"""A command of the engine stopped by SIGINT, SIGTERM or SIGHUP ends what it started. No container, agent or model.

`proc.run` starts every program in a session of its own, so no signal to the engine reaches it. The program here is
a stand-in for `docker run`: it writes its pid and sleeps, and `on_kill` stands in for the `docker kill` of
`sandbox.run_container`.
"""

import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from blamingo_engine import proc

ENGINE_COMMAND = """
import sys
from pathlib import Path
from blamingo_engine import proc

folder = Path(sys.argv[1])
proc.stop_on_signals()
try:
    proc.run(["bash", "-c", f"echo $$ > {folder}/pid; exec sleep 300"], cwd=folder,
             on_kill=lambda: (folder / "on_kill").touch())
finally:
    (folder / "finally").touch()
"""


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class StoppedBySignal(unittest.TestCase):
    def stopped_by(self, signum: signal.Signals, times: int = 1) -> None:
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            command = subprocess.Popen([sys.executable, "-c", ENGINE_COMMAND, temp],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(300):
                if (folder / "pid").exists() and (folder / "pid").read_text().strip():
                    break
                time.sleep(0.1)
            pid = int((folder / "pid").read_text())
            self.addCleanup(lambda: alive(pid) and os.kill(pid, signal.SIGKILL))
            for _ in range(times):
                command.send_signal(signum)
            command.wait(timeout=30)
            self.assertTrue((folder / "finally").exists(), "the command ended without running its clean-up")
            self.assertTrue((folder / "on_kill").exists(), "on_kill, the container's docker kill, did not run")
            self.assertFalse(alive(pid), "the program the command started runs on after it")

    def test_sigint(self):
        self.stopped_by(signal.SIGINT)

    def test_sigterm_as_kill_or_timeout_sends_it(self):
        self.stopped_by(signal.SIGTERM)

    def test_sighup_as_tmux_kill_session_sends_it(self):
        self.stopped_by(signal.SIGHUP)

    def test_two_hangups_as_the_terminal_and_uv_run_send_them(self):
        self.stopped_by(signal.SIGHUP, times=2)

    def test_two_interrupts_as_ctrl_c_under_uv_run_sends_them(self):
        self.stopped_by(signal.SIGINT, times=2)


def wait_for_pid(file: Path) -> int:
    for _ in range(300):
        if file.exists() and file.read_text().strip():
            return int(file.read_text())
        time.sleep(0.1)
    raise AssertionError(f"no pid in {file}")


class KilledHard(unittest.TestCase):
    """A SIGKILL of the engine, which no `finally` sees, as `kill -9` or the out-of-memory killer sends it (audit #233 d)."""

    def test_the_program_dies_with_the_engine(self):
        with tempfile.TemporaryDirectory() as temp:
            engine = subprocess.Popen([sys.executable, "-c", ENGINE_COMMAND, temp],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            pid = wait_for_pid(Path(temp, "pid"))
            self.addCleanup(lambda: alive(pid) and os.kill(pid, signal.SIGKILL))
            engine.kill()
            engine.wait(timeout=30)
            for _ in range(50):
                if not alive(pid):
                    break
                time.sleep(0.1)
            self.assertFalse(alive(pid), "the program the engine started runs on after a SIGKILL of the engine")


class OutputHeldOpen(unittest.TestCase):
    """A program that exits while a process it started still holds its output pipe (audit #233 h)."""

    def run_in_thread(self, cmd: list[str], folder: Path, timeout: float) -> dict:
        done: dict = {}

        def run() -> None:
            started = time.monotonic()
            done["result"] = proc.run(cmd, cwd=folder, timeout=timeout)
            done["seconds"] = time.monotonic() - started

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        thread.join(15)
        return done

    def test_a_child_left_in_the_group_is_killed_when_the_program_exits(self):
        with tempfile.TemporaryDirectory() as temp:
            done = self.run_in_thread(["bash", "-c", f"(echo $BASHPID > {temp}/child; exec sleep 60) & "
                                                      f"until [ -s {temp}/child ]; do sleep 0.05; done; echo out; exit 0"],
                                      Path(temp), 30)
            child = wait_for_pid(Path(temp, "child"))
            self.addCleanup(lambda: alive(child) and os.kill(child, signal.SIGKILL))
            self.assertIn("result", done, "proc.run waited for a child that holds its output pipe")
            self.assertEqual((done["result"].finish, done["result"].exit_code, done["result"].stdout),
                             (proc.Finish.EXITED, 0, "out\n"))
            self.assertLess(done["seconds"], 5)
            time.sleep(0.2)
            self.assertFalse(alive(child), "the child the program left running runs on")

    def test_a_process_that_left_the_group_is_not_waited_for_past_the_drain(self):
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(proc, "DRAIN_SECONDS", 1.0):
            done = self.run_in_thread(["bash", "-c", f"setsid bash -c 'echo $$ > {temp}/child; exec sleep 60' & "
                                                      f"until [ -s {temp}/child ]; do sleep 0.05; done; echo out"],
                                      Path(temp), 30)
            child = wait_for_pid(Path(temp, "child"))
            os.kill(child, signal.SIGKILL)
            self.assertIn("result", done, "proc.run waited for a process outside its group that holds its output pipe")
            self.assertEqual((done["result"].finish, done["result"].stdout), (proc.Finish.EXITED, "out\n"))
            self.assertLess(done["seconds"], 5)

    def test_a_program_that_cannot_start_exits_127(self):
        result = proc.run(["/no/such/program"], cwd=Path("/"))
        self.assertEqual(result.exit_code, 127)
        self.assertIn("No such file or directory", result.stderr)


class PythonWithoutPidfd(unittest.TestCase):
    """Issue #256, item 1: `proc.run` waits on `os.pidfd_open`, which some Python builds lack (the uv Python on WSL2).
    Before the fix the engine started its command and failed with AttributeError at its first program."""

    def test_the_engine_refuses_to_start_with_one_line(self):
        from blamingo_engine import cli
        with mock.patch.object(proc.os, "pidfd_open", None), \
                mock.patch.object(sys, "argv", ["blamingo-engine", "report", "--run", "/nonexistent/run"]), \
                self.assertRaises(SystemExit) as refused:
            cli.main()
        message = str(refused.exception.code)
        self.assertIn("os.pidfd_open", message)
        self.assertEqual(len(message.splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
