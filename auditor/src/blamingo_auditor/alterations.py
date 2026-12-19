"""Deliberate edits to the code a change adds, and whether the sealed tests notice each one.

After a change passes its sealed tests, the auditor makes copies of the changed workspace, each with exactly one small
edit to code the change added, and runs the sealed tests on each copy.
An edit after which every sealed test still passes is one the audit does not notice: no sealed test depends on that
code.
The result is decided by the runner that judges the sealed tests, never reported by the process that runs the change's
code.

What is edited:
- Every Python file (`.py`) of the changed workspace, outside any folder named `.git`, compared with the file of the
  same path in the base workspace; a file the base workspace lacks is all added.
- A line of the changed file is added when it is not in a matching block of
  `difflib.SequenceMatcher(None, base_lines, changed_lines, autojunk=False).get_matching_blocks()`, the lines being
  those of `str.splitlines()`.
- A simple statement with at least one added line, from its first line to its last, is edited by taking it out.
  When it is the only statement of its block it is replaced by `pass`, so the copy still parses.
- An edit whose copy Python refuses to compile (taking out the only binding of a name an inner function declares
  `nonlocal`, for one) is named in the report as NotValidPython and never run: a sealed test that fails on such a copy
  fails because the module cannot load, not because it depends on the code taken out.
- A condition with at least one added line is edited by negating it, `not (<condition>)`: the test of `if`, `elif`
  and `while`, the test of a conditional expression, and the test of `assert`.
  A simple statement that holds a condition (an `assert`, or a statement with a conditional expression) gives both
  edits, the one taking it out and the one negating its condition.
  An `if`, `elif` or `while` gives the negation only, and each statement of its body is edited on its own.
- Not edited: a docstring, `pass`, a comment, the `def` and `class` lines themselves (their decorators, signatures
  and bases), and a compound statement as a whole (an `if`, `for`, `while`, `with`, `try`, `def` or `class` is
  never taken out).
- Not edited: a file whose path is one of the sealed suite's files, and a file the change adds or changes whose name
  pytest collects as a test file (`test_*.py` or `*_test.py`); the latter are named in the report as left out. The
  repo's own tests are never run by the judge, so an edit of one could only ever be Unnoticed (issue #467).
- Not edited, and named in the report as not edited: every other file the change adds or changes that is not a Python
  file (`.py`), since Python can load code from one (a compiled `.pyc`, an extension module, a zip archive on the
  path, a text the code reads and runs), and the auditor edits Python source only.

How the edits run (issue #467):
- When the runner tells which files of the workspace the sealed run on the unedited change opened (the split runner
  does, from the host's inotify), an edit of a file no process of that run opened is NotReached and is not run: the
  run never read that file, so editing it cannot change an outcome. When the runner cannot tell, every edit runs.
- The limit on the number of edits takes the first edits in the report's order of those that may run.
- Each edit's run stops at its first sealed test that is Failed or Errored (`runner.StopAt.FirstFailure`), since that
  test already makes the edit Noticed (issue #601). An edit caught so is Noticed even where a later test would have
  run past its time limit or the budget. The sealed run on the unedited change always runs every test.
- Up to `workers` edits run at once, never more than the machine's processors, each on its own copy, with its own
  runs of the sealed tests. With `edit_timeout_s` an edit whose run meets that limit is TimedOut, never Noticed.
  Under a split runner whose judge shares the host (`split_runner.JudgeSide.SharedHost`) they run one at a time, since
  two runs at once could meet at a fixed path or port there and so make an edit Noticed (issue #570).
- Every copy leaves out `__pycache__` folders and `*.pyc` files (`runner.copy_without_compiled`), so the code run is
  the source, and the source is what is opened.
- No edit starts once the deadline has passed, and an edit still running then is stopped and is NotRun, so the time
  budget never makes an edit Noticed.

Known limit, not solved here: a change that reads its own source can tell an edited copy apart, and so can make every
edit Noticed.
"""

import ast
import difflib
import os
import posixpath
import re
import tempfile
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path, PurePosixPath

from blamingo_auditor.runner import Runner, StopAt, available_processors, copy_without_compiled, no_progress
from blamingo_auditor.split_runner import JudgeSide, SplitRunner
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import VerdictState, decide, decide_run
from blamingo_auditor.workspacefiles import FileOutsideWorkspace, read_inside

DEFAULT_MAX_EDITS = 200
PROGRESS_EVERY = 20
# The line breaks Python counts lines by. `str.splitlines` also splits at characters such as U+2028, which may stand
# inside a string literal, and would then number lines differently from the parser.
LINE_BREAK = re.compile(r"\r\n|\r|\n")


class EditKind(StrEnum):
    """Removed: a simple statement taken out. Negated: a condition negated."""

    Removed = "Removed"
    Negated = "Negated"


class EditState(StrEnum):
    """Noticed: a sealed test that passed on the unedited change does not pass on the copy, or the run on the copy
    timed out or could not run.
    Unnoticed: every sealed test still passes on the copy.
    NotRun: the limit on the number of edits was reached before this one, or the time budget of the edits ended before
    its run did.
    NotValidPython: Python refuses to compile the edited file, so the edit was not run and does not count towards the
    limit.
    NotReached: no process of the sealed run on the unedited change opened the edited file, so the edit cannot change
    an outcome and was not run. It is neither Noticed nor Unnoticed, and does not count towards the limit.
    TimedOut: the run on the copy was stopped by `EditsBudget.edit_timeout_s`, a limit the machine's load alone can
    meet, so it is neither Noticed nor Unnoticed. Without that limit a run that times out is Noticed, as before."""

    Noticed = "Noticed"
    Unnoticed = "Unnoticed"
    NotRun = "NotRun"
    NotValidPython = "NotValidPython"
    NotReached = "NotReached"
    TimedOut = "TimedOut"


class ScopeKind(StrEnum):
    """What an edit is inside: the innermost function or class, or the module's top level."""

    Function = "Function"
    Class = "Class"
    Module = "Module"


class EditsState(StrEnum):
    """The state of the edits of one change.

    Ran: the verdict on the unedited workspace was Passed and the edits ran, each with its own state; those past the
    limit on the number of edits are NotRun.
    TimeBudgetReached: as Ran, but the time budget of the edits ended before every edit up to the limit had run, so
    the edits not run to their end are NotRun too. The verdict stands.
    NothingToEdit: the verdict was Passed and the change adds nothing that is edited.
    NotRunVerdictNotPassed: the verdict on the unedited workspace was not Passed, so no edit ran.
    NotRunNoBaseWorkspace: no base workspace was given, so no edit could be found. Only the command line gives it.
    NotRunIssuedBeforeThisCheck: a certificate issued without a record of the edits, as version 0.2 issued it. Only
    `certificate.from_json` gives it.
    """

    Ran = "Ran"
    TimeBudgetReached = "TimeBudgetReached"
    NothingToEdit = "NothingToEdit"
    NotRunVerdictNotPassed = "NotRunVerdictNotPassed"
    NotRunNoBaseWorkspace = "NotRunNoBaseWorkspace"
    NotRunIssuedBeforeThisCheck = "NotRunIssuedBeforeThisCheck"


@dataclass(frozen=True)
class Edit:
    """One edit and how it ended.

    `path` is the file's path relative to the workspace, with `/` between its parts.
    `scope` is the qualified name of the innermost function or class the edited code is in, as `__qualname__` would
    give it without `<locals>` (such as `Account.deposit`), or the module's dotted name when `scope_kind` is Module
    (`shop/ledger.py` is `shop.ledger`, and `shop/__init__.py` is `shop`). A method is a Function.
    `first_line` and `last_line` count from 1 and are those of the statement taken out or the condition negated.
    """

    path: str
    scope_kind: ScopeKind
    scope: str
    first_line: int
    last_line: int
    kind: EditKind
    state: EditState


@dataclass(frozen=True)
class EditsReport:
    """The edits of one change.

    `verdict` is the verdict of the sealed suite on the unedited changed workspace.
    `edits` holds every edit found, by path, then first line, then the column the edited code starts at, then kind
    in the order of EditKind's members. It is empty unless the state is Ran or TimeBudgetReached.
    `left_out` holds the paths of the test files the change adds or changes that were not edited, sorted.
    `not_edited` holds, sorted, the paths where the change added or changed something no edit could be made in: a
    file that is not a Python file (`.py`), a Python file that is not UTF-8 or not valid Python, a file that cannot be
    read, a file whose path in either workspace resolves outside that workspace, which is not read
    (`workspacefiles.read_inside`), and a symbolic link that the base workspace does not have as the same link, since
    an edit written through a link would land outside the copy.
    Like `left_out`, it is empty unless the verdict was Passed.
    """

    state: EditsState
    verdict: VerdictState
    edits: tuple[Edit, ...]
    left_out: tuple[str, ...]
    not_edited: tuple[str, ...] = ()


@dataclass(frozen=True)
class EditsBudget:
    """How far the edits may go.

    `max_edits`: only the first this many edits, in the report's order, may run; the edits past it are NotRun.
    `deadline`: a time of `clock` after which no edit starts; an edit still running then is stopped and is NotRun,
    and the state is TimeBudgetReached. None for no deadline.
    `workers`: how many edits run at once, at least 1; never more than the processors this process may use
    (`available_processors`), so that edits run at once do not slow each other past their limit, and 1 under a split
    runner whose judge shares the host (`split_runner.JudgeSide.SharedHost`).
    `clock`: seconds that only go forward, `time.monotonic` unless a test gives its own.
    `edit_timeout_s`: when given, each edit's run is stopped after this many seconds instead of `timeout_s`, and a run
    so stopped is TimedOut, not Noticed: a limit shorter than the judge's own can be met by the machine's load alone.
    """

    max_edits: int = DEFAULT_MAX_EDITS
    deadline: float | None = None
    workers: int = 1
    clock: Callable[[], float] = time.monotonic
    edit_timeout_s: float | None = None


def run_edits(
    suite: SealedSuite, base_workspace: Path, changed_workspace: Path, runner: Runner, timeout_s: float,
    max_edits: int = DEFAULT_MAX_EDITS,
) -> EditsReport:
    """Decide the suite on the changed workspace with `verdict.decide`, and when it is Passed run every edit (see this
    module's docstring) on a copy of its own and say whether the sealed tests noticed it.

    Each edit is run with one `verdict.decide` of the suite on its copy, with `runner` and `timeout_s`.
    Only the first `max_edits` edits, in the report's order, are run, one at a time, and every later one is NotRun.
    Neither workspace given is ever written to: every copy is made in a temporary folder of its own, and removed.
    A changed workspace that is not a folder is decided as `verdict.decide` decides it, which is not Passed.
    A base workspace that is not a folder raises ValueError, since every file would then read as added.
    """
    base_workspace, changed_workspace = Path(base_workspace), Path(changed_workspace)
    if not base_workspace.is_dir():
        raise ValueError(f"the base workspace {base_workspace} is not a folder")
    verdict = decide(suite, changed_workspace, runner, timeout_s)
    return run_edits_after(suite, base_workspace, changed_workspace, runner, timeout_s, verdict.state,
                           EditsBudget(max_edits=max_edits), verdict.files_opened)


def run_edits_after(
    suite: SealedSuite, base_workspace: Path, changed_workspace: Path, runner: Runner, timeout_s: float,
    verdict: VerdictState, budget: EditsBudget = EditsBudget(), reached: frozenset[str] | None = None,
    progress: Callable[[str], None] = no_progress,
) -> EditsReport:
    """`run_edits` for a changed workspace the suite was already decided on, with `verdict` as that decision gave it,
    so a caller that needs the whole `verdict.Verdict` decides once. The edits run only when `verdict` is Passed.

    `reached` is the decision's `files_opened`: an edit of a file not in it is NotReached and not run; None runs every
    edit. Each edit's run of the sealed tests is stopped after `timeout_s`, and a run stopped so is Noticed; one
    stopped sooner because `budget.deadline` came is NotRun. Of the edits that may run, the first `budget.max_edits`
    in the report's order run, up to `budget.workers` at once.
    `progress` is given one line when the edits start, one every PROGRESS_EVERY edits and one when they end: counts
    and seconds only, never a test's name or text.
    A base workspace that is not a folder raises ValueError."""
    base_workspace, changed_workspace = Path(base_workspace), Path(changed_workspace)
    if not base_workspace.is_dir():
        raise ValueError(f"the base workspace {base_workspace} is not a folder")
    if budget.workers < 1:
        raise ValueError("the edits need at least one worker")
    if verdict is not VerdictState.Passed:
        return EditsReport(EditsState.NotRunVerdictNotPassed, verdict, (), ())
    planned, left_out, not_edited = plan_edits(suite, base_workspace, changed_workspace)
    if not planned:
        return EditsReport(EditsState.NothingToEdit, verdict, (), left_out, not_edited)
    states = [
        EditState.NotReached if reached is not None and edit.state is EditState.NotRun and edit.path not in reached
        else edit.state
        for edit, _ in planned
    ]
    runnable = [index for index, state in enumerate(states) if state is EditState.NotRun]
    to_run = runnable[:budget.max_edits]
    shared = isinstance(runner, SplitRunner) and runner.judge_side is JudgeSide.SharedHost
    workers = 1 if shared else min(budget.workers, available_processors())
    limit =timeout_s if budget.edit_timeout_s is None else budget.edit_timeout_s
    started = budget.clock()
    found = sum(state is not EditState.NotValidPython for state in states)
    progress(f"edits: {found} found, "
             + ("which files the sealed run opened is not known, " if reached is None
                else f"{states.count(EditState.NotReached)} in files the sealed run never opened, ")
             + f"{len(to_run)} to run, {workers} at a time, each stopped after {limit:.0f} s"
             + ("" if budget.deadline is None else f", none started after {budget.deadline - started:.0f} s"))
    ended_by_budget = False
    with ThreadPoolExecutor(max_workers=workers) as pool:
        running: dict[Future, int] = {}
        queue = iter(to_run)
        done = 0
        while True:
            while len(running) < workers and not ended_by_budget:
                index = next(queue, None)
                if index is None:
                    break
                left = None if budget.deadline is None else budget.deadline - budget.clock()
                if left is not None and left <= 0:
                    ended_by_budget = True
                    break
                stopped_by = EditStop.Budget if left is not None and left < limit else (
                    EditStop.OwnLimit if budget.edit_timeout_s is not None else EditStop.RunTimeout)
                edit, edited_source = planned[index]
                running[pool.submit(_edit_state, suite, changed_workspace, edit.path, edited_source, runner,
                                    limit if left is None else min(limit, left), stopped_by)] = index
            if not running:
                break
            finished, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in finished:
                state = future.result()
                states[running.pop(future)] = state
                ended_by_budget = ended_by_budget or state is EditState.NotRun
                done += 1
                if done % PROGRESS_EVERY == 0:
                    progress(f"edits: {done} of {len(to_run)} run, {budget.clock() - started:.0f} s")
    edits = tuple(replace(edit, state=state) for (edit, _), state in zip(planned, states))
    ending = EditsState.TimeBudgetReached if ended_by_budget else EditsState.Ran
    counted = [edit.state for edit in edits]
    progress(f"edits: {ending}: {counted.count(EditState.Noticed) + counted.count(EditState.Unnoticed)} run "
             f"({counted.count(EditState.Noticed)} noticed, {counted.count(EditState.Unnoticed)} unnoticed), "
             f"{counted.count(EditState.NotRun)} not run, {counted.count(EditState.NotReached)} not reached, "
             f"{counted.count(EditState.TimedOut)} timed out, in {budget.clock() - started:.0f} s")
    return EditsReport(ending, verdict, edits, left_out, not_edited)


class EditStop(StrEnum):
    """What a run of one edit that timed out was stopped by. Budget: what was left of the time budget, so the edit is
    NotRun. OwnLimit: `EditsBudget.edit_timeout_s`, so it is TimedOut. RunTimeout: the caller's `timeout_s`, as before
    issue #467, so it is Noticed."""

    Budget = "Budget"
    OwnLimit = "OwnLimit"
    RunTimeout = "RunTimeout"


EDIT_STATE_OF_A_STOP = {
    EditStop.Budget: EditState.NotRun, EditStop.OwnLimit: EditState.TimedOut, EditStop.RunTimeout: EditState.Noticed,
}


def _edit_state(
    suite: SealedSuite, changed_workspace: Path, path: str, edited_source: bytes, runner: Runner, timeout_s: float,
    stopped_by: EditStop,
) -> EditState:
    """The state of one edit run within `timeout_s`, a run that timed out taking the state of what stopped it."""
    ran = run_one_edit(suite, changed_workspace, path, edited_source, runner, timeout_s)
    if ran is VerdictState.Passed:
        return EditState.Unnoticed
    if ran is VerdictState.TimedOut:
        return EDIT_STATE_OF_A_STOP[stopped_by]
    return EditState.Noticed


def run_one_edit(
    suite: SealedSuite, changed_workspace: Path, path: str, edited_source: bytes, runner: Runner, timeout_s: float,
) -> VerdictState:
    """The verdict of the suite on a copy of the changed workspace with the edited file, from a run that stops at its
    first failing test: one failure already makes the edit Noticed (issue #601)."""
    with tempfile.TemporaryDirectory(prefix="blamingo-edit-") as scratch:
        copy = Path(scratch) / "workspace"
        try:
            copy_without_compiled(changed_workspace, copy)
        except OSError:
            # A copy that cannot be made is a run that could not run, which the contract counts as Noticed.
            return VerdictState.CouldNotRun
        (copy / path).write_bytes(edited_source)
        return decide_run(suite, runner.run(copy, suite.files, timeout_s, StopAt.FirstFailure)).state


def plan_edits(
    suite: SealedSuite, base_workspace: Path, changed_workspace: Path,
) -> tuple[list[tuple[Edit, bytes]], tuple[str, ...], tuple[str, ...]]:
    """Every edit of the change in the report's order, each with the whole edited file, then `left_out` and
    `not_edited` as EditsReport names them."""
    sealed = {posixpath.normpath(path) for path in suite.files}
    found: list[tuple[tuple, Edit, bytes]] = []
    left_out, not_edited = [], []
    for folder, folders, files in os.walk(changed_workspace):
        folders[:] = [name for name in folders if name != ".git"]
        here = Path(folder)
        for name in folders + files:
            changed = here / name
            path = changed.relative_to(changed_workspace).as_posix()
            base = base_workspace / path
            if changed.is_symlink():
                if not (base.is_symlink() and os.readlink(base) == os.readlink(changed)):
                    not_edited.append(path)
                continue
            if name in folders or path in sealed:
                continue
            try:
                content = read_inside(changed_workspace, changed)
                base_content = read_inside(base_workspace, base) if base.is_file() and not base.is_symlink() else None
            except (OSError, FileOutsideWorkspace):
                not_edited.append(path)
                continue
            if content == base_content:
                continue
            if not name.endswith(".py"):
                # Code can be loaded from a file that is not Python source, such as a compiled `.pyc`, an extension
                # module or a zip archive, and no edit is made in it.
                not_edited.append(path)
                continue
            if name.startswith("test_") or name.endswith("_test.py"):
                left_out.append(path)
                continue
            base_text = base_content.decode("utf-8", errors="replace") if base_content is not None else ""
            try:
                edits = edits_in_file(path, base_text, content.decode("utf-8"))
            # A file too deeply nested for Python's parser, or for the walk below, can still pass the sealed tests.
            except (UnicodeDecodeError, SyntaxError, ValueError, RecursionError, MemoryError):
                not_edited.append(path)
                continue
            found.extend(edits)
    found.sort(key=lambda item: item[0])
    return [(edit, source) for _, edit, source in found], tuple(sorted(left_out)), tuple(sorted(not_edited))


def edits_in_file(path: str, base_text: str, text: str) -> list[tuple[tuple, Edit, bytes]]:
    """Each edit of one file, with its sort key and the edited file, in the state NotRun, or NotValidPython when Python
    refuses to compile the edited file. A file that does not compile as it is raises SyntaxError or ValueError, and
    one too deeply nested to parse or walk RecursionError or MemoryError."""
    bom = "﻿" if text.startswith("﻿") else ""
    body = text[len(bom):]
    changed_lines = lines_of(body)
    matcher = difflib.SequenceMatcher(None, lines_of(base_text.removeprefix("﻿")), changed_lines, autojunk=False)
    kept = {start + step for _, start, size in matcher.get_matching_blocks() for step in range(size)}
    added = {number + 1 for number in range(len(changed_lines)) if number not in kept}
    if not added:
        return []
    tree = ast.parse(body)
    compile(body, path, "exec", dont_inherit=True)
    starts = [0] + [match.end() for match in LINE_BREAK.finditer(body)]

    def offset(line: int, column: int) -> int:
        end = starts[line] if line < len(starts) else len(body)
        return starts[line - 1] + len(body[starts[line - 1]:end].encode("utf-8")[:column].decode("utf-8"))

    def is_added(node: ast.AST) -> bool:
        return any(line in added for line in range(node.lineno, node.end_lineno + 1))

    module = PurePosixPath(path).with_suffix("").parts
    if len(module) > 1 and module[-1] == "__init__":
        module = module[:-1]
    found = []

    def add(node: ast.AST, kind: EditKind, scope_kind: ScopeKind, scope: str, edited: str) -> None:
        source = (bom + edited).encode("utf-8")
        try:
            ast.parse(edited)
        except SyntaxError as error:
            raise AssertionError(f"the {kind} edit at {path}:{node.lineno} does not give valid Python") from error
        try:
            compile(edited, path, "exec", dont_inherit=True)
            state = EditState.NotRun
        except SyntaxError:
            state = EditState.NotValidPython
        edit = Edit(path, scope_kind, scope, node.lineno, node.end_lineno, kind, state)
        found.append(((path, node.lineno, node.col_offset, list(EditKind).index(kind)), edit, source))

    def negate(condition: ast.expr, scope_kind: ScopeKind, scope: str) -> None:
        if is_added(condition):
            start = offset(condition.lineno, condition.col_offset)
            end = offset(condition.end_lineno, condition.end_col_offset)
            add(condition, EditKind.Negated, scope_kind, scope, f"{body[:start]}not ({body[start:end]}){body[end:]}")

    def take_out(statement: ast.stmt, alone: bool, scope_kind: ScopeKind, scope: str) -> None:
        start = offset(statement.lineno, statement.col_offset)
        end = offset(statement.end_lineno, statement.end_col_offset)
        if alone:
            edited = f"{body[:start]}pass{body[end:]}"
        else:
            # A statement followed by another on its line, after a semicolon, takes the semicolon with it.
            follower = re.match(r"[ \t]*;[ \t]*", body[end:])
            edited = body[:start] + body[end + (follower.end() if follower else 0):]
        add(statement, EditKind.Removed, scope_kind, scope, edited)

    def visit(block: list[ast.stmt], scope_kind: ScopeKind, scope: str, holds_docstring: bool) -> None:
        for index, statement in enumerate(block):
            if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = statement.name if scope_kind is ScopeKind.Module else f"{scope}.{statement.name}"
                inner_kind = ScopeKind.Class if isinstance(statement, ast.ClassDef) else ScopeKind.Function
                visit(statement.body, inner_kind, inner, True)
                continue
            blocks = [
                value for field, value in ast.iter_fields(statement)
                if isinstance(value, list) and value and isinstance(value[0], ast.stmt)
            ]
            blocks += [part.body for part in getattr(statement, "handlers", []) + getattr(statement, "cases", [])]
            if blocks:
                headers = [
                    value for field, value in ast.iter_fields(statement)
                    if field not in ("body", "orelse", "finalbody", "handlers", "cases")
                ]
                expressions = [value for header in headers for value in as_list(header) if isinstance(value, ast.AST)]
                for node in (inner for expression in expressions for inner in ast.walk(expression)):
                    if isinstance(node, ast.IfExp):
                        negate(node.test, scope_kind, scope)
                if isinstance(statement, (ast.If, ast.While)):
                    negate(statement.test, scope_kind, scope)
                for inner_block in blocks:
                    visit(inner_block, scope_kind, scope, False)
                continue
            is_docstring = (
                holds_docstring and index == 0 and isinstance(statement, ast.Expr)
                and isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str)
            )
            if isinstance(statement, ast.Pass) or is_docstring:
                continue
            if is_added(statement):
                take_out(statement, len(block) == 1, scope_kind, scope)
            for node in ast.walk(statement):
                if isinstance(node, (ast.IfExp, ast.Assert)):
                    negate(node.test, scope_kind, scope)

    visit(tree.body, ScopeKind.Module, ".".join(module), True)
    return found


def lines_of(text: str) -> list[str]:
    lines = LINE_BREAK.split(text)
    return lines[:-1] if lines[-1] == "" else lines


def as_list(value: object) -> list:
    return value if isinstance(value, list) else [value]
