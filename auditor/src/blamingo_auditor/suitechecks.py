"""Checks of a suite at the seal, on the code as it is before the change (the base workspace).

They run before a suite is written to the vault, and each gives named faults, never a bare yes or no.

What a test checks: the form of its docstring.
Two people who read this section must write the same parser.

1. The docstring is the test function's docstring as `ast.get_docstring(node, clean=True)` gives it, which is
   `inspect.cleandoc` of the string: indentation removed, and blank lines at the start and the end removed.
   A test function without a docstring is read as the empty text.
2. It is split into lines with `str.splitlines()`. A line is blank when it holds only white space.
3. When no line is blank, the docstring has no claim block.
4. Otherwise the last paragraph is every line after the last blank line.
   It is the claim block when at least one of its lines, with white space stripped at both ends, is a claim line.
   When none is, the docstring has no claim block.
5. The claim lines, read after white space is stripped at both ends, with case as written:
   - a line equal to `Checks the ticket.`: the test checks the ticket itself.
   - a line that starts with `Checks the answer on:`: the test checks the answer whose topic is the text after that
     prefix, with white space stripped at both ends. It names an answer when `questions.normalise` of it equals
     `questions.normalise` of the answer's topic.
   - a line equal to `Guards existing behaviour.`: the test is a guard, a test of behaviour that must not change,
     which passes on the base workspace already. A test without this line in its claim block is a test of new
     behaviour.
   The first two are the `Checks` lines. Any other line, such as `Checks it quickly.`, is not a claim line.
6. The behaviour of the test is the docstring without its claim block and without the blank line before it, with
   each run of white space made one space and none left at the ends.
   A docstring with no claim block is all behaviour, so a docstring of one sentence has the behaviour it had in
   version 0.2.
   `testwriter.behaviour_of` gives this behaviour, so `verdict.decide`, `verdict.feedback` and `verdict.seal_faults`
   see the behaviour sentence only, and a coding agent is never told what a test checks or that it is a guard.
7. A docstring's claim is read into a `Claim`, and its faults (`claim_faults`) are:
   - NamesNothing: no claim block, or a claim block with no `Checks` line.
   - NamesMoreThanOne: two or more `Checks` lines.
   - UnreadableClaim: a line of the claim block that is not a claim line, a `Checks the answer on:` line whose topic
     is empty, or the guard line more than once. Its detail is that line, stripped.
   - UnknownTopic: a `Checks the answer on:` line whose topic names no answer. Its detail is the topic as written.

An example, a test of the answer on the topic "same account", which is a test of new behaviour:

    def test_a_transfer_to_the_same_account_changes_nothing():
        \"\"\"A transfer from an account to itself leaves its balance as it was.

        Checks the answer on: same account
        \"\"\"

Its behaviour is "A transfer from an account to itself leaves its balance as it was."

A fault's `subject` and `detail`, by kind:

| Kind | `subject` | `detail` |
|---|---|---|
| NamesNothing, NamesMoreThanOne | The test id. | The empty text. |
| UnreadableClaim | The test id. | The line, stripped. |
| UnknownTopic | The test id. | The topic as written. |
| AnswerNotNamed | The answer's topic as given. | The empty text. |
| UnknownModule | The test file's path. | The module's dotted name as the import resolves it. |
| UnknownName | The test file's path. | `module.name`. |
| CannotFollow | The test file's path. | `ast.unparse` of the use. |
| PassesBeforeChange | The test id of the function. | The empty text. |
| GuardDoesNotPass | The test id of the function. | The outcomes of its cases on the base workspace by name, sorted and joined by `, `. |
| NeverRunsHere | The test id of the function. | The empty text. |
| NotCollected | The test id of the function. | The empty text. |
| UnreadTest | The test id of the function as the run reports it, without a case's parameters. | The empty text. |
| FailsOnlyAtNewNames | The empty text, since the fault is of the whole suite. | The New names it may not rest on, sorted and joined by `, `. |
| Unsteady | The test id as the runner reports it, one case of a parametrised test each. | The outcomes seen in the runs by name, sorted and joined by `, `. |
| NamesNoSentence | The test id. | The empty text. |
| NoGuardInFile | The test file's path. | The empty text. |
| OnlyGuards | The empty text, since the fault is of the whole suite. | The number of tests, in decimal. |
| TestsAnExampleLiteral | The test id, or the test file's path for a literal outside every test function. | The literal. |
| TestsAnAssumption | The test id. | The literal of the assumption's topic, normalised. |
| AssertsAnUnsaidLiteral | The test id. | The text the assertion expects, squeezed. |
| AssertsOnlyAbsences | The test id. | The empty text. |
| FailingCallOnlyInGuards | The call as the ticket writes it, between its backticks, stripped. | The test ids of the guards that make it, in the order of the files and the tests, joined by `, `. |

Test ids are those of `testwriter`.
In every check the faults are sorted by subject, then by the order of `SuiteFaultKind`'s members, then by detail, each
once.
"""

import ast
import configparser
import os
import re
import shlex
import sys
import time
import tomllib
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath

from blamingo_auditor import shape, testwriter
from blamingo_auditor.questions import QUOTED_LITERALS, Decision, Question, normalise
from blamingo_auditor.runner import (
    RunCause, RunResult, RunState, Runner, TestOutcome, available_processors, no_progress, runs_apart,
)

DEFAULT_RUNS = 10
# The folders of a workspace that the modules of the repo are imported from, relative to it (see `check_names`).
DEFAULT_IMPORT_ROOTS = (".", "src")
# A literal of an example is a text in backticks or in quotes of at least this many characters (`check_sentences`).
MIN_LITERAL_CHARS = 4
# How much of the end of pytest's output on the base workspace the writer is told (`refusal_text`).
REFUSAL_OUTPUT_CHARS = 3000
CHECKS_THE_TICKET = "Checks the ticket."
CHECKS_THE_ANSWER_ON = "Checks the answer on:"
GUARDS_EXISTING_BEHAVIOUR = "Guards existing behaviour."


class Role(StrEnum):
    """NewBehaviour: the test must not pass on the base workspace. Guard: it must pass there."""

    NewBehaviour = "NewBehaviour"
    Guard = "Guard"


@dataclass(frozen=True)
class ChecksTheTicket:
    """A `Checks the ticket.` line."""


@dataclass(frozen=True)
class ChecksAnAnswer:
    """A `Checks the answer on: <topic>` line, with the topic as written, stripped."""

    topic: str


@dataclass(frozen=True)
class Claim:
    """What a test's docstring says, read by the form in this module's docstring.

    `behaviour` is the behaviour sentence.
    `checks` holds every `Checks` line of the claim block, in order, and is empty when there is none.
    `unreadable` holds every line of the claim block that `claim_faults` reports as UnreadableClaim, stripped, in
    order.
    `form` says whether the docstring has a claim block at all.
    """

    behaviour: str
    checks: tuple[ChecksTheTicket | ChecksAnAnswer, ...]
    role: Role
    unreadable: tuple[str, ...]
    form: "ClaimForm"


class ClaimForm(StrEnum):
    """WithClaimBlock: the docstring's last paragraph is a claim block. NoClaimBlock: it is not, or there is no
    blank line."""

    WithClaimBlock = "WithClaimBlock"
    NoClaimBlock = "NoClaimBlock"


class SuiteFaultKind(StrEnum):
    NamesNothing = "NamesNothing"
    NamesMoreThanOne = "NamesMoreThanOne"
    UnreadableClaim = "UnreadableClaim"
    UnknownTopic = "UnknownTopic"
    AnswerNotNamed = "AnswerNotNamed"
    UnknownModule = "UnknownModule"
    UnknownName = "UnknownName"
    CannotFollow = "CannotFollow"
    PassesBeforeChange = "PassesBeforeChange"
    GuardDoesNotPass = "GuardDoesNotPass"
    NeverRunsHere = "NeverRunsHere"
    NotCollected = "NotCollected"
    UnreadTest = "UnreadTest"
    FailsOnlyAtNewNames = "FailsOnlyAtNewNames"
    Unsteady = "Unsteady"
    NamesNoSentence = "NamesNoSentence"
    NoGuardInFile = "NoGuardInFile"
    OnlyGuards = "OnlyGuards"
    TestsAnExampleLiteral = "TestsAnExampleLiteral"
    # The name of version 0.4, when only an example nobody settled was checked; an alias of the same member.
    TestsAnUnsettledExample = "TestsAnExampleLiteral"
    TestsAnAssumption = "TestsAnAssumption"
    AssertsAnUnsaidLiteral = "AssertsAnUnsaidLiteral"
    AssertsOnlyAbsences = "AssertsOnlyAbsences"
    FailingCallOnlyInGuards = "FailingCallOnlyInGuards"


@dataclass(frozen=True)
class SuiteFault:
    """One fault a check found. `subject` and `detail` are as the table in this module's docstring says."""

    kind: SuiteFaultKind
    subject: str
    detail: str


class CheckState(StrEnum):
    """Held: the check was made and found no fault. Faults: it was made and found at least one.
    CouldNotBeChecked: it could not be made, for the reason the result gives; that is never a success."""

    Held = "Held"
    Faults = "Faults"
    CouldNotBeChecked = "CouldNotBeChecked"


@dataclass(frozen=True)
class CheckResult:
    """The outcome of one check. `faults` is empty unless the state is Faults. `reason` says why the check could not
    be made, for a person, and is the empty text unless the state is CouldNotBeChecked; it may quote the tests."""

    state: CheckState
    faults: tuple[SuiteFault, ...]
    reason: str


class SuiteChecksState(StrEnum):
    """The state of all four checks together.

    AllHeld: every check Held. FaultsFound: at least one check found faults and none could not be made.
    CouldNotBeChecked: at least one check could not be made. NotRun: no check was run, as for a suite sealed without a
    base workspace; `check_suite` never gives it, and the command line prints it.
    """

    AllHeld = "AllHeld"
    FaultsFound = "FaultsFound"
    CouldNotBeChecked = "CouldNotBeChecked"
    NotRun = "NotRun"


@dataclass(frozen=True)
class SuiteReport:
    """The four checks of one suite, each with its own state."""

    claims: CheckResult
    names: CheckResult
    checks_something: CheckResult
    steady: CheckResult

    @property
    def state(self) -> SuiteChecksState:
        """AllHeld, FaultsFound or CouldNotBeChecked, as SuiteChecksState defines them, from the four results."""
        return _state_of(self.checks().values())

    def checks(self) -> dict[str, CheckResult]:
        """The four results by the name of their field."""
        return {
            "claims": self.claims, "names": self.names, "checks_something": self.checks_something, "steady": self.steady,
        }


def _state_of(results: Iterable[CheckResult]) -> SuiteChecksState:
    states = {result.state for result in results}
    if CheckState.CouldNotBeChecked in states:
        return SuiteChecksState.CouldNotBeChecked
    if CheckState.Faults in states:
        return SuiteChecksState.FaultsFound
    return SuiteChecksState.AllHeld


def _is_claim_line(stripped: str) -> bool:
    return stripped in (CHECKS_THE_TICKET, GUARDS_EXISTING_BEHAVIOUR) or stripped.startswith(CHECKS_THE_ANSWER_ON)


def read_claim(docstring: str) -> Claim:
    """Read a test's docstring, as `ast.get_docstring(node, clean=True)` gives it, by the form in this module's
    docstring. It never raises for any text."""
    lines = docstring.splitlines()
    blank = [index for index, line in enumerate(lines) if not line.strip()]
    last_paragraph = [line.strip() for line in lines[blank[-1] + 1 :]] if blank else []
    if not any(_is_claim_line(line) for line in last_paragraph):
        return Claim(" ".join(docstring.split()), (), Role.NewBehaviour, (), ClaimForm.NoClaimBlock)

    checks: list[ChecksTheTicket | ChecksAnAnswer] = []
    unreadable: list[str] = []
    guard_lines = 0
    for line in last_paragraph:
        if line == CHECKS_THE_TICKET:
            checks.append(ChecksTheTicket())
        elif line.startswith(CHECKS_THE_ANSWER_ON):
            topic = line.removeprefix(CHECKS_THE_ANSWER_ON).strip()
            checks.append(ChecksAnAnswer(topic))
            if not topic:
                unreadable.append(line)
        elif line == GUARDS_EXISTING_BEHAVIOUR:
            guard_lines += 1
            if guard_lines > 1:
                unreadable.append(line)
        else:
            unreadable.append(line)
    return Claim(
        behaviour=" ".join(" ".join(lines[: blank[-1]]).split()),
        checks=tuple(checks),
        role=Role.Guard if guard_lines else Role.NewBehaviour,
        unreadable=tuple(unreadable),
        form=ClaimForm.WithClaimBlock,
    )


def claim_faults(test_id: str, claim: Claim, answers: Sequence[Decision]) -> tuple[SuiteFault, ...]:
    """Return the faults of one test's claim: NamesNothing, NamesMoreThanOne, UnreadableClaim and UnknownTopic, as this
    module's docstring defines them, each with `test_id` as its subject."""
    faults = []
    if claim.form is ClaimForm.NoClaimBlock or not claim.checks:
        faults.append(SuiteFault(SuiteFaultKind.NamesNothing, test_id, ""))
    if len(claim.checks) > 1:
        faults.append(SuiteFault(SuiteFaultKind.NamesMoreThanOne, test_id, ""))
    faults.extend(SuiteFault(SuiteFaultKind.UnreadableClaim, test_id, line) for line in claim.unreadable)
    topics = {normalise(answer.topic) for answer in answers}
    faults.extend(
        SuiteFault(SuiteFaultKind.UnknownTopic, test_id, check.topic)
        for check in claim.checks
        if isinstance(check, ChecksAnAnswer) and check.topic and normalise(check.topic) not in topics
    )
    return _in_order(faults)


def check_claims(files: Mapping[str, str], answers: Sequence[Decision]) -> CheckResult:
    """Check what every test of the files says it checks.

    `files` maps each test file's path to its source, as a suite holds them; the tests are those of
    `testwriter.collected_tests`.
    The faults are every test's `claim_faults`, and AnswerNotNamed for every answer that no test's `Checks the answer
    on:` line names.
    CouldNotBeChecked when a file is not Python source or the files hold no test.
    No code is run.
    """
    try:
        claims = _claims_by_test(files)
    except (SyntaxError, ValueError) as error:
        return _could_not_check(f"A test file is not Python source: {error}")
    if not claims:
        return _could_not_check("The files hold no test.")

    faults = [fault for test_id, claim in claims.items() for fault in claim_faults(test_id, claim, answers)]
    named = {
        normalise(check.topic)
        for claim in claims.values()
        for check in claim.checks
        if isinstance(check, ChecksAnAnswer) and check.topic
    }
    faults.extend(
        SuiteFault(SuiteFaultKind.AnswerNotNamed, answer.topic, "")
        for answer in answers
        if normalise(answer.topic) not in named
    )
    return _checked(faults)


def check_names(
    files: Mapping[str, str], ticket: str, answers: Sequence[Decision], base_workspace: Path,
    import_roots: Sequence[str] = DEFAULT_IMPORT_ROOTS,
) -> CheckResult:
    """Check that the tests use only names of the repo that exist in the base workspace or that the ticket or an answer
    names, by reading the tests' sources and the base workspace's Python sources. No code is run.

    `import_roots` are the folders the repo's modules are imported from, each relative to the base workspace, in the
    order Python would search them. The top of the workspace, `.`, is read when it is one of them. Any other root is
    read only when it is a folder of the base workspace that holds at least one package (a folder directly under it
    with an `__init__.py`), so the default reads `src/` for a repo that keeps its package there, as tox does, and
    nothing more for a repo that does not. A module is in the base workspace when it is found under a root that is
    read, and its names are those of the first such root that has it. Everything below says "under its root" for that.

    The modules of the repo are every module that is not of the standard library (`sys.stdlib_module_names` of the
    auditor's Python, and `__future__`), not `pytest` or `_pytest` or a module under them, not one of `files`
    (a test file or a helper of the suite, by its path read as a dotted name), or a package that holds such a file and
    is not in the base workspace, and not of a library. A suite file placed inside a package of the base workspace
    leaves that package the repo's, so its names are still checked; the suite file is one more name the package binds.
    A library is a module whose top level is not in the base workspace and is a distribution the base workspace
    declares it depends on, by its name lowered with every run of `-`, `_` and `.` made one `_` (`google-crc32c` is
    `google_crc32c`): read from the top `pyproject.toml` (`[project]` dependencies and optional dependencies,
    `[dependency-groups]`, Poetry's dependency tables), the top `setup.cfg` (`install_requires`, `tests_require`,
    `[options.extras_require]`), every `*requirements*.txt` of the top folder and of the folder of each package
    directly under a root that is read, and every `.txt` of a top folder named `requirements`; and of which the workspace has no module anywhere outside a hidden folder and outside a package:
    no `<name>.py` and no folder `<name>` that holds Python, whose folder has no `__init__.py`. Its names are not
    read. A top level under a root of the base workspace is the repo's even when the workspace also declares it, as a
    repo that lists itself among its test requirements does. A top level that is neither under a root nor a library
    stays the repo's, as a module the change would have to add or one under a folder that is not a root, and is an
    UnknownModule unless named.
    A module of the base workspace is a file `a/b.py` or `a/b/__init__.py` under its root for the name `a.b`, or a
    folder `a/b` that holds a Python file somewhere under it. A relative import is resolved against the test file's
    path in the suite.
    The names a module of the base workspace binds are those its top level binds by `def`, `class`, an assignment or
    an annotated assignment to a name, a `for` or `with` target, an import, and a `from m import *` of a module of the
    base workspace (which binds what that module binds, by these rules); and, for a package, its submodules.
    A name is named by the ticket or an answer when it occurs, as a whole word, in the ticket's text or in an answer's
    topic or choice: neither preceded nor followed by a letter, a digit or an underscore. A module is named only by its
    whole dotted name, not preceded by a `.` or a `/` either, or by a path of it under an import root from the path's
    start: `a/b.py`, or a path inside the folder `a/b/` such as `a/b/__init__.py`, for `a.b` (`src/a/b.py` under the
    root `src`). Its last part alone never names it (issue #492): "a" or "models" in a ticket names no `x.a` or
    `x.models`, and `plugins/x/a.py` names no `x.a` when `plugins` is not a root.

    Faults, each once per file and name:
    - UnknownModule: an import of a module of the repo that is not in the base workspace and is not named.
    - UnknownName: a name imported with `from m import name`, or an attribute read on a name bound to a module of the
      repo (`m.name`, `a.b.name`, and `getattr(m, "name")` with a string literal), that the module does not bind in
      the base workspace and that is not named. A module the base workspace lacks and the ticket or an answer names,
      which the change would add, binds no name, so every name a test takes from it is a fault unless named, when the
      test reaches it as a module: by `import`, as the module of `from m import`, or as a name `from a import b` takes
      when the ticket or an answer writes a path of `a.b` (a dotted `a.b` alone may name a function `b` of `a`). An
      UnknownModule has none of its names checked. So a module of the base workspace that the ticket names, such as
      `bank` in "Add transfer to bank.py", still has its names checked, and a name it does not bind is a fault unless
      the ticket or an answer names that name.
      `getattr(m, "name")` and `getattr(m, "name", default)` are reads of `m.name` wherever they stand, so a module
      reached through them is followed as one reached by `m.name`.
      A string literal that is a whole dotted name, `a.b.c` or `a.b:c`, whose first part is a module of the base
      workspace, is read as the libraries that resolve such names read it (`pkgutil.resolve_name`, `pydoc.locate`,
      `mock.patch`, pytest's `monkeypatch`): a read of the first part that is not a module of the base workspace, on
      the module before it. A text such as `"bank.py"` is read so too. A module the change would add that the file
      reaches as a module, as above, counts here as a module of the base workspace.
    - CannotFollow: a use the check cannot follow, whatever module it is about: an import of, or from, a module whose
      dotted name has a part that is a loader of the standard library (`importlib`, `pkgutil`, `pydoc`, `runpy`,
      `zipimport`, `modulefinder`) or a library that does the same work (`importlib_metadata`,
      `importlib_resources`, `pkg_resources`), and a read of an attribute of that name, by `.` or `getattr`; a call of
      `__import__`, `pytest.importorskip`, `operator.attrgetter`, `operator.methodcaller`, `eval`, `exec`, `compile`,
      `vars`, `globals` or `locals`, a read of `sys.modules` or of an attribute `__dict__`, `__getattribute__`,
      `__globals__`, `f_globals`, `f_locals` or `f_builtins`, `getattr`, `hasattr`, `setattr` or `delattr` with a
      name that is not a string literal, and `from m import *` of a module of the repo; any use of `__builtins__`, and
      a use of the module `builtins` other than an attribute read on it; and a module of the repo or of the suite
      used as a value anywhere other than an attribute read on it, the first argument of `getattr`, `hasattr`,
      `setattr` or `delattr`, or the value of a plain alias (`a = m`, `a: T = m`, `(a := m)`, outside a class body),
      such as an argument, an item of a container or a default value. A plain alias binds its name to the module, as
      an import does, and a name bound to two different modules, by imports or aliases, is CannotFollow.
    A file of the suite (a helper) that binds a name to a module, by an import or a plain alias anywhere in it, passes
    that binding on: a file that imports the name from it (`from helper import b`, `from helper import *`), or reads
    it as an attribute of it (`helper.b`), reaches the same module, through any number of helpers.
    Attributes read on anything other than a module of the repo, such as an object a function returned, are not
    checked; nor is code a test runs in another process, or a dotted name it computes at run time and hands to a
    library that resolves it. So the repo's objects a library hands back, such as a fixture of a pytest plugin, an
    entry point a library loads by its name, or the repo's code a client of a library reaches, are not checked.
    CouldNotBeChecked also when what the suite's files bind through one another does not settle within one round per
    file and one more.
    CouldNotBeChecked when a test file is not Python source, the base workspace is not a folder, or a folder of it
    cannot be read. A Python file of the base workspace that does not parse binds nothing.
    Roots, files and folders are taken after links and `..` are resolved, so nothing outside the base workspace is
    read: a root that leaves it is not read, and a module whose file or folder is a link to outside it is not in it.
    """
    if not base_workspace.is_dir():
        return _could_not_check(f"The base workspace {base_workspace} is not a folder.")
    workspace = base_workspace.resolve()
    try:
        roots_read = [root for root in (_root_read(workspace, name) for name in import_roots) if root is not None]
    except OSError as error:
        return _could_not_check(f"The import roots of the base workspace {base_workspace} cannot be read: {error}")
    trees = {}
    for path, source in files.items():
        try:
            trees[path] = ast.parse(source, filename=path)
        except (SyntaxError, ValueError) as error:
            return _could_not_check(f"The test file {path} is not Python source: {error}")

    try:
        return _names_checked(
            trees, ticket, answers, _BaseWorkspace(workspace, roots_read), _declared_libraries(workspace, roots_read),
            import_roots,
        )
    except OSError as error:
        return _could_not_check(f"The base workspace {base_workspace} cannot be read: {error}")


def _names_checked(
    trees: Mapping[str, ast.Module], ticket: str, answers: Sequence[Decision], base: "_BaseWorkspace",
    libraries: frozenset[str], import_roots: Sequence[str],
) -> CheckResult:
    suite_modules = {
        prefix
        for path in trees
        for prefix in _prefixes(_dotted_of_path(path))
        if prefix == _dotted_of_path(path) or base.form(prefix) is ModuleForm.Missing
    }
    uses = _NameUses(
        base, testwriter.allowed_text(ticket, answers), frozenset(suite_modules), libraries, import_roots,
    )
    # A file binds a name to a module by importing it from another file of the suite, so what each file binds is read
    # again until no file binds anything new. A chain of imports through every file settles within one round a file.
    exports: dict[str, _Exports] = {}
    for _ in range(len(trees) + 2):
        reads = {path: uses.read(path, tree, exports) for path, tree in trees.items()}
        found = {_dotted_of_path(path): bound for path, (_, bound) in reads.items()}
        if found == exports:
            return _checked([fault for faults, _ in reads.values() for fault in faults])
        exports = found
    return _could_not_check(
        "The files of the suite bind names to modules through one another in a way that does not settle, so which "
        "module a name stands for cannot be read."
    )


def check_checks_something(
    files: Mapping[str, str], base_workspace: Path, runner: Runner, timeout_s: float,
) -> CheckResult:
    """Run the suite once on the base workspace with `runner` and check each test against its role.

    A test function is judged by all its cases: it passes when every case the run reports for it is Passed.
    PassesBeforeChange: a test of new behaviour that passes. A test of new behaviour that is Failed or Errored is what
    is wanted.
    GuardDoesNotPass: a guard that does not pass.
    NeverRunsHere (decision 214): a test, of either role, with a case the run reports Skipped. It can never run where
    the judge runs, so it decides nothing; it is this fault alone, never PassesBeforeChange or GuardDoesNotPass too.
    The tests the checks read (`testwriter.collected_tests`) must be the test functions the run reports, since the
    judge reads them the same way (`verdict.decide_run`):
    NotCollected: a test the checks read that the run does not report, so pytest does not collect it, as a method of a
    class not named `Test...` or with an `__init__`; the judge would count it Errored for every change. It is this
    fault alone.
    UnreadTest: a test function the run reports that the checks do not read, as one defined under an `if`, a `try` or
    a `with`, inherited by another class, or bound by assignment; no check reads it, and the judge could not tell its
    behaviour.
    FailsOnlyAtNewNames is made only by `check_seal`, with an agreed shape (issue #506).
    The role of each test comes from `read_claim`; a test whose claim has faults is judged by the role it reads as.
    CouldNotBeChecked when the run is CouldNotRun or TimedOut, with the run's state and detail in the reason.
    The base workspace is never written to.
    """
    return _roles_held(files, runner.run(base_workspace, files, timeout_s))


def check_steady(
    files: Mapping[str, str], base_workspace: Path, runner: Runner, timeout_s: float, runs: int = DEFAULT_RUNS,
) -> CheckResult:
    """Run the suite `runs` times on the base workspace with `runner`, one call of `runner.run` each, and check that
    every test ends the same way each time.

    Unsteady: a test id whose outcome is not the same in every run, or that some runs report and others do not; the
    detail names the outcomes seen, with `NotReported` for a run that did not report it.
    CouldNotBeChecked when any run is CouldNotRun or TimedOut, with which run (counting from 1), its state and its
    detail in the reason, or when `runs` is less than 2, because one run cannot show a difference.
    The base workspace is never written to.
    """
    if runs < 2:
        return _too_few_runs(runs)
    return _steadiness([runner.run(base_workspace, files, timeout_s) for _ in range(runs)])


def check_suite(
    files: Mapping[str, str], ticket: str, answers: Sequence[Decision], base_workspace: Path, runner: Runner,
    timeout_s: float, runs: int = DEFAULT_RUNS, import_roots: Sequence[str] = DEFAULT_IMPORT_ROOTS,
    progress: Callable[[str], None] = no_progress,
) -> SuiteReport:
    """Run all four checks of a suite and give one report: `check_claims`, `check_names`, `check_checks_something` and
    `check_steady`, with these arguments.

    The run of `check_checks_something` may be the first run of `check_steady`, so `runner.run` is called `runs` times
    in all, or once when `runs` is less than 2.
    Every check is made even when another found faults, so the report names all of them.
    `progress` is given the seconds of the checks that run no code and of each run (`_runs_beside_checks`).
    """
    results, made = _runs_beside_checks(files, base_workspace, runner, timeout_s, runs, {
        "claims": lambda: check_claims(files, answers),
        "names": lambda: check_names(files, ticket, answers, base_workspace, import_roots),
    }, progress)
    return SuiteReport(made["claims"], made["names"], _roles_held(files, results[0]), _steadiness_of(results, runs))


def _runs_beside_checks(
    files: Mapping[str, str], base_workspace: Path, runner: Runner, timeout_s: float, runs: int,
    checks: Mapping[str, Callable[[], CheckResult]], progress: Callable[[str], None],
) -> tuple[list[RunResult], dict[str, CheckResult]]:
    """The `max(runs, 1)` runs of the suite on the base workspace, in the order started, and the results of `checks`,
    which run no code, by name, made in their order while the runs go.

    The runs go at once, up to one per processor (`available_processors`), when two runs of the runner share nothing
    the tests or the code under test can write to by a fixed name (`runner.runs_apart`: `ContainerRunner`, and
    `SplitRunner` whose judge has namespaces of its own), and one after another otherwise, a split runner whose judge
    shares the host among them. Each run is its own
    call of `runner.run` with the same arguments, so what a run gives does not depend on which run started first, and
    the first result is always the first run started.
    `progress` is given one line with each check's seconds, then one line per run in the order started: its state,
    its count of tests and its seconds."""
    count = max(runs, 1)
    at_once = min(count, available_processors()) if runs_apart(runner) else 1
    with ThreadPoolExecutor(max_workers=at_once) as pool:
        started = [pool.submit(_timed, lambda: runner.run(base_workspace, files, timeout_s)) for _ in range(count)]
        made = _made_timed(checks, progress)
        timed = [future.result() for future in started]
    for number, (result, seconds) in enumerate(timed, start=1):
        progress(f"run {number} of {count} on the base: {result.state}, {len(result.outcomes)} tests, {seconds:.1f} s")
    return [result for result, _ in timed], made


def _made_timed(checks: Mapping[str, Callable[[], CheckResult]], progress: Callable[[str], None]) -> dict[str, CheckResult]:
    """Each check of `checks` made in their order, by name; `progress` is given one line with each one's seconds."""
    timed = {name: _timed(check) for name, check in checks.items()}
    progress("checks that run no code: " + ", ".join(f"{name} {seconds:.1f} s" for name, (_, seconds) in timed.items()))
    return {name: result for name, (result, _) in timed.items()}


def _timed[T](work: Callable[[], T]) -> tuple[T, float]:
    started = time.monotonic()
    return work(), time.monotonic() - started


def _steadiness_of(results: Sequence[RunResult], runs: int) -> CheckResult:
    return _steadiness(results) if runs >= 2 else _too_few_runs(runs)


LITERALS_NOT_MADE = CheckResult(CheckState.CouldNotBeChecked, (), "The check of the suite's texts was not made.")
ABSENCES_NOT_MADE = CheckResult(CheckState.CouldNotBeChecked, (), "The check of what the tests assert was not made.")
CALLS_NOT_MADE = CheckResult(CheckState.CouldNotBeChecked, (), "The check of the ticket's failing calls was not made.")


@dataclass(frozen=True)
class SealReport:
    """The checks at the seal of a suite written from requirements (decision 210): the four checks of `check_suite`,
    the rules of `check_sentences`, the texts of `check_literals`, the assertions of `check_absences`, the failing
    calls of `check_failing_calls`, and the end of pytest's output of the first run on the base workspace, which the
    writer is told when the suite is refused.
    `base_output` may quote the tests, so it is never shown to a coding agent. A report made without `literals` holds
    LITERALS_NOT_MADE, one made without `absences` ABSENCES_NOT_MADE, and one made without `calls` CALLS_NOT_MADE,
    which are never a success."""

    suite: SuiteReport
    sentences: CheckResult
    base_output: str
    base_cause: RunCause = RunCause.NotGiven
    literals: CheckResult = LITERALS_NOT_MADE
    absences: CheckResult = ABSENCES_NOT_MADE
    calls: CheckResult = CALLS_NOT_MADE

    @property
    def state(self) -> SuiteChecksState:
        """AllHeld, FaultsFound or CouldNotBeChecked, as SuiteChecksState defines them, from the eight results."""
        return _state_of(self.checks().values())

    def checks(self) -> dict[str, CheckResult]:
        """The eight results by the name of their check."""
        return {
            **self.suite.checks(), "sentences": self.sentences, "literals": self.literals, "absences": self.absences,
            "calls": self.calls,
        }


def check_sentences(files: Mapping[str, str], examples_not_exact: Sequence[str]) -> CheckResult:
    """Check the rules of a suite written from requirements that need no run (decision 210, finding 33 and issue #324).

    NamesNoSentence: a test whose claim block holds `Checks the ticket.`, since in such a suite every test names the
    requirement or the settled question it checks.
    NoGuardInFile: a test file with at least one test and no guard, since a guard that shares the file's set-up shows
    a mistake in that set-up before the change.
    OnlyGuards: a suite with at least one test and no test of new behaviour, since it checks nothing the ticket adds.
    TestsAnExampleLiteral (named TestsAnUnsettledExample in version 0.4, an alias kept): a string literal of a test
    file, other than a docstring, that contains a literal of an example in `examples_not_exact`, the sentences of the
    requirements of the kind Example whose question was not settled as `questions.EXACTLY_THIS_FORM`: nobody settled
    it, it was over the limit or not asked, or it was settled as any form that says the same or as something else.
    A literal of a sentence is each text between a pair of backticks, single
    quotes or double quotes in it, straight (' ") or typographic (‘ ’, “ ”, „ “, « », » «), with white space stripped
    at both ends, of at least MIN_LITERAL_CHARS characters.
    The tests are those of `testwriter.collected_tests` and their role is that of `read_claim`.
    CouldNotBeChecked when a file is not Python source or the files hold no test. No code is run.
    """
    try:
        trees = {path: ast.parse(files[path], filename=path) for path in sorted(files)}
    except (SyntaxError, ValueError) as error:
        return _could_not_check(f"A test file is not Python source: {error}")
    literals = {
        literal
        for sentence in examples_not_exact
        for pattern in QUOTED_LITERALS
        for found in pattern.findall(sentence)
        if len(literal := found.strip()) >= MIN_LITERAL_CHARS
    }

    faults = []
    roles = []
    for path, tree in trees.items():
        test_of_node: dict[int, str] = {}
        roles_in_file = []
        for names, function in testwriter.collected_tests(tree):
            test_id = "::".join((path, *names))
            claim = read_claim(ast.get_docstring(function, clean=True) or "")
            roles_in_file.append(claim.role)
            if any(isinstance(check, ChecksTheTicket) for check in claim.checks):
                faults.append(SuiteFault(SuiteFaultKind.NamesNoSentence, test_id, ""))
            test_of_node.update((id(node), test_id) for node in ast.walk(function))
        if roles_in_file and Role.Guard not in roles_in_file:
            faults.append(SuiteFault(SuiteFaultKind.NoGuardInFile, path, ""))
        roles.extend(roles_in_file)

        docstrings = _docstring_ids(tree)
        faults.extend(
            SuiteFault(SuiteFaultKind.TestsAnExampleLiteral, test_of_node.get(id(node), path), literal)
            for node in ast.walk(tree)
            if testwriter.is_text(node) and id(node) not in docstrings
            for literal in literals
            if literal in node.value
        )

    if not roles:
        return _could_not_check("The files hold no test.")
    if Role.NewBehaviour not in roles:
        faults.append(SuiteFault(SuiteFaultKind.OnlyGuards, "", str(len(roles))))
    return _checked(faults)


def check_literals(
    files: Mapping[str, str], ticket: str, answers: Sequence[Decision], assumptions: Sequence[Question],
) -> CheckResult:
    """Check by script, with no code run, that the texts of a suite written from requirements come from the ticket or
    the answers, never from a reading's assumption or a reader's wording (decision 210, issues #417 and #418).

    `answers` are the decisions of the answers the writer was given (`testwriter.WriterAnswer.decision`), so their
    text is the ticket's sentences and the people's own words, never a reader's choice. `assumptions` are the points
    that get no test: those the readings agreed on (`pipeline.TicketRead.assumptions`) and, from `pipeline`, the
    questions nobody settled.
    The allowed text is the ticket and every answer's topic and choice (`testwriter.allowed_text`).

    Both kinds look only at tests of new behaviour: a guard passes on the base code, so what it uses or expects is
    behaviour that already exists, never a reader's wording.
    A test uses a string literal or an f-string that is in its function, other than a docstring, or that a scope binds
    once to a name (`NAME = ...`, one target) which the test uses, and so on through such names. A scope is the module,
    a function or a class body, and a name is looked up as Python looks it up. A class attribute bound once in a class
    body is used through `self.NAME` or `cls.NAME` in a method of that class (its first parameter), or through
    `Class.NAME` where the class's name is bound once.

    TestsAnAssumption: a test that uses a literal which holds, compared normalised (`questions.normalise`), a literal
    of an assumption's topic that the allowed text, normalised, does not hold. A literal of a topic is a text between a
    pair of the quotes or backticks of `check_sentences` in it, stripped, of at least MIN_LITERAL_CHARS characters.
    Only the topic is read, never a choice: the topic names the case the readings assumed, while a choice is a
    reader's wording of the outcome, which AssertsAnUnsaidLiteral finds where a test expects it, and often holds the
    repo's own names, which a test must give the code as inputs.
    The subject is the test id and the detail the topic's literal, normalised.

    AssertsAnUnsaidLiteral: a text a test of new behaviour expects that neither the allowed text holds nor the
    file's own texts allow.
    The places that expect a text, each read as a literal or as a pattern, are: an operand of `==` or `in`; an
    argument of a call to a method whose name starts with `assert` (a pattern when the name holds `Regex`), but its
    `msg`; the `match` argument of `pytest.raises` (a pattern); the first argument of `match` called on the name a
    `with pytest.raises(...) as name` binds (a pattern); and, in the test of an `assert` statement, the pattern (first
    argument) of a call to `re.search`, `re.match` or `re.fullmatch` and the first argument of a call to the method
    `startswith` or `endswith`.
    The places that only forbid, and so expect nothing, are: an operand of any other comparison, such as `!=` or
    `not in`; anything under `not`, in the condition of a comprehension, which only picks items, or in an argument of
    a call to a method whose name starts with `assert` and holds `Not` or is `assertFalse`; and the message of an
    `assert` statement or the `msg` of an `assert...` call.
    The texts a test expects are the constant parts, squeezed, of at least MIN_LITERAL_CHARS characters, of what
    stands in a place that expects one: a string literal; each constant part of an f-string, and what stands in each
    of its replacement fields; each side of a `+` or a `%`; the text a method of `str` is called on, and the arguments
    of `format`, `format_map` or `join` called on a text; each element of a list, tuple or set display; and a name or
    class attribute bound once as above, which stands for its value. What stands within the arguments of any other
    call inside such a place is an input the test gives the code, and is not expected.
    The file's own texts are the constant parts of every string literal and f-string of the file, other than a
    docstring, that is used outside every place, expecting or forbidding, of every function of the file that is not a
    guard (its binding to a name is not a use), such as an input a test gives the code, and the texts a guard of the
    file expects.
    A text is allowed when it occurs, squeezed, in one of them or in the allowed text, squeezed; a pattern is allowed
    too when it does so with each backslash before a character that is not a letter, a digit or `_` taken away
    (`demo \\(1\\.0\\)` is `demo (1.0)`); and a text that is one character repeated n times is allowed when the
    allowed text gives n, in digits or as a word up to twenty, followed by a name of that character (`four
    asterisks` allows `****`; the names are those of CHARACTER_NAMES and the character's Unicode name).
    Letter case counts, with one exception (issue #510): a text that is one word in capital letters, digits and `_`,
    starting with a letter (`WARN`, `ERROR`), is allowed when the allowed text holds that word as a whole word in any
    case ("Warn when ..."), since programs print levels and keywords in capitals. A text in lower or mixed case, or
    of more than one word, matches only in its own case.
    The subject is the test id and the detail the text, squeezed.

    The tests are those of `testwriter.collected_tests` and their role is that of `read_claim`.
    CouldNotBeChecked when a file is not Python source or the files hold no test.
    The check cannot see a value the test computes (`"*" * 4`) or a number, it does not read the base code, it does
    not follow a text into a helper function the test calls, and it takes a `msg` given by position to an `assert...`
    call as expected.

    `check_seal` runs this check with the keyword `assumptions` (none by default), and `SealReport` holds its result
    as `literals`, named so in `SealReport.checks`, so `refusal_text` tells the writer its faults as it tells the
    others.
    """
    try:
        trees = {path: ast.parse(files[path], filename=path) for path in sorted(files)}
    except (SyntaxError, ValueError) as error:
        return _could_not_check(f"A test file is not Python source: {error}")
    allowed = testwriter.allowed_text(ticket, answers)
    allowed_normalised, allowed_squeezed = normalise(allowed), _squeezed(allowed)
    assumed = sorted({
        normalised
        for question in assumptions
        for pattern in QUOTED_LITERALS
        for found in pattern.findall(question.topic)
        if len(found.strip()) >= MIN_LITERAL_CHARS and (normalised := normalise(found.strip())) not in allowed_normalised
    })

    faults = []
    tests_seen = 0
    for path, tree in trees.items():
        docstrings = _docstring_ids(tree)
        new_behaviour: dict[int, str] = {}
        guards: set[int] = set()
        for names, function in testwriter.collected_tests(tree):
            tests_seen += 1
            if read_claim(ast.get_docstring(function, clean=True) or "").role is Role.NewBehaviour:
                new_behaviour[id(function)] = "::".join((path, *names))
            else:
                guards.add(id(function))

        regions, functions = _scopes_of(tree)
        placed: set[int] = set()
        expected_by_test = []
        for scoped in functions:
            if id(scoped.function) in guards:
                continue
            expected = _expected_texts(scoped.function, scoped.inner, tree, placed)
            if id(scoped.function) not in new_behaviour:
                continue
            test_id = new_behaviour[id(scoped.function)]
            used = [
                normalise(text) for text in [
                    *_texts_within(scoped.function.body, scoped.inner, docstrings, set()),
                    *_texts_within(_outside_the_body(scoped.function), scoped.outer, docstrings, set()),
                ]
            ]
            faults.extend(
                SuiteFault(SuiteFaultKind.TestsAnAssumption, test_id, literal)
                for literal in assumed if any(literal in text for text in used)
            )
            expected_by_test.append((test_id, expected))

        own = [_squeezed(text) for text in _own_texts(regions, docstrings, placed)]
        faults.extend(
            SuiteFault(SuiteFaultKind.AssertsAnUnsaidLiteral, test_id, text)
            for test_id, texts in expected_by_test
            for text, form in texts
            if not _is_allowed(text, form, allowed_squeezed, own)
        )
    if not tests_seen:
        return _could_not_check("The files hold no test.")
    return _checked(faults)


@dataclass(frozen=True)
class _Scope:
    """The names a module, a function or a class body binds: `once` maps each name bound exactly once, by an
    assignment to that name alone, to the value it is bound to. A name the scope does not bind is looked up in
    `enclosing`, the scope Python looks it up in next, and None for the module.

    `classes` maps a name whose attributes are a class's names to that class body's scope: in a method, its first
    parameter; in the scope that defines a class, the class's name when it is bound once. `_scopes_of` fills it.
    """

    once: Mapping[str, ast.expr]
    bound: frozenset[str]
    bound_once: frozenset[str]
    enclosing: "_Scope | None"
    classes: dict[str, "_Scope"]

    @classmethod
    def of(
        cls, body: Sequence[ast.stmt], parameters: Sequence[str], enclosing: "_Scope | None",
        classes: dict[str, "_Scope"],
    ) -> "_Scope":
        stores: Counter[str] = Counter(parameters)
        assigned = {}
        for node in _in_scope(body):
            if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
                stores[node.id] += 1
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                stores[node.name] += 1
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                stores.update((alias.asname or alias.name).split(".")[0] for alias in node.names)
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                assigned[node.targets[0].id] = node.value
        once = {name: value for name, value in assigned.items() if stores[name] == 1}
        bound_once = frozenset(name for name, count in stores.items() if count == 1)
        return cls(once, frozenset(stores), bound_once, enclosing, classes)

    def value_of(self, name: str) -> "tuple[ast.expr, _Scope] | None":
        """The value a name stands for here and the scope it was bound in, or None when it is not bound once."""
        if name in self.bound:
            return (self.once[name], self) if name in self.once else None
        return self.enclosing.value_of(name) if self.enclosing is not None else None

    def value_of_attribute(self, owner: str, attribute: str) -> "tuple[ast.expr, _Scope] | None":
        """The value `owner.attribute` stands for and the class body's scope it was bound in, or None when the owner is
        not a class this scope can see or the class does not bind the attribute once."""
        if owner in self.classes:
            body = self.classes[owner]
            return (body.once[attribute], body) if attribute in body.once else None
        if owner in self.bound:
            return None
        return self.enclosing.value_of_attribute(owner, attribute) if self.enclosing is not None else None


def _bound_value(node: ast.AST, scope: _Scope) -> "tuple[ast.expr, _Scope] | None":
    """What a name or a class attribute read here stands for, as `_Scope.value_of` and `value_of_attribute` give it."""
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        return scope.value_of(node.id)
    if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and isinstance(node.value, ast.Name):
        return scope.value_of_attribute(node.value.id, node.attr)
    return None


@dataclass(frozen=True)
class _FunctionScopes:
    """A function, the scope of its body and the scope it is defined in, where its decorators and defaults are read."""

    function: ast.FunctionDef | ast.AsyncFunctionDef
    inner: _Scope
    outer: _Scope


class _Body(StrEnum):
    OfAClass = "OfAClass"
    Other = "Other"


def _scopes_of(tree: ast.Module) -> tuple[list[tuple[Sequence[ast.AST], _Scope]], list[_FunctionScopes]]:
    """Every region of the file with the scope its names are read in (the module's body, each function's body, its
    decorators and defaults, and each class body), and every function of the file with its scopes."""
    module = _Scope.of(tree.body, (), None, {})
    regions: list[tuple[Sequence[ast.AST], _Scope]] = [(tree.body, module)]
    functions: list[_FunctionScopes] = []

    def visit(body: Sequence[ast.stmt], scope: _Scope, kind: _Body) -> None:
        # A function or class defined in a class body does not see the class body's names.
        defining = scope.enclosing if kind is _Body.OfAClass and scope.enclosing is not None else scope
        for node in _in_scope(body):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                positional = [*node.args.posonlyargs, *node.args.args]
                instance = {positional[0].arg: scope} if kind is _Body.OfAClass and positional else {}
                inner = _Scope.of(node.body, _parameters(node), defining, instance)
                regions.extend([(_outside_the_body(node), scope), (node.body, inner)])
                functions.append(_FunctionScopes(node, inner, scope))
                visit(node.body, inner, _Body.Other)
            elif isinstance(node, ast.ClassDef):
                class_body = _Scope.of(node.body, (), defining, {})
                if node.name in scope.bound_once:
                    scope.classes[node.name] = class_body
                regions.append((node.body, class_body))
                visit(node.body, class_body, _Body.OfAClass)

    visit(tree.body, module, _Body.Other)
    return regions, functions


def _outside_the_body(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.expr]:
    """A function's decorators and its parameters' defaults, such as the cases of `pytest.mark.parametrize`."""
    defaults = [*function.args.defaults, *(value for value in function.args.kw_defaults if value is not None)]
    return [*function.decorator_list, *defaults]


def _parameters(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    arguments = function.args
    every = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg]
    return [argument.arg for argument in every if argument is not None]


def _in_scope(nodes: Iterable[ast.AST], pruned: frozenset[int] | set[int] = frozenset()) -> Iterator[ast.AST]:
    """Every node under `nodes`, the nodes themselves among them, but those in `pruned` and what is under them, and
    what is under a function or a class, whose names are of another scope."""
    stack = list(reversed(list(nodes)))
    while stack:
        node = stack.pop()
        if id(node) in pruned:
            continue
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            stack.extend(reversed(list(ast.iter_child_nodes(node))))


def _docstring_ids(tree: ast.Module) -> set[int]:
    return {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body and isinstance(node.body[0], ast.Expr) and testwriter.is_text(node.body[0].value)
    }


def _texts_within(
    nodes: Iterable[ast.AST], scope: _Scope, docstrings: set[int], followed: set[int],
    pruned: frozenset[int] | set[int] = frozenset(),
) -> list[str]:
    """The string literals and the constant parts of the f-strings under `nodes`, other than docstrings, and through
    each name or class attribute used there that is bound once, those of its value."""
    texts = []
    for node in _in_scope(nodes, pruned):
        if testwriter.is_text(node) and id(node) not in docstrings:
            texts.append(node.value)
        elif (bound := _bound_value(node, scope)) is not None and id(bound[0]) not in followed:
            followed.add(id(bound[0]))
            texts.extend(_texts_within([bound[0]], bound[1], docstrings, followed))
    return texts


_PATTERN_CALLS = frozenset(["re.search", "re.match", "re.fullmatch"])


class TextForm(StrEnum):
    """How a place reads the text it expects: as the text itself, or as a regular expression."""

    Literal = "Literal"
    Pattern = "Pattern"


_TEXT_METHODS = frozenset(name for name in dir(str) if not name.startswith("_"))
_BUILDING_METHODS = frozenset(["format", "format_map", "join"])
_PREFIX_METHODS = frozenset(["startswith", "endswith"])


def _forbidding_parts(node: ast.AST) -> list[ast.expr]:
    """What stands under a node in a place that only forbids or picks: the operand of `not`, the conditions of a
    comprehension, and the arguments of an `assert...` call that forbids."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return [node.operand]
    if isinstance(node, ast.comprehension):
        return list(node.ifs)
    if isinstance(node, ast.Call):
        name = testwriter.called_name(node.func)
        if name is not None and name.startswith("assert") and ("Not" in name or name == "assertFalse"):
            return [*node.args, *(keyword.value for keyword in node.keywords)]
    return []


def _expected_texts(
    function: ast.FunctionDef | ast.AsyncFunctionDef, scope: _Scope, tree: ast.Module, placed: set[int],
) -> list[tuple[str, TextForm]]:
    """The texts a function expects, squeezed, of at least MIN_LITERAL_CHARS characters, each with its form, as
    `check_literals` says. Each literal and each name read in a place that expects or forbids is added to `placed`,
    so it is not taken as one of the file's own texts."""
    bound_imports = testwriter.imported_names(tree)
    raises_names = {
        item.optional_vars.id
        for node in _in_scope(function.body) if isinstance(node, (ast.With, ast.AsyncWith))
        for item in node.items
        if isinstance(item.context_expr, ast.Call) and testwriter.is_pytest_raises(item.context_expr)
        and isinstance(item.optional_vars, ast.Name)
    }
    forbidding = {
        id(inner) for node in _in_scope(function.body) for top in _forbidding_parts(node) for inner in ast.walk(top)
    }
    expecting: list[tuple[ast.expr, TextForm]] = []
    aside: list[ast.expr] = []

    def place(node: ast.expr, form: TextForm, owner: ast.AST) -> None:
        if id(owner) in forbidding:
            aside.append(node)
        else:
            expecting.append((node, form))

    for node in _in_scope(function.body):
        if isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
            for index, operator in enumerate(node.ops):
                for operand in operands[index : index + 2]:
                    if isinstance(operator, (ast.Eq, ast.In)):
                        place(operand, TextForm.Literal, node)
                    else:
                        aside.append(operand)
        elif isinstance(node, ast.Call):
            name = testwriter.called_name(node.func)
            if name is not None and name.startswith("assert"):
                aside.extend(keyword.value for keyword in node.keywords if keyword.arg == "msg")
                form = TextForm.Pattern if "Regex" in name else TextForm.Literal
                for argument in [*node.args, *(kw.value for kw in node.keywords if kw.arg != "msg")]:
                    place(argument, form, node)
            if testwriter.is_pytest_raises(node):
                for keyword in node.keywords:
                    if keyword.arg == "match":
                        place(keyword.value, TextForm.Pattern, node)
            if (
                isinstance(node.func, ast.Attribute) and node.func.attr == "match" and node.args
                and isinstance(node.func.value, ast.Name) and node.func.value.id in raises_names
            ):
                place(node.args[0], TextForm.Pattern, node)
        elif isinstance(node, ast.Assert):
            if node.msg is not None:
                aside.append(node.msg)
            for call in ast.walk(node.test):
                if not isinstance(call, ast.Call) or not call.args:
                    continue
                if testwriter.called_path(call.func, bound_imports) in _PATTERN_CALLS:
                    place(call.args[0], TextForm.Pattern, call)
                elif isinstance(call.func, ast.Attribute) and call.func.attr in _PREFIX_METHODS:
                    place(call.args[0], TextForm.Literal, call)
    texts: list[tuple[str, TextForm]] = []
    for node, form in expecting:
        _expected_in(node, form, scope, placed, texts, set())
    for node in aside:
        _expected_in(node, TextForm.Literal, scope, placed, [], set())
    return [(squeezed, form) for text, form in texts if len(squeezed := _squeezed(text)) >= MIN_LITERAL_CHARS]


def _expected_in(
    node: ast.expr, form: TextForm, scope: _Scope, placed: set[int], texts: list[tuple[str, TextForm]],
    followed: set[int],
) -> None:
    if testwriter.is_text(node):
        placed.add(id(node))
        texts.append((node.value, form))
    elif isinstance(node, ast.JoinedStr):
        for part in node.values:
            _expected_in(part.value if isinstance(part, ast.FormattedValue) else part, form, scope, placed, texts, followed)
    elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        _expected_in(node.left, form, scope, placed, texts, followed)
        _expected_in(node.right, form, scope, placed, texts, followed)
    elif isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        for element in node.elts:
            _expected_in(element, form, scope, placed, texts, followed)
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _TEXT_METHODS:
        receiver = node.func.value
        _expected_in(receiver, form, scope, placed, texts, followed)
        if node.func.attr in _BUILDING_METHODS and _is_a_text(receiver, scope):
            for argument in [*node.args, *(keyword.value for keyword in node.keywords)]:
                _expected_in(argument, form, scope, placed, texts, followed)
    elif (bound := _bound_value(node, scope)) is not None and id(bound[0]) not in followed:
        placed.add(id(node))
        followed.add(id(bound[0]))
        _expected_in(bound[0], form, bound[1], placed, texts, followed)


def _is_a_text(node: ast.expr, scope: _Scope) -> bool:
    """Whether a node is a string literal or an f-string, or a name or class attribute bound once to one."""
    followed: set[int] = set()
    while (bound := _bound_value(node, scope)) is not None and id(bound[0]) not in followed:
        followed.add(id(bound[0]))
        node, scope = bound
    return testwriter.is_text(node) or isinstance(node, ast.JoinedStr)


def _own_texts(regions: Sequence[tuple[Sequence[ast.AST], _Scope]], docstrings: set[int], placed: set[int]) -> list[str]:
    """The file's own texts of `check_literals`: what every use outside a place that expects or forbids gives, read
    in each region's scope with the values of its names bound once left out, since a binding is not a use."""
    texts = []
    for body, scope in regions:
        bindings = {
            id(node.value) for node in _in_scope(body)
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id in scope.once
        }
        texts.extend(_texts_within(body, scope, docstrings, set(), placed | bindings))
    return texts


# Names a ticket may give a character by, beside its Unicode name, for a run of it that the ticket counts in words.
CHARACTER_NAMES = {
    "*": ("asterisk", "star"),
    "-": ("dash", "hyphen"),
    ".": ("dot", "period"),
    "#": ("hash",),
    "_": ("underscore",),
    "x": ("x",),
}
_NUMBER_WORDS = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
    "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty",
)
# A backslash before a character that is not a letter, a digit or `_` in a pattern stands for that character.
_ESCAPED = re.compile(r"\\([^\w])")


def _is_allowed(text: str, form: TextForm, allowed: str, own: Sequence[str]) -> bool:
    readings = [text, _ESCAPED.sub(r"\1", text)] if form is TextForm.Pattern else [text]
    return any(reading in allowed or any(reading in own_text for own_text in own) for reading in readings) \
        or _counted_in_words(text, allowed) or _a_word_in_capitals_of(text, allowed)


# Issue #510: on conan 20188 the answer wrote the verb "Warn" and conan prints the level `WARN:`, which a right test
# expected. Programs print levels and keywords in capitals while a sentence writes the same word in lower case or with
# a capital first letter; the other way round, and a text of more than one word, a message's wording, keep their case.
_WORD_IN_CAPITALS = re.compile(r"[A-Z][A-Z0-9_]*")


def _a_word_in_capitals_of(text: str, allowed: str) -> bool:
    """Whether the text is one word in capital letters that the allowed text holds as a whole word in any case."""
    return _WORD_IN_CAPITALS.fullmatch(text) is not None \
        and re.search(rf"(?<!\w){re.escape(text)}(?!\w)", allowed, re.IGNORECASE) is not None


def _counted_in_words(text: str, allowed: str) -> bool:
    """Whether a text that is one character repeated is given by the allowed text as its count and the character's
    name, as `check_literals` says."""
    if len(set(text)) != 1:
        return False
    count, character = len(text), text[0]
    numbers = [str(count), *([_NUMBER_WORDS[count]] if count < len(_NUMBER_WORDS) else [])]
    names = [*CHARACTER_NAMES.get(character, ()), unicodedata.name(character, "").lower()]
    pattern = (
        rf"\b(?:{'|'.join(numbers)})\s+(?:{'|'.join(re.escape(name) for name in names if name)})(?:s|es)?\b"
    )
    return re.search(pattern, allowed.lower()) is not None


def _squeezed(text: str) -> str:
    return " ".join(text.split())


class AssertionKind(StrEnum):
    """What one assertion of a test states. Outcome: something the code gives or does. Absence: that a text or an item
    is not there, that a condition is false, or that an exception is not raised (`check_absences`)."""

    Outcome = "Outcome"
    Absence = "Absence"


# Issue #523: on conan 20208 the one test of new behaviour caught every exception and asserted only that the old
# error text was absent, so the merged change, a change doing the opposite and a change that crashed all passed it.
_ABSENCE_METHODS = frozenset([
    "assertNotIn", "assertNotRegex", "assertNotRegexpMatches", "assertFalse", "assertNoLogs", "assert_not_called",
    "assert_not_awaited",
])
_PYTEST_OUTCOMES = frozenset(["raises", "warns", "deprecated_call"])
_CODE_SPAN = re.compile(r"`[^`]*`")
_ABSENCE_WORDS = re.compile(
    r"\b(?:no|never|nothing|cannot|left\s+out|(?:stop|drop|skip)(?:s|ped|ping)?|omit(?:s|ted|ting)?"
    r"|(?:remov|exclud)(?:e|es|ed|ing)|hid(?:e|es|den|ing)|suppress(?:es|ed|ing)?)\b"
    r"|\b\w+n['’]t\b"
    r"|\b(?:must|should|shall|will|would|can|could|may|might|need|do|does|did|is|are|was|were|be|been|being|has|have"
    r"|had)\s+not\b"
    r"|\bnot\b(?!\s+(?:a|an|the|this|that|these|those|its|their|his|her|our|my|your|only|just)\b)",
    re.IGNORECASE,
)


def states_an_absence(sentence: str) -> bool:
    """Whether a sentence of the ticket or an answer says that something is not there or does not happen, so that a
    test of it may assert only absences (`check_absences`).

    Read by script, with every span between backticks taken away first, since code (`--no-cache`, `not_found`) is a
    name and not a negation. It is one when it holds, in any case and as whole words:
    - `no`, `never`, `nothing`, `cannot`, `left out`, or a word ending in `n't`;
    - a form of `stop`, `drop`, `skip`, `omit`, `remove`, `exclude`, `hide` or `suppress`;
    - `not` right after a form of `be`, `do` or `have` or after a modal (`must not`, `does not`, `are not`);
    - any other `not` but one followed by an article, a demonstrative, a possessive, `only` or `just`, which
      contrasts two things ("a `conanconfig.yml` file, not a `conanfile.py`", "not only") rather than denies one.
    A sentence that only reports what fails today ("`conan install` crashes with a TypeError") is not one: it says
    nothing of what the software does once the change is made.
    Erring towards an absence only lets a test through, never refuses one: on sentry-python 6692 of the first replay
    the people settled "drop None values, not set on span", and the tests that only assert those attributes are gone
    are right.
    """
    return _ABSENCE_WORDS.search(_CODE_SPAN.sub(" ", sentence)) is not None


def _kind_of_condition(test: ast.expr) -> AssertionKind:
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return AssertionKind.Absence
    if isinstance(test, ast.Compare) and all(isinstance(operator, ast.NotIn) for operator in test.ops):
        return AssertionKind.Absence
    if isinstance(test, ast.BoolOp):
        kinds = {_kind_of_condition(value) for value in test.values}
        return AssertionKind.Absence if kinds == {AssertionKind.Absence} else AssertionKind.Outcome
    if (
        isinstance(test, ast.Call) and isinstance(test.func, ast.Name) and test.func.id in ("all", "any")
        and len(test.args) == 1 and isinstance(test.args[0], (ast.GeneratorExp, ast.ListComp, ast.SetComp))
    ):
        return _kind_of_condition(test.args[0].elt)
    return AssertionKind.Outcome


def _is_assertion_error(node: ast.expr | None) -> bool:
    if isinstance(node, ast.Call):
        node = node.func
    return isinstance(node, ast.Name) and node.id == "AssertionError"


def _assertions(
    function: ast.FunctionDef | ast.AsyncFunctionDef, helpers: Mapping[str, ast.FunctionDef | ast.AsyncFunctionDef],
    methods: Mapping[str, ast.FunctionDef | ast.AsyncFunctionDef],
) -> list[AssertionKind]:
    """The kind of every assertion a test makes, in its body and in each function of the file it calls (`helpers` by
    name, `methods` of its class through `self.` or `cls.`), each such function read once."""
    kinds: list[AssertionKind] = []
    read: set[int] = {id(function)}

    def follow(called: ast.FunctionDef | ast.AsyncFunctionDef | None, in_handler: bool) -> None:
        if called is not None and id(called) not in read:
            read.add(id(called))
            for statement in called.body:
                visit(statement, in_handler)

    def visit(node: ast.AST, in_handler: bool) -> None:
        if isinstance(node, ast.Assert):
            kinds.append(_kind_of_condition(node.test))
        elif isinstance(node, ast.Raise) and _is_assertion_error(node.exc):
            kinds.append(AssertionKind.Absence if in_handler else AssertionKind.Outcome)
        elif isinstance(node, ast.Call):
            name = testwriter.called_name(node.func)
            called = None
            if isinstance(node.func, ast.Name):
                called = helpers.get(node.func.id)
            elif (
                isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)
                and node.func.value.id in ("self", "cls")
            ):
                called = methods.get(node.func.attr)
            follow(called, in_handler)
            if name == "fail":
                kinds.append(AssertionKind.Absence if in_handler else AssertionKind.Outcome)
            elif name in _ABSENCE_METHODS:
                kinds.append(AssertionKind.Absence)
            elif name is not None and (
                (name.startswith("assert") and called is None)
                or testwriter.is_pytest_raises(node)
                or (name in _PYTEST_OUTCOMES and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "pytest")
            ):
                kinds.append(AssertionKind.Outcome)
            # conan's `TestClient.run(..., assert_error=True)` asserts that the command fails.
            kinds.extend(
                AssertionKind.Outcome for keyword in node.keywords
                if keyword.arg is not None and keyword.arg.startswith("assert")
                and not (isinstance(keyword.value, ast.Constant) and keyword.value.value in (False, None))
            )
        for child in ast.iter_child_nodes(node):
            visit(child, in_handler or isinstance(node, ast.ExceptHandler))

    for statement in function.body:
        visit(statement, False)
    return kinds


def _functions_of(body: Sequence[ast.stmt]) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    return {node.name: node for node in body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def check_absences(files: Mapping[str, str], answers: Sequence[Decision]) -> CheckResult:
    """Check by script, with no code run, that every test of new behaviour asserts an outcome, not only absences
    (issue #523).

    AssertsOnlyAbsences: a test of new behaviour every assertion of which is an Absence, or which makes none, while no
    sentence it checks states an absence (`states_an_absence`). The sentence a test checks is the text (`choice`) of
    the answer its `Checks the answer on:` line names, matched as `check_claims` matches it; a test that names no
    answer of `answers` has no sentence. A guard may assert only absences: it passes on the base code already.

    The assertions of a test are found in its body and, read once each, in every function of its file it calls by
    name and every method of its class it calls through `self.` or `cls.`:
    - an `assert` statement: an Absence when its condition is `not ...`, a comparison whose operators are all
      `not in`, `all(...)` or `any(...)` of a comprehension whose element is an Absence, or an `and` or `or` of
      Absences; an Outcome otherwise, `!=`, `is not None` and `== ""` among them;
    - a call of a method of _ABSENCE_METHODS (`assertNotIn`, `assertFalse`, `assert_not_called`, ...): an Absence;
    - `fail(...)` (`pytest.fail`, `self.fail`) or `raise AssertionError`: an Absence inside an `except` clause, where it
      says an exception is not raised, and an Outcome elsewhere;
    - `pytest.raises`, `pytest.warns`, `pytest.deprecated_call`, and a call of any other function or method whose name
      starts with `assert` (`assertEqual`, `numpy.testing.assert_array_equal`) that is not a function of the file: an
      Outcome;
    - a keyword argument of any call whose name starts with `assert` and whose value is not `False` or `None`, as
      conan's `client.run("create .", assert_error=True)`, which asserts that the command fails: an Outcome.
    So a test that only calls the code, or that catches every exception and asserts nothing else, makes no assertion,
    and one that catches every exception and asserts only that an old error text is absent makes only Absences.

    The tests are those of `testwriter.collected_tests` and their role is that of `read_claim`.
    CouldNotBeChecked when a file is not Python source or the files hold no test.
    The check does not follow a fixture, a function of another file or a call through a name it rebinds, and it
    does not see what an Outcome asserts: `assert result is not None` counts as one.
    """
    try:
        trees = {path: ast.parse(files[path], filename=path) for path in sorted(files)}
    except (SyntaxError, ValueError) as error:
        return _could_not_check(f"A test file is not Python source: {error}")
    sentence_of = {normalise(answer.topic): answer.choice for answer in answers}

    faults = []
    tests_seen = 0
    for path, tree in trees.items():
        helpers = _functions_of(tree.body)
        methods_by_function = {
            id(function): _functions_of(node.body)
            for node in ast.walk(tree) if isinstance(node, ast.ClassDef)
            for function in node.body if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        for names, function in testwriter.collected_tests(tree):
            tests_seen += 1
            claim = read_claim(ast.get_docstring(function, clean=True) or "")
            if claim.role is Role.Guard:
                continue
            kinds = _assertions(function, helpers, methods_by_function.get(id(function), {}))
            if any(kind is AssertionKind.Outcome for kind in kinds):
                continue
            sentences = [
                sentence_of.get(normalise(check.topic), "") for check in claim.checks if isinstance(check, ChecksAnAnswer)
            ]
            if not any(states_an_absence(sentence) for sentence in sentences):
                faults.append(SuiteFault(SuiteFaultKind.AssertsOnlyAbsences, "::".join((path, *names)), ""))
    if not tests_seen:
        return _could_not_check("The files hold no test.")
    return _checked(faults)


class CallMade(StrEnum):
    """How a test stands to a failing call of the ticket (`check_failing_calls`).
    Makes: one call of the test, or of a helper it calls, has the call's words in order, each read from a text.
    MayMake: it has them only if words the test computes, which no script reads, are some of them, and at least one
    of them is read.
    DoesNotMake: neither."""

    Makes = "Makes"
    MayMake = "MayMake"
    DoesNotMake = "DoesNotMake"


_FAILURE_WORDS = re.compile(
    r"\b(?:crash(?:es|ed|ing)?|fail(?:s|ed|ing|ures?)?|errors?|exceptions?|traceback|broken)\b", re.IGNORECASE,
)
_AS_EXPECTED = re.compile(r"\bas\s+expected\b", re.IGNORECASE)
# A word a ticket writes in place of a value: `<path>`, `{name}`, `$HOME`, `...`.
_PLACEHOLDER = re.compile(r"<[^<>]+>|\{[^{}]*\}|\$\w+|\.\.\.|…")
# The list of console scripts of a `setup.py`, and one script in it, as conan's `'conan=conans.conan:run'`.
_SETUP_PY_SCRIPTS = re.compile(r"""["']console_scripts["']\s*:\s*\[([^\]]*)\]""")
_SETUP_PY_SCRIPT = re.compile(r"""["']\s*([A-Za-z0-9][\w.-]*)\s*=\s*[\w.]+\s*:\s*[\w.]+\s*["']""")
# Helpers called from helpers are followed this deep.
_HELPER_DEPTH = 4
# A word a test computes: it may be any word.
_COMPUTED = None
# The start of a path a test builds with folders no script reads, before the file name it ends in.
_IN_SOME_FOLDER = "\0/"
type _Word = str | None
type _Function = ast.FunctionDef | ast.AsyncFunctionDef


def _shell_words(text: str) -> list[str]:
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def failing_calls(sentence: str, programs: frozenset[str]) -> tuple[str, ...]:
    """The calls a sentence of the ticket shows failing today, each as it is written between its backticks, stripped.

    Read by script: a span between backticks is a call when its first word, split as a shell splits it, is one of
    `programs` and another word follows that is not a placeholder (`<path>`, `{name}`, `$HOME`, `...`). The sentence
    must report a failure: with its spans taken away it holds `crash`, `fail`, `failure`, `error`, `exception`,
    `traceback` or `broken`, and not `as expected`, which a step that fails as it should says (conan 20208 of the
    second replay, "fails on unresolved url as expected").
    A call written as a function, `open_array(path, mode="r")`, is not read: no stored ticket lists one, and its
    receiver, which no script can match, often decides the failure (zarr-python 4402's "`keys()`").
    """
    if not _FAILURE_WORDS.search(_CODE_SPAN.sub(" ", sentence)) or _AS_EXPECTED.search(sentence):
        return ()
    calls: list[str] = []
    for span in _CODE_SPAN.findall(sentence):
        call = span.strip("`").strip()
        words = _shell_words(call)
        if (
            len(words) >= 2 and words[0] in programs and call not in calls
            and any(not _PLACEHOLDER.fullmatch(word) for word in words[1:])
        ):
            calls.append(call)
    return tuple(calls)


def declared_programs(workspace: Path) -> frozenset[str]:
    """The console scripts the workspace declares: the keys of `[project.scripts]` and of Poetry's `scripts` in the
    top `pyproject.toml`, the names of `console_scripts` under `[options.entry_points]` in the top `setup.cfg`, and
    each `'name=module:function'` text of a `'console_scripts': [...]` list of the top `setup.py`. Read, never run; a
    file outside the workspace, or one that does not read or parse, declares none, and a `setup.py` that builds the
    list in another way declares none."""
    workspace = workspace.resolve()
    try:
        data = tomllib.loads(_text_inside(workspace, workspace / "pyproject.toml"))
    except tomllib.TOMLDecodeError:
        data = {}
    names = {
        *_table(_table(data.get("project")).get("scripts")),
        *_table(_table(_table(data.get("tool")).get("poetry")).get("scripts")),
        *(
            script
            for listed in _SETUP_PY_SCRIPTS.findall(_text_inside(workspace, workspace / "setup.py"))
            for script in _SETUP_PY_SCRIPT.findall(listed)
        ),
    }
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string(_text_inside(workspace, workspace / "setup.cfg"))
    except configparser.Error:
        pass
    for line in parser.get("options.entry_points", "console_scripts", fallback="").splitlines():
        if "=" in line:
            names.add(line.split("=", 1)[0].strip())
    return frozenset(name for name in names if name)


def _argument_words(
    node: ast.expr, bound: Mapping[str, list[_Word]], assigned: Mapping[str, ast.expr], seen: frozenset[str],
) -> list[_Word]:
    """The words an argument gives a command: a text split as a shell splits it, and a number as written; an f-string
    so split, a word with a value in it computed; the words of each element of a list, a tuple or a set; a name's
    bound words, or the words of the one value the function assigns to it, or else one computed word; `list(x)`,
    `tuple(x)`, `str(x)`, `Path(x)` and `os.fspath(x)` as `x`; a path joined with `/` or `os.path.join` whose last
    part is a text, as `proj / "conanfile.py"`: a path with folders that ends in that file name; and one computed word
    for anything else."""
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            return _shell_words(node.value)
        return [str(node.value)] if isinstance(node.value, (int, float)) and not isinstance(node.value, bool) else []
    if isinstance(node, ast.JoinedStr):
        text = "".join(
            part.value if isinstance(part, ast.Constant) and isinstance(part.value, str) else "\0"
            for part in node.values
        )
        return [_COMPUTED if "\0" in word else word for word in _shell_words(text)]
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return [word for element in node.elts for word in _argument_words(element, bound, assigned, seen)]
    if isinstance(node, ast.Starred):
        return _argument_words(node.value, bound, assigned, seen)
    if isinstance(node, ast.Name):
        if node.id in bound:
            return bound[node.id]
        if node.id in assigned and node.id not in seen:
            return _argument_words(assigned[node.id], bound, assigned, seen | {node.id})
        return [_COMPUTED]
    last_part = None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        last_part = node.right
    elif isinstance(node, ast.Call) and not node.keywords and node.args:
        name = testwriter.dotted_name(node.func)
        if name in (["list"], ["tuple"], ["str"], ["Path"], ["pathlib", "Path"], ["os", "fspath"]) \
                and len(node.args) == 1:
            return _argument_words(node.args[0], bound, assigned, seen)
        if name in (["os", "path", "join"], ["path", "join"]):
            last_part = node.args[-1]
    if last_part is not None:
        end = _argument_words(last_part, bound, assigned, seen)
        if len(end) == 1 and end[0] is not _COMPUTED:
            return [_IN_SOME_FOLDER + PurePosixPath(end[0]).name]
    return [_COMPUTED]


def _assignments(function: _Function) -> dict[str, ast.expr]:
    """The value of each name the function assigns as a whole name, the last one in its source when it assigns more."""
    assigned: dict[str, ast.expr] = {}
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            assigned[node.targets[0].id] = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            assigned[node.target.id] = node.value
    return assigned


def _bind(
    called: _Function, call: ast.Call, is_method: bool, bound: Mapping[str, list[_Word]],
    assigned: Mapping[str, ast.expr],
) -> dict[str, list[_Word]]:
    """The words each parameter of a helper gets from one call of it: a positional argument's words, the words of all
    the rest for `*args`, a keyword argument's words by name, and none for any other parameter or after a starred
    argument, whose length no script knows."""
    parameters = [argument.arg for argument in (*called.args.posonlyargs, *called.args.args)][int(is_method):]
    names = [*parameters, *(argument.arg for argument in called.args.kwonlyargs)]
    if called.args.vararg is not None:
        names.append(called.args.vararg.arg)
    words: dict[str, list[_Word]] = {name: [] for name in names}
    positional: list[ast.expr] = []
    for argument in call.args:
        if isinstance(argument, ast.Starred):
            break
        positional.append(argument)
    for name, argument in zip(parameters, positional):
        words[name] = _argument_words(argument, bound, assigned, frozenset())
    if called.args.vararg is not None:
        words[called.args.vararg.arg] = [
            word for argument in positional[len(parameters):]
            for word in _argument_words(argument, bound, assigned, frozenset())
        ]
    for keyword in call.keywords:
        if keyword.arg in words:
            words[keyword.arg] = _argument_words(keyword.value, bound, assigned, frozenset())
    return words


def _calls_of(
    function: _Function, bound: Mapping[str, list[_Word]], helpers: Mapping[str, _Function],
    methods: Mapping[str, _Function], depth: int = 0,
) -> Iterator[list[_Word]]:
    """The words of the positional arguments of every call in the function, and of every call in each function of its
    file it calls by name and each method of its class it calls through `self.` or `cls.`, followed with the words the
    call gives its parameters, up to _HELPER_DEPTH deep."""
    assigned = _assignments(function)
    for node in ast.walk(function):
        if not isinstance(node, ast.Call):
            continue
        yield [word for argument in node.args for word in _argument_words(argument, bound, assigned, frozenset())]
        called, is_method = None, False
        if isinstance(node.func, ast.Name):
            called = helpers.get(node.func.id)
        elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) \
                and node.func.value.id in ("self", "cls"):
            called, is_method = methods.get(node.func.attr), True
        if called is not None and depth < _HELPER_DEPTH:
            yield from _calls_of(called, _bind(called, node, is_method, bound, assigned), helpers, methods, depth + 1)


def _same_word(written: str, made: str) -> bool:
    """Whether a word of a test's call is the ticket's word: the same text; any word for a placeholder; and for a path
    with folders, a path with folders that ends in the same file name, since a ticket's `path/to/conanfile.py` is
    made in a test's own folder. A file name alone is only that file name (issue #522: two cases)."""
    if written == made or _PLACEHOLDER.fullmatch(written):
        return True
    with_folders = "/" in written.strip("/") and "/" in made.strip("/")
    return with_folders and PurePosixPath(written).name == PurePosixPath(made).name


def _holds_in_order(wanted: Sequence[str], words: Sequence[_Word], computed_counts: bool) -> bool:
    position = 0
    for word in words:
        if position == len(wanted):
            break
        if (word is _COMPUTED and computed_counts) or (word is not _COMPUTED and _same_word(wanted[position], word)):
            position += 1
    return position == len(wanted)


def _made_by(wanted: Sequence[str], calls: Sequence[list[_Word]]) -> CallMade:
    """Makes when one call holds the words in order, each read; MayMake when one does with computed words standing for
    some of them and at least one of them read, since `os.chdir(folder)` holds a computed word too."""
    if any(_holds_in_order(wanted, words, False) for words in calls):
        return CallMade.Makes
    if any(
        _holds_in_order(wanted, words, True)
        and any(word is not _COMPUTED and _same_word(written, word) for written in wanted for word in words)
        for words in calls
    ):
        return CallMade.MayMake
    return CallMade.DoesNotMake


def check_failing_calls(
    files: Mapping[str, str], requirements: Sequence[str], programs: frozenset[str],
) -> CheckResult:
    """Check by script, with no code run, that each failing call the ticket shows is made by a test of new behaviour,
    not only by guards (issue #530).

    The calls are `failing_calls` of each sentence of `requirements`, the requirements the writer was given alone or
    as changed by the people, with `programs`, the base workspace's `declared_programs`.
    FailingCallOnlyInGuards: a guard Makes the call (`CallMade`) and no test of new behaviour Makes or MayMake it. A
    guard passes on the code as it is, so a guard that makes a call the ticket shows failing passes the failure itself,
    and a change that brings the failure back passes it too (conan 20208 of the second fixes rerun).
    A test makes a call when one call in it, or in a helper it calls, has as positional arguments the call's words
    after the program, in order, with other words between them allowed (`-nr`, `--lockfile-out`): the program is left
    out, since a test runs the command through the code (`Cli(api).run([...])`, `client.run("...")`). Its words are
    read as `_argument_words` reads them, a helper's parameters getting the words its caller gives; a word is the
    ticket's word by `_same_word`.
    Where no script can decide, nothing is refused: a call no test makes, and a call a test of new behaviour may make
    through a word it computes, give no fault, and a fixture is not followed.
    Held when no sentence shows a failing call. CouldNotBeChecked when a file is not Python source or the files hold
    no test.
    """
    calls = list(dict.fromkeys(call for sentence in requirements for call in failing_calls(sentence, programs)))
    if not calls:
        return _checked(())
    try:
        trees = {path: ast.parse(files[path], filename=path) for path in sorted(files)}
    except (SyntaxError, ValueError) as error:
        return _could_not_check(f"A test file is not Python source: {error}")
    tests: list[tuple[str, Role, list[list[_Word]]]] = []
    for path, tree in trees.items():
        helpers = _functions_of(tree.body)
        methods_by_function = {
            id(function): _functions_of(node.body)
            for node in ast.walk(tree) if isinstance(node, ast.ClassDef)
            for function in node.body if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        for names, function in testwriter.collected_tests(tree):
            role = read_claim(ast.get_docstring(function, clean=True) or "").role
            made = list(_calls_of(function, {}, helpers, methods_by_function.get(id(function), {})))
            tests.append(("::".join((path, *names)), role, made))
    if not tests:
        return _could_not_check("The files hold no test.")
    faults = []
    for call in calls:
        wanted = _shell_words(call)[1:]
        guards = [test for test, role, made in tests if role is Role.Guard and _made_by(wanted, made) is CallMade.Makes]
        in_new = any(
            role is Role.NewBehaviour and _made_by(wanted, made) is not CallMade.DoesNotMake for _, role, made in tests
        )
        if guards and not in_new:
            faults.append(SuiteFault(SuiteFaultKind.FailingCallOnlyInGuards, call, ", ".join(guards)))
    return _checked(faults)


def check_seal(
    files: Mapping[str, str], ticket: str, answers: Sequence[Decision], examples_not_exact: Sequence[str],
    base_workspace: Path, runner: Runner, timeout_s: float, runs: int = DEFAULT_RUNS,
    import_roots: Sequence[str] = DEFAULT_IMPORT_ROOTS, agreed_shape: Sequence[shape.ShapeEntry] = (),
    assumptions: Sequence[Question] = (), requirements: Sequence[str] = (),
    progress: Callable[[str], None] = no_progress,
) -> SealReport:
    """Run the checks at the seal of a suite written from requirements: `check_suite` with these arguments,
    `check_sentences` with the examples not settled as exactly this form, `check_literals` with the ticket, the
    answers and `assumptions`, `check_absences` with the answers and `check_failing_calls` with `requirements`, the
    sentences of the requirements the writer was given alone or as changed, and the programs the base workspace
    declares; and keep the last REFUSAL_OUTPUT_CHARS characters of the `detail` of the first run on the base workspace.

    `agreed_shape` is the shape the person agreed (decision 214). `check_names` takes each of its New names as named,
    as if the ticket held it, since the person agreed the change adds it.
    A New name whose last part neither the ticket nor an answer names as a whole word is the shape's alone, and a test
    that fails on the base workspace only because such a name is not there shows no missing behaviour (issue #506):
    `checks_something` finds FailsOnlyAtNewNames when the suite has a test of new behaviour and none of them fails or
    errors there for another reason, while at least one fails or errors only at such a name (a test the run does not
    report is NotCollected and counts for neither): its
    traceback ends in an error of `shape.errors_at` for that name Missing (`shape.FailurePlace.AtTheShape`). A test
    whose traceback the output does not hold counts as failing for another reason.
    A test file that cannot be collected because of such a name is not run at all, which `runner.RunCause` names.
    `runner.run` is called as `check_suite` calls it, and never more. The base workspace is never written to.
    `progress` is given the seconds of the checks that run no code and of each run, as `check_suite` gives them.
    """
    new = [entry for entry in agreed_shape if entry.change is shape.ShapeChange.New]
    stated = testwriter.allowed_text(ticket, answers)
    shape_only = [entry for entry in new if not _is_named(entry.name.rsplit(".", 1)[-1], stated)]
    named = "\n".join([ticket, *(entry.name for entry in new)])
    results, made = _runs_beside_checks(files, base_workspace, runner, timeout_s, runs, {
        "claims": lambda: check_claims(files, answers),
        "names": lambda: check_names(files, named, answers, base_workspace, import_roots),
        "sentences": lambda: check_sentences(files, examples_not_exact),
        "literals": lambda: check_literals(files, ticket, answers, assumptions),
        "absences": lambda: check_absences(files, answers),
        "calls": lambda: check_failing_calls(files, requirements, declared_programs(base_workspace)),
    }, progress)
    return SealReport(
        suite=SuiteReport(
            made["claims"], made["names"], _roles_held(files, results[0], shape_only), _steadiness_of(results, runs),
        ),
        sentences=made["sentences"],
        literals=made["literals"],
        absences=made["absences"],
        calls=made["calls"],
        base_output=results[0].detail[-REFUSAL_OUTPUT_CHARS:],
        base_cause=results[0].cause,
    )


def refusal_text(report: SealReport, output: str) -> str:
    """What the writer is told when its suite is refused at the seal: every fault of the eight checks, each with its
    check, kind, subject and detail; the reason of each check that could not be made; and the last
    REFUSAL_OUTPUT_CHARS characters of `output`, pytest's output on the code as it is.

    It is for the writer only, never for a coding agent, since it quotes the tests.
    """
    checks = report.checks()
    lines = [
        f"- {name}: {fault.kind} on {fault.subject or 'the whole suite'}" + (f": {fault.detail}" if fault.detail else "")
        for name, result in checks.items()
        for fault in result.faults
    ]
    lines += [
        f"- {name}: could not be checked: {result.reason}"
        for name, result in checks.items()
        if result.state is CheckState.CouldNotBeChecked
    ]
    return (
        "\n\nAn earlier set of tests you wrote for this ticket was refused by these checks, run on the code as it is "
        "today. Write the tests again so that every check holds.\n" + "\n".join(lines)
        + "\nThe end of pytest's output for that set on the code as it is today:\n"
        + output[-REFUSAL_OUTPUT_CHARS:] + "\n"
    )


NOT_REPORTED = "NotReported"
# A reported case of a parametrised test carries its parameters after the function's test id.
_PARAMETERS = re.compile(r"\[.*\]$")
# Names that let a test reach a module's attributes or import a module by a name the check cannot read.
_UNFOLLOWABLE_CALLS = frozenset(["__import__", "eval", "exec", "compile", "vars", "globals", "locals"])
_ATTRIBUTE_BUILTINS = frozenset(["getattr", "hasattr", "setattr", "delattr"])
_UNFOLLOWABLE_PATHS = frozenset(["pytest.importorskip", "operator.attrgetter", "operator.methodcaller"])
_UNFOLLOWABLE_ATTRIBUTES = frozenset(["__dict__", "__getattribute__", "__globals__", "f_globals", "f_locals", "f_builtins"])
# Modules of the standard library whose work is to load a module or an object by a name given as text, and their
# backports on PyPI and setuptools' loader, which do the same work as libraries.
_LOADER_MODULES = frozenset([
    "importlib", "pkgutil", "pydoc", "runpy", "zipimport", "modulefinder",
    "importlib_metadata", "importlib_resources", "pkg_resources",
])
# The distribution name a requirement starts with (PEP 508), before any extra, version, marker or URL.
_REQUIREMENT_NAME = re.compile(r"\s*([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)")
# A text that is a whole dotted name, as `pkgutil.resolve_name`, `pydoc.locate`, `mock.patch` and pytest's
# `monkeypatch` resolve it: `a.b.c`, or `a.b:c`.
_DOTTED_TEXT = re.compile(r"[^\W\d]\w*(?:\.[^\W\d]\w*)*(?::[^\W\d]\w*(?:\.[^\W\d]\w*)*)?")
# Every module has these whatever its source binds.
_MODULE_ATTRIBUTES = frozenset(
    ["__name__", "__doc__", "__file__", "__spec__", "__loader__", "__package__", "__path__", "__builtins__"]
)


def _in_order(faults: Sequence[SuiteFault]) -> tuple[SuiteFault, ...]:
    kinds = list(SuiteFaultKind)
    return tuple(sorted(set(faults), key=lambda fault: (fault.subject, kinds.index(fault.kind), fault.detail)))


def _checked(faults: Sequence[SuiteFault]) -> CheckResult:
    ordered = _in_order(faults)
    return CheckResult(CheckState.Faults if ordered else CheckState.Held, ordered, "")


def _could_not_check(reason: str) -> CheckResult:
    return CheckResult(CheckState.CouldNotBeChecked, (), reason)


def _too_few_runs(runs: int) -> CheckResult:
    return _could_not_check(f"Asked for {runs} run(s); one run cannot show that an outcome changes between runs.")


def _claims_by_test(files: Mapping[str, str]) -> dict[str, Claim]:
    """Every test's claim by test id. Source that is not Python raises SyntaxError or ValueError."""
    claims = {}
    for path in sorted(files):
        for names, function in testwriter.collected_tests(ast.parse(files[path], filename=path)):
            claims["::".join((path, *names))] = read_claim(ast.get_docstring(function, clean=True) or "")
    return claims


class BaseFailure(StrEnum):
    """Why a test of new behaviour does not pass on the base workspace, as `check_seal` reads it (issue #506).

    It is read only for a test the run reports.
    ForBehaviour: a case failed or errored at an error that is not at a shape-only New name, or with no traceback in
    the output. OnlyAtANewName: every case that failed or errored did so at a
    shape-only New name. NoFailure: no case failed or errored (it passed or was skipped).
    """

    ForBehaviour = "ForBehaviour"
    OnlyAtANewName = "OnlyAtANewName"
    NoFailure = "NoFailure"


def _base_failure(
    case_ids: Sequence[str], run: RunResult, errors: Sequence[tuple[str, re.Pattern]],
) -> BaseFailure:
    failed =[case for case in case_ids if run.outcomes[case] in (TestOutcome.Failed, TestOutcome.Errored)]
    if not failed:
        return BaseFailure.NoFailure
    places = shape.failure_places(failed, run.detail, errors).values()
    if all(place is shape.FailurePlace.AtTheShape for place in places):
        return BaseFailure.OnlyAtANewName
    return BaseFailure.ForBehaviour


def _roles_held(
    files: Mapping[str, str], run: RunResult, shape_only: Sequence[shape.ShapeEntry] = (),
) -> CheckResult:
    if run.state is not RunState.Completed:
        return _could_not_check(f"The run of the suite on the base workspace was {run.state}.\n{run.detail}")
    try:
        claims = _claims_by_test(files)
    except (SyntaxError, ValueError) as error:
        return _could_not_check(f"A test file is not Python source: {error}")

    case_ids: dict[str, list[str]] = {}
    for test_id in run.outcomes:
        case_ids.setdefault(_PARAMETERS.sub("", test_id), []).append(test_id)
    faults = [SuiteFault(SuiteFaultKind.UnreadTest, test_id, "") for test_id in case_ids if test_id not in claims]
    for test_id, claim in claims.items():
        seen = [run.outcomes[case] for case in case_ids.get(test_id, [])]
        passes = bool(seen) and all(outcome is TestOutcome.Passed for outcome in seen)
        if not seen:
            faults.append(SuiteFault(SuiteFaultKind.NotCollected, test_id, ""))
        elif TestOutcome.Skipped in seen:
            faults.append(SuiteFault(SuiteFaultKind.NeverRunsHere, test_id, ""))
        elif claim.role is Role.NewBehaviour and passes:
            faults.append(SuiteFault(SuiteFaultKind.PassesBeforeChange, test_id, ""))
        elif claim.role is Role.Guard and not passes:
            detail = ", ".join(sorted({outcome.value for outcome in seen}))
            faults.append(SuiteFault(SuiteFaultKind.GuardDoesNotPass, test_id, detail))
    if shape_only:
        errors = [error for entry in shape_only for error in shape.errors_at(entry, shape.DifferenceKind.Missing)]
        failures = {
            _base_failure(case_ids[test_id], run, errors)
            for test_id, claim in claims.items() if claim.role is Role.NewBehaviour and test_id in case_ids
        }
        if BaseFailure.OnlyAtANewName in failures and BaseFailure.ForBehaviour not in failures:
            names = ", ".join(sorted(entry.name for entry in shape_only))
            faults.append(SuiteFault(SuiteFaultKind.FailsOnlyAtNewNames, "", names))
    return _checked(faults)


def _steadiness(results: Sequence[RunResult]) -> CheckResult:
    stopped = [
        f"Run {number} of {len(results)} was {result.state}.\n{result.detail}"
        for number, result in enumerate(results, start=1)
        if result.state is not RunState.Completed
    ]
    if stopped:
        return _could_not_check("\n".join(stopped))
    test_ids = {test_id for result in results for test_id in result.outcomes}
    faults = []
    for test_id in test_ids:
        seen = {str(result.outcomes.get(test_id, NOT_REPORTED)) for result in results}
        if len(seen) > 1:
            faults.append(SuiteFault(SuiteFaultKind.Unsteady, test_id, ", ".join(sorted(seen))))
    return _checked(faults)


def _dotted_of_path(path: str) -> str:
    parts = PurePosixPath(path).with_suffix("").parts
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _prefixes(dotted: str) -> Iterator[str]:
    parts = dotted.split(".")
    return (".".join(parts[:end]) for end in range(1, len(parts) + 1))


def _is_named(name: str, text: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text) is not None


def _resolves(level: int, package: Sequence[str], module: str | None) -> bool:
    """Whether a relative import stays inside the top level, as Python requires."""
    return level - 1 < len(package) or (level - 1 == len(package) and bool(module))


def _absolute(level: int, package: Sequence[str], module: str | None) -> str:
    if level == 0:
        return module or ""
    return ".".join([*package[: len(package) - (level - 1)], *([module] if module else [])])


class ModuleForm(StrEnum):
    """How a dotted name is found under a root of the base workspace, in the order Python's finder prefers.

    Package: a folder with `__init__.py`. File: a file `name.py`. Folder: a folder without `__init__.py` that holds a
    Python file somewhere under it. Missing: none of these.
    """

    Package = "Package"
    File = "File"
    Folder = "Folder"
    Missing = "Missing"


class _BaseWorkspace:
    """The modules of the base workspace and the names each binds, read from their sources and never run.

    `roots` are the folders the modules are imported from, in the order they are searched; a module is that of the
    first root that has it. A file or folder that resolves, through a link, outside `workspace` is not of it.
    """

    def __init__(self, workspace: Path, roots: Sequence[Path]):
        self.workspace = workspace
        self.roots = roots
        self.bound: dict[str, frozenset[str]] = {}

    def form(self, dotted: str) -> ModuleForm:
        return self._found(dotted)[1]

    def _found(self, dotted: str) -> tuple[Path | None, ModuleForm]:
        parts = dotted.split(".")
        if not all(part.isidentifier() for part in parts):
            return None, ModuleForm.Missing
        for root in self.roots:
            folder = root.joinpath(*parts)
            if self._holds(folder / "__init__.py") and (folder / "__init__.py").is_file():
                return root, ModuleForm.Package
            if self._holds(folder.with_name(parts[-1] + ".py")) and folder.with_name(parts[-1] + ".py").is_file():
                return root, ModuleForm.File
            if self._holds(folder) and folder.is_dir() and _holds_python(folder):
                return root, ModuleForm.Folder
        return None, ModuleForm.Missing

    def _holds(self, path: Path) -> bool:
        return path.resolve().is_relative_to(self.workspace)

    def binds(self, dotted: str) -> frozenset[str]:
        if dotted in self.bound:
            return self.bound[dotted]
        # A star import that leads back here binds what was found before it, and does not recurse for ever.
        self.bound[dotted] = frozenset()
        parts = dotted.split(".")
        root, form = self._found(dotted)
        names: set[str] = set()
        if root is not None and form in (ModuleForm.Package, ModuleForm.Folder):
            names.update(_submodules(root.joinpath(*parts), self._holds))
        if root is not None and form in (ModuleForm.Package, ModuleForm.File):
            source = (
                root.joinpath(*parts, "__init__.py")
                if form is ModuleForm.Package
                else root.joinpath(*parts[:-1], parts[-1] + ".py")
            )
            package = parts if form is ModuleForm.Package else parts[:-1]
            try:
                tree = ast.parse(source.read_bytes(), filename=str(source))
            except (SyntaxError, ValueError, OSError):
                tree = ast.Module(body=[], type_ignores=[])
            names.update(self._top_level_names(tree.body, package))
        self.bound[dotted] = frozenset(names)
        return self.bound[dotted]

    def _top_level_names(self, body: Sequence[ast.stmt], package: Sequence[str]) -> Iterator[str]:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                yield node.name
            elif isinstance(node, ast.TypeAlias):
                yield from _target_names(node.name)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    yield from _target_names(target)
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
                yield from _target_names(node.target)
            elif isinstance(node, ast.Import):
                yield from (alias.asname or alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name != "*":
                        yield alias.asname or alias.name
                    elif _resolves(node.level, package, node.module):
                        yield from self.binds(_absolute(node.level, package, node.module))
            if isinstance(node, (ast.For, ast.AsyncFor)):
                yield from _target_names(node.target)
            if isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    if item.optional_vars is not None:
                        yield from _target_names(item.optional_vars)
            # Statements in a block at the top level, such as under `if` or `try`, bind names of the module too.
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                for field in ("body", "orelse", "finalbody"):
                    yield from self._top_level_names(getattr(node, field, []), package)
                for handler in getattr(node, "handlers", []):
                    yield from self._top_level_names(handler.body, package)
                for case in getattr(node, "cases", []):
                    yield from self._top_level_names(case.body, package)


def _target_names(target: ast.expr) -> Iterator[str]:
    if isinstance(target, ast.Name):
        yield target.id
    elif isinstance(target, (ast.Tuple, ast.List)):
        for element in target.elts:
            yield from _target_names(element)
    elif isinstance(target, ast.Starred):
        yield from _target_names(target.value)


def _reaches_a_loader(dotted: str) -> bool:
    return any(part in _LOADER_MODULES for part in dotted.split("."))


@dataclass(frozen=True)
class _Exports:
    """The names one file of the suite binds to a module of the base workspace, and those it binds to a module of the
    suite, each to the module's dotted name. Another file of the suite that imports such a name from it reaches that
    module."""

    modules: Mapping[str, str]
    suites: Mapping[str, str]


_NO_EXPORTS = _Exports({}, {})


def _alias_names(node: ast.AST | None) -> tuple[str, ...]:
    """The names a plain alias binds, `a = b = value`, `a: T = value` or `(a := value)`, or none for any other node."""
    if isinstance(node, ast.Assign) and all(isinstance(target, ast.Name) for target in node.targets):
        return tuple(target.id for target in node.targets)
    if isinstance(node, ast.AnnAssign | ast.NamedExpr) and node.value is not None and isinstance(node.target, ast.Name):
        return (node.target.id,)
    return ()


def _is_read_on(node: ast.expr, parent: ast.AST | None) -> bool:
    return isinstance(parent, ast.Attribute) and parent.value is node


def _root_read(workspace: Path, name: str) -> Path | None:
    """The folder an import root names, when it is read: the top of the resolved `workspace`, or a folder inside it,
    after links and `..` are resolved, that holds a package directly under it."""
    root = (workspace / name).resolve()
    if root == workspace:
        return root
    if not root.is_relative_to(workspace) or not root.is_dir():
        return None
    try:
        children = list(root.iterdir())
    except OSError:
        return None
    return root if any((child / "__init__.py").is_file() for child in children) else None


def _holds_python(folder: Path) -> bool:
    return any(name.endswith(".py") for _, _, names in os.walk(folder) for name in names)


def _submodules(folder: Path, holds: Callable[[Path], bool]) -> Iterator[str]:
    # A folder its user cannot list binds no submodule, so an import of one is UnknownName and is named.
    try:
        entries = list(folder.iterdir())
    except OSError:
        return
    for entry in entries:
        if not holds(entry):
            continue
        if entry.is_file() and entry.suffix == ".py" and entry.stem != "__init__" and entry.stem.isidentifier():
            yield entry.stem
        elif entry.is_dir() and entry.name.isidentifier() and _holds_python(entry):
            yield entry.name


def _declared_libraries(workspace: Path, roots: Sequence[Path]) -> frozenset[str]:
    """The distributions the base workspace declares it depends on, each by its name lowered with every run of `-`,
    `_` and `.` made one `_`, which is the import name of most libraries, but a name the workspace has a module of.
    Read, never run: the top `pyproject.toml` and `setup.cfg`, every `*requirements*.txt` of the top folder and of
    the folder of each top-level package under `roots` (as conan keeps `conans/requirements.txt`), and every `.txt`
    of a top folder named `requirements`. A file that is not inside the workspace after links are resolved, or does
    not read or parse, declares nothing."""
    packages = [child for root in roots for child in _children(root) if (child / "__init__.py").is_file()]
    files = [
        path for folder in (workspace, *packages) for path in _children(folder)
        if path.name.endswith(".txt") and "requirements" in path.name
    ]
    files += [path for path in _children(workspace / "requirements") if path.suffix == ".txt"]
    requirements = [
        *_pyproject_requirements(_text_inside(workspace, workspace / "pyproject.toml")),
        *_setup_cfg_requirements(_text_inside(workspace, workspace / "setup.cfg")),
        *(line for path in files for line in _text_inside(workspace, path).splitlines()),
    ]
    # A line that starts with `-` is an option of pip, such as `-r other.txt` or `-e .[all]`, not a requirement.
    declared = {
        re.sub(r"[-_.]+", "_", match.group(1)).lower()
        for requirement in requirements
        if not requirement.lstrip().startswith("-") and (match := _REQUIREMENT_NAME.match(requirement.split("#")[0]))
    }
    return frozenset(declared - _module_names_anywhere(workspace))


def _children(folder: Path) -> list[Path]:
    try:
        return list(folder.iterdir())
    except OSError:
        return []


def _module_names_anywhere(workspace: Path) -> set[str]:
    """The names, lowered, of every Python file and of every folder that holds one, anywhere in the workspace outside
    a hidden folder, that is not inside a package (a folder with `__init__.py`): a declared name among them may be a
    module of the repo under a folder that is not an import root, so it is not taken to be a library. A module inside
    a package, such as moto's many `responses.py`, is imported only under its package's name."""
    packages: set[Path] = set()
    with_python: dict[Path, list[str]] = {}
    for folder, folders, files in os.walk(workspace):
        folders[:] = [name for name in folders if not name.startswith(".")]
        here = Path(folder).relative_to(workspace)
        if "__init__.py" in files:
            packages.add(here)
        stems = [name[: -len(".py")] for name in files if name.endswith(".py")]
        if stems:
            with_python[here] = stems
    names: set[str] = set()
    for here, stems in with_python.items():
        if here not in packages:
            names.update(stem.lower() for stem in stems)
        names.update(
            folder.name.lower() for folder in (here, *here.parents) if folder.parts and folder.parent not in packages
        )
    return names


def _text_inside(workspace: Path, path: Path) -> str:
    try:
        if not path.resolve().is_relative_to(workspace) or not path.is_file():
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _pyproject_requirements(text: str) -> list[str]:
    """The requirements of `[project]`'s dependencies and optional dependencies, of `[dependency-groups]`, and the
    names of Poetry's dependency tables, but `python`."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return []
    project = _table(data.get("project"))
    poetry = _table(_table(data.get("tool")).get("poetry"))
    lists = [
        project.get("dependencies"),
        *_table(project.get("optional-dependencies")).values(),
        *_table(data.get("dependency-groups")).values(),
    ]
    poetry_tables = [
        poetry.get("dependencies"), poetry.get("dev-dependencies"),
        *(_table(group).get("dependencies") for group in _table(poetry.get("group")).values()),
    ]
    return [
        *(entry for value in lists if isinstance(value, list) for entry in value if isinstance(entry, str)),
        *(name for table in poetry_tables for name in _table(table) if name != "python"),
    ]


def _table(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _setup_cfg_requirements(text: str) -> list[str]:
    """The requirements of `install_requires` and `tests_require` under `[options]`, and of every extra under
    `[options.extras_require]`."""
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string(text)
    except configparser.Error:
        return []
    values = [parser.get("options", key, fallback="") for key in ("install_requires", "tests_require")]
    if parser.has_section("options.extras_require"):
        values += [value for _, value in parser.items("options.extras_require")]
    return [line for value in values for line in value.splitlines()]


class _NameUses:
    """Reads the names of the repo a test file uses, with the base workspace, the text that may name a name, and the
    modules that are the suite's own."""

    def __init__(
        self, base: _BaseWorkspace, named_text: str, suite_modules: frozenset[str], libraries: frozenset[str],
        import_roots: Sequence[str],
    ):
        self.base = base
        self.named_text = named_text
        self.suite_modules = suite_modules
        self.libraries = libraries
        # The modules the change would add (`is_new_module`) that a file of the suite reaches as a module, gathered
        # over every read, so a module one file imports is one in every file; their names are checked too.
        self.new_modules: set[str] = set()
        self.root_prefixes = {
            "" if PurePosixPath(root) == PurePosixPath(".") else f"{PurePosixPath(root).as_posix()}/"
            for root in import_roots
        }

    def is_repo_module(self, dotted: str) -> bool:
        """Whether the names of `dotted` are the repo's: its top level is under a root of the base workspace, or is in
        no place the tests can import it from before the change, so the change would have to add it."""
        top = dotted.split(".")[0]
        if top in sys.stdlib_module_names or top in ("__future__", "pytest", "_pytest") or dotted in self.suite_modules:
            return False
        return self.base.form(top) is not ModuleForm.Missing or top.lower() not in self.libraries

    def is_named_module(self, dotted: str) -> bool:
        """Whether the ticket or an answer names the module `dotted` by its whole dotted name, which is not the end of
        a longer dotted name or of a path, or by a path of it under an import root (`is_named_by_path`). Its last part
        alone never names it: "a", "models" or "client" in a ticket would otherwise name every module ending so."""
        whole = re.search(rf"(?<![\w./]){re.escape(dotted)}(?!\w)", self.named_text) is not None
        return whole or self.is_named_by_path(dotted)

    def is_named_by_path(self, dotted: str) -> bool:
        """Whether the ticket or an answer writes a path of the module `dotted` under an import root, from its start:
        `a/b.py`, or a path inside the folder `a/b/` such as `a/b/__init__.py`, for `a.b`."""
        path = dotted.replace(".", "/")
        return any(
            re.search(rf"(?<![\w./-]){re.escape(prefix + path)}(?:\.py(?!\w)|/)", self.named_text) is not None
            for prefix in self.root_prefixes
        )

    def is_new_module(self, dotted: str) -> bool:
        """Whether `dotted` is a module of the repo that the base workspace lacks and the ticket or an answer names, so
        the change would add it. It binds no name yet, so every name a test takes from it must be named."""
        return (
            self.is_repo_module(dotted)
            and self.base.form(dotted) is ModuleForm.Missing
            and self.is_named_module(dotted)
        )

    def read(
        self, path: str, tree: ast.Module, exports: Mapping[str, "_Exports"],
    ) -> tuple[list[SuiteFault], "_Exports"]:
        """The faults of one test file, and the names it binds to modules, given what each file of the suite binds,
        by its dotted name."""
        found: list[SuiteFault] = []

        def fault(kind: SuiteFaultKind, detail: str) -> None:
            found.append(SuiteFault(kind, path, detail))

        package = PurePosixPath(path).parts[:-1]
        # Each name bound to a module of the base workspace, and each bound to a module of the suite, by dotted name.
        modules: dict[str, str] = {}
        suites: dict[str, str] = {}

        def is_module(dotted: str) -> bool:
            return self.base.form(dotted) is not ModuleForm.Missing or dotted in self.new_modules

        def imports_as_a_module(dotted: str) -> None:
            self.new_modules.update(prefix for prefix in _prefixes(dotted) if self.is_new_module(prefix))

        def bind(table: dict[str, str], name: str, module: str, node: ast.AST) -> bool:
            """Bind `name` to `module` and return whether that is new; a name bound to two modules is CannotFollow."""
            other = suites if table is modules else modules
            if name in other or table.get(name, module) != module:
                fault(SuiteFaultKind.CannotFollow, ast.unparse(node))
                return False
            new = name not in table
            table[name] = module
            return new

        def exported(module: str) -> _Exports:
            return exports.get(module, _NO_EXPORTS)

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if _reaches_a_loader(alias.name):
                        fault(SuiteFaultKind.CannotFollow, ast.unparse(node))
                        continue
                    imports_as_a_module(alias.name)
                    if self.is_repo_module(alias.name) and not is_module(alias.name):
                        fault(SuiteFaultKind.UnknownModule, alias.name)
                    # `import a.b` binds `a`, and `import a.b as c` binds `c` to `a.b`.
                    bound, module = (alias.asname, alias.name) if alias.asname else (alias.name.split(".")[0],) * 2
                    if module in self.suite_modules:
                        bind(suites, bound, module, node)
                    elif self.is_repo_module(module) and is_module(module):
                        bind(modules, bound, module, node)
            elif isinstance(node, ast.ImportFrom):
                if not _resolves(node.level, package, node.module):
                    fault(SuiteFaultKind.CannotFollow, ast.unparse(node))
                    continue
                module = _absolute(node.level, package, node.module)
                imported = {alias.name for alias in node.names}
                if any(_reaches_a_loader(f"{module}.{name}") for name in imported) or (
                    module == "sys" and "modules" in imported
                ):
                    fault(SuiteFaultKind.CannotFollow, ast.unparse(node))
                if module in self.suite_modules:
                    for alias in node.names:
                        if alias.name == "*":
                            for name, target in exported(module).modules.items():
                                bind(modules, name, target, node)
                            for name, target in exported(module).suites.items():
                                bind(suites, name, target, node)
                            continue
                        name, submodule = alias.asname or alias.name, f"{module}.{alias.name}"
                        if submodule in self.suite_modules:
                            bind(suites, name, submodule, node)
                        elif alias.name in exported(module).modules:
                            bind(modules, name, exported(module).modules[alias.name], node)
                        elif alias.name in exported(module).suites:
                            bind(suites, name, exported(module).suites[alias.name], node)
                    continue
                if not self.is_repo_module(module):
                    continue
                if "*" in imported:
                    fault(SuiteFaultKind.CannotFollow, ast.unparse(node))
                imports_as_a_module(module)
                if not is_module(module):
                    fault(SuiteFaultKind.UnknownModule, module)
                    continue
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    name, submodule = alias.asname or alias.name, f"{module}.{alias.name}"
                    # A name the ticket writes as `a.b` may be a function of `a`, so only a path makes it a module.
                    if (
                        alias.name not in self.base.binds(module)
                        and self.is_new_module(submodule)
                        and self.is_named_by_path(submodule)
                    ):
                        self.new_modules.add(submodule)
                    if submodule in self.suite_modules:
                        bind(suites, name, submodule, node)
                    elif is_module(submodule):
                        bind(modules, name, submodule, node)
                    elif not self.binds(module, alias.name):
                        fault(SuiteFaultKind.UnknownName, submodule)

        imported_paths = testwriter.imported_names(tree)

        def builtin(node: ast.expr) -> str:
            """The builtin an expression names, or the empty text."""
            if isinstance(node, ast.Name) and node.id not in imported_paths:
                return node.id
            called = testwriter.called_path(node, imported_paths) or ""
            return called.removeprefix("builtins.") if called.startswith("builtins.") else ""

        def literal_getattr(node: ast.expr) -> tuple[ast.expr, str] | None:
            """The object and the name of `getattr(object, "name")`, a read of an attribute by another spelling."""
            if (
                isinstance(node, ast.Call)
                and builtin(node.func) == "getattr"
                and len(node.args) in (2, 3)
                and not node.keywords
                and not any(isinstance(argument, ast.Starred) for argument in node.args)
                and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[1].value, str)
            ):
                return node.args[0], node.args[1].value
            return None

        def read_of(node: ast.expr) -> tuple[ast.expr, str] | None:
            if isinstance(node, ast.Attribute):
                return node.value, node.attr
            return literal_getattr(node)

        def module_of(node: ast.expr) -> str:
            """The dotted name of the module of the base workspace an expression stands for, or the empty text."""
            if isinstance(node, ast.Name):
                return modules.get(node.id, "")
            if isinstance(node, ast.NamedExpr):
                return module_of(node.value)
            if read := read_of(node):
                value, name = read
                if outer := module_of(value):
                    submodule = f"{outer}.{name}"
                    return submodule if is_module(submodule) else ""
                if suite := suite_of(value):
                    return exported(suite).modules.get(name, "")
            return ""

        def suite_of(node: ast.expr) -> str:
            """The dotted name of the module of the suite an expression stands for, or the empty text."""
            if isinstance(node, ast.Name):
                return suites.get(node.id, "")
            if isinstance(node, ast.NamedExpr):
                return suite_of(node.value)
            if read := read_of(node):
                value, name = read
                outer = suite_of(value) or module_of(value)
                if outer and f"{outer}.{name}" in self.suite_modules:
                    return f"{outer}.{name}"
                if suite := suite_of(value):
                    return exported(suite).suites.get(name, "")
            return ""

        def check_attribute(module: str, name: str) -> None:
            if not self.binds(module, name):
                fault(SuiteFaultKind.UnknownName, f"{module}.{name}")

        def check_text(text: str) -> None:
            """Read a text that is a whole dotted name, `a.b.c` or `a.b:c`, as the libraries that resolve such names
            read it: a read of the name after the last module of the base workspace it passes through."""
            if not _DOTTED_TEXT.fullmatch(text) or not ("." in text or ":" in text):
                return
            head, *rest = re.split(r"[.:]", text)
            if not self.is_repo_module(head) or not is_module(head):
                return
            module = head
            for name in rest:
                if not is_module(f"{module}.{name}"):
                    check_attribute(module, name)
                    return
                module = f"{module}.{name}"

        parents = {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}

        def alias_names(node: ast.AST | None) -> tuple[str, ...]:
            """The names a plain alias binds. A name a class body binds is read as an attribute of the class, so an
            assignment there is no alias."""
            return () if isinstance(parents.get(id(node)), ast.ClassDef) else _alias_names(node)

        # A plain assignment of a module to a name binds that name to the module, as an import does.
        aliased = True
        while aliased:
            aliased = False
            for node in ast.walk(tree):
                names = alias_names(node)
                if not names:
                    continue
                module, suite = module_of(node.value), suite_of(node.value)
                for name in names:
                    if module:
                        aliased = bind(modules, name, module, node) or aliased
                    elif suite:
                        aliased = bind(suites, name, suite, node) or aliased

        def is_followed(node: ast.expr) -> bool:
            """Whether a module used as `node` reaches only a place the check reads: an attribute read on it, the
            first argument of a getattr-like builtin, or the value of a plain alias."""
            parent = parents.get(id(node))
            if isinstance(parent, ast.Attribute):
                return _is_read_on(node, parent)
            if isinstance(parent, ast.Call):
                return bool(parent.args) and parent.args[0] is node and builtin(parent.func) in _ATTRIBUTE_BUILTINS
            return bool(alias_names(parent)) and parent.value is node

        called_functions = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            called_functions.add(id(node.func))
            name = builtin(node.func)
            if name in _UNFOLLOWABLE_CALLS or testwriter.called_path(node.func, imported_paths) in _UNFOLLOWABLE_PATHS:
                fault(SuiteFaultKind.CannotFollow, ast.unparse(node))
            elif name in _ATTRIBUTE_BUILTINS:
                literal = (
                    len(node.args) >= 2
                    and not any(isinstance(argument, ast.Starred) for argument in node.args[:2])
                    and isinstance(node.args[1], ast.Constant)
                    and isinstance(node.args[1].value, str)
                )
                if not literal or node.args[1].value in _LOADER_MODULES:
                    fault(SuiteFaultKind.CannotFollow, ast.unparse(node))
                elif name == "getattr" and (module := module_of(node.args[0])):
                    check_attribute(module, node.args[1].value)

        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                check_text(node.value)
            if isinstance(node, ast.Attribute):
                if node.attr in _UNFOLLOWABLE_ATTRIBUTES or node.attr in _LOADER_MODULES or (
                    node.attr == "modules" and testwriter.called_path(node.value, imported_paths) == "sys"
                ):
                    fault(SuiteFaultKind.CannotFollow, ast.unparse(node))
                elif isinstance(node.ctx, ast.Load) and (module := module_of(node.value)):
                    check_attribute(module, node.attr)
            # A builtin of the lists above that is passed around rather than called is as hard to follow.
            if (
                isinstance(node, ast.Name | ast.Attribute)
                and isinstance(node.ctx, ast.Load)
                and id(node) not in called_functions
                and builtin(node) in _UNFOLLOWABLE_CALLS | _ATTRIBUTE_BUILTINS
            ):
                fault(SuiteFaultKind.CannotFollow, ast.unparse(node))
            # A module, of the repo or of the suite, that reaches anything other than an attribute read, a getattr-like
            # call or a plain alias, such as an argument, a container or an attribute of another object, is read where
            # this check cannot follow.
            is_value = isinstance(node, ast.NamedExpr | ast.Call) or (
                isinstance(node, ast.Name | ast.Attribute) and isinstance(node.ctx, ast.Load)
            )
            if is_value and (module_of(node) or suite_of(node)) and not is_followed(node):
                fault(SuiteFaultKind.CannotFollow, ast.unparse(node))
            # The builtins reached as a namespace give `__import__` and the rest by a key the check cannot read.
            if (isinstance(node, ast.Name) and node.id == "__builtins__") or (
                isinstance(node, ast.Name | ast.Attribute)
                and testwriter.called_path(node, imported_paths) == "builtins"
                and not _is_read_on(node, parents.get(id(node)))
            ):
                fault(SuiteFaultKind.CannotFollow, ast.unparse(node))
        return found, _Exports(modules, suites)

    def binds(self, module: str, name: str) -> bool:
        return (
            name in self.base.binds(module)
            or name in _MODULE_ATTRIBUTES
            or f"{module}.{name}" in self.suite_modules
            or _is_named(name, self.named_text)
        )
