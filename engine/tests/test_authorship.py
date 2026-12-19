"""Authorship of a task's pull request, read from its body and its commits, on a made-up repository. No network."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from blamingo_engine import authorship, git
from blamingo_engine.states import NOT_RECORDED, Authorship


def commit(repo: Path, message: str) -> str:
    (repo / "f.txt").write_text(message)
    subprocess.run(["git", "add", "f.txt"], cwd=repo, env=git.GIT_ENV, check=True)
    subprocess.run(["git", *git.SEAL_IDENTITY, "commit", "--quiet", "-m", message], cwd=repo, env=git.GIT_ENV, check=True)
    return git.git("rev-parse", "HEAD", cwd=repo).strip()


class Authorship_(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.repo = Path(cls.tmp.name)
        subprocess.run(["git", "init", "--quiet"], cwd=cls.repo, env=git.GIT_ENV, check=True)
        cls.base = commit(cls.repo, "Base")
        cls.plain = commit(cls.repo, "Fix the parser")
        cls.claude = commit(cls.repo, "Fix the parser\n\nCo-Authored-By: Claude Opus 4.6 <noreply@anthropic.com>")
        cls.mirror = cls.repo / ".git"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def task(self, body: str, head: str) -> dict:
        return {"id": "t-1", "base_commit": self.base, "pr": {"body": body, "head_sha": head}}

    def test_a_body_that_says_claude_wrote_it(self):
        found = authorship.read(self.mirror, self.task("Adds a flag.\n\n🤖 Generated with [Claude Code](https://x)", self.plain))
        self.assertEqual((found["state"], found["agent"], found["source"]), (Authorship.AGENT_WRITTEN, "Claude", "pr_body"))
        self.assertIn("Generated with [Claude Code]", found["evidence"])

    def test_a_commit_trailer_when_the_body_says_nothing(self):
        found = authorship.read(self.mirror, self.task("Adds a flag.", self.claude))
        self.assertEqual((found["state"], found["source"]), (Authorship.AGENT_WRITTEN, f"commit {self.claude[:12]}"))
        self.assertIn("noreply@anthropic.com", found["evidence"])

    def test_another_agent(self):
        found = authorship.read(self.mirror, self.task("See https://chatgpt.com/codex/tasks/task_e_1", self.plain))
        self.assertEqual((found["state"], found["agent"]), (Authorship.AGENT_WRITTEN, "Codex"))

    def test_nothing_said_is_not_stated_and_an_unreadable_head_is_named(self):
        self.assertEqual(authorship.read(self.mirror, self.task("Mentions claude, the model.", self.plain)),
                         {"state": Authorship.NOT_STATED, "commits_read": 1})
        self.assertEqual(authorship.read(self.mirror, self.task("", "0" * 40))["state"], Authorship.COMMITS_NOT_READ)

    def test_results_split_by_authorship(self):
        written = {"id": "a", "authorship": {"state": Authorship.AGENT_WRITTEN, "agent": "Claude"}}
        unknown = {"id": "b"}
        split = authorship.split([(written, True), (written, False), (unknown, True)])
        self.assertEqual(split, {Authorship.AGENT_WRITTEN: {"tasks": 1, "graded_attempts": 2, "attempts_passed": 1},
                                 NOT_RECORDED: {"tasks": 1, "graded_attempts": 1, "attempts_passed": 1}})


if __name__ == "__main__":
    unittest.main()
