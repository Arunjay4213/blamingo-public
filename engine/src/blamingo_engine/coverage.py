"""Does the prompt state the change that the failing hidden tests check? A judged check: one model call per task.

A task whose prompt does not ask for the tested change cannot be passed for any reason a repo fix could change. Whether
a text asks for a behaviour cannot be read mechanically, so a model answers, and the engine accepts the answer only
with a quote it can find: words of the prompt for "stated", an added line of the hidden tests for "not stated".
The model has no tools and never sees the gold patch, so its answer cannot lean on how the fix was made.
"""

import hashlib
from pathlib import Path

from . import modelcall
from .agentbinary import AgentBinary
from .cluster import collapse, test_module_sections
from .statement import request_text
from .states import CallEnd, PromptCoverage, RejectReason

MIN_QUOTE_CHARS = 12
CLIP = {"prompt": 24000, "test_patch": 30000, "red_output": 4000}

SYSTEM = """\
You check one thing about a coding task made from a merged pull request.
You get the task text an engineer is given, the hidden test patch, and the end of the output of those tests on the
code before the change. The engineer never sees the tests and must write the change from the task text and the
repository alone.
Say how much of what the failing tests check the task text asks for.
- tested_change: one sentence saying what behaviour the failing tests check.
- covered: "All" when the task text states or directly implies every behaviour the failing tests check.
  "Some" when it asks for the main change and a failing test also checks a behaviour, an input or a case the text
  never mentions. "None" when the text does not ask for the tested change at all: it is a question, it has no
  request, it asks for something else, or it describes only a problem that is not what the tests check.
- request_quote: the words of the task text that ask for the tested change, copied exactly from one place in it.
  An empty string when covered is "None".
- unstated_test_line: one added line of the hidden test patch, copied exactly without its leading "+", that checks
  something the task text does not ask for. An empty string when covered is "All".
- reason: one sentence.
Exact names, messages and values do not have to be in the task text. Judge the behaviour, not the wording.
Use only what you are given."""

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["tested_change", "covered", "request_quote", "unstated_test_line", "reason"],
    "properties": {"tested_change": {"type": "string"}, "covered": {"type": "string", "enum": ["All", "Some", "None"]},
                   "request_quote": {"type": "string"}, "unstated_test_line": {"type": "string"},
                   "reason": {"type": "string"}},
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


def input_sha256(task: dict) -> str:
    """What a judgement was made on. A stored judgement counts only while the prompt and the tests are the same."""
    return hashlib.sha256(f"{request_text(task)}\0{task['test_patch']}".encode("utf-8", "surrogateescape")).hexdigest()


def settle(task: dict, answer: dict) -> tuple[PromptCoverage, str]:
    """The state for a model answer. An answer whose quote the engine cannot find is Unverified, whatever it says."""
    request = collapse(answer["request_quote"])
    in_prompt = len(request) >= MIN_QUOTE_CHARS and request in collapse(request_text(task))
    test_line = collapse(answer["unstated_test_line"])
    added = {collapse(line[1:]) for line in task["test_patch"].splitlines()
             if line.startswith("+") and not line.startswith("+++")}
    in_tests = len(test_line) >= MIN_QUOTE_CHARS and test_line in added
    if answer["covered"] == "All":
        return (PromptCoverage.STATED, "") if in_prompt else (
            PromptCoverage.UNVERIFIED, "the judge said All, but its request quote is not in the prompt")
    if not in_tests:
        return PromptCoverage.UNVERIFIED, (f"the judge said {answer['covered']}, but its test line is not an added "
                                           "line of the hidden test patch")
    if answer["covered"] == "None":
        return PromptCoverage.NOT_STATED, ""
    return (PromptCoverage.PARTLY_STATED, "") if in_prompt else (
        PromptCoverage.UNVERIFIED, "the judge said Some, but its request quote is not in the prompt")


def judge(task: dict, model: str, binary: AgentBinary, budget: modelcall.Budget | modelcall.Reservation,
          work: Path) -> dict | None:
    """One model call, stored as `prompt_coverage` on the task. None when the cost cap did not cover the call, or the
    call was not started because calls in a row had ended on limits."""
    clipped: list[str] = []
    text = "\n".join([
        "== Task text the engineer is given (title, then body)", _clip(request_text(task), "prompt", clipped),
        "== Hidden test patch, test modules only", _clip(test_module_sections(task), "test_patch", clipped),
        "== End of the output of the hidden tests on the code before the change", _clip(red_output(task), "red_output", clipped)])
    made = modelcall.call(f"prompt coverage {task['id']}", model, binary, SYSTEM, text, SCHEMA, budget, work)
    detail = made.record.get("detail", "")
    if made.end is not CallEnd.ANSWERED and (modelcall.stopped_by_cap(detail) or modelcall.not_started(detail)):
        return None
    result = {"input_sha256": input_sha256(task), "model": model, "clipped": clipped, "call": made.record}
    if made.end is CallEnd.ANSWERED:
        state, detail = settle(task, made.output)
        result |= {"state": state, "detail": detail, "judgement": made.output}
    else:
        result |= {"state": PromptCoverage.JUDGE_FAILED, "detail": made.record.get("detail", "the model call failed")}
    task["prompt_coverage"] = result
    return result


def current(task: dict) -> dict | None:
    """The stored judgement, when it was made on the prompt and the tests the task has now."""
    stored = task.get("prompt_coverage")
    return stored if stored and stored["input_sha256"] == input_sha256(task) else None


def needs_judgement(task: dict) -> bool:
    """No judgement for the prompt the task has now, or a call that gave no answer."""
    stored = current(task)
    return stored is None or stored["state"] == PromptCoverage.JUDGE_FAILED


def rejection(task: dict) -> tuple[RejectReason, str] | None:
    """Only a verified NotStated rejects. PartlyStated is recorded and kept: the rule prefers a missed bad task over a
    wrongly rejected one."""
    stored = current(task)
    if not stored or stored["state"] != PromptCoverage.NOT_STATED:
        return None
    j = stored["judgement"]
    return RejectReason.TESTED_CHANGE_NOT_STATED, (
        f"the prompt does not ask for what the failing tests check ({j['tested_change']}): {j['reason']} "
        f"A test line it does not cover: `{collapse(j['unstated_test_line'])[:160]}`")
