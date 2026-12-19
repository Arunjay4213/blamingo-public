"""Running test files on a workspace, and the one result shape every runner returns."""

import ctypes
import errno
import os
import posixpath
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Protocol
from xml.etree import ElementTree


class RunState(StrEnum):
    Completed = "Completed"
    CouldNotRun = "CouldNotRun"
    TimedOut = "TimedOut"


class TestOutcome(StrEnum):
    """How one test ended. Skipped: pytest reported it skipped (decision 214); it decided nothing, so no reader of an
    outcome takes it for a pass or a failure. Every runner (`LocalRunner`, `ContainerRunner`, `SplitRunner`) gives
    Skipped for a skip and Errored only for a test whose set-up, fixture or subject broke."""

    Passed = "Passed"
    Failed = "Failed"
    Errored = "Errored"
    Skipped = "Skipped"


class StopAt(StrEnum):
    """How far a run goes. LastTest: every test runs, as a verdict needs. FirstFailure: the run stops after the first
    test that is Failed or Errored (pytest's `-x`); the tests after it have no outcome. A deliberate edit is Noticed
    once one sealed test fails on it, so its run needs no more (issue #601)."""

    LastTest = "LastTest"
    FirstFailure = "FirstFailure"


class RunCause(StrEnum):
    """Why a run ended as it did, so that a caller can tell a suite that cannot be run from a place that cannot run it.

    NotGiven: the runner that made the result does not say. Ran: the tests ran to a report.
    TestsNotCollected: pytest started and could not collect the test files, or collected no test; under the split
    runner, also with the collection subject started and the wire whole.
    TestFilePathRefused: a test file's path is absolute, leaves the workspace, or passes through a link of it.
    WorkspaceUnusable: the workspace is not a folder or cannot be copied.
    RunnerFailed: the program that runs pytest did not start or ended in a way that is not pytest's.
    TimedOut: the run was stopped at its time limit while the tests ran.
    SubjectDidNotStart (split runner): a subject's program could not be started, or did not answer its first request,
    which runs none of the change's code; with the state TimedOut, the run was stopped while a subject had been
    starting longer than a start takes.
    WireBroken (split runner): the collection subject started and then broke the wire by exiting, closing its output or
    writing a line that is not the wire's.
    CollectionTimeLimit (split runner): the collection subject started and then did not answer a request within the
    time limit of one request, which only the change's code, an import of it, can take.
    JudgeSideNotIsolated (split runner under docker_transport): the judge would share the host, because this machine
    cannot give it namespaces of its own or they could not be made, so nothing ran; there a sealed test could read a
    job's keys from the environment of the job's other processes. The verdict's cause is RunnerFault, which the server
    posts as a check that did not judge.
    CallbacksBeyondLimit (split runner): a test's subject called the judge from more of the change's own threads at
    once than the judge serves (`proxy.MAX_OPEN_CALLBACKS`, `proxy.MAX_OPEN_CALLBACK_BYTES`), so that test has no
    outcome; or a call from the change's own thread still ran in the judge after its test ended and the judge stopped
    it (`proxy.CALLBACK_END_GRACE_S`), so no later test ran. The run keeps the outcomes of the tests that ran. The
    verdict's cause is CallbacksBeyondLimit, the setup's: the judge could not serve the change, which the server posts
    as a check that did not judge, unless another test failed (issue #625).
    """

    NotGiven = "NotGiven"
    Ran = "Ran"
    TestsNotCollected = "TestsNotCollected"
    TestFilePathRefused = "TestFilePathRefused"
    WorkspaceUnusable = "WorkspaceUnusable"
    RunnerFailed = "RunnerFailed"
    TimedOut = "TimedOut"
    SubjectDidNotStart = "SubjectDidNotStart"
    WireBroken = "WireBroken"
    CollectionTimeLimit = "CollectionTimeLimit"
    JudgeSideNotIsolated = "JudgeSideNotIsolated"
    CallbacksBeyondLimit = "CallbacksBeyondLimit"


@dataclass(frozen=True)
class RunResult:
    """What one run gave.

    `outcomes` maps each test id (see `testwriter`) to its outcome, and is empty unless the state is Completed, but for
    a split run that could not go on: it then holds the tests that ran, each in a subject that started.
    `detail` is text for a person who looks into the run, such as the end of the test program's output.
    It may quote the tests, so it is never shown to a coding agent.
    `files_opened` holds the paths, relative to the workspace with `/` between parts, of the workspace's files any
    process of the change opened during a completed run, or None when the runner cannot tell them whole. Only
    `SplitRunner` tells them (issue #467).
    `reports` holds pytest's own report of each test that did not pass, by test id, and of each file that could not be
    collected, by its path: the tests' text and output, so it is kept only by a `SplitRunner` made with
    `keeps_reports`, for the explain job (issue #626), and is None otherwise.
    """

    state: RunState
    outcomes: Mapping[str, TestOutcome]
    detail: str
    cause: RunCause = RunCause.NotGiven
    files_opened: frozenset[str] | None = None
    reports: Mapping[str, str] | None = None


class Runner(Protocol):
    """Whatever can run test files on a workspace."""

    def run(
        self, workspace: Path, test_files: Mapping[str, str], timeout_s: float, stop_at: StopAt = StopAt.LastTest,
    ) -> RunResult:
        """Run the test files on the workspace and say how each test ended.

        `workspace` is the folder of the repo with the change under test applied.
        `test_files` maps each test file's path, relative to the workspace's root, to its source.
        A run that takes longer than `timeout_s` seconds is stopped and is TimedOut.
        With `StopAt.FirstFailure` the run stops after the first test that is Failed or Errored, and is Completed with
        the outcomes of the tests that ran.
        """
        raise NotImplementedError


class Inherits(StrEnum):
    """What of the caller's environment a run's process gets."""

    WholeEnvironment = "WholeEnvironment"
    OnlyPlainVariables = "OnlyPlainVariables"


# The variables a Python program needs to start and to find its files and its language, and that hold no secret.
PLAIN_VARIABLES = frozenset({
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TERM", "TMPDIR", "TMP", "TEMP",
    "VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "SYSTEMROOT",
})


PR_SET_DUMPABLE = 4


def hide_environment() -> None:
    """Make this process's environment, which holds a job's keys, unreadable by any other process of the same user, a
    judge and so a sealed test among them: /proc/<pid>/environ of a process that is not dumpable is root's only.
    It also turns off this process's core dumps and tracing by the same user. A child's execve makes it dumpable again.
    """
    if sys.platform == "linux":
        ctypes.CDLL(None, use_errno=True).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)


def available_processors() -> int:
    """The processors this process may run on."""
    return len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1


def no_progress(line: str) -> None:
    pass


def plain_environment() -> dict[str, str]:
    """The variables of PLAIN_VARIABLES that this process has set, with their values."""
    return {name: value for name, value in os.environ.items() if name in PLAIN_VARIABLES}


def copy_without_compiled(workspace: Path, copy: Path) -> Path:
    """Copy the workspace into `copy`, links as links, leaving out every `__pycache__` folder and every `*.pyc` file,
    and return `copy`. Every runner and the proofs run the change's code only from such a copy (issue #476,
    decision 215: a compiled Python file is never run).

    Python loads an unchecked hash-based `__pycache__/<module>.<tag>.pyc` without opening or checking the `.py`, and
    imports a sourceless `<module>.pyc` with no `.py` at all, so a change that commits one would be tested as compiled
    code no one can read. With them left out, each module runs from its source, and a module that exists only
    compiled fails to import, so a change whose code lives only in a compiled file does not pass.
    Raises OSError or `shutil.Error` when the copy cannot be made."""

    def compiled(folder: str, names: list[str]) -> set[str]:
        return {name for name in names if name == "__pycache__" or name.endswith(".pyc")}

    shutil.copytree(workspace, copy, symlinks=True, ignore=compiled)
    return copy


class LocalRunner:
    """Runs the tests with pytest on this machine, with no isolation from it.

    It is for sample repos and for the auditor's own tests; a repo that is not trusted runs in `EngineRunner`.
    `inherits` says what of this process's environment pytest's process gets. A job gives OnlyPlainVariables, since
    the code it judges runs in that process and a CI job's environment holds its keys and tokens. The code can still
    read every file this user can.
    """

    def __init__(self, inherits: Inherits = Inherits.WholeEnvironment) -> None:
        self._inherits = inherits

    def run(
        self, workspace: Path, test_files: Mapping[str, str], timeout_s: float, stop_at: StopAt = StopAt.LastTest,
    ) -> RunResult:
        """Copy the workspace to a temporary folder, write the test files there, and run pytest on those files only.

        Nothing is written into `workspace` or beside it, and the temporary folder is removed afterwards.
        pytest runs as `python -m pytest` of the auditor's own Python, in a subprocess whose working folder is the
        copy, so the copy's top level can be imported, and with bytecode writing turned off, because a symbolic link in
        the copy can lead an import's `__pycache__` out of it.
        The outcomes are read from pytest's junit XML and keyed by test id with the path as given in `test_files`.

        Completed: every test file was collected and at least one test ran.
        A test whose body fails is Failed.
        A test whose fixture or set-up fails is Errored.
        A test pytest reports as skipped (an expected failure too) is Skipped: it did not run to its end, so it showed
        nothing, and it is told apart from a test that broke.
        With `StopAt.FirstFailure` pytest gets `-x`, so the run ends after the first test that is Failed or Errored, and
        the tests after it have no outcome.
        CouldNotRun: the workspace cannot be copied (a file its user cannot read, a named pipe), a test file could not
        be collected (a syntax error, a failed import), no test was collected, pytest could not start, a path in
        `test_files` is absolute or leaves the workspace, or a path in `test_files` passes through a symbolic link of
        the workspace, since a test file written through it could land outside the copy, in a folder the change chose.
        TimedOut: the run was stopped after `timeout_s` seconds.
        """
        module_of_path = {}
        for given in test_files:
            relative = _inside_relative(given)
            if relative is None:
                return RunResult(RunState.CouldNotRun, {}, f"The test file path {given!r} is absolute or leaves the workspace.", RunCause.TestFilePathRefused)
            module_of_path[given] = relative.with_suffix("").as_posix().replace("/", ".")
        if not workspace.is_dir():
            return RunResult(RunState.CouldNotRun, {}, f"The workspace {workspace} is not a folder.", RunCause.WorkspaceUnusable)

        inherits = self._inherits
        return _run_on_copy(
            workspace, test_files, module_of_path, timeout_s,
            lambda copy, out, files: _local_start(copy, out, files, inherits, stop_at),
        )


@dataclass(frozen=True)
class ContainerRunner:
    """Runs the tests with pytest inside a container of the team's own image, beside the workspace's code.

    It is for the replay of merged changes and stored attempts, whose code was not written against the auditor: the
    change's code and its `conftest.py` run in the same pytest process as the tests, as under `LocalRunner`, so a
    change written to forge a pass can. What the container adds is the team's environment and no network.
    `python` is the interpreter's path in the image, `user` the `uid:gid` the container runs as, which must be able to
    write the copy and the report folder on the host, and `environment` the variables pytest needs to import the repo.
    """

    image: str
    python: str
    user: str
    environment: tuple[tuple[str, str], ...]

    def run(
        self, workspace: Path, test_files: Mapping[str, str], timeout_s: float, stop_at: StopAt = StopAt.LastTest,
    ) -> RunResult:
        """As `LocalRunner.run`, with pytest started by `container_command` in a container that is killed at the end.

        The copy is mounted read-write at `/work`, the working folder, and the report folder at `/blamingo-out`;
        nothing else of the host is mounted and the container has no network.
        """
        module_of_path = {}
        for given in test_files:
            relative = _inside_relative(given)
            if relative is None:
                return RunResult(RunState.CouldNotRun, {}, f"The test file path {given!r} is absolute or leaves the workspace.", RunCause.TestFilePathRefused)
            module_of_path[given] = relative.with_suffix("").as_posix().replace("/", ".")
        if not workspace.is_dir():
            return RunResult(RunState.CouldNotRun, {}, f"The workspace {workspace} is not a folder.", RunCause.WorkspaceUnusable)

        def start(copy: Path, out: Path, files: list[str]) -> "_Started":
            name = "blamingo-run-" + out.parent.name.removeprefix("blamingo-run-")
            return _Started(container_command(self, copy, out, name, files, stop_at), None, None,
                            (("docker", "kill", name),))

        return _run_on_copy(workspace, test_files, module_of_path, timeout_s, start)


def runs_apart(runner: object) -> bool:
    """Whether two runs of `runner` at once share nothing the tests or the code under test can write to by a fixed
    name, so they may run at the same time without changing how either ends: a `ContainerRunner`, each of whose runs
    is a container of its own, with no network, its own /tmp, HOME and copy; and a `SplitRunner` whose judge has
    namespaces of its own now (`JudgeSide.OwnNamespaces`), so not one that fell back to the shared host.
    Every other runner runs the sealed tests on this machine as any process of this user, where two runs at once share
    fixed paths under /tmp, HOME, TMPDIR and loopback ports, so a suite steady one run after another could end
    differently when its runs overlap; their runs go one after another."""
    # split_runner imports this module.
    from .split_runner import JudgeSide, SplitRunner

    if isinstance(runner, SplitRunner):
        return runner.judge_side is JudgeSide.OwnNamespaces
    return isinstance(runner, ContainerRunner)


def stop_flags(stop_at: StopAt) -> list[str]:
    """pytest's options for how far a run goes."""
    return ["-x"] if stop_at is StopAt.FirstFailure else []


def container_command(
    runner: ContainerRunner, copy: Path, out: Path, name: str, files: list[str], stop_at: StopAt = StopAt.LastTest,
) -> list[str]:
    """The `docker run` that runs pytest on `files` in the copy and writes its report into `out`."""
    environment = [part for key, value in runner.environment for part in ("--env", f"{key}={value}")]
    return [
        "docker", "run", "--rm", "--init", "--name", name,
        "--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--user", runner.user, *environment,
        # exec: Docker mounts a tmpfs noexec by default, and a test that builds a virtual environment under /tmp and
        # runs its interpreter then fails for the container and not for the code. The engine mounts it the same way.
        "--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=1g",
        f"--mount=type=bind,source={copy},target=/work",
        f"--mount=type=bind,source={out},target=/blamingo-out",
        "--workdir", "/work",
        runner.image, runner.python, "-m", "pytest", *files,
        "--junitxml=/blamingo-out/junit.xml", "--rootdir=/work", "-p", "no:cacheprovider", "-q", *stop_flags(stop_at),
    ]


@dataclass(frozen=True)
class _Started:
    """How one pytest run is started: its command, its working folder and environment on the host (None for the
    caller's own), and the commands that end what it started outside its own process group."""

    command: list[str]
    cwd: Path | None
    environment: Mapping[str, str] | None
    stop_commands: tuple[tuple[str, ...], ...]


def _local_start(copy: Path, out: Path, files: list[str], inherits: "Inherits", stop_at: StopAt) -> _Started:
    command = [
        sys.executable, "-m", "pytest", *files,
        f"--junitxml={out / 'junit.xml'}", f"--rootdir={copy}", "-p", "no:cacheprovider", "-q", *stop_flags(stop_at),
    ]
    environment = {
        name: value for name, value in os.environ.items()
        if inherits is Inherits.WholeEnvironment or name in PLAIN_VARIABLES
    }
    return _Started(command, copy, {**environment, "PYTHONDONTWRITEBYTECODE": "1"}, ())


def _run_on_copy(workspace: Path, test_files: Mapping[str, str], module_of_path: Mapping[str, str], timeout_s: float, start) -> RunResult:
    with tempfile.TemporaryDirectory(prefix="blamingo-run-") as scratch:
        copy = Path(scratch) / "workspace"
        try:
            copy_without_compiled(workspace, copy)
        except OSError as error:
            return RunResult(RunState.CouldNotRun, {}, f"The workspace {workspace} cannot be copied: {error}", RunCause.WorkspaceUnusable)
        for given in test_files:
            if _passes_through_link(copy, _inside_relative(given)):
                return RunResult(RunState.CouldNotRun, {}, f"The test file path {given!r} passes through a link in the workspace.", RunCause.TestFilePathRefused)
        for given, source in test_files.items():
            target = copy / _inside_relative(given)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(source, encoding="utf-8")

        out = Path(scratch) / "out"
        out.mkdir()
        junit = out / "junit.xml"
        output = Path(scratch) / "output.txt"
        started = start(copy, out, list(test_files))
        with output.open("wb") as sink:
            # A session of its own, so a timeout can kill whatever the tests started, not only pytest.
            process = subprocess.Popen(
                started.command, cwd=started.cwd, env=started.environment,
                stdout=sink, stderr=subprocess.STDOUT, start_new_session=True,
            )
            try:
                exit_code = process.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                _stop(started)
                return RunResult(RunState.TimedOut, {}, f"Stopped after {timeout_s} seconds.\n{_tail(output)}", RunCause.TimedOut)
        _stop(started)
        detail = _tail(output)

        try:
            report = _read_junit(junit, module_of_path) if exit_code in PYTEST_RAN_TESTS else None
        except OSError:
            report = None
        except JunitRefused as refused:
            return RunResult(RunState.CouldNotRun, {}, f"pytest's junit report was refused: {refused}.\n{detail}",
                             RunCause.RunnerFailed)
        if report is None:
            cause = RunCause.TestsNotCollected if exit_code in PYTEST_COULD_NOT_COLLECT else RunCause.RunnerFailed
            return RunResult(RunState.CouldNotRun, {}, f"pytest ended with exit code {exit_code}.\n{detail}", cause)
        if report.state is _JunitState.CaseOfNoGivenFile:
            return RunResult(RunState.CouldNotRun, {}, f"A test file could not be collected.\n{detail}", RunCause.TestsNotCollected)
        if report.state is _JunitState.NoCase:
            return RunResult(RunState.CouldNotRun, {}, f"No test was collected.\n{detail}", RunCause.TestsNotCollected)
        return RunResult(RunState.Completed, report.outcomes, detail, RunCause.Ran)


def _stop(started: _Started) -> None:
    for command in started.stop_commands:
        subprocess.run(command, capture_output=True, timeout=60, check=False)


DETAIL_CHARS = 4000
# pytest's exit codes when every file was collected: all passed, and some failed.
PYTEST_RAN_TESTS = (0, 1)
# pytest's exit codes when it started and did not get to run the tests: stopped by errors while collecting (2), wrong
# use of its command line, as for a file it does not find (4), and no test collected (5).
PYTEST_COULD_NOT_COLLECT = (2, 4, 5)


def _inside_relative(given: str) -> PurePosixPath | None:
    path = PurePosixPath(posixpath.normpath(given))
    if path.is_absolute() or not path.parts or path.parts[0] == "..":
        return None
    return path


def _passes_through_link(root: Path, relative: PurePosixPath) -> bool:
    return any((root.joinpath(*relative.parts[:depth])).is_symlink() for depth in range(1, len(relative.parts) + 1))


def _tail(output: Path) -> str:
    with output.open("rb") as written:
        written.seek(max(0, written.seek(0, os.SEEK_END) - DETAIL_CHARS))
        return written.read(DETAIL_CHARS).decode("utf-8", errors="replace")


def _outcome_of(case: ElementTree.Element) -> TestOutcome:
    if case.find("failure") is not None:
        return TestOutcome.Failed
    if case.find("error") is not None:
        return TestOutcome.Errored
    if case.find("skipped") is not None:
        return TestOutcome.Skipped
    return TestOutcome.Passed


class _JunitState(StrEnum):
    Read = "Read"
    NoCase = "NoCase"
    # pytest reports a file it could not collect as a case that belongs to none of the given files.
    CaseOfNoGivenFile = "CaseOfNoGivenFile"


@dataclass(frozen=True)
class _JunitReport:
    state: _JunitState
    outcomes: Mapping[str, TestOutcome]


# The most of pytest's junit report the runner reads. The tests' code runs in pytest's process, and in a container's the
# report's folder is mounted, so it can rewrite the report after pytest (issue #588).
MAX_REPORT_BYTES = 16 * 1024 * 1024


class JunitRefused(Exception):
    """A junit report the runner does not take; the message says why, for a person."""


def _read_junit(junit: Path, module_of_path: Mapping[str, str]) -> _JunitReport:
    """Key each test case by its test id. The report is read without following a link, as a regular file of at most
    MAX_REPORT_BYTES. Raises OSError when there is no such file, and JunitRefused when it is larger or not XML."""
    descriptor = os.open(junit, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with open(descriptor, "rb") as report:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise OSError(errno.EINVAL, "not a regular file", str(junit))
        data = report.read(MAX_REPORT_BYTES + 1)
    if len(data) > MAX_REPORT_BYTES:
        raise JunitRefused(f"it is larger than {MAX_REPORT_BYTES} bytes")
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError as error:
        raise JunitRefused(f"it is not XML ({error})") from None
    outcomes: dict[str, TestOutcome] = {}
    for case in root.iter("testcase"):
        classname = case.get("classname", "")
        owners = [
            (given, module) for given, module in module_of_path.items()
            if classname == module or classname.startswith(module + ".")
        ]
        if not owners:
            return _JunitReport(_JunitState.CaseOfNoGivenFile, {})
        given, module = max(owners, key=lambda owner: len(owner[1]))
        classes = classname[len(module):].lstrip(".")
        test_id = "::".join([given, *([classes.replace(".", "::")] if classes else []), case.get("name", "")])
        outcome = _outcome_of(case)
        # A test whose teardown also errors can be reported twice; the worse report of the two stands.
        earlier = outcomes.get(test_id, outcome)
        outcomes[test_id] = max(earlier, outcome, key=OUTCOME_SEVERITY.index)
    return _JunitReport(_JunitState.Read if outcomes else _JunitState.NoCase, outcomes)


OUTCOME_SEVERITY = [TestOutcome.Passed, TestOutcome.Skipped, TestOutcome.Errored, TestOutcome.Failed]
