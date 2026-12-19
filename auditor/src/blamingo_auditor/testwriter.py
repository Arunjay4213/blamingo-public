"""Tests of behaviour, written from the ticket and the person's answers before any code exists.

A test id is the test file's path, two colons, and the test function's name: `auditor_tests/test_x.py::test_name`.
For a test method it is the path, the class name and the method name, each joined by two colons.
The behaviour of a test is its docstring without its claim block (the form is in the docstring of `suitechecks`), with
each run of white space made one space and none left at the ends. A docstring without a claim block is all behaviour.
"""

import ast
import json
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath, PureWindowsPath

from blamingo_auditor import suitechecks
from blamingo_auditor.questions import QUOTED_LITERALS, Decision, ModelCall, Question, normalise
from blamingo_auditor.shape import ShapeEntry
from blamingo_auditor.ticketread import Requirement, RequirementKind

# suitechecks reads tests with this module's helpers and this module reads claims with suitechecks, so each imports
# the other as a module and reaches its names only when called; a `from` import of a name in either one would fail.

LONG_TEXT_CHARS = 40
MOCK_MODULES = ("unittest.mock", "mock")
PATCH_FORMS = ("", ".object", ".dict", ".multiple")
FIXTURES_THAT_PATCH = ("mocker", "monkeypatch")
PATCH_CALLS = frozenset(
    [f"{module}.patch{form}" for module in MOCK_MODULES for form in PATCH_FORMS]
    + [f"mocker.patch{form}" for form in PATCH_FORMS]
    + ["monkeypatch.setattr"]
)
WORKING_FOLDER_CALLS = frozenset(["os.chdir", "os.fchdir", "contextlib.chdir", "monkeypatch.chdir"])
COMPARISONS_ON_TEXT = (ast.Eq, ast.NotEq, ast.In, ast.NotIn)


class Fault(StrEnum):
    """A fault that makes a test unfair to a correct change wherever the code runs."""

    PrivateName = "PrivateName"
    PatchesInternals = "PatchesInternals"
    ExactLongText = "ExactLongText"
    NoDocstring = "NoDocstring"


class ApartFault(StrEnum):
    """A fault only when the code runs Apart (CodeRuns), where the tests' process is not the code's."""

    ChangesWorkingFolder = "ChangesWorkingFolder"


class Refusal(StrEnum):
    ReplyUnreadable = "ReplyUnreadable"
    FaultFound = "FaultFound"


class CodeRuns(StrEnum):
    """Where the code under test runs while a suite is checked and judged, which decides whether the writer is given
    SPLIT_RULE and whether `behaviour_faults` refuses ChangesWorkingFolder. WithTheTests: in the tests' own process,
    as under `runner.LocalRunner` and `runner.ContainerRunner`. Apart: in another process, as under
    `split_runner.SplitRunner`."""

    WithTheTests = "WithTheTests"
    Apart = "Apart"


@dataclass(frozen=True)
class FoundFault:
    """One fault in a test file. `line` counts from 1, and `detail` is the name or the text at fault."""

    fault: Fault | ApartFault
    line: int
    detail: str


@dataclass(frozen=True)
class WrittenTests:
    """Test files by path, and the behaviour of every test in them by test id."""

    files: Mapping[str, str]
    behaviours: Mapping[str, str]


@dataclass(eq=False)
class TestsRefused(Exception):
    """The tests a model wrote were not accepted.

    `faults` maps each file path to the faults found in it, and is empty when the reason is ReplyUnreadable.
    `claim_faults` holds the faults of what the tests say they check, as `suitechecks.check_claims` finds them, and is
    empty unless `write_tests_with_claims` refused the reply for them.
    `reply` is the text the model returned when `listed_files_call` refused it before it became the map form, so a
    caller that keeps every reply loses none; it is the empty text for every other refusal, whose reply the caller
    already holds.
    """

    reason: Refusal
    faults: Mapping[str, tuple[FoundFault, ...]]
    claim_faults: "tuple[suitechecks.SuiteFault, ...]" = ()
    reply: str = ""


def writing_prompt(ticket: str, answers: Sequence[Decision], repo_notes: str) -> str:
    """The prompt of `write_tests` and `write_tests_with_claims`. It holds the ticket, every answer's topic and choice
    and the repo notes word for word, and states the docstring form of `suitechecks`: the claim lines, word for word,
    and that every answer's topic is named by at least one test."""
    answer_lines = "\n".join(f"- {answer.topic}: {answer.choice}" for answer in answers) or "- (none)"
    return (
        "Write pytest tests of behaviour for the ticket below, before any code for it exists.\n"
        "The person who owns the ticket answered the open questions as listed; the tests must hold to those answers.\n"
        "Test only what the ticket and the answers state, through the public interface they name.\n"
        "Never import or touch a name that starts with an underscore, never patch or monkeypatch anything, and never "
        "assert on an exact long message the ticket and the answers do not give word for word.\n"
        "Use only names of the repo that exist in it today or that the ticket or an answer names, and reach them by "
        "plain imports and attribute reads: no importlib, pkgutil, pydoc or runpy, no __import__, eval or exec, no star "
        "import, and no getattr with a name that is not a string literal.\n"
        "Every test function carries a docstring of this form, which says what the test checks:\n"
        "- first one sentence that states in plain words the behaviour it checks;\n"
        "- then a blank line;\n"
        f"- then exactly one line that is either `{suitechecks.CHECKS_THE_TICKET}`, for a test of the ticket itself, "
        f"or `{suitechecks.CHECKS_THE_ANSWER_ON} <topic>`, with the topic of one answer below as it is written there;\n"
        f"- and, only for a test of behaviour that must not change, which passes on the code as it is today, one more "
        f"line `{suitechecks.GUARDS_EXISTING_BEHAVIOUR}`.\n"
        "Write each of those lines exactly as given, and no other line after the blank line.\n"
        "Every answer's topic is named by at least one test.\n"
        "A test that is not marked as guarding existing behaviour must fail on the code as it is today.\n"
        "An example:\n"
        "    def test_a_transfer_to_the_same_account_changes_nothing():\n"
        '        """A transfer from an account to itself leaves its balance as it was.\n'
        "\n"
        f"        {suitechecks.CHECKS_THE_ANSWER_ON} same account\n"
        '        """\n'
        "Reply with one JSON object and nothing else, of the shape "
        '{"files": {"<relative path ending in .py>": "<python source>"}}.\n\n'
        f"Ticket:\n{ticket}\n\n"
        f"Answers:\n{answer_lines}\n\n"
        f"Repo notes:\n{repo_notes}\n"
    )


def is_path_inside_repo(path: str) -> bool:
    if not path or "\\" in path or PureWindowsPath(path).drive:
        return False
    posix = PurePosixPath(path)
    return not posix.is_absolute() and ".." not in posix.parts and posix.suffix == ".py" and posix.name != ".py"


def collected_tests(tree: ast.Module) -> Iterator[tuple[tuple[str, ...], ast.FunctionDef | ast.AsyncFunctionDef]]:
    """Yield each collected test with the names that lead to it: top level functions and methods of classes.

    pytest's own rules, its settings and inheritance cannot all be read from the source, so the seal refuses a suite
    whose run on the base workspace reports other test functions than these (`NotCollected`, `UnreadTest`), and for a
    sealed suite these are the tests pytest runs.
    """

    def walk(body: list[ast.stmt], prefix: tuple[str, ...]):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                yield (*prefix, node.name), node
            elif isinstance(node, ast.ClassDef):
                yield from walk(node.body, (*prefix, node.name))

    return walk(tree.body, ())


def behaviour_of(function: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    return suitechecks.read_claim(ast.get_docstring(function, clean=True) or "").behaviour


def unreadable() -> TestsRefused:
    return TestsRefused(Refusal.ReplyUnreadable, {})


def parse_files(reply: str) -> dict[str, str]:
    try:
        parsed = json.loads(reply)
    except (json.JSONDecodeError, RecursionError) as error:
        raise unreadable() from error
    if not isinstance(parsed, dict) or set(parsed) != {"files"} or not isinstance(parsed["files"], dict):
        raise unreadable()
    files = parsed["files"]
    for path, source in files.items():
        if not is_path_inside_repo(path) or not isinstance(source, str):
            raise unreadable()
    return files


# The shape a provider is asked to hold the writer's reply to (`model.json_call`): a schema cannot hold a map whose keys
# are paths, so the files come as a list, and `listed_files_call` turns it into the map `parse_files` reads.
FILES_SCHEMA = {
    "type": "object",
    "properties": {"files": {"type": "array", "items": {
        "type": "object",
        "properties": {"path": {"type": "string"}, "source": {"type": "string"}},
        "required": ["path", "source"],
        "additionalProperties": False,
    }}},
    "required": ["files"],
    "additionalProperties": False,
}
LIST_FORM = (
    '\nGive "files" as a list, not as a map: {"files": [{"path": "<relative path ending in .py>", "source": '
    '"<python source>"}]}, with each path once.\n'
)


def listed_files_call(ask: ModelCall) -> ModelCall:
    """Wrap a model call so the writer's reply may come as a list of files, which a JSON schema can hold.

    The prompt gets one more line that asks for `{"files": [{"path": ..., "source": ...}]}`, and such a reply is
    returned as the map form `{"files": {path: source}}`, which `write_tests` and `write_tests_with_claims` read.
    A reply that is not that list form, or that gives a path twice, raises TestsRefused with ReplyUnreadable: two
    sources for one path are never merged and neither is chosen. Such a refusal carries the reply's text.
    """

    def asking(prompt: str) -> str:
        reply = ask(prompt + LIST_FORM)
        refused = TestsRefused(Refusal.ReplyUnreadable, {}, reply=reply)
        try:
            parsed = json.loads(reply)
        except (json.JSONDecodeError, RecursionError) as error:
            raise refused from error
        items = parsed.get("files") if isinstance(parsed, dict) and set(parsed) == {"files"} else None
        if not isinstance(items, list) or not all(isinstance(item, dict) and set(item) == {"path", "source"} for item in items):
            raise refused
        paths = [item["path"] for item in items]
        if not all(isinstance(path, str) for path in paths) or len(set(paths)) != len(paths):
            raise refused
        return json.dumps({"files": {item["path"]: item["source"] for item in items}})

    return asking


def write_tests(ticket: str, answers: Sequence[Decision], repo_notes: str, ask: ModelCall) -> WrittenTests:
    """Write the tests of a ticket with one call of `ask`.

    The prompt holds the ticket, every answer's topic and choice, and the repo notes word for word.
    No argument carries a change or a diff, so the tests cannot be fitted to one.
    The whole reply must be one JSON object of the shape `{"files": {"<path>": "<python source>"}}`.
    Every path is relative, stays inside the repo, and ends in `.py`; every source parses as Python; and the files
    hold at least one test function between them.
    A reply that breaks any of this raises TestsRefused with ReplyUnreadable.
    A reply in which `behaviour_faults` finds a fault, with the ticket and the answers as the allowed text, raises
    TestsRefused with FaultFound and the faults by file.
    """
    written = readable_reply(ask(writing_prompt(ticket, answers, repo_notes)))
    faults = file_behaviour_faults(written.files, ticket, answers)
    if faults:
        raise TestsRefused(Refusal.FaultFound, faults)
    return written


def readable_reply(reply: str) -> WrittenTests:
    """The tests of a reply, or TestsRefused with ReplyUnreadable as `write_tests` says."""
    files = parse_files(reply)

    trees = {}
    for path, source in files.items():
        try:
            trees[path] = ast.parse(source, filename=path)
        except (SyntaxError, ValueError) as error:
            raise unreadable() from error

    behaviours = {
        "::".join((path, *names)): behaviour_of(function)
        for path, tree in trees.items()
        for names, function in collected_tests(tree)
    }
    if not behaviours:
        raise unreadable()
    return WrittenTests(files=dict(files), behaviours=behaviours)


def file_behaviour_faults(
    files: Mapping[str, str], ticket: str, answers: Sequence[Decision], code_runs: CodeRuns = CodeRuns.WithTheTests,
) -> dict[str, tuple[FoundFault, ...]]:
    allowed = allowed_text(ticket, answers)
    return {path: found for path, source in files.items() if (found := behaviour_faults(source, allowed, code_runs))}


def write_tests_with_claims(
    ticket: str, answers: Sequence[Decision], repo_notes: str, ask: ModelCall,
) -> WrittenTests:
    """Write the tests of a ticket with one call of `ask`, as `write_tests` does, and refuse tests that do not say what
    they check.

    The prompt is `writing_prompt`, which states the form of the docstring of `suitechecks`: the behaviour sentence,
    a blank line, one `Checks the ticket.` or `Checks the answer on: <topic>` line, and `Guards existing behaviour.`
    for a test of behaviour that must not change, with every answer's topic named by at least one test.
    Every refusal for ReplyUnreadable of `write_tests` stands. Otherwise the reply is checked with both
    `behaviour_faults` and `suitechecks.check_claims` with these answers, and when either finds a fault the reply raises
    TestsRefused with FaultFound, `faults` holding the files with a behaviour fault as `write_tests` gives them (empty
    when none has one), and `claim_faults` the faults of `check_claims` (empty when it Held).
    The behaviours of the WrittenTests are the behaviour sentences only.
    `write_tests` itself does not check the claims, because the suites of version 0.2 say nothing of what they check.
    """
    return accepted_with_claims(ask(writing_prompt(ticket, answers, repo_notes)), ticket, answers)


def accepted_with_claims(
    reply: str, ticket: str, answers: Sequence[Decision], code_runs: CodeRuns = CodeRuns.WithTheTests,
) -> WrittenTests:
    """The tests of a reply once `write_tests_with_claims`'s checks accept them, or the TestsRefused it raises;
    `behaviour_faults` reads them for where the code runs (`code_runs`)."""
    written = readable_reply(reply)
    faults = file_behaviour_faults(written.files, ticket, answers, code_runs)
    claims = suitechecks.check_claims(written.files, answers)
    if claims.state is suitechecks.CheckState.CouldNotBeChecked:
        raise unreadable()
    if faults or claims.state is suitechecks.CheckState.Faults:
        raise TestsRefused(Refusal.FaultFound, faults, claims.faults)
    return written


class Basis(StrEnum):
    """What a test of a suite written from requirements rests on (decisions 208 and 210).

    Stated: it names a requirement, a sentence of the ticket. Answered: it names a question a person settled.
    Unnamed: its claim names no answer of the list, names more than one, or says it checks the ticket; such a suite
    is refused at the seal, and the basis is given so that what was refused can be read.
    """

    Stated = "Stated"
    Answered = "Answered"
    Unnamed = "Unnamed"


@dataclass(frozen=True)
class SettledQuestion:
    """A question a person settled as one of the choices on offer: its topic, the choice, and the person's words it
    rests on. `subject`, in this and the other settled answers, is `subject_of` the quote in the text it was found in:
    the line that heads the list or table the quote is an item or a row of, or the empty text (issue #511)."""

    topic: str
    choice: str
    quote: str
    subject: str = ""


@dataclass(frozen=True)
class SettledOtherwise:
    """A question a person settled as none of the choices on offer: its topic and the person's words. What was chosen
    is only in those words, so no sentence of a model about them reaches the writer. The topic is given as it is: the
    caller cuts a reader's quoted wording from it where the people never saw it (`pipeline`, issue #418)."""

    topic: str
    quote: str
    subject: str = ""


@dataclass(frozen=True)
class SettledInTheirWords:
    """A question the replay's stand-in settled as one of the choices on offer: its topic and the words of the people
    of the change it rests on. The choice's text is a reader's wording, which those words may not support in every
    detail, so it stays in the record and reaches no prompt of the writer (issue #418)."""

    topic: str
    quote: str
    subject: str = ""


@dataclass(frozen=True)
class ChangedRequirement:
    """A requirement of the ticket that the people of the change settled otherwise, as the replay's stand-in found in
    their words (`standin.RequirementFate.Changed`, issue #419): the ticket's sentence and their words."""

    sentence: str
    quote: str
    subject: str = ""


SettledAnswer = SettledQuestion | SettledOtherwise | SettledInTheirWords | ChangedRequirement


@dataclass(frozen=True)
class WriterAnswer:
    """One answer the writer of a suite from requirements is given.

    `name` is `R1`, `R2`, ... for a requirement and `Q1`, `Q2`, ... for a settled question; a test names it with
    `Checks the answer on: <name>`. `text` is what the test checks.
    """

    name: str
    text: str
    basis: Basis

    @property
    def decision(self) -> Decision:
        """The answer as the writer and the checks take it: the name as the topic and the text as the choice."""
        return Decision(self.name, self.text)


@dataclass(frozen=True)
class SuiteTest:
    """One test of a suite written from requirements: its test id, its behaviour sentence, the name of the answer its
    claim names as the WriterAnswer gives it (the empty text for an Unnamed test), its role and its basis."""

    test_id: str
    behaviour: str
    answer: str
    role: "suitechecks.Role"
    basis: Basis


REQUIREMENT_RULES = (
    "\n\nHow to read the answers of this ticket, and rules for its tests:\n"
    "- Each answer is a sentence copied from the ticket (R1, R2, ...) or what the people of the change decided "
    "(Q1, ...). Write at least one test for every answer and no test for anything else. A test checks what its "
    "sentence says and nothing the sentence does not say.\n"
    # Issues #417 and #497: the writer applied a sentence to a case the ticket never names, on tox 4048 a string form
    # instead of the ticket's table, on conan 20208 a folder instead of the ticket's failing `conanfile.py` call, on
    # zarr 4402 an in-memory store instead of the ticket's HTTP listing; on zarr 4288 a guard applied a table row about
    # the default to an explicit `fill_value=None`. The rule stated as a principle alone was not followed.
    "- Test each answer on the case it is about: the call, the command, the input, the file or the store that the "
    "answer or the ticket gives for it, used as the ticket gives it, with the same kind of input (a file where it "
    "gives a file, not a folder; the store, the transport or the class it uses, not another one). Where the ticket "
    # Issue #522: conan 20208 shows two failing calls; the one test made only the call its answer quoted, and a change
    # that broke the other call, with a folder in its path, passed.
    "shows calls or commands that go wrong today, each of them is made as the ticket writes it by at least one test "
    "of new behaviour that checks what the answer about it says, also when two of them fail the same way and an "
    "answer quotes only one: two calls whose arguments differ, such as a path with folders and a file name alone, "
    "are two cases. A suite in which such a call is made only by guards is refused. Where the case already holds on "
    "the code as it is "
    "today, its tests are guards. Never apply an answer to an input, a form or a case that neither the answer nor "
    "the ticket names, to have a test that fails or to make a set-up easier. A guard, too, checks only a case its "
    "answer is about.\n"
    "- A text a test of new behaviour expects comes word for word from the ticket or an answer, or is a text the file "
    "gives the code or a guard of the file expects; never word a message, a count or a format yourself.\n"
    # The claim lines are written out, since suitechecks is only partly loaded when it imports this module.
    "- Every test names its answer with a line `Checks the answer on: R1` (or Q1 and so on). Never "
    "write `Checks the ticket.`.\n"
    "- Assert on what someone who uses the software sees when the sentence holds: the result, the output or the "
    "message, the files written, and not only that a command ended without an error or that some error of a class "
    "was raised. Where the sentence names a message, a value or a place, the test checks that. A change that only "
    "silences an error, or that handles one of the cases a sentence lists and not the others, must not pass. A test "
    "of new behaviour whose only assertions are that a text is absent, that an exception is not raised or that a "
    "call does not fail is refused, unless the sentence it checks itself says that something is not there or does "
    "not happen.\n"
    "- Every test file holds at least one test marked as guarding existing behaviour that uses the same set-up as the "
    "file's other tests and passes on the code as it is today, so that a mistake in the set-up shows before the "
    "change. A guard names the answer it stands beside.\n"
    "- A test of new behaviour must reach the code under test on the code as it is today and fail there because the "
    "behaviour is missing, never because its own set-up fails. Import a module the ticket creates inside the test "
    "that uses it, never at the top of the file.\n"
)


# Issue #451: under the split runner every guard of build 5 started an HTTP server in the test's process, which the
# code, in a container with no network, could not reach, so the seal refused the suite as GuardDoesNotPass.
# Review A11: it must recommend no call of PATCH_CALLS, since `behaviour_faults` refuses each in every mode.
SPLIT_RULE = (
    "- The tests run in one process and the code under test runs in another process, in a container with no network "
    "that sees only its own copy of the repo. A server, socket, thread or file a test makes on its own side cannot "
    "be reached by the code, so never start a server or listen on a port on the test's side for the code to call. "
    "Make what the code must reach through the modules the code itself imports (such as `module.socket.socket()` or "
    "`module.threading.Thread(target=module.function)` for the module under test), so it is made where the code "
    "runs.\n"
    "- The code's working folder is its own copy of the repo. A test that changes its own working folder, with "
    "`monkeypatch.chdir`, `os.chdir` or `contextlib.chdir`, is refused, since the code never sees the change.\n"
    "- When the code does its work on a thread or a queue it starts, such as a worker that posts a comment, and the "
    "ticket allows it, drive that work inside one of the test's calls to the code: call the code's own function that "
    "runs the job or waits for it, rather than sleeping or polling the test's own objects. A function of the test "
    "that the code calls from its own thread is still called while the test sleeps or polls, but a wait inside a "
    "call does not depend on guessing how long the work takes.\n"
)


def writer_answers(requirements: Sequence[Requirement], settled: Sequence[SettledAnswer]) -> tuple[WriterAnswer, ...]:
    """The answers a suite from requirements is written from: the requirements of the kind Requirement as `R1`, `R2`,
    ... in their order, with the basis Stated and the sentence as the text, then the settled questions as `Q1`, `Q2`,
    ... in their order, with the basis Answered.

    A requirement of the kind Example is not an answer: it is a question, and comes back only as a settled question.
    Each text is whole sentences (issue #606): the topic, or a ChangedRequirement's sentence, and a SettledQuestion's
    choice each end with a full stop unless they already end with `.`, `?` or `!` (a closing quote, backtick or
    bracket after it allowed).
    A SettledQuestion holds its topic, the choice, and the quote it rests on. When the quote is the choice itself, white
    space squeezed, with no subject, as for every choice a person picks (`personanswers.parse`), the text holds the
    topic and that the people chose the choice from those on offer (PEOPLE_CHOSE), then the choice, and no
    IN_THEIR_WORDS: they picked those words and did not write them (issue #606).
    A SettledOtherwise's text holds its topic as given, that it was settled as none of the choices on offer, and the
    quote.
    A SettledInTheirWords's text holds its topic, that the people of the change settled it, and the quote, and never
    the choice the stand-in picked. Its topic is `topic_without_quoted` of it, since it is a reader's and the answer
    rests only on the people's words (issue #418).
    A ChangedRequirement's text holds the ticket's sentence, that the people of the change settled it otherwise, and
    the quote.
    In every settled answer with a subject the quote is given as `In their words, under "<subject>": "<quote>"`, so an
    item of a list is never read without the line that says what the list is about (issue #511).
    """
    stated = [requirement for requirement in requirements if requirement.kind is RequirementKind.Requirement]
    return (
        *(WriterAnswer(f"R{number}", requirement.sentence, Basis.Stated) for number, requirement in enumerate(stated, 1)),
        *(
            WriterAnswer(f"Q{number}", _settled_text(question), Basis.Answered)
            for number, question in enumerate(settled, 1)
        ),
    )


WITHHELD_WORDING = "[a wording withheld]"


def topic_without_quoted(topic: str) -> str:
    """A question's topic with each text between quotes or backticks (`questions.QUOTED_LITERALS`), quotes and all,
    replaced by WITHHELD_WORDING: what a reader quoted in a topic is a reader's wording, never the people's."""
    for pattern in QUOTED_LITERALS:
        topic = pattern.sub(WITHHELD_WORDING, topic)
    return topic


_LIST_ITEM = re.compile(r"^([ \t]*)(?:[-*+]|\d+[.)])[ \t]+")
_TABLE_ROW = re.compile(r"^[ \t]*\|")
_TABLE_RULE = re.compile(r"^[ \t]*\|?(?:[ \t]*:?-+:?[ \t]*\|)+[ \t]*:?-*:?[ \t]*$")
_HEADING = re.compile(r"^[ \t]*#{1,6}[ \t]+")


def subject_of(quote: str, text: str) -> str:
    """The line of `text` that says what the quote is about when the quote, found as `standin` finds it (its words in
    order with white space between them, the first place), starts on an item of a list or a row of a table, and the
    empty text otherwise (issue #511: on zarr 4402 "drops names that are empty or still contain `/`;" was an item of
    the list under "`list_dir` now:", and without that line the writer tested another layer).

    For an item: the nearest line above it, passing over blank lines, items at its own indent or deeper and lines
    indented deeper than it, that is either an item at a lesser indent (its parent item) or a line that ends with `:`
    or is a heading; any other line, such as a paragraph before a loose list, gives the empty text.
    For a row: the table's header row, when a rule row (`|---|`) follows it and the row is below that rule.
    The line is given stripped, without its list or heading marks. A quote that starts on such a line already holds
    its subject and gives the empty text, as does a quote not found in the text.
    """
    words = quote.split()
    found = re.search(r"\s+".join(re.escape(word) for word in words), text) if words else None
    if found is None:
        return ""
    lines = text.split("\n")
    index = text.count("\n", 0, found.start())
    if (item := _LIST_ITEM.match(lines[index])) is not None:
        return _list_subject(lines[:index], len(item.group(1).expandtabs()))
    if _TABLE_ROW.match(lines[index]):
        top = index
        while top > 0 and _TABLE_ROW.match(lines[top - 1]):
            top -= 1
        if index > top + 1 and _TABLE_RULE.match(lines[top + 1]):
            return lines[top].strip()
    return ""


def _list_subject(above: Sequence[str], indent: int) -> str:
    for line in reversed(above):
        if not line.strip():
            continue
        item = _LIST_ITEM.match(line)
        if item is not None:
            if len(item.group(1).expandtabs()) < indent:
                return line[item.end():].strip()
            continue
        if len(line.expandtabs()) - len(line.expandtabs().lstrip()) > indent:
            continue
        if _HEADING.match(line):
            return _HEADING.sub("", line).strip()
        return line.strip() if line.rstrip().endswith(":") else ""
    return ""


IN_THEIR_WORDS = "In their words"
PEOPLE_CHOSE = "The people of the change chose this answer from the choices on offer:"
_ENDS_A_SENTENCE = re.compile(r"[.?!][\"'`”’)\]]*$")


def _as_sentence(text: str) -> str:
    """The text stripped, with a full stop added unless it already ends with `.`, `?` or `!`, or one of them followed
    by closing quotes, backticks or brackets (issue #606: "How an ignored Re-run is shown The people ..."). A colon at
    the end becomes the full stop, since what it introduced is not what follows it here."""
    text = text.strip().removesuffix(":").rstrip()
    return text if _ENDS_A_SENTENCE.search(text) else f"{text}."


def _settled_text(question: SettledAnswer) -> str:
    quote = " ".join(question.quote.split())
    subject = " ".join(question.subject.split())
    words = f'{IN_THEIR_WORDS}, under "{subject}": "{quote}"' if subject else f'{IN_THEIR_WORDS}: "{quote}"'
    match question:
        case SettledQuestion() if not subject and quote == " ".join(question.choice.split()):
            return f"{_as_sentence(question.topic)} {PEOPLE_CHOSE} {_as_sentence(question.choice)}"
        case SettledOtherwise():
            return (f"{_as_sentence(question.topic)} The people of the change settled it as none of the choices on "
                    f"offer. {words}")
        case SettledInTheirWords():
            return f"{_as_sentence(topic_without_quoted(question.topic))} The people of the change settled it. {words}"
        case ChangedRequirement():
            return f"{_as_sentence(question.sentence)} The people of the change settled this otherwise. {words}"
        case SettledQuestion():
            return (f"{_as_sentence(question.topic)} The people of the change settled it: "
                    f"{_as_sentence(question.choice)} {words}")


def requirements_writing_prompt(
    ticket: str, answers: Sequence[WriterAnswer], repo_notes: str, agreed_shape: Sequence[ShapeEntry] = (),
    code_runs: CodeRuns = CodeRuns.WithTheTests, assumptions: Sequence[Question] = (), unsettled: Sequence[str] = (),
) -> str:
    """The prompt of `write_tests_for_requirements`: `writing_prompt` of the ticket, the answers' decisions and the
    repo notes, followed by REQUIREMENT_RULES, and then by SPLIT_RULE when the code runs Apart (issue #459): under a
    runner where the code runs with the tests the rule is false, so the prompt is as it was before issue #451.

    When `limited_answers` finds an answer that limits a behaviour, `limit_rule` of their names follows (issue #524);
    with none, the prompt is as before.

    With assumptions, the points of the readings given no test (`pipeline.TicketRead.assumptions`, decision 210),
    ASSUMPTIONS_RULE follows, then one line per assumption in the order given, `  - <topic>: <choice>` with the
    choices joined by ` / `, each text through `topic_without_quoted`, so a reader's quoted wording never reaches the
    writer (issue #507).
    With unsettled points, the questions nobody settled (answered with nothing, or left out by the limit), each as the
    caller words it, UNSETTLED_RULE follows, then one line per point in the order given, `  - <point>` (review of
    2026-12-12, A9).
    When either list is given and an answer is Answered, ANSWER_WINS_RULE follows them (issue #521): the people's
    words can settle a case the readings assumed otherwise, which a script cannot always tell. With neither, the
    prompt is as before.

    With an agreed shape (decision 214), the rules then require every test that reaches an agreed name to call it as
    the agreed entry gives it, listing one line per entry in the order agreed, `<kind> <name><signature>` with the kind
    by its value and the name and signature exactly as agreed (`function bank.transfer(amount: int) -> int`); and they
    forbid any other name the change adds. With none, the prompt is as before.
    """
    prompt = writing_prompt(ticket, [answer.decision for answer in answers], repo_notes) + REQUIREMENT_RULES
    if code_runs is CodeRuns.Apart:
        prompt += SPLIT_RULE
    limiting = limited_answers(answers)
    if limiting:
        prompt += limit_rule(limiting)
    if assumptions:
        prompt += ASSUMPTIONS_RULE + "".join(
            f"  - {topic_without_quoted(question.topic)}: "
            + " / ".join(topic_without_quoted(choice) for choice in question.choices) + "\n"
            for question in assumptions
        )
    if unsettled:
        prompt += UNSETTLED_RULE + "".join(f"  - {point}\n" for point in unsettled)
    if (assumptions or unsettled) and any(answer.basis is Basis.Answered for answer in answers):
        prompt += ANSWER_WINS_RULE
    if not agreed_shape:
        return prompt
    return prompt + AGREED_SHAPE_RULE + "".join(
        f"  {entry.kind.value} {entry.name}{entry.signature}\n" for entry in agreed_shape
    )


# Issue #507: on zarr 4288 all three readings expected an explicit `fill_value=None` to change, and the writer, never
# shown that, sealed a guard of today's behaviour on it.
ASSUMPTIONS_RULE = (
    "- The readings of this ticket assumed the points listed below where the ticket and the answers leave the "
    "behaviour open, and nobody confirmed them. Write no test of a point below, guard or not, beyond what an answer "
    "above states, and never assert the opposite of one: where a point says a behaviour changes, today's behaviour "
    "on that case is not a guard.\n"
)

# Review of 2026-12-12, A9: a point the readings disagreed on that the limit of three left unasked, or that the
# person left unanswered, reached the writer as nothing at all, while an agreed point was guarded by ASSUMPTIONS_RULE.
UNSETTLED_RULE = (
    "- The points listed below are open: the ticket offers more than one outcome for them or gives them only as an "
    "example, or its readings chose differently on them, and nobody settled them. Write no test of a point below, "
    "guard or not, beyond what an answer above states: a change may take any outcome for it.\n"
)

# Issue #521: on conan 20208 an assumption kept a `conanfile.py` path working, the people's words refused it, and the
# writer was told both to test the answer and never to assert the opposite of the assumption.
ANSWER_WINS_RULE = (
    "- Where a point listed above and an answer disagree, or a point is about a case an answer settles, the answer "
    "wins: test what the answer says, even when that is the opposite of the point, and leave the point aside.\n"
)

# Issue #524: zarr-python 4316's answer reshapes a value "only when" its shape fits, and every test used a value that
# fits, so three changes that reshape any value of the right size passed the sealed tests.
_LIMIT = re.compile(r"\b(?:only\s+(?:when|if|where)|unless|except)\b", re.IGNORECASE)
_CODE = re.compile(r"`[^`]*`")


def limited_answers(answers: Sequence[WriterAnswer]) -> tuple[str, ...]:
    """The names of the answers, in their order, whose own words limit a behaviour to some cases: "only when", "only
    if", "only where", "unless" or "except" as whole words, in any letter case, outside text between backticks.

    A Stated answer's own words are its sentence; an Answered one's are its text after IN_THEIR_WORDS, the people's
    words, or after PEOPLE_CHOSE, the choice a person picked and so stands behind, so a reader's topic, or a choice
    the people did not pick, never counts. Whether such a word limits the behaviour the
    answer is about, and not some other, no script can tell: the writer is told which answers hold one.
    """
    def own_words(answer: WriterAnswer) -> str:
        if answer.basis is Basis.Stated:
            return answer.text
        place = max(answer.text.rfind(IN_THEIR_WORDS), answer.text.rfind(PEOPLE_CHOSE))
        return answer.text[place:] if place >= 0 else ""

    return tuple(answer.name for answer in answers if _LIMIT.search(_CODE.sub(" ", own_words(answer))))


def limit_rule(names: Sequence[str]) -> str:
    """The rule the writer is given for the answers `limited_answers` names (issues #524 and #531).

    Issue #531: told only "as near as the answer allows", zarr-python 4316's writer tested excluded values that every
    tree refuses, as guards, so the rule says what nearest is, and that a guard far from the limit does not count.
    """
    return (
        "- These answers limit a behaviour to some cases, with words such as only when, unless or except: "
        f"{', '.join(names)}. For each of them, test both sides of the limit: a case it includes, where the behaviour "
        "happens, and the nearest cases it excludes, where the behaviour must not happen; there check what the ticket "
        "or the answers say happens instead, or else that the behaviour does not happen. A nearest excluded case is "
        "the included case with only what the limit is about changed and everything else kept as it is there: for a "
        "limit on a shape, unit axes added, moved or removed; for a limit on a condition, that one condition flipped. "
        "Test more than one such case. Where the code as it is today already behaves so on an excluded case, that "
        "test is a guard, and it counts as the test of the excluded side only if it uses one of these nearest cases; "
        "a case further from the limit, which today's code and a change that goes beyond the limit may both refuse, "
        "is not enough. A change that does the behaviour beyond its limit must not pass.\n"
    )


AGREED_SHAPE_RULE = (
    "- The people of the change agreed the outside shape of the change: the names it adds or whose signature it "
    "changes, listed below by kind, dotted name (module, then the name in it) and signature. A class's signature is "
    "that of its `__init__`. Every test that reaches one of these names calls it by exactly that name with arguments "
    "that fit exactly that signature. A test uses no other name the change adds. A test that fails on the code as it "
    "is today only because a New name the ticket does not name is not there yet shows nothing missing, so it never "
    "counts as the test that fails.\n"
)


def write_tests_for_requirements(
    ticket: str, answers: Sequence[WriterAnswer], repo_notes: str, ask: ModelCall,
    agreed_shape: Sequence[ShapeEntry] = (), code_runs: CodeRuns = CodeRuns.WithTheTests,
    assumptions: Sequence[Question] = (), unsettled: Sequence[str] = (),
) -> WrittenTests:
    """Write a suite from requirements with one call of `ask`, as `write_tests_with_claims` does with the answers'
    decisions, with `requirements_writing_prompt` of the agreed shape, `code_runs`, the assumptions and the unsettled
    points as the prompt.
    The assumptions are never allowed text: a test that expects a text only they hold is refused as before.

    Every refusal of `write_tests_with_claims` stands, with the same reasons and faults: so a requirement or a settled
    question that no test names refuses the reply with AnswerNotNamed. When the code runs Apart, a test that changes
    its working folder is refused too (ChangesWorkingFolder).
    A rewrite is the same call with what the writer is told about the refused suite added to the repo notes.
    """
    reply = ask(requirements_writing_prompt(
        ticket, answers, repo_notes, agreed_shape, code_runs, assumptions, unsettled,
    ))
    return accepted_with_claims(reply, ticket, [answer.decision for answer in answers], code_runs)


def tests_of(files: Mapping[str, str], answers: Sequence[WriterAnswer]) -> tuple[SuiteTest, ...]:
    """Every test of the files, as `collected_tests` finds them, by path and then in the file's order, with what its
    claim names and its basis.

    A test whose claim has exactly one `Checks` line, a `Checks the answer on:` line naming an answer's name compared
    by `questions.normalise`, has that answer's name and basis; every other test is Unnamed. The role is that of
    `suitechecks.read_claim`.
    A file that is not Python source raises SyntaxError.
    """
    by_name = {normalise(answer.name): answer for answer in answers}
    found = []
    for path in sorted(files):
        for names, function in collected_tests(ast.parse(files[path], filename=path)):
            claim = suitechecks.read_claim(ast.get_docstring(function, clean=True) or "")
            named = None
            if len(claim.checks) == 1 and isinstance(claim.checks[0], suitechecks.ChecksAnAnswer):
                named = by_name.get(normalise(claim.checks[0].topic))
            found.append(SuiteTest(
                test_id="::".join((path, *names)),
                behaviour=claim.behaviour,
                answer=named.name if named else "",
                role=claim.role,
                basis=named.basis if named else Basis.Unnamed,
            ))
    return tuple(found)


def allowed_text(ticket: str, answers: Sequence[Decision]) -> str:
    """The text a test may quote at length: the ticket and every answer's topic and choice."""
    return "\n".join([ticket, *(f"{answer.topic}\n{answer.choice}" for answer in answers)])


def is_private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__") and len(name) > 4)


def called_name(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def dotted_name(node: ast.expr) -> list[str] | None:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return [node.id, *reversed(parts)]


def imported_names(tree: ast.Module) -> dict[str, str]:
    """Map each name an import binds to the dotted path it stands for, so a call can be read whatever its alias."""
    bound: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    bound[alias.asname] = alias.name
                else:
                    head = alias.name.split(".")[0]
                    bound[head] = head
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for alias in node.names:
                if alias.name == "*":
                    if node.module in MOCK_MODULES:
                        bound["patch"] = f"{node.module}.patch"
                else:
                    bound[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return bound


def called_path(func: ast.expr, bound: Mapping[str, str]) -> str | None:
    parts = dotted_name(func)
    if parts is None:
        return None
    head, *rest = parts
    if head in bound:
        return ".".join([bound[head], *rest])
    if head in FIXTURES_THAT_PATCH:
        return ".".join(parts)
    return None


def is_patch_call(call: ast.Call, bound: Mapping[str, str]) -> bool:
    return called_path(call.func, bound) in PATCH_CALLS


def is_pytest_raises(call: ast.Call) -> bool:
    func = call.func
    if isinstance(func, ast.Attribute):
        return func.attr == "raises" and isinstance(func.value, ast.Name) and func.value.id == "pytest"
    return isinstance(func, ast.Name) and func.id == "raises"


def checked_texts(tree: ast.Module) -> Iterator[ast.Constant]:
    """Yield each string literal that an assertion compares against: the places ExactLongText looks."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
            for index, op in enumerate(node.ops):
                if isinstance(op, COMPARISONS_ON_TEXT):
                    yield from (side for side in operands[index : index + 2] if is_text(side))
        elif isinstance(node, ast.Call):
            name = called_name(node.func)
            if name is not None and name.startswith("assert"):
                yield from (arg for arg in node.args if is_text(arg))
                yield from (kw.value for kw in node.keywords if is_text(kw.value))
            if is_pytest_raises(node):
                yield from (kw.value for kw in node.keywords if kw.arg == "match" and is_text(kw.value))


def is_text(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def behaviour_faults(
    source: str, allowed_text: str, code_runs: CodeRuns = CodeRuns.WithTheTests,
) -> tuple[FoundFault, ...]:
    """Return what makes the tests of one file unfair to a correct change, read from the syntax tree, by line.

    A test function is a function or method whose name starts with `test`.

    PrivateName: an import of, or an attribute access to, a name that starts with an underscore and is not of the
    form `__name__`.
    PatchesInternals: a call of `patch` in any of its forms (`mock.patch`, `patch`, `patch.object`, `patch.dict`,
    `patch.multiple`, `mocker.patch`), or of `monkeypatch.setattr`.
    ExactLongText: a string literal of `LONG_TEXT_CHARS` characters or more that does not occur in `allowed_text`
    and is one side of `==`, `!=`, `in` or `not in`, an argument of a call to a method whose name starts with
    `assert`, or the `match` argument of `pytest.raises`.
    NoDocstring: a test function with no docstring, or an empty one.
    ChangesWorkingFolder, only when the code runs Apart: a call of `os.chdir`, `os.fchdir`, `contextlib.chdir` or
    `monkeypatch.chdir`. It changes the working folder of the tests' process only, so code that reads or writes a
    relative path never sees it, and the test would fail a correct change (review A15).

    Source that is not Python raises SyntaxError.
    """
    tree = ast.parse(source)
    found: set[FoundFault] = set()
    bound = imported_names(tree)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.update(
                    FoundFault(Fault.PrivateName, node.lineno, part) for part in alias.name.split(".") if is_private(part)
                )
        elif isinstance(node, ast.ImportFrom):
            module_parts = (node.module or "").split(".")
            found.update(FoundFault(Fault.PrivateName, node.lineno, part) for part in module_parts if is_private(part))
            found.update(
                FoundFault(Fault.PrivateName, node.lineno, alias.name) for alias in node.names if is_private(alias.name)
            )
        elif isinstance(node, ast.Attribute) and is_private(node.attr):
            found.add(FoundFault(Fault.PrivateName, node.lineno, node.attr))
        elif isinstance(node, ast.Call) and is_patch_call(node, bound):
            found.add(FoundFault(Fault.PatchesInternals, node.lineno, ast.unparse(node.func)))
        elif (
            isinstance(node, ast.Call) and code_runs is CodeRuns.Apart
            and called_path(node.func, bound) in WORKING_FOLDER_CALLS
        ):
            found.add(FoundFault(ApartFault.ChangesWorkingFolder, node.lineno, ast.unparse(node.func)))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            if not behaviour_of(node):
                found.add(FoundFault(Fault.NoDocstring, node.lineno, node.name))

    for text in checked_texts(tree):
        if len(text.value) >= LONG_TEXT_CHARS and text.value not in allowed_text:
            found.add(FoundFault(Fault.ExactLongText, text.lineno, text.value))

    return tuple(sorted(found, key=lambda fault: (fault.line, fault.fault, fault.detail)))
