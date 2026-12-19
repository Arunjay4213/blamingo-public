"""`cases` and `case-checkout` on a made-up run with a stand-in for GitHub. No network, no container, nothing a result."""

import dataclasses
import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from blamingo_engine import cases, git
from blamingo_engine.config import load_repo_config
from blamingo_engine.states import CaseGrade, CaseSplit, CaseTree, CodeCut, HumanTextKind, HumanTextState, StatementSource
from blamingo_engine.store import RunPaths, write_json

TOOL_LINES = "Make the change described above in this repository, then stop. Each shell command you run is run by bash."
BASE_FILES = {
    "pyproject.toml": "[project]\nname = \"pkg\"\n",
    "src/pkg/__init__.py": "import os\n",
    "src/pkg/size.py": "def limit(size):\n    return size\n",
    "AGENTS.md": "Keep it short.\n",
}
HEAD_FILES = {
    "src/pkg/size.py": "def limit(size):\n    return min(size, MAXIMUM_SIZE)\n\n\nMAXIMUM_SIZE = 100\n",
    "tests/test_size.py": "import os\n\nfrom pkg.size import limit\n\n\ndef test_limit():\n    assert limit(500) == 100\n",
}
ISSUE_BODY = "A size of 500 is kept as it is.\n\n```\nassert limit(500) == 100\n```"
MERGED_AT = "2026-10-02T12:00:00Z"
TEMPLATE = "## Checklist\n\n- [ ] I added a release note\n"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def commit(repo: Path, files: dict[str, str], message: str) -> str:
    for path, content in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(content)
    subprocess.run(["git", "add", "--all"], cwd=repo, env=git.GIT_ENV, check=True)
    subprocess.run(["git", *git.SEAL_IDENTITY, "commit", "--quiet", "-m", message], cwd=repo, env=git.GIT_ENV, check=True)
    return git.git("rev-parse", "HEAD", cwd=repo).strip()


def user(login: str, kind: str = "User") -> dict:
    return {"login": login, "type": kind}


class StandInGitHub:
    """Answers the reads `cases` makes, from a fixed table, and counts them."""

    def __init__(self, answers: dict[str, list | dict]):
        self.answers = answers
        self.reads: list[str] = []

    def __call__(self, path: str) -> list | dict:
        self.reads.append(path)
        if path not in self.answers:
            raise subprocess.CalledProcessError(1, ["gh", "api", path], stderr=f"HTTP 404: Not Found ({path})")
        return self.answers[path]


def github(repo: str = "made-up/pkg") -> StandInGitHub:
    page = "?per_page=100&page=1"
    return StandInGitHub({
        f"repos/{repo}/issues/7": {"user": user("reporter"), "created_at": "2026-09-01T09:00:00Z"},
        f"repos/{repo}/issues/7/comments{page}": [
            {"user": user("maintainer"), "created_at": "2026-09-02T09:00:00Z", "body": "Yes, 100 is the right cap."},
        ],
        f"repos/{repo}/issues/12": {"user": user("author"), "created_at": "2026-10-01T09:00:00Z"},
        f"repos/{repo}/issues/12/comments{page}": [
            {"user": user("codecov[bot]", "Bot"), "created_at": "2026-10-01T09:05:00Z", "body": "Coverage went up."},
            {"user": user("maintainer"), "created_at": "2026-10-01T10:00:00Z",
             "body": "Please name the constant.\r\nLike this:\r\n```python\r\nMAXIMUM_SIZE = 100\r\n```\r\nThanks."},
            {"user": user("maintainer"), "created_at": "2026-10-05T10:00:00Z", "body": "Released in 1.2."},
        ],
        f"repos/{repo}/pulls/12/reviews{page}": [
            {"user": user("reviewer"), "submitted_at": "2026-10-01T11:00:00Z", "body": "", "state": "APPROVED"},
            {"user": user("reviewer"), "submitted_at": "2026-10-01T11:30:00Z", "body": "The cap reads well.\n```\nimport os\nprint(limit(5))\n```",
             "state": "COMMENTED"},
        ],
        f"repos/{repo}/pulls/12/comments{page}": [
            {"user": user("reviewer"), "created_at": "2026-10-01T11:10:00Z", "diff_hunk": "@@ -1,2 +1,2 @@\n-    return size",
             "body": "Shorter:\n```suggestion\n    return min(size, 100)\n```"},
            {"user": user("reviewer"), "created_at": "2026-10-01T11:20:00Z", "diff_hunk": "@@ -1,2 +1,5 @@",
             "body": "Is `return min(size, MAXIMUM_SIZE)` right for a negative size? See `limit`."},
        ],
    })


class CasesRun(unittest.TestCase):
    """A made-up repo with one merged pull request, its task, two graded attempts and one that errored."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        work = root / "source"
        work.mkdir()
        subprocess.run(["git", "init", "--quiet"], cwd=work, env=git.GIT_ENV, check=True)
        (work / ".github").mkdir()
        self.base = commit(work, {**BASE_FILES, ".github/pull_request_template.md": TEMPLATE}, "Base")
        self.head = commit(work, HEAD_FILES, "Cap the size")
        self.merged = commit(work, {"README.md": "pkg\n"}, "Another merge after it")
        self.paths = RunPaths(root / "made-up__pkg" / "v1")
        self.paths.repo_dir.mkdir(parents=True)
        subprocess.run(["git", "clone", "--quiet", "--bare", str(work), str(self.paths.mirror)], env=git.GIT_ENV,
                       check=True)
        self.cfg = dataclasses.replace(load_repo_config("tox-dev/tox"), repo="made-up/pkg",
                                       checkout_files={"src/pkg/_version.py": "__version__ = \"9.9\"\n"})

        def diff(*paths: str) -> str:
            return git.git("--git-dir", self.paths.mirror, "diff", "--binary", self.base, self.head, "--", *paths)

        self.statement_now = "Cap the size\n\nA size above 100 is capped.\n\nThis change is pull request #12."
        self.statement_before = "Cap the size\n\nA size above 100 is capped."
        agent_diff = ("diff --git a/src/pkg/size.py b/src/pkg/size.py\n--- a/src/pkg/size.py\n+++ b/src/pkg/size.py\n"
                      "@@ -1,2 +1,2 @@\n def limit(size):\n-    return size\n+    return min(size, 100)\n"
                      "diff --git a/AGENTS.md b/AGENTS.md\n--- a/AGENTS.md\n+++ b/AGENTS.md\n@@ -1 +1 @@\n"
                      "-Keep it short.\n+Keep it very short.\n")
        task = {
            "id": "made-up__pkg-12", "repo": "made-up/pkg",
            "pr": {"number": 12, "url": "https://github.com/made-up/pkg/pull/12", "title": "Cap the size",
                   "body": "Fixes #7\r\n\r\nCaps the size.\r\n\r\n## Checklist\r\n\r\n- [ ] I added a release note\r\n",
                   "author": "author", "merged_at": MERGED_AT, "head_sha": self.head, "merge_commit_sha": self.merged},
            "linked_issue": {"state": "Found", "number": 7, "url": "https://github.com/made-up/pkg/issues/7",
                             "title": "Sizes are not capped", "body": ISSUE_BODY},
            "authorship": {"state": "NotStated", "commits_read": 1},
            "base_commit": self.base,
            "changes": [{"path": "src/pkg/size.py", "status": "M", "kind": "source"},
                        {"path": "tests/test_size.py", "status": "A", "kind": "test"}],
            "gold_patch": diff("src/pkg/size.py"), "test_patch": diff("tests/test_size.py"),
            "statement": {"kind": "PullRequestWithInterface", "state": "Complete", "parts": [],
                          "text": self.statement_now},
            "status": {"state": "Validated"},
            "validation": {"image": {"tag": "blamingo-env/made-up__pkg:0123456789abcdef", "key": "0123456789abcdef",
                                     "state": "Ready", "image_id": "sha256:" + "a" * 64}},
            "attempts": [
                {"id": "attempt-1", "label": "opus-working", "number": 1, "model": "claude-opus-5-5",
                 "statement_sha256": sha(self.statement_now), "prompt": f"{self.statement_now}\n\n{TOOL_LINES}",
                 "variant": {"name": "none"}, "diff": agent_diff.split("diff --git a/AGENTS.md")[0],
                 "image": "blamingo-env/made-up__pkg:0123456789abcdef", "image_id": "sha256:" + "a" * 64,
                 "status": {"state": "Graded", "outcome": "Pass", "detail": "hidden tests passed"},
                 "grade_check": {"variant_paths_left_out": []}},
                {"id": "attempt-2", "label": "baseline", "number": 1, "model": "haiku",
                 "prompt": f"{self.statement_before}\n\n{TOOL_LINES}",
                 "variant": {"name": "short-agents", "sha256": "b" * 64}, "diff": agent_diff,
                 "status": {"state": "Graded", "outcome": "Fail", "detail": "hidden tests failed"},
                 "grade_check": {"variant_paths_left_out": ["AGENTS.md"]}},
                {"id": "attempt-3", "label": "baseline", "number": 2, "model": "haiku",
                 "status": {"state": "Errored", "reason": "Interrupted"}},
            ],
        }
        rejected = {**task, "id": "made-up__pkg-13", "attempts": [], "status": {"state": "Rejected",
                                                                              "reason": "NoTestChange"}}
        write_json(self.paths.run_file, {"repo": "made-up/pkg", "run_id": "v1",
                                         "split": {"working": ["made-up__pkg-12"], "held_out": []}})
        write_json(self.paths.task_file(task["id"]), task)
        write_json(self.paths.task_file(rejected["id"]), rejected)
        self.task = task

    def tearDown(self):
        self.tmp.cleanup()

    def export(self, fetch=None) -> tuple[dict, list[dict]]:
        summary = cases.export(self.cfg, self.paths, fetch or github())
        return summary, json.loads((self.paths.run_dir / cases.CASES_FILE).read_text())

    def test_one_case_per_exported_task_with_the_stored_fields(self):
        summary, written = self.export()
        self.assertEqual([c["task_id"] for c in written], ["made-up__pkg-12"])
        case = written[0]
        self.assertEqual((case["base_commit"], case["head_commit"], case["merged_commit"], case["merged_at"]),
                         (self.base, self.head, self.merged, MERGED_AT))
        self.assertEqual(case["split"], CaseSplit.WORKING)
        self.assertEqual(case["authorship"]["state"], "NotStated")
        self.assertEqual(summary["tasks"], 1)
        self.assertEqual(summary["attempts"], 2)
        self.assertEqual(summary["attempts_left_out"], {"Errored": 1})

    def test_the_ticket_is_the_statement_now_and_each_attempt_names_the_one_it_saw(self):
        _, [case] = self.export()
        self.assertEqual(case["ticket"], {"kind": "PullRequestWithInterface", "state": "Complete",
                                          "sha256": sha(self.statement_now), "text": self.statement_now})
        first, second = case["attempts"]
        self.assertEqual((first["statement_sha256"], first["statement_source"]),
                         (sha(self.statement_now), StatementSource.RECORDED))
        self.assertEqual((second["statement_sha256"], second["statement_source"]),
                         (sha(self.statement_before), StatementSource.FROM_PROMPT))
        self.assertEqual(case["statements_seen"], {sha(self.statement_before): self.statement_before})

    def test_a_recorded_sha_that_the_prompt_does_not_give_stops_the_export_before_any_read(self):
        self.task["attempts"][0]["statement_sha256"] = "c" * 64
        write_json(self.paths.task_file(self.task["id"]), self.task)
        fetch = github()
        with self.assertRaises(cases.StatementNotRecovered):
            cases.export(self.cfg, self.paths, fetch)
        self.assertEqual(fetch.reads, [])
        self.assertFalse((self.paths.run_dir / cases.CASES_FILE).exists())

    def test_attempts_carry_their_diff_grade_and_variant(self):
        _, [case] = self.export()
        first, second = case["attempts"]
        self.assertEqual([a["id"] for a in case["attempts"]], ["attempt-1", "attempt-2"])
        self.assertEqual((first["grade"], second["grade"]), (CaseGrade.PASSED, CaseGrade.FAILED))
        self.assertEqual((first["model"], second["model"]), ("claude-opus-5-5", "haiku"))
        self.assertEqual(second["diff"], self.task["attempts"][1]["diff"])
        self.assertEqual(second["variant"], {"name": "short-agents", "sha256": "b" * 64})
        self.assertEqual(second["variant_paths_left_out"], ["AGENTS.md"])
        self.assertEqual(second["image"], {"tag": "NotRecorded", "image_id": "NotRecorded"})

    def test_human_text_is_what_people_wrote_by_the_merge_in_order_without_code_of_the_change(self):
        _, [case] = self.export()
        human = case["human_text"]
        self.assertEqual(human["state"], HumanTextState.FETCHED)
        self.assertEqual(human["left_out"], {"bot_items": 1, "after_merge": 1})
        items = human["items"]
        self.assertEqual([i["kind"] for i in items], [
            HumanTextKind.ISSUE, HumanTextKind.ISSUE_COMMENT, HumanTextKind.PULL_REQUEST,
            HumanTextKind.PULL_REQUEST_COMMENT, HumanTextKind.REVIEW_COMMENT, HumanTextKind.REVIEW_COMMENT,
            HumanTextKind.REVIEW])
        self.assertEqual(items[0]["text"], f"Sizes are not capped\n\n{ISSUE_BODY}")
        self.assertEqual(items[0]["removed"], [])
        self.assertEqual((items[0]["author"], items[0]["at"]), ("reporter", "2026-09-01T09:00:00Z"))
        self.assertEqual(items[2]["text"], "Cap the size\n\nFixes #7\n\nCaps the size.")
        self.assertEqual(items[3]["text"], f"Please name the constant.\nLike this:\n{cases.CUT_MARK}\nThanks.")
        self.assertEqual([r["rule"] for r in items[3]["removed"]], [CodeCut.BLOCK_QUOTES_THE_CHANGE])
        self.assertEqual(items[4]["text"], f"Shorter:\n{cases.CUT_MARK}")
        self.assertEqual([r["rule"] for r in items[4]["removed"]], [CodeCut.SUGGESTION_BLOCK])
        self.assertEqual(items[5]["text"], f"Is {cases.CUT_MARK} right for a negative size? See `limit`.")
        self.assertEqual(items[6]["text"], "The cap reads well.\n```\nimport os\nprint(limit(5))\n```")
        self.assertEqual(items[6]["removed"], [])
        self.assertNotIn("diff_hunk", json.dumps(human))
        self.assertNotIn("return min(size", json.dumps(human))

    def test_a_fenced_block_that_quotes_no_line_of_the_change_is_kept(self):
        text = "It fails like this:\n```\nTraceback (most recent call last):\nValueError: too big\n```"
        self.assertEqual(cases.cut_code(text, {"return min(size, MAXIMUM_SIZE)"}), (text, []))

    def test_prose_and_a_single_name_are_kept_though_the_change_adds_them(self):
        lines = {"Sizes above the cap are capped to it.", "MAXIMUM_SIZE_ALLOWED,"}
        text = "Sizes above the cap are capped to it. It is `MAXIMUM_SIZE_ALLOWED,` in the list."
        self.assertEqual(cases.cut_code(text, lines), (text, []))

    def test_a_read_that_fails_is_recorded_on_its_task(self):
        fetch = github()
        del fetch.answers["repos/made-up/pkg/pulls/12/reviews?per_page=100&page=1"]
        _, [case] = self.export(fetch)
        self.assertEqual(case["human_text"]["state"], HumanTextState.FETCH_FAILED)
        self.assertIn("HTTP 404", case["human_text"]["detail"])

    def test_the_image_is_the_stored_one_and_the_one_the_config_builds_now(self):
        _, [case] = self.export()
        image = case["image"]
        self.assertEqual(image["stored"]["key"], "0123456789abcdef")
        self.assertEqual(image["stored"]["build_record"], {"state": "NotKept"})
        self.assertTrue(image["now"]["dockerfile"].startswith(f"FROM {self.cfg.base_image}\n"))
        self.assertEqual(image["now"]["tag"], f"blamingo-env/made-up__pkg:{image['now']['key']}")
        self.assertFalse(image["same_key"])

    def test_gold_and_attempt_checkouts(self):
        gold = Path(self.tmp.name) / "gold"
        cases.checkout(self.cfg, self.paths, self.task, CaseTree.GOLD, gold)
        self.assertEqual((gold / "src/pkg/size.py").read_text(), HEAD_FILES["src/pkg/size.py"])
        self.assertTrue((gold / "tests/test_size.py").exists())
        self.assertEqual((gold / "src/pkg/_version.py").read_text(), "__version__ = \"9.9\"\n")
        self.assertFalse((gold / "README.md").exists())
        self.assertFalse(git.git_dir(gold).exists())
        self.assertFalse((gold / ".git").exists())

        attempt = Path(self.tmp.name) / "attempt"
        cases.checkout(self.cfg, self.paths, self.task, CaseTree.ATTEMPT, attempt, "attempt-2")
        self.assertIn("return min(size, 100)", (attempt / "src/pkg/size.py").read_text())
        self.assertEqual((attempt / "AGENTS.md").read_text(), "Keep it short.\n")
        self.assertFalse((attempt / "tests/test_size.py").exists())

    def test_base_and_gold_without_tests_checkouts(self):
        base = Path(self.tmp.name) / "base"
        cases.checkout(self.cfg, self.paths, self.task, CaseTree.BASE, base)
        self.assertEqual({p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()},
                         {*BASE_FILES, ".github/pull_request_template.md", "src/pkg/_version.py"})
        self.assertEqual((base / "src/pkg/size.py").read_text(), BASE_FILES["src/pkg/size.py"])
        self.assertFalse(git.git_dir(base).exists())

        change = Path(self.tmp.name) / "change"
        cases.checkout(self.cfg, self.paths, self.task, CaseTree.GOLD_WITHOUT_TESTS, change)
        self.assertEqual((change / "src/pkg/size.py").read_text(), HEAD_FILES["src/pkg/size.py"])
        self.assertEqual((change / "src/pkg/_version.py").read_text(), "__version__ = \"9.9\"\n")
        self.assertFalse((change / "tests").exists())

    def test_a_checkout_into_a_folder_with_files_or_of_an_errored_attempt_is_refused(self):
        full = Path(self.tmp.name) / "full"
        full.mkdir()
        (full / "keep.txt").write_text("mine")
        with self.assertRaises(cases.CheckoutRefused):
            cases.checkout(self.cfg, self.paths, self.task, CaseTree.BASE, full)
        self.assertEqual((full / "keep.txt").read_text(), "mine")
        with self.assertRaises(cases.CheckoutRefused):
            cases.checkout(self.cfg, self.paths, self.task, CaseTree.ATTEMPT, Path(self.tmp.name) / "errored",
                           "attempt-3")


if __name__ == "__main__":
    unittest.main()
