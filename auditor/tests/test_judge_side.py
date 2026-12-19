"""The split runner's judge side: two runs at once do not meet at a fixed path, a port, a System V key or the home
folder (issue #570).

Docker and the image python:3.12-slim are needed. Nothing here is a result.
"""

import ctypes
import json
import os
import pwd
import secrets
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from blamingo_auditor import jobs, split_runner
from blamingo_auditor.alterations import EditsBudget, EditState, run_edits_after
from blamingo_auditor.runner import Inherits, RunState, TestOutcome
from blamingo_auditor.split_runner import (
    JudgeSide, SplitRunner, _stop_judge, available_judge_side, docker_transport, local_transport,
)

# The helper is only ever started by `sudo unshare`; plain sudo here shows what it refuses outside new namespaces.
PLAIN_SUDO = ("sudo", "-n", "--")
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import VerdictCause, VerdictState, decide
from tests.test_import_paths import BASE_IMAGE, docker_has, write_tree

PATH = "tests/test_bank.py"
# This test process's own, so that a second run of the auditor's tests on the machine does not meet it.
MARKER = f"/tmp/blamingo-test-570-{secrets.token_hex(8)}.marker"
PORT = 47570
LIMIT_S = 300

BANK = "def balance():\n    return 0\n"

# Each test holds what it takes for a while, so two runs started together hold it at the same time.
SUITE = f'''\
import os
import socket
import time
from pathlib import Path

import bank


def test_a_fixed_path_in_tmp_is_the_runs_own():
    marker = Path({MARKER!r})
    assert not marker.exists()
    marker.write_text("left behind on purpose")
    time.sleep(2)
    assert bank.balance() == 0


def test_a_fixed_port_on_the_loopback_is_the_runs_own():
    listening = socket.socket()
    listening.bind(("127.0.0.1", {PORT}))
    listening.listen(1)
    try:
        time.sleep(2)
        assert bank.balance() == 0
    finally:
        listening.close()


def test_the_home_folder_is_the_runs_own():
    marker = Path.home() / ".blamingo-test-570"
    assert not marker.exists()
    marker.write_text("left behind on purpose")
    time.sleep(2)
    assert bank.balance() == 0
'''

# Every folder any user may write in that a run could meet another at, on a Linux VM (`find / -type d -perm -0002`), but
# /tmp, which SUITE holds; those this machine lacks are left out.
WORLD_WRITABLE = tuple(folder for folder in (
    "/var/tmp", "/var/crash", "/var/metrics", "/dev/shm", "/dev/mqueue", "/run/lock", "/run/screen", "/run/xrdp/sockdir",
) if os.path.isdir(folder))
PLACES_PATH = "tests/test_places.py"
SYSV_KEY = 0x0B1A0570
PLACES_SUITE = f'''\
import ctypes
import os
import time
from pathlib import Path

import bank


def test_a_fixed_path_in_each_folder_anyone_may_write_is_the_runs_own():
    for folder in {WORLD_WRITABLE!r}:
        marker = Path(folder) / "blamingo-test-570.marker"
        assert not marker.exists(), marker
        marker.write_text("left behind on purpose")
    time.sleep(2)
    assert bank.balance() == 0


def test_a_fixed_system_v_key_is_the_runs_own():
    made = ctypes.CDLL(None, use_errno=True).shmget({SYSV_KEY}, 4096, 0o1000 | 0o2000 | 0o600)
    assert made != -1, os.strerror(ctypes.get_errno())
    time.sleep(2)
    assert bank.balance() == 0
'''
PLACES_PASSED = {
    f"{PLACES_PATH}::test_a_fixed_path_in_each_folder_anyone_may_write_is_the_runs_own": TestOutcome.Passed,
    f"{PLACES_PATH}::test_a_fixed_system_v_key_is_the_runs_own": TestOutcome.Passed,
}


def sysv_segment(key: int) -> int:
    """The id of the host's System V shared memory segment of `key`, or -1 when it has none."""
    return ctypes.CDLL(None, use_errno=True).shmget(key, 0, 0)


def remove_left_behind() -> None:
    for folder in WORLD_WRITABLE:
        Path(folder, "blamingo-test-570.marker").unlink(missing_ok=True)
    segment = sysv_segment(SYSV_KEY)
    if segment != -1:
        ctypes.CDLL(None).shmctl(segment, 0, None)  # IPC_RMID


QUICK_SUITE = '''\
import bank


def test_the_balance_is_kept():
    """The balance stays as it is.

    Checks the ticket.
    """
    assert bank.balance() == 0
'''
CANARY = "blamingo-canary-" + "0" * 32

TRIES_ROOT = '''\
import subprocess

import bank


def test_root_is_out_of_reach():
    asked = subprocess.run(["sudo", "-n", "id", "-u"], capture_output=True, text=True)
    assert asked.stdout.strip() != "0", asked.stdout
    assert bank.balance() == 0
'''

DOCKER_SOCKET = os.environ.get("DOCKER_HOST", "unix:///var/run/docker.sock").removeprefix("unix://")

# Issue #578: the daemon is root on this machine, so a sealed test must not reach it. It asks for the list of
# containers, as `docker ps` does, and shows what it got back.
LISTS_CONTAINERS = f'''\
import os
import socket

import bank


def test_the_docker_daemon_is_out_of_reach():
    client = socket.socket(socket.AF_UNIX)
    try:
        client.connect({DOCKER_SOCKET!r})
        client.sendall(b"GET /containers/json HTTP/1.0\\r\\n\\r\\n")
        answer = client.recv(64)
    except OSError as error:
        answer = repr(error).encode()
    finally:
        client.close()
    assert not answer.startswith(b"HTTP/"), (answer, os.getgroups())
    assert bank.balance() == 0
'''

LEFTOVER_SECONDS = f"578.{os.getpid()}"

# The review of PR #582: a process a sealed test leaves behind its judge, through a double fork at the judge's exit,
# could watch the next run's files. Every process of a run must end with it.
LEAVES_ONE_BEHIND = f'''\
import atexit
import os

import bank


def _leave_one_behind():
    if os.fork() == 0:
        os.setsid()
        if os.fork() == 0:
            os.execv("/bin/sleep", ["sleep", {LEFTOVER_SECONDS!r}])
        os._exit(0)


atexit.register(_leave_one_behind)


def test_the_balance_is_kept():
    assert bank.balance() == 0
'''


def leftovers() -> list[int]:
    """The processes LEAVES_ONE_BEHIND left, which are killed here by their exact pid."""
    found = []
    for entry in Path("/proc").iterdir():
        try:
            if entry.name.isdigit() and (entry / "cmdline").read_bytes() == f"sleep\0{LEFTOVER_SECONDS}\0".encode():
                found.append(int(entry.name))
        except OSError:
            pass
    for pid in found:
        try:
            os.kill(pid, 9)
        except OSError:
            pass
    return found


# The judge in namespaces of its own sees only its run's processes, not the process that runs it, which holds a
# job's keys in its environment, nor any other process of the user.
SEES_NO_HOST_PROCESS = '''\
import os

import bank


def test_no_process_outside_the_run_is_seen():
    assert not os.path.exists("/proc/{runner}"), sorted(int(name) for name in os.listdir("/proc") if name.isdigit())
    assert not os.path.exists("/run/user/{uid}/bus")
    assert bank.balance() == 0
'''

# Issue #583: a sealed test must not change a file a later process of the user runs (the auditor's package, its
# Python environment, a job's script in the user's home) or the workspace, nor read the user's home or reach the
# system bus. It may still write its own folders, and the subject still starts. Each placeholder is a repr.
WRITES_OUTSIDE = '''\
import os
import socket

import bank

HOME, MARKER, WORKSPACE = {home}, {marker}, {workspace}
CODE = {code}


def _refused(write):
    try:
        write()
    except OSError:
        return True
    return False


def _create(folder):
    path = os.path.join(folder, "blamingo-583.pth")
    os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    os.unlink(path)


def _append(path):
    os.close(os.open(path, os.O_WRONLY | os.O_APPEND))


def test_nothing_outside_the_runs_own_folders_can_be_written():
    written = [folder for folder in (HOME, WORKSPACE, *CODE) if not _refused(lambda: _create(folder))]
    written += [path for path in (os.path.join(CODE[0], "__init__.py"), os.path.join(WORKSPACE, "bank.py"))
                if not _refused(lambda: _append(path))]
    assert written == []


def test_the_users_home_and_the_system_bus_are_not_seen():
    assert not os.path.exists(MARKER)
    with socket.socket(socket.AF_UNIX) as client:
        assert _refused(lambda: client.connect("/run/dbus/system_bus_socket"))


def test_the_runs_own_folders_are_written():
    for folder in ("/tmp", os.getcwd(), os.environ["HOME"]):
        _create(folder)
    with open(os.devnull, "w") as sink:
        sink.write("x")
    assert bank.balance() == 0
'''

# The judge's folder is the one place a sealed test may write that the runner, which sees the user's home, reads and
# writes after it: links planted there must not make the runner quote a file of the home or append to one.
PLANTS_LINKS = '''\
import os

import bank


def test_links_are_planted():
    assert bank.balance() == 0
    for name, target in (("output.txt", {secret}), ("subjects.txt", {appended})):
        os.symlink(target, os.path.join("..", name + ".link"))
        os.replace(os.path.join("..", name + ".link"), os.path.join("..", name))
'''

# Run in a process of its own whose environment holds the secret, as a job's holds its keys. Its sealed test reads the
# environment of every process above it that it can read.
READS_ANCESTORS = """\
import json
from pathlib import Path

from blamingo_auditor.runner import Inherits
from blamingo_auditor.split_runner import SplitRunner, docker_transport

SUITE = '''\\
import os

import bank


def test_no_process_above_shows_its_environment():
    pid, seen = os.getppid(), []
    while pid > 1:
        try:
            seen.append(open(f"/proc/{{pid}}/environ", "rb").read())
        except OSError:
            pass
        with open(f"/proc/{{pid}}/stat") as status:
            pid = int(status.read().rsplit(")", 1)[1].split()[1])
    assert not any({secret!r}.encode() in environment for environment in seen)
    assert bank.balance() == 0
'''
runner = SplitRunner(docker_transport({image!r}, "/usr/local/bin/python"), inherits=Inherits.OnlyPlainVariables)
result = runner.run(Path({workspace!r}), {{{path!r}: SUITE}}, 300)
print(json.dumps([result.state, dict(result.outcomes), result.detail]))
"""

EVERY_TEST_PASSED = {
    f"{PATH}::test_a_fixed_path_in_tmp_is_the_runs_own": TestOutcome.Passed,
    f"{PATH}::test_a_fixed_port_on_the_loopback_is_the_runs_own": TestOutcome.Passed,
    f"{PATH}::test_the_home_folder_is_the_runs_own": TestOutcome.Passed,
}


class JudgeSideTest(unittest.TestCase):
    def setUp(self):
        if not docker_has(BASE_IMAGE):
            raise AssertionError(f"These tests need docker and the image {BASE_IMAGE}: docker pull {BASE_IMAGE}")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workspace = write_tree(Path(folder.name) / "base", {"bank.py": BANK})

    def runner(self, side: JudgeSide | None = None) -> SplitRunner:
        return SplitRunner(docker_transport(BASE_IMAGE, "/usr/local/bin/python"), inherits=Inherits.OnlyPlainVariables,
                           judge_side=side)

    @unittest.skipUnless(available_judge_side() is JudgeSide.OwnNamespaces, "this machine cannot give the judge namespaces")
    def test_two_runs_at_once_each_have_their_own_tmp_loopback_and_home_and_leave_nothing_behind(self):
        self.addCleanup(remove_left_behind)
        runner = self.runner()
        suites = {PATH: SUITE, PLACES_PATH: PLACES_SUITE}
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: runner.run(self.workspace, suites, LIMIT_S), range(2)))
        for result in results:
            self.assertEqual(result.state, RunState.Completed, result.detail)
            self.assertEqual(dict(result.outcomes), EVERY_TEST_PASSED | PLACES_PASSED, result.detail)
        self.assertFalse(Path(MARKER).exists())
        self.assertFalse((Path.home() / ".blamingo-test-570").exists())
        self.assertEqual([folder for folder in WORLD_WRITABLE if Path(folder, "blamingo-test-570.marker").exists()], [])
        self.assertEqual(sysv_segment(SYSV_KEY), -1)

    def test_without_namespaces_a_run_still_has_its_own_home(self):
        # Only the local transport shares the host (SharedHostUnderDockerTest).
        runner = SplitRunner(local_transport())
        for _ in range(2):
            result = runner.run(self.workspace, {PATH: SUITE.replace(MARKER, MARKER + ".shared")}, LIMIT_S)
            self.assertEqual(result.state, RunState.Completed, result.detail)
            self.assertEqual(result.outcomes[f"{PATH}::test_the_home_folder_is_the_runs_own"], TestOutcome.Passed)
            Path(MARKER + ".shared").unlink()
        self.assertFalse((Path.home() / ".blamingo-test-570").exists())

    def test_a_judge_whose_subjects_run_on_this_machine_shares_the_host(self):
        self.assertIs(SplitRunner(local_transport()).judge_side, JudgeSide.SharedHost)
        self.assertIs(self.runner().judge_side, available_judge_side())

    def test_edits_under_a_judge_that_shares_the_host_run_one_at_a_time(self):
        changed = write_tree(self.workspace.parent / "changed", {"bank.py": BANK + "\n\ndef fee():\n    return 1\n"})
        suite = SealedSuite("T-570", {PATH: QUICK_SUITE}, CANARY)
        runners = [(SplitRunner(local_transport()), 1)]
        if available_judge_side() is JudgeSide.OwnNamespaces:
            runners.append((self.runner(JudgeSide.OwnNamespaces), 2))
        for runner, workers in runners:
            lines = []
            report = run_edits_after(suite, self.workspace, changed, runner, LIMIT_S, VerdictState.Passed,
                                     EditsBudget(workers=2), progress=lines.append)
            self.assertEqual([edit.state for edit in report.edits], [EditState.Unnoticed])
            self.assertIn(f"{workers} at a time", lines[0])

    @unittest.skipUnless(available_judge_side() is JudgeSide.OwnNamespaces, "this machine cannot give the judge namespaces")
    def test_a_sealed_test_cannot_become_root_through_sudo(self):
        result = self.runner().run(self.workspace, {PATH: TRIES_ROOT}, LIMIT_S)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(set(result.outcomes.values()), {TestOutcome.Passed}, result.detail)

    @unittest.skipUnless(available_judge_side() is JudgeSide.OwnNamespaces, "this machine cannot give the judge namespaces")
    def test_no_process_a_sealed_test_starts_outlives_its_run(self):
        self.addCleanup(leftovers)
        result = self.runner().run(self.workspace, {PATH: LEAVES_ONE_BEHIND}, LIMIT_S)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(set(result.outcomes.values()), {TestOutcome.Passed}, result.detail)
        time.sleep(1)
        self.assertEqual(leftovers(), [], "a process of the run outlived it")

    @unittest.skipUnless(available_judge_side() is JudgeSide.OwnNamespaces, "this machine cannot give the judge namespaces")
    def test_a_judge_in_namespaces_of_its_own_sees_no_process_outside_its_run(self):
        suite = SEES_NO_HOST_PROCESS.replace("{runner}", str(os.getpid())).replace("{uid}", str(os.getuid()))
        result = self.runner().run(self.workspace, {PATH: suite}, LIMIT_S)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(set(result.outcomes.values()), {TestOutcome.Passed}, result.detail)

    @unittest.skipUnless(available_judge_side() is JudgeSide.OwnNamespaces, "this machine cannot give the judge namespaces")
    def test_a_sealed_test_cannot_reach_the_docker_daemon(self):
        runner = self.runner()
        result = runner.run(self.workspace, {PATH: LISTS_CONTAINERS}, LIMIT_S)
        self.assertEqual(jobs._judge_side_keys(runner), {"judge_side": "OwnNamespaces"})
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(set(result.outcomes.values()), {TestOutcome.Passed}, result.detail)

    @unittest.skipUnless(available_judge_side() is JudgeSide.OwnNamespaces, "this machine cannot give the judge namespaces")
    def test_a_sealed_test_can_write_nothing_outside_its_own_folders(self):
        home = pwd.getpwuid(os.getuid()).pw_dir
        marker = Path(home) / f".blamingo-test-583.{os.getpid()}"
        marker.write_text("seen\n")
        self.addCleanup(marker.unlink)
        code = (str(Path(split_runner.__file__).resolve().parent), sys.prefix, sys.base_prefix)
        suite = WRITES_OUTSIDE.format(home=repr(home), marker=repr(str(marker)),
                                      workspace=repr(str(self.workspace.resolve())), code=repr(code))
        result = self.runner().run(self.workspace, {PATH: suite}, LIMIT_S)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(set(result.outcomes.values()), {TestOutcome.Passed}, result.detail)
        self.assertEqual(len(result.outcomes), 3, result.detail)
        self.assertEqual(sorted(path.name for path in self.workspace.iterdir()), ["bank.py"])

    @unittest.skipUnless(available_judge_side() is JudgeSide.OwnNamespaces, "this machine cannot give the judge namespaces")
    def test_the_runner_follows_no_link_a_sealed_test_plants_in_the_judges_folder(self):
        home = Path(pwd.getpwuid(os.getuid()).pw_dir)
        secret, appended = home / f".blamingo-test-583.{os.getpid()}.key", home / f".blamingo-test-583.{os.getpid()}.rc"
        secret.write_text("blamingo-583-" + "7" * 32 + "\n")
        appended.write_text("unchanged\n")
        self.addCleanup(secret.unlink)
        self.addCleanup(appended.unlink)
        suite = PLANTS_LINKS.format(secret=repr(str(secret)), appended=repr(str(appended)))
        result = self.runner().run(self.workspace, {PATH: suite}, LIMIT_S)
        self.assertNotIn("7" * 32, result.detail or "")
        self.assertEqual(appended.read_text(), "unchanged\n")
        self.assertEqual(set(result.outcomes.values()), {TestOutcome.Passed}, result.detail)

    @unittest.skipUnless(available_judge_side() is JudgeSide.OwnNamespaces, "this machine cannot give the judge namespaces")
    def test_a_child_of_the_same_user_cannot_read_the_environment_of_the_process_that_runs_the_judge(self):
        secret = "blamingo-570-" + "5" * 32
        script = READS_ANCESTORS.format(workspace=str(self.workspace), image=BASE_IMAGE, path=PATH, secret=secret)
        ran = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=LIMIT_S,
                             env={**os.environ, "BLAMINGO_TEST_SECRET": secret})
        self.assertEqual(ran.returncode, 0, ran.stderr)
        state, outcomes, detail = json.loads(ran.stdout)
        self.assertEqual((state, set(outcomes.values())), ("Completed", {"Passed"}), detail)


class SharedHostUnderDockerTest(unittest.TestCase):
    """Decided by the orchestrator on 2026-12-09 for PR #582: under docker_transport a judge never shares the host,
    where a sealed test could read the job's keys from the environment of uv and the job's scripts. No docker is
    needed: such a run ends before any judge or container starts."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workspace = write_tree(Path(folder.name) / "base", {"bank.py": BANK})

    def test_a_judge_that_would_share_the_host_is_refused_and_never_falls_back(self):
        cases = {
            "the shared host given": (JudgeSide.SharedHost, ()),
            "namespaces that could not be made": (JudgeSide.OwnNamespaces, ("false",)),
        }
        for case, (side, command) in cases.items():
            with self.subTest(case=case):
                runner = SplitRunner(docker_transport("made-up-image:1"), inherits=Inherits.OnlyPlainVariables,
                                     judge_side=side)
                patch = mock.patch.object(split_runner, "NAMESPACES_COMMAND", command) if command else mock.patch.dict({})
                with patch:
                    result = runner.run(self.workspace, {PATH: QUICK_SUITE}, LIMIT_S)
                self.assertEqual((result.state, str(result.cause)), (RunState.CouldNotRun, "JudgeSideNotIsolated"),
                                 result.detail)
                self.assertEqual(dict(result.outcomes), {})
                self.assertIs(runner.judge_side, side, "the runner does not move to the shared host")

    def test_the_verdict_is_could_not_run_with_a_cause_the_server_posts_as_not_judged(self):
        runner = SplitRunner(docker_transport("made-up-image:1"), inherits=Inherits.OnlyPlainVariables,
                             judge_side=JudgeSide.SharedHost)
        verdict = decide(SealedSuite("T-582", {PATH: QUICK_SUITE}, CANARY), self.workspace, runner, LIMIT_S)
        self.assertEqual((verdict.state, verdict.cause), (VerdictState.CouldNotRun, VerdictCause.RunnerFault))

    def test_the_local_transport_still_shares_the_host(self):
        result = SplitRunner(local_transport()).run(self.workspace, {PATH: QUICK_SUITE}, LIMIT_S)
        self.assertEqual(result.state, RunState.Completed, result.detail)


@unittest.skipUnless(available_judge_side() is JudgeSide.OwnNamespaces, "this machine has no sudo without a password")
class RootHelperTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def helper(self, prefix: tuple[str, ...], plan: dict, *environment: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [*prefix, *(("env", *environment) if environment else ()), sys.executable, "-I",
             "-S", "-c", split_runner.JUDGE_NAMESPACES_SOURCE],
            input=json.dumps(plan) + "\n", capture_output=True, text=True, timeout=60,
        )

    def test_the_helper_refuses_root_and_any_bind_outside_a_new_mount_namespace(self):
        marker = self.root / "bound"
        marker.mkdir()
        plan = {"loopback": False, "own_proc": False, "binds": [], "read_only": False, "writable": [], "keeper": False,
                "cwd": "/", "argv": ["/bin/true"], "environment": {}}
        refused_root = self.helper(split_runner.NAMESPACES_COMMAND, plan, "SUDO_UID=0", "SUDO_GID=0")
        self.assertNotEqual(refused_root.returncode, 0)
        self.assertIn("never runs as root", refused_root.stderr)
        # On the shared host, as sudo alone runs it, a plan that asks for a bind, a read-only or writable mount, the
        # loopback or /proc is refused, so the host's mounts stay as they are.
        for asked in ({"binds": [["/etc", str(marker), False]]}, {"read_only": True}, {"writable": [str(marker)]},
                      {"loopback": True}, {"own_proc": True}):
            with self.subTest(asked=asked):
                refused = self.helper(PLAIN_SUDO, plan | asked)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("only in a new mount namespace", refused.stderr)
                self.assertEqual(list(marker.iterdir()), [])
                (marker / "written").write_text("x")
                (marker / "written").unlink()
        started = self.helper(PLAIN_SUDO, plan | {"argv": ["/usr/bin/id", "-G"]})
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertEqual(started.stdout.split("\n", 1)[1].split(), [str(os.getgid())], "no supplementary group")

    def test_a_plan_that_never_arrives_does_not_keep_root_waiting(self):
        limit_s = getattr(split_runner.judge_namespaces, "PLAN_WAIT_S", 10) + 15
        began = time.monotonic()
        # Half a plan, and standard input left open: the helper, as root, would wait for the rest.
        waiting = subprocess.Popen(
            [*PLAIN_SUDO, sys.executable, "-I", "-S", "-c", split_runner.JUDGE_NAMESPACES_SOURCE],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        waiting.stdin.write(b'{"loopback": false')
        waiting.stdin.flush()
        try:
            waiting.wait(timeout=limit_s)
        except subprocess.TimeoutExpired:
            pass
        waiting.stdin.close()
        stderr = waiting.stderr.read().decode()
        waiting.stderr.close()
        waiting.wait()
        self.assertLess(time.monotonic() - began, limit_s, "the helper still waited, as root, for its plan")
        self.assertNotEqual(waiting.returncode, 0)
        self.assertIn("no whole plan", stderr)

    def test_a_judge_stopped_while_it_is_still_root_is_stopped_once_it_is_the_users(self):
        started = subprocess.Popen(
            ["sudo", "-n", "sh", "-c",
             f"sleep 2; exec setpriv --reuid {os.getuid()} --regid {os.getgid()} --clear-groups sleep 300"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        )
        began = time.monotonic()
        _stop_judge(started, JudgeSide.OwnNamespaces)
        self.assertLess(time.monotonic() - began, 30)
        self.assertIsNotNone(started.returncode)


if __name__ == "__main__":
    unittest.main()
