"""Calls of one attempt that run at once, through the engine's shell as Claude Code starts it, in real containers.

Claude Code keeps the shell process of a background command running, so the agent's next command starts beside it.
Needs Docker and the base image of the marshmallow config; no agent, no model. The workspace is an empty folder.

No test compares a time with a budget: a container takes seconds longer to start on a loaded machine.
A call that must still run while another ends waits for a file the test makes once it has seen that end.
A wrong ordering then ends the waiting call at its time limit, which the test sees.
"""

import contextlib
import dataclasses
import io
import json
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

from blamingo_engine import agentcall, sandbox
from blamingo_engine.config import load_repo_config
from blamingo_engine.states import Environment, RunEnd, ShellAccess

CFG = load_repo_config("marshmallow-code/marshmallow")
IMAGE_IS_HERE = subprocess.run(["docker", "image", "inspect", CFG.base_image], capture_output=True).returncode == 0
RELEASE = "release"
WAIT_FOR_RELEASE = f"until [ -e {RELEASE} ]; do sleep 0.1; done"
LONG_CALL = f"touch long-started; {WAIT_FOR_RELEASE}; echo long done"
# The second call of the time-limit test starts halfway to the first one's limit: it is running when that limit
# comes, and its own limit comes half a limit later, so each side has 10 s for a slow container start.
TIME_LIMIT_SECONDS = 20
# Only how long to look for a file before the test gives up; a call that makes it in time does not depend on it.
WAIT_FOR_FILE_SECONDS = 60


def as_claude_code(line: str) -> list[str]:
    """The arguments Claude Code 2.1.326 passes its shell for one Bash command, a background one too."""
    quoted = "'" + line.replace("'", "'\"'\"'") + "'"
    return ["-c", f"shopt -u extglob 2>/dev/null || true && eval {quoted} < /dev/null && pwd -P >| /tmp/claude-0000-cwd"]


@unittest.skipUnless(IMAGE_IS_HERE, f"needs Docker and the image {CFG.base_image}")
class CallsAtOnce(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir="/var/tmp")
        self.calls_log = Path(self.tmp.name) / "calls.jsonl"
        self.addCleanup(self.tmp.cleanup)

    def shell(self, environment: Environment, call_seconds: int = 60) -> Path:
        """A shell of a new session with its own empty workspace, so each subtest starts from nothing."""
        self.session = f"overlap-{uuid.uuid4().hex[:8]}"
        self.workspace = Path(self.tmp.name) / f"workspace-{self.session}"
        self.workspace.mkdir()
        tools = Path(self.tmp.name) / f"tools-{self.session}"
        self.addCleanup(agentcall.remove_tools, tools)
        self.addCleanup(sandbox.kill_session, self.session)
        cfg = dataclasses.replace(CFG, test_timeout_seconds=call_seconds)
        shell = agentcall.write_shell(tools, cfg, cfg.base_image, self.workspace, self.calls_log, self.session,
                                      ShellAccess.CONTAINER_SHELL, environment)
        if environment is Environment.BARE:
            sandbox.start_environment(cfg, cfg.base_image, self.workspace, self.session,
                                      agentcall.background_output_dir(self.workspace))
        return shell

    def start(self, shell: Path, line: str) -> subprocess.Popen:
        return subprocess.Popen([shell, *as_claude_code(line)], cwd=self.workspace, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def output(self, shell: Path, line: str) -> str:
        return self.start(shell, line).communicate()[0]

    def wait_for(self, name: str) -> None:
        """Wait until a call has made the file `name` in the workspace, that is until it has begun its line."""
        for _ in range(WAIT_FOR_FILE_SECONDS * 10):
            if (self.workspace / name).exists():
                return
            time.sleep(0.1)
        self.fail(f"no call made {name} in {WAIT_FOR_FILE_SECONDS} s")

    def release(self) -> None:
        (self.workspace / RELEASE).touch()

    def calls(self) -> dict[str, dict]:
        return {call["line"]: call for call in map(json.loads, self.calls_log.read_text().splitlines())}

    def short_call_beside_a_long_one(self, environment: Environment) -> None:
        shell = self.shell(environment)
        long_call = self.start(shell, LONG_CALL)
        self.wait_for("long-started")
        self.assertEqual(self.output(shell, "echo short done"), "short done\n")
        # The long call waits for the release, so a short call that waited behind it ends only after its time limit.
        self.assertIsNone(long_call.poll(), "the short call ended only after the long one")
        self.release()
        # The end of the short call did not stop the long one.
        self.assertEqual(long_call.communicate()[0], "long done\n")
        self.assertEqual(long_call.returncode, 0)

    def test_a_file_moved_out_of_the_workspace_is_named_when_the_call_ends(self):
        # Audit of 2026-11-19, part 4, item 4 (lost_files.py): tox 4332's agent moved a source file to /tmp to test
        # without it, the next call's /tmp was empty, and the diff deleted the file, with nothing said.
        self.session = f"overlap-{uuid.uuid4().hex[:8]}"
        self.workspace = Path(self.tmp.name) / f"workspace-{self.session}"
        (self.workspace / "pkg").mkdir(parents=True)
        (self.workspace / "pkg/core.py").write_text("x = 1\n")
        tools = Path(self.tmp.name) / f"tools-{self.session}"
        self.addCleanup(agentcall.remove_tools, tools)
        self.addCleanup(sandbox.kill_session, self.session)
        shell = agentcall.write_shell(tools, CFG, CFG.base_image, self.workspace, self.calls_log, self.session,
                                      ShellAccess.CONTAINER_SHELL, Environment.PREPARED)
        said = self.output(shell, "mv pkg/core.py /tmp/core.py && ls /tmp")
        self.assertIn("core.py\n", said)
        self.assertIn("1 file(s) of the repository are gone from the workspace: pkg/core.py.", said)
        self.assertIn("/tmp included, is kept after a call", said)
        self.assertEqual(self.calls()["mv pkg/core.py /tmp/core.py && ls /tmp"]["files_gone"], ["pkg/core.py"])
        self.assertNotIn("blamingo:", self.output(shell, "echo next"), "a call that removes nothing says nothing")

    def test_prepared_a_short_call_does_not_wait_for_a_long_one(self):
        self.short_call_beside_a_long_one(Environment.PREPARED)

    def test_bare_a_short_call_does_not_wait_for_a_long_one(self):
        self.short_call_beside_a_long_one(Environment.BARE)

    def test_bare_the_end_of_a_call_stops_its_own_processes_and_an_idle_container_runs_nothing(self):
        shell = self.shell(Environment.BARE)
        long_call = self.start(shell, LONG_CALL)
        self.wait_for("long-started")
        # One process keeps the call's environment, and one drops it, as a test that starts a server may.
        self.output(shell, "sleep 301 & env -i /bin/sleep 302 & echo left two")
        beside = self.output(shell, "cat /proc/[0-9]*/cmdline | tr '\\0' ' '")
        self.assertNotIn("sleep 301", beside)
        self.assertIn("sleep 302", beside)
        self.assertIn("touch long-started", beside)
        self.release()
        self.assertEqual(long_call.communicate()[0], "long done\n")
        idle = self.output(shell, "cat /proc/[0-9]*/cmdline | tr '\\0' ' '")
        self.assertNotIn("sleep 302", idle)

    def test_bare_a_call_at_its_time_limit_does_not_stop_another(self):
        shell = self.shell(Environment.BARE, call_seconds=TIME_LIMIT_SECONDS)
        over = self.start(shell, "touch over-started; sleep 300")
        self.wait_for("over-started")
        time.sleep(TIME_LIMIT_SECONDS / 2)
        beside = self.start(shell, f"touch beside-started; {WAIT_FOR_RELEASE}; echo beside done")
        self.wait_for("beside-started")
        self.assertIsNone(over.poll(), "the second call began only after the first one's time limit")
        over.communicate()
        self.assertEqual(over.returncode, 124)
        self.release()
        self.assertEqual(beside.communicate()[0], "beside done\n")
        calls = self.calls()
        self.assertEqual(calls["touch over-started; sleep 300"]["end"]["kind"], "TimedOut")
        self.assertEqual(calls[f"touch beside-started; {WAIT_FOR_RELEASE}; echo beside done"]["end"],
                         {"kind": "Exited", "code": 0})

    def test_a_call_passes_its_output_on_as_it_comes_and_reads_the_background_output_folder_only(self):
        for environment in Environment:
            with self.subTest(environment=environment):
                shell = self.shell(environment)
                folder = agentcall.background_output_dir(self.workspace)
                (folder / "task.output").write_text("from Claude Code\n")
                call = self.start(shell, f"cat {folder}/task.output; touch {folder}/x 2>&1; {WAIT_FOR_RELEASE}; echo end")
                self.assertEqual(call.stdout.readline(), "from Claude Code\n")
                self.assertIn("Read-only file system", call.stdout.readline())
                # The call waits for the release, so output held back to its end comes only after its time limit.
                self.assertIsNone(call.poll(), "the output came only once the call had ended")
                self.release()
                self.assertEqual(call.communicate()[0], "end\n")

    def test_three_calls_started_together_end_together(self):
        for environment in Environment:
            with self.subTest(environment=environment):
                shell = self.shell(environment)
                # Each call waits until all three have begun, so calls run one after another end at their time limit.
                calls = [self.start(shell, f"touch started-{number}; until [ $(ls started-* | wc -l) -eq 3 ]; "
                                           f"do sleep 0.1; done; echo {number}") for number in range(3)]
                self.assertEqual([call.communicate()[0] for call in calls], ["0\n", "1\n", "2\n"])


class FilesGone(unittest.TestCase):
    """The engine's own shell program on a workspace, with each call's container stood in by `bash -c` on the host and
    a new empty folder for the call's /tmp, as each call's new container has. No Docker."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.workspace = root / "workspace"
        (self.workspace / "pkg").mkdir(parents=True)
        (self.workspace / "pkg/core.py").write_text("x = 1\n")
        self.tools = root / "tools"
        self.calls_log = root / "calls.jsonl"
        agentcall.write_shell(self.tools, CFG, "image", self.workspace, self.calls_log, "session",
                              ShellAccess.CONTAINER_SHELL, Environment.PREPARED)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(agentcall.remove_tools, self.tools)

    def run_container(self, cfg, image, workspace, command, timeout, **kw) -> sandbox.ContainerRun:
        with tempfile.TemporaryDirectory(dir=self.tmp.name) as call_tmp:
            done = subprocess.run(["bash", "-c", command[-1].replace("/tmp/", f"{call_tmp}/")], cwd=workspace,
                                  capture_output=True, text=True)
        return sandbox.ContainerRun(RunEnd.EXITED, done.returncode, "", done.stdout, done.stderr, 0.1)

    def call(self, line: str) -> str:
        said = io.StringIO()
        with (mock.patch.object(agentcall, "run_container", self.run_container),
              mock.patch.object(sys, "argv", ["agentcall", str(self.tools / "spec.json"), "--line", line]),
              contextlib.redirect_stdout(said), contextlib.redirect_stderr(said)):
            with self.assertRaises(SystemExit):
                agentcall.main()
        return said.getvalue()

    def test_a_file_made_in_an_earlier_call_and_moved_out_is_named(self):
        # The review of 2026-11-19, item I (v4_files_gone.py): a file the agent wrote in one call and moved to /tmp in
        # the next was lost with nothing said, because only the repository's own files were listed.
        self.call("mv pkg/core.py /tmp/core.py")
        self.assertEqual(self.call("printf 'y = 2\\n' > pkg/helper.py"), "")
        said = self.call("mv pkg/helper.py /tmp/helper.py")
        self.assertIn("1 file(s) you made in an earlier call are no longer at their paths: pkg/helper.py.", said)
        self.assertIn("/tmp included, is kept after a call", said)
        self.assertNotIn("of the repository", said)
        gone = [json.loads(line).get("files_gone") for line in self.calls_log.read_text().splitlines()]
        self.assertEqual(gone, [["pkg/core.py"], None, ["pkg/helper.py"]])
        self.assertEqual(self.call("true"), "", "a call that removes nothing says nothing")


if __name__ == "__main__":
    unittest.main()
