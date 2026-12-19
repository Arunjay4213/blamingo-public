"""The stop check's parts that need no container and no Claude Code: its answers, its cap, its copy of the diff, and the
settings that give a session its hook. The repository is made up. tests/claude_probe.py runs the hook in a real session.
"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_engine import agent, git, stopcheck
from blamingo_engine.states import StopCheck, StopCheckDecision
from madeupkey import made_up_key_file

CHECKS = [{"name": "release-note", "source": "the repo's labeler", "command": ["true"], "config_paths": []}]


def checked(state: str, outcome: str = "Failed") -> dict:
    return {"state": state, "definitions": CHECKS, "diff_sha256": "0" * 16,
            "checks": [{"name": "release-note", "outcome": outcome, "run": {"kind": "Exited", "code": 1},
                        "output_tail": "no file under changes/\n"}]}


class Answers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.spec = {"log": str(Path(self.tmp.name) / "stop-checks.jsonl"), "cap": stopcheck.STOP_CHECK_CAP}

    def tearDown(self):
        self.tmp.cleanup()

    def fire(self, result: dict) -> tuple[dict, dict | None]:
        with mock.patch.object(stopcheck, "run_checks", return_value=result) as run:
            entry, answer = stopcheck.fire(self.spec, {"stop_hook_active": False})
        with open(self.spec["log"], "a") as log:
            log.write(json.dumps(entry) + "\n")
        self.ran = run.called
        return entry, answer

    def test_a_failing_check_sends_the_agent_back_with_its_output(self):
        entry, answer = self.fire(checked("Failed"))
        self.assertEqual(entry["decision"], StopCheckDecision.SENT_BACK)
        self.assertEqual(answer["decision"], "block")
        self.assertTrue(answer["reason"].startswith(stopcheck.SENT_BACK_TEXT))
        self.assertIn("Check `release-note` (the repo's labeler), exit 1:\nno file under changes/", answer["reason"])

    def test_passing_checks_and_a_gate_without_result_let_the_agent_stop(self):
        for state, decision in (("Passed", StopCheckDecision.PASSED), ("NotCompleted", StopCheckDecision.NOT_COMPLETED)):
            entry, answer = self.fire(checked(state, "Passed"))
            self.assertEqual((entry["decision"], answer), (decision, None))

    def test_after_the_cap_the_agent_stops_and_no_check_runs(self):
        for _ in range(stopcheck.STOP_CHECK_CAP):
            self.assertIsNotNone(self.fire(checked("Failed"))[1])
        entry, answer = self.fire(checked("Failed"))
        self.assertEqual((entry["decision"], answer, self.ran), (StopCheckDecision.CAP_REACHED, None, False))
        fired = [json.loads(line) for line in Path(self.spec["log"]).read_text().splitlines()]
        self.assertEqual(stopcheck.summary(fired), {"cap": 3, "fired": 4, "sent_back": 3, "last": "CapReached"})

    def test_an_error_of_the_hook_lets_the_agent_stop_and_errs_the_attempt(self):
        with mock.patch.object(stopcheck, "run_checks", side_effect=OSError("disk full")):
            entry, answer = stopcheck.fire(self.spec, {})
        self.assertEqual((entry["decision"], answer), (StopCheckDecision.ENGINE_ERROR, None))
        self.assertIn("disk full", stopcheck.not_run_as_set([entry], "success", False))

    def test_a_session_that_ended_its_turn_without_a_firing_did_not_get_the_check(self):
        self.assertIsNotNone(stopcheck.not_run_as_set([], "success", False))
        self.assertIsNone(stopcheck.not_run_as_set([], "error_max_turns", False))
        self.assertIsNone(stopcheck.not_run_as_set([], "success", True))


class DiffOfCopy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        repo = Path(self.tmp.name) / "repo"
        (repo / "pkg").mkdir(parents=True)
        (repo / "pkg/core.py").write_text("VALUE = 1\n")
        for args in (["init", "--quiet"], ["add", "--all"], [*git.SEAL_IDENTITY, "commit", "--quiet", "-m", "Base"]):
            subprocess.run(["git", *args], cwd=repo, env=git.GIT_ENV, check=True)
        commit = git.git("--git-dir", repo / ".git", "rev-parse", "HEAD").strip()
        self.work = Path(self.tmp.name) / "work"
        git.materialize(repo / ".git", commit, self.work, {})

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_copy_gives_the_diff_and_leaves_the_workspace_and_its_index_alone(self):
        (self.work / "pkg/core.py").write_text("VALUE = 2\n")
        (self.work / "pkg/new.py").write_text("NEW = 1\n")
        (self.work / "sub/.git").mkdir(parents=True)
        (self.work / "sub/.git/config").write_text("[core]\n\tfsmonitor = touch /tmp/planted\n")
        (self.work / "sub/file.py").write_text("X = 1\n")
        os.mkfifo(self.work / "pipe")
        index = git.git_dir(self.work) / "index"
        before = index.read_bytes()
        diff = git.diff_of_copy(self.work, Path(self.tmp.name) / "scratch")
        for path in ("pkg/core.py", "pkg/new.py", "sub/file.py"):
            self.assertIn(f"diff --git a/{path} b/{path}", diff)
        self.assertNotIn(".git/config", diff)
        self.assertNotIn("pipe", diff)
        self.assertEqual(index.read_bytes(), before)
        self.assertTrue((self.work / "sub/.git/config").exists())
        self.assertEqual(list((Path(self.tmp.name) / "scratch").iterdir()), [])


class Settings(unittest.TestCase):
    def test_repo_checks_adds_the_stop_hook_and_denies_writes_to_its_files(self):
        workspace = Path("/var/tmp/blamingo-work/0123456789ab/repo")
        with tempfile.TemporaryDirectory() as temp, made_up_key_file():
            files = agent.SessionFiles(Path(temp) / "session")
            plain = json.loads(files.settings())
            checked_settings = json.loads(files.settings(StopCheck.REPO_CHECKS, 900, workspace))
        self.assertNotIn("Stop", plain["hooks"])
        hook = checked_settings["hooks"]["Stop"][0]["hooks"][0]
        self.assertEqual(hook, {"type": "command", "command": "/var/tmp/blamingo-work/0123456789ab/repo.stop-check",
                                "args": [], "timeout": 900})
        deny = checked_settings["permissions"]["deny"]
        for tool in ("Edit", "Write"):
            for path in (stopcheck.program(workspace), files.folder.resolve(), agent.ENGINE_CODE):
                self.assertIn(f"{tool}(/{path})", deny)

    def test_the_program_starts_the_engine_without_the_key(self):
        with tempfile.TemporaryDirectory() as temp, mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-test-x"}):
            workspace = Path(temp) / "repo"
            spec = Path(temp) / "stop-check.json"
            task = {"id": "t-1", "base_commit": "0" * 40, "gate": {}}
            with mock.patch.object(stopcheck.gate, "is_current", return_value=True):
                stopcheck.write_spec(spec, mock.Mock(repo="o/r", gate=[]), mock.Mock(run_dir=Path(temp)), task, "a1",
                                     "img", "s", workspace, [], Path(temp) / "log", Path(temp) / "copy")
            text = stopcheck.program(workspace).read_text()
        self.assertIn(" -i ", text)
        self.assertIn(f"-I -m blamingo_engine.stopcheck {spec}", text)
        self.assertNotIn("sk-test-x", text)


if __name__ == "__main__":
    unittest.main()
