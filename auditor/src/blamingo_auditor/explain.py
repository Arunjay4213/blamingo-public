"""The explain job (issue #626): shows the vault's admin, and nobody else, why a sealed verdict is what it is.

The job runs a task's sealed tests once more on a change a judge run already judged, and writes one file: the text of
every test that did not pass, its output and the verdict, encrypted as the vault's files are (`sealedvault.encrypt`)
to the admin's own X25519 public key. The private half is on the admin's machine alone, where `open_explanation`
opens the file.

What is open is the job's result, one ExplainState with the task and the head, and the size of the encrypted file,
which is the same whole number of PAD_BYTES for almost every explanation. Neither tells the verdict of this run, a
count, or anything of a test, in any ending: an error inside the job is the state ExplainBroke, and its traceback, which
may quote a test, goes into the encrypted file. `nothing_printed` keeps what any library prints out of the job's log.

The job is no way to learn about a change that the limit on attempts guards: it explains only a head that a finished
judge run of the same task gave a verdict on, and that verdict is already open.
It counts no attempt and changes nothing in the vault.
"""

import ast
import contextlib
import json
import os
import sys
import tempfile
import traceback
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from enum import StrEnum
from pathlib import Path

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey

from blamingo_auditor import jobs, sealedvault
from blamingo_auditor.runner import Runner, RunResult, TestOutcome
from blamingo_auditor.testwriter import behaviour_of
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import VerdictState, _function_id, _test_functions, decide_run

# An explanation is filled up to a whole number of these before it is encrypted, so its size does not tell how much
# there was to explain.
PAD_BYTES = 512 * 1024


class ExplainState(StrEnum):
    """How `explain_job` ended.

    Explained: the encrypted explanation is written. Nothing more is said: not whether the tests passed.
    ExplainBroke: an error inside the job. Its traceback is the encrypted file, when that could be written.
    The others ran no test and wrote no file. NoExplainKey: the vault's main holds no explain key.
    ExplainKeyUnusable: the file is not an X25519 public key that can be encrypted to.
    HeadNotJudged: no judge result of the task gives a verdict on this head.
    TaskNotStarted, TaskNotSealed, TaskCannotBeRead, SuiteCannotBeOpened, SuiteOfAnotherTask and VaultUnusable: as
    `jobs.JudgeState` names them.
    """

    Explained = "Explained"
    ExplainBroke = "ExplainBroke"
    NoExplainKey = "NoExplainKey"
    ExplainKeyUnusable = "ExplainKeyUnusable"
    HeadNotJudged = "HeadNotJudged"
    TaskNotStarted = "TaskNotStarted"
    TaskNotSealed = "TaskNotSealed"
    TaskCannotBeRead = "TaskCannotBeRead"
    SuiteCannotBeOpened = "SuiteCannotBeOpened"
    SuiteOfAnotherTask = "SuiteOfAnotherTask"
    VaultUnusable = "VaultUnusable"


class OpenState(StrEnum):
    """How `open_explanation` ended. Opened: the explanation is given. The others give why not.

    KeyHasNoPassphrase: the private key can be read with no passphrase, so any program of this machine could use it.
    KeyUnusable: the file is not an X25519 private key in PEM.
    NoTerminal: there is no terminal to ask for the passphrase on.
    PassphraseWrong: the key does not open with the passphrase typed.
    NotForThisKeyOrDamaged: the file is not one encrypted to this key.
    """

    Opened = "Opened"
    KeyHasNoPassphrase = "KeyHasNoPassphrase"
    KeyUnusable = "KeyUnusable"
    NoTerminal = "NoTerminal"
    PassphraseWrong = "PassphraseWrong"
    NotForThisKeyOrDamaged = "NotForThisKeyOrDamaged"


WHY_NOT_OPENED = {
    OpenState.KeyHasNoPassphrase:
        "This key file has no passphrase, so a coding agent on this machine could read the sealed tests with it "
        "alone. Give it one, and delete the file that has none: "
        "openssl pkey -aes-256-cbc -in THIS_KEY -out NEW_KEY",
    OpenState.KeyUnusable: "The key file does not hold an X25519 private key in PEM.",
    OpenState.NoTerminal:
        "The passphrase is typed on a terminal and read from nowhere else, and this command has none. Run it in a "
        "terminal of your own, not through a coding agent.",
    OpenState.PassphraseWrong: "The key does not open with that passphrase.",
    OpenState.NotForThisKeyOrDamaged: "The file is not an explanation encrypted to this key, or it is damaged.",
}


class NoTerminal(Exception):
    """There is no terminal to ask for a passphrase on."""


def explain_job(
    task_id: str, workspace: Path, head_commit: str, judged: Path, vault: Path, private_key: str, explain_key: Path,
    runner: Runner, timeout_s: float, explained: Path,
) -> dict:
    """Run the task's sealed suite on the change in `workspace`, write the encrypted explanation to `explained`, and
    give the open result: `state` (an ExplainState), `task` and `head_commit`, the same in every state.

    In this order, each before any test runs: the admin's public key is read from the file `explain_key`; the task's
    record is taken; a judge result `judge-*.json` in the folder `judged`, the task's open results, must give a
    verdict on `head_commit`; the suite is opened. Then the suite runs once on a private copy of the workspace, as
    `jobs.judge_job` runs it, with `runner`, whose `RunResult.reports` is each test's output where it keeps them
    (a `SplitRunner` with `keeps_reports`), stopped after `timeout_s`.
    Nothing is written in the vault folder, so no attempt is counted.
    Raises `jobs.TaskIdRefused` and nothing else.
    """
    jobs.checked_task_id(task_id)
    opened = {"task": task_id, "head_commit": head_commit}
    recipient = _admin_key(explain_key)
    if isinstance(recipient, ExplainState):
        return {"state": recipient} | opened
    try:
        state, text = _explained(task_id, workspace, head_commit, judged, vault, private_key, runner, timeout_s)
    except sealedvault.VaultUnusable:
        state, text = ExplainState.VaultUnusable, None
    # Whatever broke, its text may quote a sealed test, so only the admin gets it.
    except Exception:
        state = ExplainState.ExplainBroke
        text = "The explain job broke before it could explain this head:\n\n" + _quoted(traceback.format_exc())
    if text is not None:
        try:
            sealedvault.write_whole(explained, sealedvault.encrypt(_padded(text), recipient))
        except Exception:
            state = ExplainState.ExplainBroke
    return {"state": state} | opened


@contextlib.contextmanager
def nothing_printed() -> Iterator[None]:
    """Send everything this process prints during the block nowhere, what a library or a thread of it writes to the
    file descriptors among it, since the text of an error may quote a sealed test and a job's log is open."""
    sys.stdout.flush()
    sys.stderr.flush()
    kept = os.dup(1), os.dup(2)
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 1)
    os.dup2(nowhere, 2)
    # No `finally`: an error that leaves the block ends the process, and Python would print its traceback.
    yield
    sys.stdout.flush()
    sys.stderr.flush()
    os.dup2(kept[0], 1)
    os.dup2(kept[1], 2)
    for descriptor in (*kept, nowhere):
        os.close(descriptor)


def open_explanation(content: bytes, key_pem: bytes, ask_passphrase: Callable[[], str]) -> tuple[OpenState, str]:
    """The text of an explanation, with the private key of the admin, for `Opened`; otherwise the state and the
    sentence that says why not.

    A key that can be read with no passphrase is refused before anything is asked. `ask_passphrase` asks the person
    for the passphrase on a terminal and raises NoTerminal when there is none.
    The text is shown as `plain` shows it, since anyone who holds the public key can make such a file.
    """
    try:
        unprotected = serialization.load_pem_private_key(key_pem, password=None)
    # What the parser raises for a key that has a passphrase, as it must.
    except TypeError:
        unprotected = None
    except (ValueError, UnsupportedAlgorithm):
        return _not_opened(OpenState.KeyUnusable)
    if unprotected is not None:
        if isinstance(unprotected, X25519PrivateKey):
            return _not_opened(OpenState.KeyHasNoPassphrase)
        return _not_opened(OpenState.KeyUnusable)
    try:
        key = serialization.load_pem_private_key(key_pem, password=ask_passphrase().encode("utf-8"))
    except NoTerminal:
        return _not_opened(OpenState.NoTerminal)
    # A TypeError is an empty passphrase.
    except (ValueError, TypeError):
        return _not_opened(OpenState.PassphraseWrong)
    if not isinstance(key, X25519PrivateKey):
        return _not_opened(OpenState.KeyUnusable)
    try:
        text = sealedvault.decrypt(content, key)
    except ValueError:
        return _not_opened(OpenState.NotForThisKeyOrDamaged)
    return OpenState.Opened, plain(text.decode("utf-8", errors="replace").rstrip("\n")) + "\n"


def _not_opened(state: OpenState) -> tuple[OpenState, str]:
    return state, WHY_NOT_OPENED[state]


def plain(text: str) -> str:
    """The text with every character a terminal could act on written as its code, such as `\\x1b` or `\\u202e`: all
    but the printable ones, the new line and the tab."""
    return "".join(
        character if character.isprintable() or character in "\n\t" else character.encode("unicode_escape").decode("ascii")
        for character in text
    )


def _admin_key(explain_key: Path) -> X25519PublicKey | ExplainState:
    if not os.path.lexists(explain_key):
        return ExplainState.NoExplainKey
    try:
        key = sealedvault.load_key(explain_key.read_text(encoding="ascii"), X25519PublicKey)
        # A key of the right kind that no exchange can be made with is found here, and not after the tests ran.
        sealedvault.encrypt(b"", key)
    except (OSError, ValueError):
        return ExplainState.ExplainKeyUnusable
    return key


def _explained(
    task_id: str, workspace: Path, head_commit: str, judged: Path, vault: Path, private_key: str, runner: Runner,
    timeout_s: float,
) -> tuple[ExplainState, str | None]:
    """The state, and the explanation's text when it is Explained."""
    if not sealedvault.has_record(vault, task_id):
        return ExplainState.TaskNotStarted, None
    task = jobs._taken(vault, task_id, private_key)
    if isinstance(task, sealedvault.TakeFailure):
        return ExplainState.TaskCannotBeRead, None
    if isinstance(task, jobs.WaitingTask):
        return ExplainState.TaskNotSealed, None
    verdicts = _judged_verdicts(judged, task_id, head_commit)
    if not verdicts:
        return ExplainState.HeadNotJudged, None
    try:
        suite = sealedvault.open(vault, task.suite_sha256, private_key)
    except sealedvault.OpenRefused:
        return ExplainState.SuiteCannotBeOpened, None
    if suite.ticket_id != task_id:
        return ExplainState.SuiteOfAnotherTask, None
    with tempfile.TemporaryDirectory(prefix="blamingo-explained-", ignore_cleanup_errors=True) as scratch:
        tested = jobs._copied(workspace, Path(scratch) / "workspace")
        run = runner.run(tested, suite.files, timeout_s)
    return ExplainState.Explained, _explanation(task_id, head_commit, verdicts, suite, run)


def _judged_verdicts(judged: Path, task_id: str, head_commit: str) -> dict[str, str]:
    """The verdict of each finished judge run of the task on this head, by the name of its open result."""
    verdicts = {}
    for path in sorted(judged.glob("judge-*.json")):
        try:
            result = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            continue
        if isinstance(result, dict) and result.get("task") == task_id and result.get("head_commit") == head_commit \
                and result.get("verdict") in tuple(VerdictState):
            verdicts[path.stem] = f"{result['verdict']} ({result.get('cause', 'no cause given')})"
    return verdicts


def _explanation(
    task_id: str, head_commit: str, judged: Mapping[str, str], suite: SealedSuite, run: RunResult,
) -> str:
    """The explanation's text, for the admin alone. A line of a test, of its output or of the change starts with the
    mark of `_quoted`, so none can pass for a line of the explanation."""
    verdict = decide_run(suite, run)
    reports = dict(run.reports or {})
    counts = Counter(verdict.outcomes.values())
    told = ", ".join(f"{counts[outcome]} {outcome}" for outcome in TestOutcome if counts[outcome]) or "no test ran"
    parts = [
        "Why the sealed tests gave this verdict. For the vault's admin only: a coding agent that reads this can "
        "write to the tests.",
        f"Task: {task_id}\nHead commit: {plain(head_commit)}\n"
        + "".join(f"The verdict of {plain(name)}: {plain(given)}\n" for name, given in judged.items())
        + f"The verdict of this run: {verdict.state} ({verdict.cause})\n"
          f"The tests of this run: {told}",
    ]
    functions = {"::".join((path, *names)): (path, node) for path, names, node in _test_functions(suite)}
    not_passed: dict[str, list[str]] = {}
    for test_id, outcome in sorted(verdict.outcomes.items()):
        if outcome is not TestOutcome.Passed:
            not_passed.setdefault(test_id.partition("::")[0], []).append(test_id)
    for path, test_ids in not_passed.items():
        lines = suite.files.get(path, "").split("\n")
        tests = [node for owner, node in functions.values() if owner == path]
        parts.append(f"=== What the tests of {plain(path)} share ===\n" + _quoted(_without(lines, tests)))
        for test_id in test_ids:
            _, node = functions.get(_function_id(test_id), (path, None))
            parts.append("\n".join([
                f"=== {plain(test_id)}: {verdict.outcomes[test_id]} ===",
                "The behaviour it checks:", _quoted("" if node is None else behaviour_of(node)),
                "The test:", _quoted("not a test of the sealed suite" if node is None else _source(lines, node)),
                "Its output:", _quoted(reports.pop(test_id, "none kept of this test; see the end of the run's output")),
            ]))
    if not not_passed and verdict.state is not VerdictState.Passed:
        parts += [f"=== {plain(path)}, whole, since no test ran to an outcome ===\n" + _quoted(source)
                  for path, source in sorted(suite.files.items())]
    parts += [f"=== The output about {plain(name)} ===\n" + _quoted(text) for name, text in reports.items()]
    parts.append("=== The end of the run's whole output ===\n" + _quoted(verdict.detail))
    return "\n\n".join(parts) + "\n"


def _first_line(node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    return min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)])


def _source(lines: list[str], node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    return "\n".join(lines[_first_line(node) - 1:node.end_lineno])


def _without(lines: list[str], nodes: list[ast.FunctionDef | ast.AsyncFunctionDef]) -> str:
    """The lines of a test file that are in none of its tests: its imports, constants, helpers and fixtures."""
    in_tests = {number for node in nodes for number in range(_first_line(node), node.end_lineno + 1)}
    return "\n".join(line for number, line in enumerate(lines, start=1) if number not in in_tests).strip("\n")


def _quoted(text: str) -> str:
    return "\n".join(f"    | {line}" for line in plain(text.rstrip("\n")).split("\n"))


def _padded(text: str) -> bytes:
    """The text's bytes filled up with new lines to a whole number of PAD_BYTES."""
    content = text.encode("utf-8")
    return content + b"\n" * (-len(content) % PAD_BYTES)
