import fcntl
import json
import os
import pwd
import re
import subprocess
import uuid
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from xml.etree import ElementTree

from . import proc
from .config import RepoConfig, expand
from .images import LABEL_ANY, MOUNT, PYTHON
from .states import RunEnd, TestReport

LABEL_SESSION = "blamingo.session"
# Lines that show a test reached for the network, which containers do not have. Loopback still works, so local servers
# (moto, for example) are not matched.
NETWORK_ERROR = re.compile(
    r"Temporary failure in name resolution|Name or service not known|nodename nor servname|socket\.gaierror"
    r"|Network is unreachable|No route to host|Failed to establish a new connection|Could not resolve host"
    r"|getaddrinfo failed"
)
# Docker is started with a fixed environment, so a caller cannot point it at another daemon or config.
DOCKER_ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": pwd.getpwuid(os.getuid()).pw_dir}


class TestOutcome(StrEnum):
    PASSED = "Passed"
    FAILED = "Failed"
    TIMED_OUT = "TimedOut"
    OUT_OF_MEMORY = "OutOfMemory"
    DOCKER_ERROR = "DockerError"


INFRA_OUTCOMES = {TestOutcome.TIMED_OUT, TestOutcome.OUT_OF_MEMORY, TestOutcome.DOCKER_ERROR}


@dataclass(frozen=True)
class ContainerRun:
    end: RunEnd
    exit_code: int
    detail: str
    stdout: str
    stderr: str
    seconds: float

    def summary(self) -> dict:
        if self.end is RunEnd.EXITED:
            return {"kind": self.end.value, "code": self.exit_code}
        if self.end is RunEnd.DOCKER_ERROR:
            return {"kind": self.end.value, "reason": self.detail}
        return {"kind": self.end.value, "detail": self.detail}

    def test_outcome(self) -> TestOutcome:
        if self.end is RunEnd.EXITED:
            return TestOutcome.PASSED if self.exit_code == 0 else TestOutcome.FAILED
        return TestOutcome(self.end.value)


def _docker(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], check=False, capture_output=True, text=True, errors="replace", env=DOCKER_ENV)


MEMORY_UNITS = {"g": "GB", "m": "MB"}


def memory_text(container_memory: str) -> str:
    """A repo config's `container_memory`, such as `8g`, as a person writes it: `8 GB`."""
    amount, unit = container_memory[:-1], container_memory[-1:]
    return f"{amount} {MEMORY_UNITS[unit]}"


def _isolation_args(cfg: RepoConfig, mount: Path, name: str, session: str, target: str,
                    background_output: Path | None) -> list[str]:
    """What every container of repo or agent code gets: no network, no capability, the host user, limits, one mount.

    `target` is where the mount is in the container: MOUNT for a checkout of Validate or Grade, and the workspace's own
    host path for an agent, so the agent's file tools and its shell name every file the same way.
    `background_output`, for an agent's call, is the folder where Claude Code writes the output of the agent's
    background commands. It is mounted read-only at its own host path, the path Claude Code gives the agent.
    """
    read_only = ["--mount", f"type=bind,source={background_output},target={background_output},readonly"] \
        if background_output else []
    return [
        "--name", name,
        "--label", f"{LABEL_ANY}=1", "--label", f"{LABEL_SESSION}={session}",
        "--network", "none",
        "--user", f"{os.getuid()}:{os.getgid()}",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--memory", cfg.container_memory, "--memory-swap", cfg.container_memory,
        "--cpus", str(cfg.container_cpus), "--pids-limit", str(cfg.container_pids),
        "--mount", f"type=bind,source={mount},target={target}",
        *read_only,
        "--workdir", target,
    ]


def docker_run_args(cfg: RepoConfig, image: str, mount: Path, name: str, session: str, target: str,
                    background_output: Path | None = None) -> list[str]:
    # No --rm: Docker would delete the container before the engine reads State.OOMKilled. run_container removes it.
    env_args = []
    for key, value in cfg.env.items():
        env_args += ["--env", f"{key}={expand([value], {'checkout': target})[0]}"]
    return [
        "docker", "run", *_isolation_args(cfg, mount, name, session, target, background_output),
        # exec: Docker mounts a tmpfs noexec by default, and tests that write a helper program there and run it fail
        # with exit 126 (conan). Code in the container can already run anything through Python, so exec adds nothing.
        "--read-only", "--tmpfs", f"/tmp:rw,exec,nosuid,nodev,size={cfg.container_tmp}",
        *env_args,
        image,
    ]


def run_container(
    cfg: RepoConfig, image: str, mount: Path, cmd: list[str], timeout: float, session: str = "engine", target: str = MOUNT,
    background_output: Path | None = None, echo: bool = False,
) -> ContainerRun:
    """Run `cmd` in a fresh container that sees only `mount`, at the path `target`, and say how it ended.

    `background_output` is for an agent's call (see _isolation_args); `echo` passes the output on as it comes (proc.run).
    """
    name = f"blamingo-{uuid.uuid4().hex[:12]}"
    killed: list[bool] = []

    def kill() -> None:
        killed.append(True)
        _docker("kill", name)

    try:
        result = proc.run(
            [*docker_run_args(cfg, image, mount, name, session, target, background_output), *cmd],
            cwd=mount, env=DOCKER_ENV, timeout=timeout, on_kill=kill, echo=echo,
        )
        inspected = _docker("inspect", "--format", "{{json .State}}", name)
        if inspected.returncode != 0:
            return ContainerRun(RunEnd.DOCKER_ERROR, result.exit_code, proc.tail(result.stderr, 800),
                                result.stdout, result.stderr, result.seconds)
        state = json.loads(inspected.stdout)
        end, detail = RunEnd.EXITED, ""
        if killed:
            end, detail = RunEnd.TIMED_OUT, f"killed after {timeout}s"
        elif state.get("OOMKilled"):
            end, detail = RunEnd.OUT_OF_MEMORY, f"over {cfg.container_memory}"
        elif state.get("Error") or result.exit_code == 125:
            end, detail = RunEnd.DOCKER_ERROR, state.get("Error") or proc.tail(result.stderr, 800)
        return ContainerRun(end, state.get("ExitCode", result.exit_code), detail,
                            result.stdout, result.stderr, result.seconds)
    finally:
        _docker("rm", "--force", name)


# The first process of a Bare environment container. It only collects the processes that calls leave behind, so that
# dead ones do not count against the pids limit until the attempt ends.
ENVIRONMENT_INIT = ["/usr/local/bin/python3", "-c",
                    "import os, time\nwhile True:\n    try:\n        os.wait()\n    except ChildProcessError:\n        time.sleep(1)"]
# The engine's own commands in the container are named by absolute path and use bash builtins only, because the agent
# can write to the first folders of PATH. The file holds the cgroup's count of processes the kernel killed for memory.
READ_MEMORY_EVENTS = ["/bin/cat", "/sys/fs/cgroup/memory.events"]
# Every process of a call inherits this variable with the call's own value, so the engine can stop one call while
# another call of the attempt runs in the same container.
CALL_MARK = "BLAMINGO_CALL"
# Stops one call: SIGKILL to every process whose environment holds the call's mark, in passes until a pass finds none,
# because a process can start another while a pass runs. A process started with another environment is not found.
STOP_CALL = ["/bin/bash", "-c", """
for pass in {1..200}; do
    found=
    for environ in /proc/[0-9]*/environ; do
        pid=${environ#/proc/}
        pid=${pid%/environ}
        while IFS= read -r -d '' variable; do
            if [ "$variable" = "$1" ]; then
                kill -9 "$pid" 2>/dev/null && found=1
                break
            fi
        done 2>/dev/null < "$environ"
    done
    [ -z "$found" ] && break
done
""", "stop-call"]
# SIGKILL to -1 reaches every process of the container but the first one and the sender, whatever its environment.
STOP_ALL = ["/bin/bash", "-c", "kill -9 -1"]


class EnvironmentNotStarted(Exception):
    pass


def environment_name(session: str) -> str:
    return f"blamingo-env-{session}"


def start_environment(cfg: RepoConfig, image: str, mount: Path, session: str, background_output: Path) -> str:
    """Start the one container a Bare attempt's shell calls all run in, with `mount` at its own host path, and return its name.

    Its root file system is writable and lasts until the container is removed, so an install made in one call is
    there in the next. It gets none of the repo config's `env`: that is part of the prepared environment.
    `background_output` is mounted read-only (see _isolation_args).
    Raises EnvironmentNotStarted when Docker does not start it.
    """
    name = environment_name(session)
    started = _docker("run", "--detach", *_isolation_args(cfg, mount, name, session, str(mount), background_output),
                      image, *ENVIRONMENT_INIT)
    if started.returncode != 0:
        _docker("rm", "--force", name)
        raise EnvironmentNotStarted(f"docker did not start the environment container: {proc.tail(started.stderr, 800)}")
    return name


def remove_environment(name: str) -> None:
    _docker("rm", "--force", name)


def environment_state(name: str, with_size: bool = False) -> dict:
    """`running` and `oom_killed` of an environment container, and with `with_size`, which makes Docker walk its files,
    `size_bytes`: what the attempt wrote outside the workspace."""
    inspected = _docker("inspect", *(["--size"] if with_size else []), "--format", "{{json .State}} {{.SizeRw}}", name)
    if inspected.returncode != 0:
        return {"running": False, "oom_killed": False, "size_bytes": None, "detail": proc.tail(inspected.stderr.strip(), 300)}
    state_json, _, size = inspected.stdout.strip().rpartition(" ")
    state = json.loads(state_json)
    return {"running": bool(state.get("Running")), "oom_killed": bool(state.get("OOMKilled")),
            "size_bytes": int(size) if size.isdigit() else None,
            "detail": state.get("Error") or f"status {state.get('Status')}, exit {state.get('ExitCode')}"}


def _oom_kills(memory_events: str) -> int | None:
    found = re.search(r"^oom_kill (\d+)$", memory_events, re.MULTILINE)
    return int(found[1]) if found else None


def run_in_environment(cfg: RepoConfig, name: str, cmd: list[str], timeout: float, workdir: str,
                       running: Path, echo: bool = False) -> ContainerRun:
    """Run `cmd` in a running environment container, starting in `workdir`, and say how it ended, in the terms of run_container.

    Calls of one container may run at once, as commands do on a developer's machine. The end of a call, at the time
    limit too, stops the processes of that call only. The call that ends while no other runs stops every process, so
    nothing runs on while the container is idle. `running` is a file every call of the container locks: shared while
    it runs, alone for the moment in which it stops every process, so a call that starts then waits for that moment only.
    A memory kill is counted on every call that was running when it happened: the limit is the container's.
    `echo` passes the output on as it comes (proc.run).
    """
    mark = f"{CALL_MARK}={uuid.uuid4().hex}"
    killed: list[bool] = []

    def stop_call() -> None:
        _docker("exec", name, *STOP_CALL, mark)

    def kill() -> None:
        killed.append(True)
        stop_call()

    with open(running) as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        before = _oom_kills(_docker("exec", name, *READ_MEMORY_EVENTS).stdout)
        result = proc.run(["docker", "exec", "--env", mark, "--workdir", workdir, name, *cmd], cwd=Path("/"),
                          env=DOCKER_ENV, timeout=timeout, on_kill=kill, echo=echo)
        stop_call()
        after = _oom_kills(_docker("exec", name, *READ_MEMORY_EVENTS).stdout)
        try:
            # Linux gives up the shared lock before it tries for this one, so of two calls that end together one gets it.
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _docker("exec", name, *STOP_ALL)
        except BlockingIOError:
            pass
    state = environment_state(name)
    end, detail = RunEnd.EXITED, ""
    if not state["running"] and state["oom_killed"]:
        end, detail = RunEnd.OUT_OF_MEMORY, f"over {cfg.container_memory}; the environment container is gone"
    elif not state["running"]:
        end, detail = RunEnd.DOCKER_ERROR, f"the environment container is not running: {state['detail']}"
    elif killed:
        end, detail = RunEnd.TIMED_OUT, f"killed after {timeout}s"
    elif before is None or after is None:
        end, detail = RunEnd.DOCKER_ERROR, "the memory events of the environment container could not be read"
    elif after > before:
        end, detail = RunEnd.OUT_OF_MEMORY, f"over {cfg.container_memory}"
    return ContainerRun(end, result.exit_code, detail, result.stdout, result.stderr, result.seconds)


def kill_session(session: str) -> list[str]:
    """Stop containers a session left behind, such as a test call still running when the agent was killed."""
    ids = _docker("ps", "--all", "--quiet", "--filter", f"label={LABEL_SESSION}={session}").stdout.split()
    if ids:
        _docker("rm", "--force", *ids)
    return ids


PYTEST_SUMMARY = re.compile(r"(?:^|\s|=)\d+ (?:passed|failed|skipped|errors?|xfailed|xpassed|deselected)\b.* in [\d.]+s")
# pytest 9 adds subtests as their own count, such as `30 failed, 47 passed, 346 subtests passed`.
PYTEST_COUNT = re.compile(r"(\d+) ((?:subtests )?(?:passed|failed|skipped|errors?|xfailed|xpassed|deselected))\b")
ANSI_COLOUR = re.compile(r"\x1b\[[0-9;]*m")
# pytest's exit code when it collected no test at all.
PYTEST_NO_TESTS = 5


def pytest_counts(output: str) -> dict[str, int]:
    """The counts on pytest's last summary line, such as `3 passed, 1 skipped in 0.2s`. Empty if there is none."""
    # A repo can turn colour on in its pytest options (moto does), which puts codes between the count and the word.
    lines = [line for line in ANSI_COLOUR.sub("", output).splitlines() if PYTEST_SUMMARY.search(line)]
    if not lines:
        return {}
    return {(name.rstrip("s") if name.startswith("error") else name).replace(" ", "_"): int(n)
            for n, name in PYTEST_COUNT.findall(lines[-1])}


def blamingo_containers() -> list[str]:
    return _docker("ps", "--all", "--quiet", "--filter", f"label={LABEL_ANY}").stdout.split()


def test_command(cfg: RepoConfig, test_args: list[str]) -> list[str]:
    return expand(cfg.test_command, {"python": PYTHON}, {"test_files": test_args})


class TestResult(StrEnum):
    """One hidden test's outcome in a run, from pytest's JUnit XML report."""

    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"
    SKIPPED = "skipped"


# pytest writes it into the checkout at the end of the session, outside every test glob, and the checkout is removed
# after the run.
JUNIT_FILE = ".blamingo-junit.xml"
JUNIT_RESULTS = {"failure": TestResult.FAILED, "error": TestResult.ERROR, "skipped": TestResult.SKIPPED}
# Where two entries share an id, as a test that passes and then fails in its teardown, the worse one counts.
RESULT_ORDER = [TestResult.PASSED, TestResult.SKIPPED, TestResult.FAILED, TestResult.ERROR]


def junit_results(xml: str) -> dict[str, TestResult]:
    """Each test of a JUnit XML report, `<classname>::<name>`, with its outcome.

    Per test, where the counts of the summary line are not: pytest 9 counts a unittest test whose subtests fail as
    passed on that line, and the report marks the same test as a failure. An xfail is `skipped`.
    """
    results: dict[str, TestResult] = {}
    for case in ElementTree.fromstring(xml).iter("testcase"):
        found = [JUNIT_RESULTS[child.tag] for child in case if child.tag in JUNIT_RESULTS] or [TestResult.PASSED]
        test = f"{case.get('classname', '')}::{case.get('name', '')}"
        results[test] = max([*found, results.get(test, TestResult.PASSED)], key=RESULT_ORDER.index)
    return dict(sorted(results.items()))


def test_report_of(check: dict) -> TestReport:
    """A check stored before `test_report` was written has `test_results` exactly when pytest wrote its report, and
    then nothing tells a run with no report from one whose report was never read."""
    if "test_report" in check:
        return TestReport(check["test_report"])
    return TestReport.RECORDED if "test_results" in check else TestReport.NOT_RECORDED


def results_of(check: dict) -> dict[str, TestResult] | None:
    """Each test's outcome in a run that ended: none at all when pytest wrote no report, and None when not recorded."""
    report = test_report_of(check)
    return None if report is TestReport.NOT_RECORDED else check.get("test_results", {})


def run_tests(cfg: RepoConfig, image: str, checkout: Path, test_files: list[str], timeout: float) -> dict:
    """The hidden tests in a container, once. `test_report` says whether pytest wrote its report, `test_results`.

    pytest runs no test at all when one file fails to collect, unless it is told to go on, so the tests of the files
    that do collect get an outcome of their own. The exit code is not 0 either way, so no verdict depends on it.
    """
    report = checkout / JUNIT_FILE
    report.unlink(missing_ok=True)
    run = run_container(cfg, image, checkout, [*test_command(cfg, test_files), "--continue-on-collection-errors",
                                               f"--junitxml={MOUNT}/{JUNIT_FILE}"], timeout)
    output = run.stdout + run.stderr
    evidence = list(dict.fromkeys(line.strip()[:300] for line in output.splitlines() if NETWORK_ERROR.search(line)))
    check = {
        "outcome": run.test_outcome(),
        "run": run.summary(),
        "seconds": run.seconds,
        "log_tail": proc.tail(output, 1500),
        "network_evidence": evidence[:5],
        "counts": pytest_counts(output),
        "test_report": TestReport.NO_REPORT,
    }
    try:
        check["test_results"] = junit_results(report.read_text(errors="replace"))
        check["test_report"] = TestReport.RECORDED
    except (OSError, ElementTree.ParseError):
        pass
    report.unlink(missing_ok=True)
    return check
