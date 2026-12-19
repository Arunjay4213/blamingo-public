"""What the hidden tests check that the statement does not say. A judged reading: one model call per task.

A model reads the statement and the hidden test patch, and never the gold patch, so nothing it writes can come from
how the fix was made. For each test the patch adds or changes it gives one of three answers, and the engine accepts
each only with something it can check:

- Stated: the statement asks for what the test checks. The quote must be in the statement.
- NotStated: one requirement line for the behaviour the statement leaves out. The line must pass `line_checks`.
- Contradicted: the statement asks for the opposite. The quote must be in the statement, and the task is rejected.
"""

import builtins
import keyword
import re
from pathlib import Path

from . import leaks, modelcall, statement
from .agentbinary import AgentBinary
from .cluster import collapse, test_module_sections
from .states import CallEnd, ReadingState, TestCoverage, TestVerdict

MIN_QUOTE_CHARS = 12
MAX_LINE_CHARS = 300
# The most one reading may cost. A reading's answer grows with the number of tests, so it gets more room than the
# calls of `cluster` and `fix`; the measured costs are in docs/DECISIONS.md, decision 125.
MAX_READING_COST_USD = 0.60
CLIP = {"statement": 24000, "test_patch": 40000, "red_output": 4000}
BACKTICKED = re.compile(r"`([^`\n]+)`")
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")
# Names of the language itself (`None`, `ValueError`, `dict`): a line may use them whether or not a test spells them.
LANGUAGE_NAMES = set(dir(builtins)) | set(keyword.kwlist)

SYSTEM = """\
You complete the statement of a coding task made from a merged pull request.
You get the statement an engineer is given, the hidden test patch, and the end of the output of those tests on the
code before the change. The engineer never sees the tests and must write the change from the statement and the
repository alone. The tests then grade the work, so the statement has to say every behaviour they check.

Cover every test function that the patch adds or changes, each in exactly one entry. Leave out tests the patch does
not touch. Tests that check the same behaviour share one entry.
- tests: the names of the test functions of this entry, exactly as in the patch, without class or parameters.
- checks: one short sentence that says which behaviour these tests check.
- verdict:
  "Stated" when the statement states that behaviour or directly implies it.
  "NotStated" when an engineer could do everything the statement asks and still fail these tests, because they
  check a behaviour, an input, a case, a default, an error or an output format that the statement never mentions.
  "Contradicted" when the statement asks for the opposite of what these tests check.
- quote: for "Stated" and "Contradicted", the words of the statement that state the behaviour, or its opposite,
  copied exactly from one place in it. An empty string for "NotStated".
- requirement: for "NotStated", one line that states the missing behaviour as a requirement. An empty string otherwise.

Rules for a requirement line:
- Plain English, at most 300 characters. Say in which situation or for which input, and what must then happen: the
  exact value, error type or message where the test pins one down.
- Say what must be observable. Never say how to implement it, and never say where the change goes: no file, no
  module and no function to edit. A function, class or key may be named only as something the tests call or read.
- Name only functions, classes, parameters, keys and values that the tests use or that the statement already names,
  each in backticks.
- State only behaviour that these tests check. Add nothing else that the repository may expect of a change, such as
  a changelog or release note entry, lint, format or type checks, documentation, or a list where new things are
  registered. Finding those is the engineer's own work.
- Do not mention the tests, a test file, or that tests exist.
- One line states one behaviour. Tests that need different missing behaviours go in different entries.
- A name or a text that the statement already lists as required is given. Do not repeat it as a line.
Use only what you are given."""

SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["entries"],
    "properties": {"entries": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["tests", "checks", "verdict", "quote", "requirement"],
        "properties": {"tests": {"type": "array", "items": {"type": "string"}}, "checks": {"type": "string"},
                       "verdict": {"type": "string", "enum": [v.value for v in TestVerdict]},
                       "quote": {"type": "string"}, "requirement": {"type": "string"}}}}},
}


def _clip(text: str, part: str, clipped: list[str]) -> str:
    limit = CLIP[part]
    if len(text) <= limit:
        return text
    clipped.append(part)
    head = limit * 2 // 3
    return f"{text[:head]}\n[... {len(text) - limit} characters left out ...]\n{text[-(limit - head):]}"


def red_output(task: dict) -> str:
    """The stored end of the hidden tests' output at the base commit: which tests fail before the fix."""
    red = [c for c in task.get("validation", {}).get("checks", []) if c["name"].startswith("RED")]
    return red[-1].get("log_tail", "") if red else ""


def line_checks(task: dict, line: str, tests_text: str, given_text: str) -> str:
    """The name of the first check a requirement line fails, or an empty string.

    WithinLength: at most MAX_LINE_CHARS characters.
    NoFixLine: the line holds no whole added line of the gold patch, which is the leak check's measure of quoted fix code.
    NamesFromTests: every identifier it puts in backticks is in the hidden tests or in the statement, so the line
    cannot name something only the fix has.
    NoTestReference: it names no hidden test file and no test function.
    NamesFixFile, NamesRepoCheck: the two rules of `statement.out_of_scope`.
    """
    if len(line) > MAX_LINE_CHARS:
        return "WithinLength"
    flat = leaks.norm(line)
    if any(len(statement.WORD.findall(fix_line)) > 1 and fix_line in flat for fix_line in statement.fix_lines(task)):
        return "NoFixLine"
    if scope := statement.out_of_scope(task, line):
        return scope
    known = set(IDENTIFIER.findall(tests_text)) | set(IDENTIFIER.findall(given_text)) | LANGUAGE_NAMES
    if any(name not in known for span in BACKTICKED.findall(line) for name in IDENTIFIER.findall(span)):
        return "NamesFromTests"
    test_names = set(re.findall(r"def (test\w*)", tests_text)) | {path.rsplit("/", 1)[-1] for path in task["tests_to_run"]}
    if any(leaks.mentions(line, name) for name in test_names):
        return "NoTestReference"
    return ""


def settle_entry(task: dict, entry: dict, tests_text: str, given_text: str) -> dict:
    """One answer of the model, for one or more tests, with the state the engine gives it. A test name that is not a
    test function of the hidden test patch is set aside under `unknown_tests`."""
    quote = collapse(entry["quote"])
    quoted = len(quote) >= MIN_QUOTE_CHARS and quote in collapse(given_text)
    known = [name for name in entry["tests"] if re.search(rf"def {re.escape(name)}\b", tests_text)]
    result = {"tests": known, "checks": entry["checks"], "verdict": entry["verdict"]}
    if len(known) < len(entry["tests"]):
        result["unknown_tests"] = [name for name in entry["tests"] if name not in known]
    if not known:
        return result | {"state": TestCoverage.UNKNOWN_TEST, "detail": "no test function of that name is in the hidden test patch"}
    if entry["verdict"] == TestVerdict.NOT_STATED:
        line = " ".join(entry["requirement"].split())
        failed = line_checks(task, line, tests_text, given_text) if line else "Empty"
        if failed:
            return result | {"state": TestCoverage.LINE_REJECTED, "detail": failed, "requirement": line}
        return result | {"state": TestCoverage.REQUIRED, "requirement": line}
    if not quoted:
        return result | {"state": TestCoverage.UNVERIFIED, "quote": entry["quote"],
                         "detail": f"the model said {entry['verdict']}, but its quote is not in the statement"}
    state = TestCoverage.STATED if entry["verdict"] == TestVerdict.STATED else TestCoverage.CONTRADICTED
    return result | {"state": state, "quote": entry["quote"]}


def read(task: dict, model: str, binary: AgentBinary, budget: modelcall.Budget | modelcall.Reservation,
         work: Path) -> dict | None:
    """One model call, stored as `test_reading` on the task. None when the call was not started: the cost cap did not
    cover it, or calls in a row had ended on limits.

    The model is given the statement without any earlier reading's lines, so a reading never rests on itself.
    """
    clipped: list[str] = []
    given_text = statement.text_before_reading(task)
    tests_text = test_module_sections(task)
    text = "\n".join([
        "== Statement the engineer is given", _clip(given_text, "statement", clipped),
        "== Hidden test patch, test modules only", _clip(tests_text, "test_patch", clipped),
        "== End of the output of the hidden tests on the code before the change", _clip(red_output(task), "red_output", clipped)])
    made = modelcall.call(f"test reading {task['id']}", model, binary, SYSTEM, text, SCHEMA, budget, work)
    # A call that was not started ends the command. One that ended at its own limit is this task's failure, kept with
    # what it cost, and the next task is read.
    if made.end is not CallEnd.ANSWERED and modelcall.not_started(made.record.get("detail", "")):
        return None
    result = {"input_sha256": statement.reading_input_sha256(task), "model": model, "clipped": clipped, "call": made.record}
    if made.end is CallEnd.ANSWERED:
        result |= {"state": ReadingState.READ,
                   "entries": [settle_entry(task, entry, tests_text, given_text) for entry in made.output["entries"]]}
    else:
        result |= {"state": ReadingState.READ_FAILED, "detail": made.record.get("detail", "the model call failed"),
                   "entries": []}
    task["test_reading"] = result
    return result
