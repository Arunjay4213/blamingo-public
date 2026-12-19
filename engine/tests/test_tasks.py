"""Mine, the leak check, the fairness check, Split and `recheck` on a made-up repository.

Nothing here is a result, no model is called and no container runs.
"""

import ast
import contextlib
import dataclasses
import hashlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_engine import (coverage, fairness, git, images, mine, proc, prompttext, recheck, report, rewrite, runset,
                             split, statement, states, suite, testreading, tickets, validate, variants, workspace)
from blamingo_engine.agent import AttemptSpec, Limits, prompt_for
from blamingo_engine.config import is_test_module, load_agent_config, load_repo_config
from blamingo_engine.states import (CandidateState, LinkedIssue, PromptCoverage, RejectReason, StatementKind,
                                    StatementState)
from blamingo_engine.store import RunPaths, read_json, write_json
from madeupkey import made_up_key_file

REPO = "made-up/pkg"
BASE_FILES = {
    "pkg/__init__.py": "",
    "pkg/core.py": "def load(name):\n    return name\n",
    "pkg/cli.py": "OPTIONS = ['--order-by', '--limit']\n",
    "pkg/client.py": "class Client:\n    pass\n",
    "policy.yml": "filters:\n  - type: value\n    key: Name\n",
    "tests/conftest.py": "import pytest\n",
    "tests/test_core.py": "from pkg.core import load\n\n\ndef test_load():\n    assert load('a') == 'a'\n",
}
CFG = dataclasses.replace(
    load_repo_config("marshmallow-code/marshmallow"), repo=REPO, prompt_source="pr_and_issue",
    test_globs=["tests/*"], runnable_test_globs=["tests/test_*.py", "tests/*/test_*.py"], source_globs=["pkg/*"],
    base_branches=[], exclude=[], unsupported_globs=[], public_json_sources=[])
PASSED_VALIDATION = {"checks": [
    {"name": "BASE", "outcome": "Passed"}, {"name": "RED1", "outcome": "Failed", "log_tail": "FAILED tests/test_core.py"},
    {"name": "RED2", "outcome": "Failed", "log_tail": "FAILED tests/test_core.py::test_load_all\n1 failed"},
    {"name": "GOLD1", "outcome": "Passed"}, {"name": "GOLD2", "outcome": "Passed"}]}


class MadeUpRepo(unittest.TestCase):
    """A repository with one base commit. Each test adds the commits of the pull requests it needs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.source = Path(self.tmp.name) / "made-up__pkg" / "source"
        self.write(BASE_FILES)
        self.run_git("init", "--quiet", "--initial-branch", "main")
        self.base = self.commit("Base")
        self.paths = RunPaths(self.source.parent / "v1")
        self.paths.tasks.mkdir(parents=True)
        write_json(self.paths.run_file, {"repo": REPO, "run_id": "v1"})

    def run_git(self, *args: str) -> str:
        return subprocess.run(["git", *git.SEAL_IDENTITY, *args], cwd=self.source, env=git.GIT_ENV, check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, files: dict[str, str]) -> None:
        for path, content in files.items():
            (self.source / path).parent.mkdir(parents=True, exist_ok=True)
            (self.source / path).write_text(content)

    def commit(self, message: str) -> str:
        self.run_git("add", "--all")
        self.run_git("commit", "--quiet", "-m", message)
        return self.run_git("rev-parse", "HEAD")

    def pull_request(self, number: int, files: dict[str, str], title: str, body: str, issue: dict | None = None) -> dict:
        """A task as Mine builds it, from a commit on top of the base. `issue` stands for the issue Mine fetched."""
        self.run_git("checkout", "--quiet", "-B", f"pr-{number}", self.base)
        self.write(files)
        head = self.commit(title)
        git.git("clone", "--bare", "--quiet", self.source, self.paths.mirror) if not self.paths.mirror.exists() else \
            git.git("--git-dir", self.paths.mirror, "fetch", "--quiet", "origin", "+refs/heads/*:refs/heads/*")
        task = mine.build_task(CFG, self.paths.mirror, {
            "number": number, "html_url": f"https://example.invalid/{number}", "title": title, "body": body,
            "user": {"login": "someone"}, "merged_at": "2026-01-01T00:00:00Z", "merge_commit_sha": head,
            "head": {"sha": head}, "base": {"sha": self.base, "ref": "main"}})
        if issue:
            task["linked_issue"] = {"state": LinkedIssue.FOUND, "number": 7, "url": "https://example.invalid/7", **issue}
        return task

    def save(self, *tasks: dict) -> None:
        for task in tasks:
            write_json(self.paths.task_file(task["id"]), task)

    def task(self, number: int) -> dict:
        return read_json(self.paths.task_file(f"made-up__pkg-{number}"))


LOAD_ALL = {
    "pkg/core.py": ("def load(name):\n    return name\n\n\ndef load_all(names):\n    loaded = []\n"
                    "    for name in names:\n        if name in loaded:\n            continue\n"
                    "        loaded.append(load(name))\n    return loaded\n"),
    "tests/test_core.py": ("from pkg.core import load, load_all\n\n\ndef test_load():\n    assert load('a') == 'a'\n\n\n"
                           "def test_load_all():\n    assert load_all(['a', 'b']) == ['a', 'b']\n"),
}


class LeakCheck(MadeUpRepo):
    def test_quoted_code_that_starts_with_a_dash_and_is_in_the_base_tree_is_not_new_fix_code(self):
        task = self.pull_request(
            1, {"pkg/cli.py": "OPTIONS = ['--order-by', '--limit']\n\n\ndef order(args):\n    return '--order-by' in args\n",
                "tests/test_core.py": BASE_FILES["tests/test_core.py"] + "\n\ndef test_order():\n    assert True\n"},
            "Read the order option", "The command should read `--order-by` from its arguments.")
        self.assertEqual(task["prompt_check"]["fix_code_spans"], [])
        self.assertEqual(task["prompt_check"]["score"], 0.0)
        self.assertEqual(task["status"]["state"], CandidateState.CANDIDATE)

    def test_quoted_yaml_list_item_in_the_base_tree_is_not_new_fix_code(self):
        task = self.pull_request(
            2, {"pkg/core.py": "def load(name):\n    return name\n\n\nEXAMPLE = '''\n  - type: value\n'''\n",
                "tests/test_core.py": BASE_FILES["tests/test_core.py"] + "\n\ndef test_example():\n    assert True\n"},
            "Add an example", "An example filter:\n\n```\n  - type: value\n```\n")
        self.assertEqual(task["prompt_check"]["fix_code_spans"], [])

    def test_a_failed_search_of_the_base_tree_is_an_error_not_a_missing_name(self):
        self.pull_request(3, LOAD_ALL, "Add load_all", "Add it.")
        with self.assertRaises(git.GitError):
            git.tree_has_text(self.paths.mirror, "0" * 40, "--order-by", word=True)


class TestModules(unittest.TestCase):
    def test_a_helper_file_in_a_test_folder_is_not_a_test_module(self):
        globs = ["tests/test_*.py", "tests/*/test_*.py"]
        for path in ("tests/test_s3/conftest.py", "tests/test_core/utilities.py", "tests/test_appmesh/data.py",
                     "tests/test_batch/__init__.py"):
            self.assertFalse(is_test_module(path, globs), path)
        for path in ("tests/test_core.py", "tests/test_s3/test_server.py", "tests/a/b/test_deep.py"):
            self.assertTrue(is_test_module(path, globs), path)

    def test_globs_that_match_on_a_suffix_still_work(self):
        globs = ["test/unittests/*test_*.py", "test/unittests/*_test.py"]
        self.assertTrue(is_test_module("test/unittests/model/info_test.py", globs))
        self.assertFalse(is_test_module("test/unittests/model/conftest.py", globs))
        self.assertFalse(is_test_module("test/functional/info_test.py", globs))


class MineTestModules(MadeUpRepo):
    def test_mine_leaves_a_changed_helper_out_of_the_tests_to_run(self):
        task = self.pull_request(4, {**LOAD_ALL, "tests/conftest.py": "import pytest\n\nVALUE = 1\n"}, "Add load_all", "Add it.")
        self.assertEqual(task["tests_to_run"], ["tests/test_core.py"])


class Prompt(MadeUpRepo):
    ISSUE = {"title": "How do I load several names?", "body": "Is there a way to load more than one name in a call?"}

    def test_the_prompt_is_the_pull_request_text_followed_by_the_issue_it_closes(self):
        task = self.pull_request(5, LOAD_ALL, "Add load_all", "Adds `load_all(names)`, which loads each name.", self.ISSUE)
        prompt = statement.compose_request(CFG, task["pr"], task["linked_issue"], {})
        self.assertEqual([part["source"] for part in prompt["parts"]], ["pull_request", "issue"])
        self.assertEqual(prompt["source"], "pr_and_issue")
        self.assertEqual(prompt["title"], "Add load_all")
        self.assertTrue(prompt["body"].startswith("Adds `load_all(names)`, which loads each name."))
        self.assertIn("The issue this pull request closes (#7): How do I load several names?", prompt["body"])
        self.assertTrue(prompt["body"].endswith(self.ISSUE["body"]))

    def test_without_an_issue_the_prompt_is_the_pull_request_text(self):
        task = self.pull_request(6, LOAD_ALL, "Add load_all", "Adds `load_all(names)`.")
        self.assertEqual(task["prompt"], {
            "source": "pr", "title": "Add load_all", "body": "Adds `load_all(names)`.", "removed": [],
            "parts": [{"source": "pull_request", "text": "Add load_all\n\nAdds `load_all(names)`."}]})

    def test_recheck_gives_a_task_with_an_issue_only_prompt_the_pull_request_text_and_restores_it(self):
        """The stored state of the old rule: the issue replaced the pull request text, so the test's name was hidden."""
        task = self.pull_request(7, LOAD_ALL, "Add load_all", "Adds `load_all(names)`, which loads each name.", self.ISSUE)
        task["prompt"] = {"source": "issue", **self.ISSUE}
        task["fairness_check"] = fairness.check(self.paths.mirror, task, [])
        self.assertEqual(fairness.rejection(task["fairness_check"])[0], RejectReason.HIDDEN_NAME)
        states.accept(task)
        task["validation"] = PASSED_VALIDATION
        states.reject_validated(task, *fairness.rejection(task["fairness_check"]))
        never_validated = self.pull_request(8, LOAD_ALL, "Add load_all", "Adds `load_all(names)`.", self.ISSUE)
        never_validated["prompt"] = {"source": "issue", **self.ISSUE}
        states.reject(never_validated, RejectReason.HIDDEN_NAME, "tests need `load_all`")
        self.save(task, never_validated)
        run = read_json(self.paths.run_file)
        run["split"] = {"seed": 1, "held_out_fraction": 0.5, "working": [], "held_out": [],
                        "assigned": {task["id"]: "held_out"}}
        write_json(self.paths.run_file, run)

        result = recheck.recheck(CFG, self.paths, dry_run=False, say=lambda text: None)

        changes = {row["id"]: row["change"] for row in result["tasks"]}
        self.assertEqual(changes, {task["id"]: recheck.Change.RESTORED, never_validated["id"]: recheck.Change.REOPENED})
        self.assertEqual(self.task(7)["status"], {"state": "Validated"})
        self.assertEqual(self.task(7)["prompt"]["source"], "pr_and_issue")
        self.assertEqual(self.task(8)["status"]["state"], "Candidate")
        stored = read_json(self.paths.run_file)
        self.assertEqual(stored["split"]["held_out"], [task["id"]])
        self.assertEqual(stored["split"]["working"], [])
        self.assertEqual(stored["rechecks"][-1]["Restored"], {task["id"]: "Validated"})
        again = recheck.recheck(CFG, self.paths, dry_run=False, say=lambda text: None)
        self.assertEqual({row["change"] for row in again["tasks"]}, {recheck.Change.KEPT})

    QUOTES_THE_FIX = ("The fix:\n\n```python\ndef load_all(names):\n    loaded = []\n    for name in names:\n"
                      "        loaded.append(load(name))\n    return loaded\n```\n")

    def test_a_pull_request_body_that_quotes_the_fix_is_left_out_and_the_title_and_the_issue_stay(self):
        task = self.pull_request(9, LOAD_ALL, "Add load_all", self.QUOTES_THE_FIX, self.ISSUE)
        self.assertEqual(task["status"]["reason"], RejectReason.DESCRIPTION_LEAKS_FIX)
        # As the rule before stored it: the issue text had no code, so the task went on to be Validated.
        task["status"] = {"state": "Validated"}
        task["prompt"] = {"source": "issue", **self.ISSUE}
        self.save(task)
        result = recheck.recheck(CFG, self.paths, dry_run=False, say=lambda text: None)
        self.assertEqual(result["tasks"][0]["after"], "Validated")
        prompt = self.task(9)["prompt"]
        self.assertEqual(prompt["source"], "pr_title_and_issue")
        self.assertEqual(prompt["title"], "Add load_all")
        self.assertTrue(prompt["body"].startswith("## The issue this pull request closes (#7)"))
        self.assertNotIn("loaded.append", prompt["body"])
        self.assertIn("score", prompt["pr_body_left_out"])

    def test_recheck_rejects_a_validated_task_when_the_issue_quotes_the_fix_too(self):
        issue = {"title": "load_all is missing", "body": self.QUOTES_THE_FIX}
        task = self.pull_request(11, LOAD_ALL, "Add load_all", self.QUOTES_THE_FIX, issue)
        task["status"] = {"state": "Validated"}
        self.save(task)
        result = recheck.recheck(CFG, self.paths, dry_run=False, say=lambda text: None)
        self.assertEqual(result["tasks"][0]["after"], "Rejected(DescriptionLeaksFix)")
        self.assertEqual(self.task(11)["history"][-1]["step"], "reject_validated")


def review_block(findings: str) -> str:
    """The shape of the block Greptile writes into a pull request body, with made-up findings."""
    return ("<!-- greptile_comment -->\n\n<!-- greptile_summary -->\n\n<h3>Summary</h3>\n\n" + findings
            + "\n\n<!-- greptile_confidence_score:4 -->\n\n<sub>Reviews (1)</sub>\n\n<!-- /greptile_comment -->")


CLAUDE_CODE_LINE = "\N{ROBOT FACE} Generated with [Claude Code](https://claude.com/claude-code)"


class ToolText(MadeUpRepo):
    """Text a tool wrote into a pull request body after the change existed, and attribution lines."""

    REQUEST = "Loading several names takes one call each.\r\nAdd a function that loads several names in one call."

    def test_a_review_block_and_an_attribution_line_are_cut_out_of_the_prompt_and_kept_as_evidence(self):
        block = review_block("The PR adds `load_all` to `pkg/core.py`. Duplicate names are skipped in the loop.")
        task = self.pull_request(20, LOAD_ALL, "Add load_all", f"{self.REQUEST}\n\n{CLAUDE_CODE_LINE}\n\n{block}\n")
        self.assertEqual(task["prompt"]["body"], self.REQUEST)
        self.assertEqual([(p["rule"], p["kind"], p["from"]) for p in task["prompt"]["removed"]],
                         [("GeneratedWith", "AttributionLine", "pr_body"), ("GreptileComment", "BotBlock", "pr_body")])
        self.assertEqual(task["prompt"]["removed"][1]["text"], block)
        self.assertEqual(task["prompt"]["removed"][1]["chars"], len(block))
        self.assertEqual(task["pr"]["body"], f"{self.REQUEST}\n\n{CLAUDE_CODE_LINE}\n\n{block}\n")

    def test_a_body_with_no_marker_is_the_prompt_byte_for_byte(self):
        body = ("Loading is slow.\r\n\r\n\r\n\r\nClaude wrote the first draft, generated with care.\n"
                "```\nCo-authored-by: Someone <someone@example.invalid>\n```\n"
                "<!-- greptile_comment -->\nan opened block that is never closed\n")
        task = self.pull_request(21, LOAD_ALL, "Add load_all", body)
        self.assertEqual({key: task["prompt"][key] for key in ("source", "title", "body", "removed")},
                         {"source": "pr", "title": "Add load_all", "body": body, "removed": []})
        self.assertEqual(statement.text(task), f"Add load_all\n\n{body.strip()}\n\nThis change is pull request #21.")

    def test_each_known_tool_and_trailer_is_cut_out_and_the_request_around_it_stays(self):
        pieces = {
            "CodeRabbitSummary": ("<!-- This is an auto-generated comment: release notes by coderabbit.ai -->\n\n"
                                  "## Summary by CodeRabbit\n\n* Added `load_all`.\n\n"
                                  "<!-- end of auto-generated comment: release notes by coderabbit.ai -->"),
            "CursorSummary": "<!-- CURSOR_SUMMARY -->\n---\n\n> [!NOTE]\n> Adds `load_all`.\n<!-- /CURSOR_SUMMARY -->",
            "EllipsisSummary": "<!-- ELLIPSIS_HIDDEN -->\n\n> [!IMPORTANT]\n> Adds `load_all`.\n\n<!-- ELLIPSIS_HIDDEN -->",
            "CubicDescription": ("<!-- This is an auto-generated description by cubic. -->\n<a href=\"x\">View</a>\n"
                                 "<!-- End of auto-generated description by cubic. -->"),
            "SourcerySummary": "## Summary by Sourcery\n\nAdd a loader.\n\nNew Features:\n- Add `load_all`.\n",
            "CoAuthoredBy": "Co-Authored-By: Someone <someone@example.invalid>\n",
            "AssistedBy": "Assisted-by: ClaudeCode:claude-opus-5\n",
        }
        for rule, piece in pieces.items():
            body = f"Before the tool wrote.\n\n{piece}\n## Notes\n\nAfter the tool wrote."
            kept, removed = mine.prompttext.strip_added_text(body)
            self.assertEqual(kept, "Before the tool wrote.\n\n## Notes\n\nAfter the tool wrote.", rule)
            self.assertEqual([p["rule"] for p in removed], [rule])
            self.assertEqual(removed[0]["text"].strip(), piece.strip(), rule)

    def test_fix_code_that_only_a_review_block_quotes_is_no_leak(self):
        block = review_block("```python\n" + LOAD_ALL["pkg/core.py"] + "```")
        task = self.pull_request(22, LOAD_ALL, "Add load_all", f"One call should load several names.\n\n{block}")
        self.assertEqual(task["prompt_check"]["score"], 0.0)
        self.assertEqual(task["status"]["state"], CandidateState.CANDIDATE)

    def test_an_issue_number_in_a_review_block_is_not_the_issue_the_pull_request_closes(self):
        def no_fetch(path):
            raise AssertionError(f"fetched {path}")

        fetch, mine.gh_api = mine.gh_api, no_fetch
        self.addCleanup(setattr, mine, "gh_api", fetch)
        task = self.pull_request(23, LOAD_ALL, "Add load_all", "Adds it.\n\n" + review_block("This fixes #7 only in part."))
        self.assertEqual(task["linked_issue"], {"state": LinkedIssue.NOT_REFERENCED})

    def test_an_issue_number_in_an_html_comment_is_not_the_issue_the_pull_request_closes(self):
        # getsentry/sentry-python's pull request template holds `<!-- * resolves: #1234 -->`, which GitHub does not
        # show; 63 of its 266 Candidates of 2026-06 to 2026-11 were given issue #1234 from it.
        self.assertIsNone(mine.closing_reference(REPO, "Adds it.\n\n#### Issues\n<!--\n* resolves: #1234\n-->\n"))
        self.assertEqual(mine.closing_reference(REPO, "<!-- resolves: #1234 -->\nFixes #7"), 7)

    def test_recheck_cuts_the_block_out_of_a_stored_prompt_and_rejects_a_task_whose_name_only_the_block_gave(self):
        # A method, so the whole-word rule decides: a name imported from a module is given only by that module.
        fetch_many = {"pkg/client.py": "class Client:\n    def fetch_many(self, names):\n        return list(names)\n",
                      "tests/test_client.py": ("from pkg.client import Client\n\n\ndef test_fetch_many():\n"
                                               "    assert Client().fetch_many(['a']) == ['a']\n")}
        block = review_block("The new `fetch_many` skips duplicates.")
        named = self.pull_request(24, fetch_many, "Add fetch_many", f"Adds `Client.fetch_many(names)`.\n\n{block}")
        unnamed = self.pull_request(25, fetch_many, "Fetch several names", f"One call should fetch several names.\n\n{block}")
        for task in (named, unnamed):
            # As a run mined before the rule stored it: the whole body was the prompt, so the block gave the name.
            task["prompt"] = {"source": "pr", "title": task["pr"]["title"], "body": task["pr"]["body"]}
            task["fairness_check"] = fairness.check(self.paths.mirror, task, [])
            self.assertIsNone(fairness.rejection(task["fairness_check"]))
            states.accept(task)
            task["validation"] = PASSED_VALIDATION
        self.save(named, unnamed)

        result = recheck.recheck(CFG, self.paths, dry_run=False, say=lambda text: None, kind=StatementKind.PULL_REQUEST_TEXT)

        rows = {row["id"]: row for row in result["tasks"]}
        self.assertEqual({row["prompt_changed"] for row in rows.values()}, {True})
        self.assertEqual(rows[named["id"]]["after"], "Validated")
        self.assertEqual(rows[unnamed["id"]]["after"], "Rejected(HiddenName)")
        self.assertEqual(rows[named["id"]]["removed"], [{"rule": "GreptileComment", "chars": len(block)}])
        self.assertEqual(self.task(24)["prompt"]["body"], "Adds `Client.fetch_many(names)`.")
        self.assertIn("cut out of 2 prompts (GreptileComment 2)", recheck.render(result, outcomes=False))
        again = recheck.recheck(CFG, self.paths, dry_run=False, say=lambda text: None)
        self.assertEqual({(row["change"], row["prompt_changed"]) for row in again["tasks"]}, {(recheck.Change.KEPT, False)})

    def test_a_prompt_that_names_a_hidden_test_file_is_recorded_and_kept(self):
        files = {**LOAD_ALL, "tests/test_many.py": "from pkg.core import load_all\n\n\ndef test_many():\n    assert load_all([]) == []\n"}
        task = self.pull_request(26, files, "Add load_all", "Adds `load_all(names)`. Tests: tests/test_many.py and test_core.py.")
        self.assertEqual(task["prompt_check"]["hidden_test_files_named"], [
            {"path": "tests/test_core.py", "new_in_pull_request": False},
            {"path": "tests/test_many.py", "new_in_pull_request": True}])
        self.assertIn("DescriptionNamesHiddenTests", task["prompt_check"]["signals"])
        self.assertEqual(task["status"]["state"], CandidateState.CANDIDATE)


TEMPLATE = ("<!-- The title becomes the commit on main. Use a descriptive title. -->\n\n## Summary\n\n"
            "[Describe what this PR changes and why, in your own words.]\n\n## For reviewers\n\n"
            "[What would you most value a second look at?]\n\n## TODO\n\n"
            "* [ ] Add unit tests and/or doctests in docstrings\n* [ ] Changes documented as a new file in `changes/`\n"
            "* [ ] GitHub Actions have all passed\n")


class TemplateText(MadeUpRepo):
    """The lines of the repo's own pull request template say what the repo asks of every change. They are not the
    author's request, so they are cut out of the pull request body and kept as evidence."""

    BODY = ("<!-- The title becomes the commit on main. Use a descriptive title. -->\r\n\r\n## Summary\r\n\r\n"
            "Loading several names takes one call each.\r\n\r\n## For reviewers\r\n\r\n"
            "[What would you most value a second look at?]\r\n\r\n## TODO\r\n\r\n"
            "- [x] Add unit tests and/or doctests in docstrings\r\n- [X] Changes documented as a new file in `changes/`\r\n"
            "- [ ] GitHub Actions have all passed\r\n- [x] Checked the loader by hand on two names\r\n")

    def with_template(self, path: str = ".github/PULL_REQUEST_TEMPLATE.md") -> None:
        self.run_git("checkout", "--quiet", "main")
        self.write({path: TEMPLATE})
        self.base = self.commit("Add a pull request template")

    def test_without_a_template_the_body_is_the_request_and_names_the_repos_release_note_rule(self):
        """The mistake as it was: with no template read, the checklist reaches the agent."""
        task = self.pull_request(60, LOAD_ALL, "Add load_all", self.BODY)
        self.assertIn("Changes documented as a new file in `changes/`", task["statement"]["text"])
        self.assertEqual(task["prompt"]["removed"], [])

    def test_template_lines_are_cut_out_and_what_the_author_wrote_under_a_template_heading_stays(self):
        self.with_template()
        task = self.pull_request(61, LOAD_ALL, "Add load_all", self.BODY)
        self.assertEqual(task["prompt"]["body"], "## Summary\r\n\r\nLoading several names takes one call each.\n\n"
                         "## TODO\n\n- [x] Checked the loader by hand on two names")
        self.assertNotIn("changes/", task["statement"]["text"])
        removed = task["prompt"]["removed"]
        self.assertEqual({(piece["rule"], piece["kind"], piece["from"]) for piece in removed},
                         {("PullRequestTemplate", "TemplateText", "pr_body")})
        self.assertEqual([" ".join(piece["text"].split())[:40] for piece in removed], [
            "<!-- The title becomes the commit on mai", "## For reviewers [What would you most va",
            "- [x] Add unit tests and/or doctests in "])
        self.assertEqual(task["pr"]["body"], self.BODY)

    def test_a_template_is_read_at_the_base_commit_from_every_place_github_reads_one(self):
        for number, path in enumerate(("pull_request_template.md", "docs/PULL_REQUEST_TEMPLATE.md",
                                       ".github/PULL_REQUEST_TEMPLATE/feature.md"), start=62):
            self.with_template(path)
            task = self.pull_request(number, LOAD_ALL, "Add load_all", self.BODY)
            self.assertNotIn("changes/", task["prompt"]["body"], path)
            self.run_git("checkout", "--quiet", "main")
            self.run_git("rm", "--quiet", path)
            self.base = self.commit("Remove the template")

    def test_a_line_in_a_code_fence_an_item_of_the_authors_own_and_a_body_with_no_template_line_stay(self):
        self.with_template()
        body = ("One call should load several names.\n\n```\n* [ ] Changes documented as a new file in `changes/`\n```\n"
                "- [x] Changes the loader\n- [x] Documented the new call in the guide\n")
        task = self.pull_request(65, LOAD_ALL, "Add load_all", body)
        self.assertEqual((task["prompt"]["body"], task["prompt"]["removed"]), (body, []))

    def test_an_item_annotated_shortened_or_of_an_older_template_is_cut(self):
        # Audit of 2026-11-19, part 4, item 3 (template_annotated.py, template_versions.py): an item was cut only when
        # it equalled the base's template word for word, so 27 of 169 tox statements kept one, 17 of them naming the
        # changelog rule the gate checks, and #4185 kept the wording of an older template.
        self.run_git("checkout", "--quiet", "main")
        self.write({".github/PULL_REQUEST_TEMPLATE.md": "## Checklist\n\n- [ ] ran the linter to address style issues "
                                                        "(`tox -e fix`)\n- [ ] wrote a changelog entry\n"})
        self.commit("An older template")
        self.with_template()
        body = ("One call should load several names.\n\n"
                "- [x] Changes documented as a new file in `changes/` (not needed, no user-facing change)\n"
                "- [x] Add unit tests and/or doctests\n"
                "- [x] ran the linter to address style issues - done\n"
                "- [x] Wrote a changelog entry.\n"
                "- [x] Checked the loader by hand on two names\n")
        task = self.pull_request(68, LOAD_ALL, "Add load_all", body)
        self.assertEqual(task["prompt"]["body"],
                         "One call should load several names.\n\n- [x] Checked the loader by hand on two names")
        self.assertNotIn("changelog", task["statement"]["text"])

    def test_an_item_without_its_box_numbered_or_ticked_is_cut_and_the_authors_own_items_stay(self):
        # The review of 2026-11-19, item H: xarray 11477 kept `- Tests added` and its `whats-new.rst` item with the box
        # taken out, and the audit's made-up bodies kept `1. [x]` and `- ✅` items. zarr-python 4330's "Update the
        # existing unreleased changelog entry" is in no template version, so only a rule on its subject would cut it.
        body = ("One call should load several names.\n\n"
                "- Add unit tests and/or doctests in docstrings\n"
                "1. [x] Changes documented as a new file in `changes/`\n"
                "- ✅ GitHub Actions have all passed\n"
                "- Update the unreleased changelog entry\n"
                "- Add unit tests for the empty list\n")
        kept, removed = prompttext.strip_added_text(body, [TEMPLATE])
        self.assertEqual(kept, "One call should load several names.\n\n"
                               "- Update the unreleased changelog entry\n- Add unit tests for the empty list")
        self.assertEqual([piece["rule"] for piece in removed], ["PullRequestTemplate"])

    def test_recheck_cuts_the_template_out_of_a_stored_statement(self):
        task = self.pull_request(66, LOAD_ALL, "Add load_all", self.BODY)
        statement.settle(CFG, self.paths.mirror, task, statement.DEFAULT_KIND, [])
        states.accept(task)
        task["validation"] = PASSED_VALIDATION
        self.save(task)
        self.with_template()
        # The template is read at the task's base commit, which is the commit before it was added.
        result = recheck.recheck(CFG, self.paths, dry_run=False, say=lambda text: None)
        self.assertFalse(result["tasks"][0]["statement_changed"])
        stored = self.pull_request(67, LOAD_ALL, "Add load_all", self.BODY)
        stored["prompt"]["body"], stored["prompt"]["removed"] = self.BODY, []
        del stored["statement"]
        states.accept(stored)
        stored["validation"] = PASSED_VALIDATION
        self.save(stored)
        result = recheck.recheck(CFG, self.paths, dry_run=False, say=lambda text: None)
        row = next(row for row in result["tasks"] if row["id"] == stored["id"])
        self.assertEqual((row["statement_changed"], row["after"]), (True, "Validated"))
        self.assertEqual([piece["rule"] for piece in row["removed"]], ["PullRequestTemplate"] * 3)
        self.assertIn("PullRequestTemplate 1", recheck.render(result, outcomes=False))


class ValidateSample(MadeUpRepo):
    def candidates(self, count: int) -> list[dict]:
        made = [{"id": f"made-up__pkg-{n}", "status": {"state": "Candidate"}, "history": []} for n in range(1, count + 1)]
        self.save(*made)
        return made

    def test_a_sample_is_drawn_by_the_seed_recorded_and_kept(self):
        made = self.candidates(30)
        drawn = validate.sample(self.paths, 10, 20261119)
        # The lowest 10 by sha256 of `sample:<seed>:<task id>`, so the draw does not depend on the order of the tasks.
        ranked = sorted((t["id"] for t in made),
                        key=lambda i: hashlib.sha256(f"sample:20261119:{i}".encode()).hexdigest())
        self.assertEqual(drawn, sorted(ranked[:10]))
        self.assertNotEqual(drawn, sorted(t["id"] for t in made[:10]), "not the first 10")
        stored = read_json(self.paths.run_file)["validate_sample"]
        self.assertEqual((stored["size"], stored["seed"], stored["key"], stored["drawn_from"], stored["tasks"]),
                         (10, 20261119, "sample:{seed}:{task_id}", 30, drawn))
        # A second run, after some of the sample were validated and new Candidates came, checks the same sample.
        for task in made:
            if task["id"] in drawn[:4]:
                task["status"] = {"state": "Validated"}
        self.save(*made, *[{"id": f"made-up__pkg-{n}", "status": {"state": "Candidate"}, "history": []}
                           for n in range(31, 41)])
        self.assertEqual(validate.sample(self.paths, 10, 20261119), drawn)
        with self.assertRaises(validate.SampleRefused):
            validate.sample(self.paths, 10, 1)
        with self.assertRaises(validate.SampleRefused):
            validate.sample(self.paths, 12, 20261119)

    def test_a_sample_larger_than_the_candidates_takes_them_all(self):
        made = self.candidates(5)
        self.assertEqual(validate.sample(self.paths, 120, 7), sorted(t["id"] for t in made))

    def test_a_split_with_the_seed_of_the_sample_is_not_the_sample_again(self):
        """Issue #271: both hashed `<seed>:<task id>`, so on sympy a split with the sample's seed held out all 100."""
        made = self.candidates(250)
        drawn = validate.sample(self.paths, 120, 20261119)
        for task in made:
            if task["id"] in drawn:
                task["status"] = {"state": "Validated"}
        self.save(*made)
        held_out = split.split(self.paths, 20261119, 0.5)["held_out"]
        # 120 fair coin flips land between 40 and 80 heads with a chance above 0.9999.
        self.assertTrue(40 <= len(held_out) <= 80, len(held_out))


class Split(MadeUpRepo):
    def tasks(self, count: int) -> list[dict]:
        made = [{"id": f"made-up__pkg-{n}", "status": {"state": "Validated"}, "history": []} for n in range(1, count + 1)]
        self.save(*made)
        return made

    def sets(self) -> dict[str, str]:
        stored = read_json(self.paths.run_file)["split"]
        return {task_id: name for name in ("working", "held_out") for task_id in stored[name]}

    def test_a_second_split_after_tasks_were_removed_moves_no_task(self):
        tasks = self.tasks(60)
        split.split(self.paths, 20261116, 0.5)
        first = self.sets()
        self.assertEqual(len(first), 60)
        self.assertTrue(15 < sum(1 for name in first.values() if name == "held_out") < 45)
        for task in tasks[::5]:
            task["status"] = {"state": "Rejected", "reason": "HiddenName", "detail": "-"}
        self.save(*tasks)
        split.split(self.paths, 20261116, 0.5)
        second = self.sets()
        self.assertEqual(len(second), 48)
        self.assertEqual({task_id: first[task_id] for task_id in second}, second)

    def test_a_task_that_returns_goes_back_to_the_set_it_had(self):
        tasks = self.tasks(20)
        split.split(self.paths, 3, 0.5)
        first = self.sets()
        tasks[0]["status"] = {"state": "Rejected", "reason": "HiddenName", "detail": "-"}
        self.save(tasks[0])
        split.split(self.paths, 3, 0.5)
        self.assertNotIn(tasks[0]["id"], self.sets())
        tasks[0]["status"] = {"state": "Validated"}
        self.save(tasks[0])
        split.split(self.paths, 3, 0.5)
        self.assertEqual(self.sets(), first)

    def test_a_split_made_by_the_old_shuffle_keeps_its_sets_and_new_tasks_are_added(self):
        tasks = self.tasks(10)
        ids = [task["id"] for task in tasks]
        run = read_json(self.paths.run_file)
        run["split"] = {"seed": 5, "held_out_fraction": 0.4, "working": ids[:6], "held_out": ids[6:]}
        write_json(self.paths.run_file, run)
        self.save({"id": "made-up__pkg-11", "status": {"state": "Validated"}, "history": []})
        split.split(self.paths, 5, 0.4)
        after = self.sets()
        self.assertEqual([after[task_id] for task_id in ids], ["working"] * 6 + ["held_out"] * 4)
        self.assertIn("made-up__pkg-11", after)

    def test_another_seed_is_refused_once_a_task_has_attempts(self):
        tasks = self.tasks(10)
        split.split(self.paths, 1, 0.5)
        first = self.sets()
        tasks[0]["attempts"] = [{"id": "attempt-1"}]
        self.save(tasks[0])
        with self.assertRaises(split.SplitRefused):
            split.split(self.paths, 2, 0.5)
        with self.assertRaises(split.SplitRefused):
            split.split(self.paths, 1, 0.4)
        self.assertEqual(self.sets(), first)


class ValidateAgain(MadeUpRepo):
    """A task whose BASE, RED and GOLD runs were made in an environment since changed, or under a load that can end a
    run at its time limit, is validated again by name; a task rejected for what its pull request is stays rejected."""

    def made(self, number: int, status: dict) -> dict:
        task = {"id": f"made-up__pkg-{number}", "status": status, "history": []}
        self.save(task)
        return task

    def test_named_tasks_rejected_for_a_run_and_validated_ones_are_candidates_again(self):
        from blamingo_engine import validate
        self.made(1, {"state": "Rejected", "reason": "EnvFailed", "detail": "BASE Failed"})
        self.made(2, {"state": "Rejected", "reason": "NotGold", "detail": "-"})
        self.made(3, {"state": "Validated"})
        self.made(4, {"state": "Rejected", "reason": "Flaky", "detail": "-"})
        again = validate.validate_again(self.paths, ["made-up__pkg-1", "made-up__pkg-2", "made-up__pkg-3"],
                                        "PYTEST_ADDOPTS now leaves out the marker external")
        self.assertEqual(again, ["made-up__pkg-1", "made-up__pkg-2", "made-up__pkg-3"])
        for number in (1, 2, 3):
            task = self.task(number)
            self.assertEqual(task["status"]["state"], CandidateState.CANDIDATE)
            self.assertEqual(task["history"][-1]["step"], "validate_again")
            self.assertIn("PYTEST_ADDOPTS", task["status"]["detail"])
            self.assertFalse(states.validation_holds(task))
        self.assertEqual(self.task(4)["status"]["reason"], "Flaky")

    def test_a_task_rejected_for_what_its_pull_request_is_is_refused_and_nothing_changes(self):
        from blamingo_engine import validate
        self.made(1, {"state": "Rejected", "reason": "EnvFailed", "detail": "-"})
        self.made(2, {"state": "Rejected", "reason": "NoTestChange", "detail": "-"})
        with self.assertRaises(states.InvalidTransition):
            validate.validate_again(self.paths, ["made-up__pkg-1", "made-up__pkg-2"], "load")
        self.assertEqual(self.task(1)["status"]["reason"], "EnvFailed")
        self.assertEqual(self.task(2)["status"]["reason"], "NoTestChange")


class JudgedCheck(MadeUpRepo):
    def judged(self, answer: dict) -> dict:
        task = self.pull_request(10, LOAD_ALL, "Add load_all", "Please add a function that loads several names in one call.")
        state, detail = coverage.settle(task, answer)
        task["prompt_coverage"] = {"input_sha256": coverage.input_sha256(task), "state": state, "detail": detail,
                                   "judgement": answer}
        return task

    ANSWER = {"tested_change": "load_all returns each name loaded.", "reason": "The text asks for it.", "covered": "All",
              "request_quote": "add a function that loads several names in one call", "unstated_test_line": ""}

    def test_all_with_a_quote_from_the_prompt_is_stated(self):
        task = self.judged(self.ANSWER)
        self.assertEqual(task["prompt_coverage"]["state"], PromptCoverage.STATED)
        self.assertIsNone(coverage.rejection(task))

    def test_all_with_a_quote_that_is_not_in_the_prompt_is_unverified(self):
        task = self.judged({**self.ANSWER, "request_quote": "add load_all to the public interface"})
        self.assertEqual(task["prompt_coverage"]["state"], PromptCoverage.UNVERIFIED)
        self.assertIsNone(coverage.rejection(task))

    def test_none_with_a_line_of_the_hidden_tests_rejects_and_a_line_from_nowhere_does_not(self):
        none = {**self.ANSWER, "covered": "None", "request_quote": "", "reason": "The text asks a question.",
                "unstated_test_line": "assert load_all(['a', 'b']) == ['a', 'b']"}
        task = self.judged(none)
        self.assertEqual(task["prompt_coverage"]["state"], PromptCoverage.NOT_STATED)
        self.assertEqual(coverage.rejection(task)[0], RejectReason.TESTED_CHANGE_NOT_STATED)
        task = self.judged({**none, "unstated_test_line": "assert load_all([]) == []"})
        self.assertEqual(task["prompt_coverage"]["state"], PromptCoverage.UNVERIFIED)
        self.assertIsNone(coverage.rejection(task))

    def test_some_is_recorded_and_never_rejects(self):
        task = self.judged({**self.ANSWER, "covered": "Some", "unstated_test_line": "assert load_all(['a', 'b']) == ['a', 'b']"})
        self.assertEqual(task["prompt_coverage"]["state"], PromptCoverage.PARTLY_STATED)
        self.assertIsNone(coverage.rejection(task))

    def test_a_judgement_made_on_another_prompt_counts_for_nothing(self):
        task = self.judged({**self.ANSWER, "covered": "None", "request_quote": "",
                            "unstated_test_line": "assert load_all(['a', 'b']) == ['a', 'b']"})
        task["prompt"]["body"] += "\nIt must return a list."
        self.assertIsNone(coverage.current(task))
        self.assertIsNone(coverage.rejection(task))

    def test_recheck_keeps_a_judged_rejection_while_the_prompt_is_the_same(self):
        task = self.judged({**self.ANSWER, "covered": "None", "request_quote": "",
                            "unstated_test_line": "assert load_all(['a', 'b']) == ['a', 'b']"})
        states.accept(task)
        task["validation"] = PASSED_VALIDATION
        states.reject_validated(task, *coverage.rejection(task))
        self.save(task)
        result = recheck.recheck(CFG, self.paths, dry_run=False, say=lambda text: None)
        self.assertEqual(result["tasks"][0]["change"], recheck.Change.KEPT)
        self.assertEqual(self.task(10)["status"]["reason"], RejectReason.TESTED_CHANGE_NOT_STATED)


class CompletedStatement(MadeUpRepo):
    """The request leaves out a name the hidden tests import. One kind rejects the task, the other completes it."""

    REQUEST = ("Load several names", "One call should load several names.")

    def test_a_hidden_name_rejects_under_the_pull_request_text_and_is_a_requirement_line_under_the_completed_kind(self):
        task = self.pull_request(30, LOAD_ALL, *self.REQUEST)
        self.assertEqual(task["statement"]["state"], StatementState.AWAITING_INTERFACE_CHECK)
        rejected = statement.settle(CFG, self.paths.mirror, task, StatementKind.PULL_REQUEST_TEXT, [])
        self.assertEqual(rejected[0], RejectReason.HIDDEN_NAME)
        self.assertEqual(statement.text(task),
                         "Load several names\n\nOne call should load several names.\n\nThis change is pull request #30.")

        self.assertIsNone(statement.settle(CFG, self.paths.mirror, task, StatementKind.PULL_REQUEST_WITH_INTERFACE, []))
        stated = task["statement"]
        self.assertEqual((stated["kind"], stated["state"]), ("PullRequestWithInterface", "Complete"))
        self.assertEqual([part["source"] for part in stated["parts"]],
                         ["pull_request", "interface_requirements", "change_number"])
        line = ("A function named `load_all`, importable from `pkg.core`. The tests call it with 1 positional argument. "
                "The change does not annotate the types of its parameters. The tests use what it returns, and the "
                "change does not annotate its type.")
        self.assertEqual([item["line"] for item in stated["parts"][1]["items"]], [line])
        self.assertEqual(stated["parts"][1]["items"][0]["test"]["path"], "tests/test_core.py")
        self.assertEqual(stated["text"], "Load several names\n\nOne call should load several names.\n\n"
                         f"## {statement.INTERFACE_HEADING}\n\n{statement.INTERFACE_INTRODUCTION}\n\n"
                         f"- {line}\n\nThis change is pull request #30.")
        # The module is the one the tests import from. The file the fix is in is never named.
        self.assertNotIn("pkg/core.py", stated["text"])

    def test_every_kind_ends_with_the_same_line_that_gives_the_change_number_and_no_check_reads_it(self):
        issue = {"title": "Loading many names takes many calls", "body": "One call per name is slow."}
        task = self.pull_request(38, LOAD_ALL, *self.REQUEST, issue)
        endings = set()
        for kind in StatementKind:
            statement.settle(CFG, self.paths.mirror, task, kind, [])
            self.assertEqual({k: v for k, v in task["statement"]["parts"][-1].items() if k != "text"},
                             {"source": "change_number", "number": 38}, kind)
            endings.add(task["statement"]["text"].rsplit("\n\n", 1)[1])
            # The leak, fairness and judged checks read the request, and a test reading reads the statement before it.
            self.assertNotIn("#38", statement.request_text(task))
            self.assertNotIn("#38", statement.text_before_reading(task))
        self.assertEqual(endings, {"This change is pull request #38."})

    def test_the_agent_is_told_the_statement_and_the_attempt_setting_is_its_kind(self):
        task = self.pull_request(31, LOAD_ALL, *self.REQUEST)
        statement.settle(CFG, self.paths.mirror, task, StatementKind.PULL_REQUEST_WITH_INTERFACE, [])
        agent = load_agent_config("claude-code")
        spec = AttemptSpec("label", 1, agent.model, agent.effort, None, Limits(30, 1.0, 900), None,
                           states.ShellAccess.TEST_COMMAND_ONLY, states.TestCommandInPrompt.NAMED)
        self.assertTrue(prompt_for(task, agent, CFG, spec).startswith(task["statement"]["text"] + "\n\nMake the change"))
        self.assertEqual(statement.not_ready(task, StatementKind.PULL_REQUEST_WITH_INTERFACE), "")
        self.assertIn("PullRequestText", statement.not_ready(task, StatementKind.PULL_REQUEST_TEXT))
        # A label that already holds attempts made on the pull request text takes none made on completed statements.
        task["attempts"] = [{"label": "baseline", "status": {"state": "Graded"}}]
        with self.assertRaises(SystemExit) as refused:
            runset.check_label_settings([task], "baseline", {"statement_kind": "PullRequestWithInterface"})
        self.assertIn("statement_kind", str(refused.exception))

    def test_a_statement_that_only_waits_for_the_fairness_check_is_not_ready_for_an_attempt(self):
        task = self.pull_request(32, LOAD_ALL, *self.REQUEST)
        self.assertIn("AwaitingInterfaceCheck", statement.not_ready(task, StatementKind.PULL_REQUEST_WITH_INTERFACE))

    def test_each_kind_of_hidden_thing_gets_a_line_that_names_where_the_tests_expect_it(self):
        files = {
            "pkg/client.py": ("class Client:\n    retries = 3\n\n    def __init__(self, timeout=5):\n"
                              "        self.timeout_seconds = timeout\n\n    def fetch_many(self, names):\n"
                              "        raise ValueError(\"no names were given to fetch\")\n"),
            "pkg/core.py": ("DEFAULT_ORDER = 'name'\n\n\ndef load(name, strict_mode=False):\n    return name\n\n\n"
                            "def _ordered(names):\n" + "".join(f"    step_{i} = sorted(names)\n" for i in range(8))
                            + "    return step_7\n"),
            "tests/test_client.py": (
                "import pytest\n\nfrom pkg.client import Client\nfrom pkg.core import DEFAULT_ORDER, load\n\n\n"
                "def test_client():\n    client = Client()\n    assert client.timeout_seconds == 5\n"
                "    assert Client.retries == 3 and DEFAULT_ORDER\n    assert load('a', strict_mode=True) == 'a'\n"
                "    with pytest.raises(ValueError, match='no names were given to fetch'):\n"
                "        client.fetch_many([])\n"),
        }
        task = self.pull_request(33, files, "Make the client fetch", "The client needs to fetch several names.")
        self.assertIsNone(statement.settle(CFG, self.paths.mirror, task, StatementKind.PULL_REQUEST_WITH_INTERFACE, []))
        self.assertEqual(sorted(item["line"] for item in task["statement"]["parts"][1]["items"]), [
            "A class attribute named `retries` on the class `Client`. The tests read it on the class. In the change "
            "its type is `int`.",
            "A method named `fetch_many` on the class `Client`. The tests call it with 1 positional argument. The "
            "change does not annotate the types of its parameters.",
            "A module level variable named `DEFAULT_ORDER`, importable from `pkg.core`. The tests read it. In the "
            "change its type is `str`.",
            "A parameter named `strict_mode` on the function `load`. The tests pass it by keyword; the change does not "
            "annotate its type.",
            "An attribute named `timeout_seconds` on instances of the class `Client`. The tests read it. Its type in "
            "the change is not read here.",
            "The exact text `no names were given to fetch`.",
        ])
        for path in ("pkg/client.py", "pkg/core.py"):
            self.assertNotIn(path, task["statement"]["text"])

    def test_each_name_line_says_how_the_tests_use_it_as_the_tests_and_the_change_read(self):
        # The six ways of issue #277: a property the tests read (tox 4172), a static method called on its class with
        # its result compared (zarr-python 4382), functions called with a count of arguments and a result used or not
        # (tox 4091, 4013), a class attribute replaced through `monkeypatch.setattr` and an instance attribute the
        # tests set and read (sentry-python 7143, 7144). The last one had no line at all: a set counted as the tests'
        # own name.
        files = {
            "pkg/types.py": (
                "class Command:\n    GLOBAL_LIMIT = 10_000\n\n"
                "    def __init__(self, args: list[str]) -> None:\n        self.args = args\n"
                "        self._span_number: int = 0\n        self.ignore = True\n\n"
                "    @property\n    def raw_args(self) -> list[str]:\n        prefix = ['-'] if self.ignore else []\n"
                "        return prefix + self.args\n\n"
                "    @staticmethod\n    def _compare_all(data: list, other: int, equal_nan: bool) -> bool:\n"
                "        if equal_nan:\n            data = [d for d in data if d == d]\n"
                "        return all(d == other for d in data)\n\n"
                "    def count(self) -> int:\n        if self._span_number > self.GLOBAL_LIMIT:\n"
                "            raise OverflowError(self._span_number)\n        self._span_number += 1\n"
                "        return self._span_number\n"),
            "pkg/redirect.py": (
                "from collections.abc import Callable\n\n\ndef record_redirect(root: str, env: str) -> None:\n"
                "    with open(root, 'w') as file:\n        file.write(env)\n\n\n"
                "def release_redirect(path: str, is_ours: Callable[[str], bool]) -> bool:\n"
                "    if not is_ours(path):\n        return False\n    import os\n    os.remove(path)\n"
                "    return True\n"),
            "tests/test_types.py": (
                "from pkg.redirect import record_redirect, release_redirect\nfrom pkg.types import Command\n\n\n"
                "def test_command(monkeypatch):\n    assert Command(['a']).raw_args == ['-', 'a']\n"
                "    assert Command._compare_all([1], 1, True) is True\n"
                "    monkeypatch.setattr(Command, 'GLOBAL_LIMIT', 2)\n    command = Command(['a'])\n"
                "    command._span_number = 1\n    assert command._span_number == 1\n\n\n"
                "def test_redirect(tmp_path):\n    record_redirect(str(tmp_path / 'r'), 'env')\n"
                "    assert release_redirect(str(tmp_path / 'r'), lambda path: True) is True\n"),
        }
        task = self.pull_request(39, files, "Keep exit code prefixes", "Prefixes are lost when a command is referenced.")
        self.assertIsNone(statement.settle(CFG, self.paths.mirror, task, StatementKind.PULL_REQUEST_WITH_INTERFACE, []))
        self.assertEqual(sorted(item["line"] for item in task["statement"]["parts"][1]["items"]), [
            "A class attribute named `GLOBAL_LIMIT` on the class `Command`. The tests replace it on the class through "
            "`monkeypatch.setattr` by a value of type `int`. In the change its type is `int`.",
            "A class named `Command`, importable from `pkg.types`. The tests create it with 1 positional argument. "
            "In the change the argument is annotated `list[str]`.",
            "A function named `record_redirect`, importable from `pkg.redirect`. The tests call it with 2 positional "
            "arguments. In the change the arguments are annotated `str` and `str`.",
            "A function named `release_redirect`, importable from `pkg.redirect`. The tests call it with 2 positional "
            "arguments. In the change the arguments are annotated `str` and `Callable[[str], bool]`. The tests use "
            "what it returns; in the change that is `bool`.",
            "A property named `raw_args` on the class `Command`. The tests read it as an attribute, without calling "
            "it; in the change it returns `list[str]`.",
            "A static method named `_compare_all` on the class `Command`. The tests call it on the class with 3 "
            "positional arguments. In the change the arguments are annotated `list`, `int` and `bool`. The tests use "
            "what it returns; in the change that is `bool`.",
            "An attribute named `_span_number` on instances of the class `Command`. The tests set it to a value of "
            "type `int` and read it. In the change its type is `int`.",
        ])

    def test_a_text_inside_a_longer_required_text_is_not_listed_again_and_half_a_word_is_no_text(self):
        files = {
            "pkg/core.py": (BASE_FILES["pkg/core.py"] + "\n\nMESSAGES = (\n    'every name must be a short word',\n"
                            "    'unloadable_resource',\n)\n\n\ndef check(names):\n    for name in names:\n"
                            "        if len(name) > 8:\n            raise ValueError(MESSAGES[0])\n    return names\n"),
            "tests/test_core.py": (BASE_FILES["tests/test_core.py"] + "\n\ndef test_check():\n"
                                   "    assert 'every name must be a short word' and 'must be a short word'\n"
                                   "    assert 'unloadable_response'\n"),
        }
        task = self.pull_request(37, files, "Check names", "Names are checked before loading.")
        self.assertIsNone(statement.settle(CFG, self.paths.mirror, task, StatementKind.PULL_REQUEST_WITH_INTERFACE, []))
        self.assertEqual([e["text"] for e in task["fairness_check"]["evidence"]],
                         ["every name must be a short word", "must be a short word"])
        self.assertEqual([item["line"] for item in task["statement"]["parts"][1]["items"]],
                         ["The exact text `every name must be a short word`."])

    def test_requirements_that_would_tell_most_of_the_fix_reject_the_task_by_name(self):
        constants = "".join(f"LIMIT_{name} = {i}\n" for i, name in enumerate(("ALPHA", "BRAVO", "CHARLIE", "DELTA")))
        test = ("from pkg import core\n\n\ndef test_limits():\n"
                "    assert (core.LIMIT_ALPHA, core.LIMIT_BRAVO, core.LIMIT_CHARLIE, core.LIMIT_DELTA) == (0, 1, 2, 3)\n")
        task = self.pull_request(34, {"pkg/core.py": BASE_FILES["pkg/core.py"] + constants, "tests/test_core.py": test},
                                 "Add limits", "The loader needs limits.")
        verdict = statement.settle(CFG, self.paths.mirror, task, StatementKind.PULL_REQUEST_WITH_INTERFACE, [])
        self.assertEqual(verdict[0], RejectReason.REQUIREMENTS_AMOUNT_TO_FIX)
        self.assertIn("TooManyRequirements: the tests need 4 names and texts that only the fix has, and the fix adds 4 lines",
                      verdict[1])
        self.assertEqual([part["source"] for part in task["statement"]["parts"]], ["pull_request", "change_number"])

    def test_a_requirement_that_would_hold_a_whole_line_of_the_fix_rejects_the_task_by_name(self):
        files = {**LOAD_ALL, "pkg/messages.txt": "\n".join(f"filler line number {i}" for i in range(8))
                 + "\nduplicate names are loaded once\n",
                 "tests/test_core.py": LOAD_ALL["tests/test_core.py"]
                 + "\n\ndef test_message():\n    assert 'duplicate names are loaded once' in open('pkg/messages.txt').read()\n"}
        task = self.pull_request(35, files, "Add load_all", "Adds `load_all(names)` and its message.")
        verdict = statement.settle(CFG, self.paths.mirror, task, StatementKind.PULL_REQUEST_WITH_INTERFACE, [])
        self.assertEqual(verdict[0], RejectReason.REQUIREMENTS_AMOUNT_TO_FIX)
        self.assertIn("FixLineInRequirement", verdict[1])

    def test_recheck_brings_a_run_to_the_completed_kind_and_reopens_a_task_rejected_for_a_hidden_name(self):
        task = self.pull_request(36, LOAD_ALL, *self.REQUEST)
        states.reject(task, *statement.settle(CFG, self.paths.mirror, task, StatementKind.PULL_REQUEST_TEXT, []))
        del task["statement"]
        self.save(task)
        kept = recheck.recheck(CFG, self.paths, dry_run=False, say=lambda text: None, kind=StatementKind.PULL_REQUEST_TEXT)
        self.assertEqual(kept["tasks"][0]["change"], recheck.Change.KEPT)
        result = recheck.recheck(CFG, self.paths, dry_run=False, say=lambda text: None,
                                 kind=StatementKind.PULL_REQUEST_WITH_INTERFACE)
        row = result["tasks"][0]
        self.assertEqual((row["change"], row["after"], row["requirement_lines"], row["statement_changed"]),
                         (recheck.Change.REOPENED, "Candidate", 1, True))
        self.assertEqual(read_json(self.paths.run_file)["statement_kind"], "PullRequestWithInterface")
        self.assertIn("statement kind PullRequestWithInterface (the run was PullRequestText)", recheck.render(result, outcomes=False))
        # Without a kind the run keeps the one it has.
        again = recheck.recheck(CFG, self.paths, dry_run=False, say=lambda text: None)
        self.assertEqual((again["statement_kind"], again["tasks"][0]["change"]), ("PullRequestWithInterface", recheck.Change.KEPT))


class TestReading(MadeUpRepo):
    """The judged part of a statement: a model's answers about the hidden tests, here made up, and the engine's checks."""

    FILES = {
        "pkg/core.py": ("def load(name):\n    return name\n\n\ndef load_all(names, skip_blank=True):\n    loaded = []\n"
                        "    for name in names:\n        if skip_blank and not name:\n            continue\n"
                        "        if not isinstance(name, str):\n            raise TypeError(name)\n"
                        "        loaded.append(load(name))\n    return loaded\n"),
        "tests/test_core.py": ("import pytest\n\nfrom pkg.core import load, load_all\n\n\ndef test_load():\n"
                               "    assert load('a') == 'a'\n\n\ndef test_load_all():\n"
                               "    assert load_all(['a', 'b']) == ['a', 'b']\n\n\ndef test_blank_names():\n"
                               "    assert load_all(['a', '']) == ['a']\n\n\ndef test_not_a_name():\n"
                               "    with pytest.raises(TypeError):\n        load_all([1])\n"),
    }
    BODY = "Adds `load_all(names)`, which loads every name in one call and keeps blank names as they are."
    KIND = StatementKind.PULL_REQUEST_WITH_REQUIREMENTS

    def waiting(self, number: int) -> dict:
        task = self.pull_request(number, self.FILES, "Add load_all", self.BODY)
        self.assertIsNone(statement.settle(CFG, self.paths.mirror, task, self.KIND, []))
        self.assertEqual(task["statement"]["state"], StatementState.AWAITING_TEST_READING)
        self.assertIn("AwaitingTestReading", statement.not_ready(task, self.KIND))
        return task

    def read(self, task: dict, answers: list[dict]) -> None:
        """Store a reading as `testreading.read` does, from made-up answers of the model. `test` names one test, or
        several with spaces between them."""
        given, tests = statement.text_before_reading(task), task["test_patch"]
        entries = [{"checks": "-", "quote": "", "requirement": "", **answer, "tests": answer["test"].split()}
                   for answer in answers]
        task["test_reading"] = {"input_sha256": statement.reading_input_sha256(task), "state": "Read", "model": "made-up",
                                "entries": [testreading.settle_entry(task, entry, tests, given) for entry in entries]}

    TYPE_LINE = "When `load_all` is given a name that is not a string, it must raise `TypeError`."

    def test_a_behaviour_the_statement_leaves_out_becomes_one_line_with_the_tests_it_came_from(self):
        task = self.waiting(50)
        self.read(task, [
            {"test": "test_load_all", "verdict": "Stated", "quote": "loads every name in one call"},
            {"test": "test_not_a_name test_never_written", "verdict": "NotStated", "requirement": self.TYPE_LINE},
            {"test": "test_also_not_a_name", "verdict": "NotStated", "requirement": self.TYPE_LINE},
            {"test": "test_load", "verdict": "Stated", "quote": "the function is documented in the guide"}])
        self.assertEqual([entry["state"] for entry in task["test_reading"]["entries"]],
                         ["Stated", "Required", "UnknownTest", "Unverified"])
        self.assertEqual(task["test_reading"]["entries"][1]["unknown_tests"], ["test_never_written"])
        self.assertIsNone(statement.apply_reading(task))
        stated = task["statement"]
        self.assertEqual((stated["state"], [part["source"] for part in stated["parts"]]),
                         ("Complete", ["pull_request", "interface_requirements", "behaviour_requirements", "change_number"]))
        self.assertEqual(stated["parts"][2]["items"], [{"line": self.TYPE_LINE, "tests": ["test_not_a_name"]}])
        self.assertTrue(stated["text"].endswith(
            f"## {statement.BEHAVIOUR_HEADING}\n\n{statement.BEHAVIOUR_INTRODUCTION}\n\n- {self.TYPE_LINE}\n\n"
            "This change is pull request #50."))
        self.assertEqual(statement.not_ready(task, self.KIND), "")

    def test_a_statement_that_asks_for_the_opposite_of_a_test_rejects_the_task_and_names_the_test(self):
        task = self.waiting(51)
        self.read(task, [{"test": "test_blank_names", "verdict": "Contradicted", "checks": "Blank names are left out.",
                          "quote": "keeps blank names as they are"}])
        reason, detail = statement.apply_reading(task)
        self.assertEqual(reason, RejectReason.STATEMENT_CONTRADICTS_TESTS)
        self.assertIn("`test_blank_names` checks: Blank names are left out.", detail)
        self.assertIn("keeps blank names as they are", detail)
        # A contradiction whose quote is not in the statement counts for nothing.
        self.read(task, [{"test": "test_blank_names", "verdict": "Contradicted", "quote": "blank names are an error"}])
        self.assertIsNone(statement.apply_reading(task))

    def test_a_line_is_dropped_by_name_when_it_breaks_a_rule(self):
        task = self.waiting(52)
        tests, given = task["test_patch"], statement.text_before_reading(task)
        for line, failed in (
                (self.TYPE_LINE, ""),
                ("Blank names are skipped: write `if skip_blank and not name:` in the loop.", "NoFixLine"),
                ("Add the type check to pkg/core.py so that a number raises `TypeError`.", "NamesFixFile"),
                ("Add a changelog entry that says numbers raise `TypeError`.", "NamesRepoCheck"),
                ("`load_all` must take a `skip_blank` option that defaults to true.", "NamesFromTests"),
                ("A number must raise `TypeError`, as test_not_a_name checks.", "NoTestReference"),
                ("x" * 301, "WithinLength")):
            self.assertEqual(testreading.line_checks(task, line, tests, given), failed, line)
        self.read(task, [{"test": "test_not_a_name", "verdict": "NotStated",
                          "requirement": "Add the type check to pkg/core.py so that a number raises `TypeError`."}])
        self.assertEqual([(e["state"], e["detail"]) for e in task["test_reading"]["entries"]], [("LineRejected", "NamesFixFile")])
        self.assertIsNone(statement.apply_reading(task))
        self.assertEqual([part["source"] for part in task["statement"]["parts"]],
                         ["pull_request", "interface_requirements", "change_number"])

    def test_a_reading_counts_only_for_the_statement_and_the_tests_it_was_made_on(self):
        task = self.waiting(53)
        self.read(task, [{"test": "test_not_a_name", "verdict": "NotStated", "requirement": self.TYPE_LINE}])
        self.assertIsNotNone(statement.current_reading(task))
        task["pr"]["body"] += " A name that is not a string is an error."
        self.assertIsNone(statement.settle(CFG, self.paths.mirror, task, self.KIND, []))
        self.assertIsNone(statement.current_reading(task))
        self.assertEqual(task["statement"]["state"], StatementState.AWAITING_TEST_READING)

    def test_recheck_adds_the_lines_of_a_stored_reading_and_rejects_a_contradicted_task_without_a_model(self):
        kept, contradicted = self.waiting(54), self.waiting(55)
        self.read(kept, [{"test": "test_not_a_name", "verdict": "NotStated", "requirement": self.TYPE_LINE}])
        self.read(contradicted, [{"test": "test_blank_names", "verdict": "Contradicted", "quote": "keeps blank names as they are"}])
        for task in (kept, contradicted):
            states.accept(task)
            task["validation"] = PASSED_VALIDATION
        self.save(kept, contradicted)
        result = recheck.recheck(CFG, self.paths, dry_run=False, say=lambda text: None, kind=self.KIND)
        rows = {row["id"]: row for row in result["tasks"]}
        self.assertEqual((rows[kept["id"]]["after"], rows[kept["id"]]["requirement_lines"]), ("Validated", 2))
        self.assertEqual(rows[contradicted["id"]]["after"], "Rejected(StatementContradictsTests)")
        self.assertIn("test reading: 2 tasks hold a reading of their hidden tests (Contradicted 1, Required 1 tests); "
                      "0 statements wait for one", recheck.render(result, outcomes=False))

    def test_the_issue_kind_leaves_the_pull_request_body_out_and_the_title_alone_is_the_request_with_no_issue(self):
        issue = {"title": "Loading many names takes many calls", "body": "One call per name is slow."}
        with_issue = self.pull_request(56, self.FILES, "Add load_all", self.BODY, issue)
        without = self.pull_request(57, self.FILES, "Load several names", self.BODY)
        for task in (with_issue, without):
            self.assertIsNone(statement.settle(CFG, self.paths.mirror, task, StatementKind.ISSUE_WITH_REQUIREMENTS, []))
            self.assertNotIn("keeps blank names", task["statement"]["text"])
            self.assertEqual(task["statement"]["state"], StatementState.AWAITING_TEST_READING)
        self.assertEqual((with_issue["prompt"]["source"], without["prompt"]["source"]), ("pr_title_and_issue", "pr_title"))
        self.assertIn("One call per name is slow.", with_issue["statement"]["text"])
        # The tests import `load_all` from `pkg.core`, which does not define it at the base commit, so each statement
        # gives it with its module.
        self.assertEqual(without["prompt"]["parts"], [{"source": "pull_request", "text": "Load several names"}])
        for task in (with_issue, without):
            self.assertIn("- A function named `load_all`, importable from `pkg.core`.", task["statement"]["text"])


class Tickets(MadeUpRepo):
    """What a ticket lacks is read from the lines its completed statement adds, each line in one kind."""

    def test_each_added_line_gets_a_kind_and_a_label_is_split_by_whether_its_ticket_lacked_something(self):
        lacking = self.pull_request(60, TestReading.FILES, "Add load_all", TestReading.BODY)
        strip = {"pkg/core.py": "def load(name):\n    return name.strip()\n",
                 "tests/test_core.py": BASE_FILES["tests/test_core.py"] + "\n\ndef test_strip():\n    assert load(' a ') == 'a'\n"}
        complete = self.pull_request(61, strip, "Strip names", "`load` strips the spaces around a name.")
        statement.settle(CFG, self.paths.mirror, lacking, StatementKind.PULL_REQUEST_WITH_REQUIREMENTS, [])
        TestReading.read(self, lacking, [
            {"test": "test_not_a_name", "verdict": "NotStated", "requirement": TestReading.TYPE_LINE},
            {"test": "test_blank_names", "verdict": "NotStated",
             "requirement": "`load_all` returns the names it loaded in the order it was given them."}])
        statement.apply_reading(lacking)
        statement.settle(CFG, self.paths.mirror, complete, StatementKind.PULL_REQUEST_WITH_REQUIREMENTS, [])
        TestReading.read(self, complete, [{"test": "test_strip", "verdict": "Stated", "quote": "strips the spaces around a name"}])
        statement.apply_reading(complete)
        for task, outcome in ((lacking, "Fail"), (complete, "Pass")):
            states.accept(task)
            task["attempts"] = [{"label": "working", "number": 1, "status": {"state": "Graded", "outcome": outcome}}]
        self.save(lacking, complete)
        write_json(self.paths.run_file, {"repo": REPO, "run_id": "v1", "statement_kind": "PullRequestWithRequirements",
                                         "split": {"working": [lacking["id"], complete["id"]], "held_out": []}})
        result = tickets.tickets(self.paths, "working")
        self.assertEqual({kind: c["lines"] for kind, c in result["per_kind"].items()},
                         {"ExactText": 0, "InterfaceName": 1, "EdgeBehaviour": 1, "OtherBehaviour": 1})
        self.assertEqual((result["lacking"]["all"], result["with_reading"]), (1, 2))
        split = result["pass_split"]
        self.assertEqual((split["lacked_nothing"]["attempts_passed"], split["lacked_something"]["attempts_passed"]), (1, 0))
        self.assertEqual(tickets.interface_kind({"kind": "HiddenMessage"}), "ExactText")
        self.assertIn("EdgeBehaviour | 1 | 1", tickets.render(result))

        write_json(self.paths.run_file, {"repo": REPO, "run_id": "v1",
                                         "split": {"working": [complete["id"]], "held_out": [lacking["id"]]}})
        with self.assertRaises(tickets.TicketsRefused):
            tickets.tickets(self.paths, "working")

    def test_tickets_and_compare_name_the_stored_files_their_numbers_come_from(self):
        task = self.pull_request(62, LOAD_ALL, "Add load_all", "Adds `load_all(names)`.")
        states.accept(task)
        task["attempts"] = [{"label": arm, "number": 1, "status": {"state": "Graded", "outcome": "Pass"}} for arm in "ab"]
        self.save(task)
        write_json(self.paths.run_file, {"repo": REPO, "run_id": "v1", "split": {"working": [task["id"]], "held_out": []}})
        first = tickets.tickets(self.paths, None)
        self.assertEqual((first["stored_source"]["task_files"], first["stored_source"]["tasks_dir"]), (1, str(self.paths.tasks)))
        self.assertIn(f"stored data: 1 task files in {self.paths.tasks}", tickets.render(first))
        compared = report.compare(self.paths, ["a", "b"])["stored_source"]
        self.assertEqual((compared["task_files_sha256"], compared["keys"]),
                         (first["stored_source"]["task_files_sha256"], ["attempts[].status"]))
        self.assertIn("NOT the stored run", report.render_comparison(report.compare(self.paths, ["a", "b"])))
        with mock.patch.dict("os.environ", {"BLAMINGO_RUNS": str(self.paths.repo_dir.parent)}):
            self.assertTrue(tickets.tickets(self.paths, None)["stored_source"]["is_stored_run"])
        task["pr"]["title"] = "Add load_all, changed"
        self.save(task)
        self.assertNotEqual(tickets.tickets(self.paths, None)["stored_source"]["task_files_sha256"],
                            first["stored_source"]["task_files_sha256"])


class TicketRewrite(MadeUpRepo):
    """The arm of the rewritten ticket: the rewrite in place of the request, the same interface lines and number."""

    REWRITTEN = "# Load several names\n\n## What should change and why\n\nOne call should load several names."

    def rewritten_task(self, number: int) -> dict:
        task = self.pull_request(number, LOAD_ALL, *CompletedStatement.REQUEST)
        self.assertIsNone(statement.settle(CFG, self.paths.mirror, task, StatementKind.PULL_REQUEST_WITH_INTERFACE, []))
        task["ticket_rewrite"] = {"state": "Rewritten", "text": self.REWRITTEN,
                                  "input_sha256": statement.rewrite_input_sha256(task)}
        return task

    def test_the_arm_is_told_the_rewrite_with_the_interface_lines_of_the_ticket_as_written(self):
        task = self.rewritten_task(70)
        kind, arm = StatementKind.PULL_REQUEST_WITH_INTERFACE, StatementKind.TICKET_REWRITTEN
        self.assertEqual(statement.not_ready(task, kind, arm), "")
        told = statement.for_arm(task, arm)
        self.assertEqual([part["source"] for part in told["parts"]],
                         ["ticket_rewritten", "interface_requirements", "change_number"])
        self.assertEqual(told["text"], self.REWRITTEN + "\n\n" + task["statement"]["parts"][1]["text"]
                         + "\n\nThis change is pull request #70.")
        self.assertEqual(statement.text(task), task["statement"]["text"])
        self.assertNotEqual(statement.sha256(task, arm), statement.sha256(task))
        agent = load_agent_config("claude-code")
        spec = AttemptSpec("rewritten", 1, agent.model, agent.effort, None, Limits(30, 1.0, 900), None,
                           states.ShellAccess.TEST_COMMAND_ONLY, states.TestCommandInPrompt.NAMED,
                           states.Environment.PREPARED, arm)
        self.assertTrue(prompt_for(task, agent, CFG, spec).startswith(told["text"] + "\n\nMake the change"))
        # A rewrite made from another request counts for nothing, and a refused one is never told.
        task["pr"]["body"] += " Names are loaded in order."
        statement.settle(CFG, self.paths.mirror, task, kind, [])
        self.assertIn("no current rewrite", statement.not_ready(task, kind, arm))
        self.assertIn("runs only on a run of kind", statement.not_ready(task, kind, StatementKind.PULL_REQUEST_TEXT))

    def test_a_run_of_the_rewritten_kind_waits_for_a_rewrite(self):
        task = self.rewritten_task(71)
        self.assertIsNone(statement.settle(CFG, self.paths.mirror, task, StatementKind.TICKET_REWRITTEN, []))
        self.assertEqual((task["statement"]["state"], task["statement"]["parts"][0]["source"]), ("Complete", "ticket_rewritten"))
        del task["ticket_rewrite"]
        statement.settle(CFG, self.paths.mirror, task, StatementKind.TICKET_REWRITTEN, [])
        self.assertEqual(task["statement"]["state"], StatementState.AWAITING_REWRITE)

    def test_a_rewrite_that_adds_a_fix_line_or_names_a_hidden_test_is_refused_by_name(self):
        task = self.rewritten_task(72)
        mirror = self.paths.mirror
        self.assertEqual(rewrite.refusal(task, self.REWRITTEN, mirror), "")
        self.assertTrue(rewrite.refusal(task, self.REWRITTEN + "\n\nSkip it: `if name in loaded:`", mirror)
                        .startswith("AddsFixLine"))
        self.assertEqual(rewrite.refusal(task, self.REWRITTEN + "\n\nThe function goes in pkg/core.py.", mirror),
                         "NamesFixFile: `pkg/core.py`")
        self.assertEqual(rewrite.refusal(task, self.REWRITTEN + "\n\nSee test_load_all.", mirror),
                         "NamesHiddenTest: `test_load_all`")

    def test_a_task_whose_attempts_were_told_its_rewrite_is_never_rewritten_again(self):
        task = self.rewritten_task(75)
        task["ticket_rewrite"]["input_sha256"] = "0" * 64
        self.assertTrue(rewrite.needs_rewrite(task))
        # A new rewrite could be refused after the outcomes were seen, and drop the task from both arms.
        task["attempts"] = [{"label": "rewritten", "statement_kind": "TicketRewritten"}]
        self.assertFalse(rewrite.needs_rewrite(task))

    def run_set(self, task_ids: list[str], arms: list[runset.Arm]) -> tuple[states.SetResult, list[tuple[str, str]]]:
        """run-set with every attempt stood in for, so no agent runs and no container starts."""
        started = []

        def attempt(cfg, agent, paths, task, spec, scope, cancel, replaces):
            started.append((task["id"], spec.label))
            return {"id": f"attempt-{len(started)}", "status": {"state": "Graded", "outcome": "Pass"},
                    "cost": {"kind": "Measured", "usd": 0.01}, "total_seconds": 1}

        binary = mock.Mock(version="2.1.326", path="/made-up/claude", sha256="0" * 64, record=dict)
        with mock.patch.object(runset, "run_attempt", attempt), \
                mock.patch.object(runset.hostprograms, "versions", dict), \
                mock.patch.object(runset.hostprograms, "summary", lambda host: "-"), \
                mock.patch.object(runset.sandbox, "blamingo_containers", list), \
                contextlib.redirect_stdout(io.StringIO()), made_up_key_file():
            ended = runset.run_set(CFG, load_agent_config("claude-code"), self.paths, task_ids, arms, "claude-opus-5-5",
                                   states.Effort.HIGH, binary, Limits(30, 1.0, 900), 1, 1, 10.0, runset.ErrorStop(3, 5),
                                   images.ImageScope(keep=False))
        return ended, started

    def test_a_task_whose_rewrite_was_refused_is_left_out_of_both_arms_by_run_set_before_any_attempt(self):
        """Before the fix run-set stopped on the refused task, so a TicketRewritten arm could not run on the held-out set."""
        told, refused = self.rewritten_task(73), self.rewritten_task(74)
        refused["ticket_rewrite"] = {**refused["ticket_rewrite"], "state": "Refused", "detail": "LeaksFix: score 1.0"}
        self.save(told, refused)
        write_json(self.paths.run_file, {**read_json(self.paths.run_file), "statement_kind": "PullRequestWithInterface"})
        none = variants.load_variant(variants.NONE)
        as_written = runset.Arm("as-written", none, states.ShellAccess.TEST_COMMAND_ONLY, states.TestCommandInPrompt.NAMED)
        rewritten = dataclasses.replace(as_written, label="rewritten", statement_kind=StatementKind.TICKET_REWRITTEN)
        ids = [told["id"], refused["id"]]
        ended, started = self.run_set(ids, [as_written, rewritten])
        self.assertEqual(ended, states.SetResult.COMPLETED)
        self.assertEqual(sorted(started), [(told["id"], "as-written"), (told["id"], "rewritten")])
        run_set = read_json(self.paths.run_file)["run_sets"][-1]
        self.assertEqual((run_set["tasks"], run_set["rewrite_refused"]),
                         ([told["id"]], [{"task": refused["id"], "detail": "LeaksFix: score 1.0"}]))
        self.assertIn(f"{refused['id']}: left out of every arm", self.paths.run_set_log.read_text())
        # A refusal made from another request is no answer for this one: the task waits for `rewrite`.
        refused["pr"]["body"] += " Names are loaded in order."
        statement.settle(CFG, self.paths.mirror, refused, StatementKind.PULL_REQUEST_WITH_INTERFACE, [])
        self.save(refused)
        with self.assertRaisesRegex(SystemExit, "no current rewrite"):
            self.run_set(ids, [as_written, rewritten])
        # With no arm told the rewrite, the refusal changes nothing.
        self.assertEqual(self.run_set(ids, [as_written])[1], [(told["id"], "as-written"), (refused["id"], "as-written")])


class RunSetImages(MadeUpRepo):
    """run-set removes an image once no cell left in the command needs it (issue #202).

    `docker` is replaced: a build puts the tag on a made-up machine and `rmi` takes it off, so the engine's own
    ensure_image and ImageScope decide what is built and removed. No container starts.
    """

    def setUp(self):
        super().setUp()
        self.on_machine: set[str] = set()
        self.events: list[tuple] = []

        def run(cmd, **_kwargs):
            tag = cmd[cmd.index("--tag") + 1]
            self.on_machine.add(tag)
            self.events.append(("build", tag))
            return proc.Result(proc.Finish.EXITED, 0, "", "", 1.0)

        def docker(*args):
            if args[0] == "rmi":
                for tag in args[1:]:
                    if tag in self.on_machine:
                        self.on_machine.remove(tag)
                        self.events.append(("rmi", tag))
            return subprocess.CompletedProcess(args, 0, "", "")

        for patch in (mock.patch.object(images, "_has_image", lambda ref: ref in self.on_machine),
                      mock.patch.object(images, "image_id", lambda ref: f"sha256:{ref}" if ref in self.on_machine else ""),
                      mock.patch.object(images.proc, "run", run), mock.patch.object(images, "_docker", docker),
                      mock.patch.object(images, "read_contents", lambda tag: {})):
            patch.start()
            self.addCleanup(patch.stop)

    def ensure(self, task: dict, scope: images.ImageScope) -> images.Image:
        with tempfile.TemporaryDirectory() as deps:
            images.write_dependency_files(CFG, self.paths.mirror, task["base_commit"], Path(deps))
            return images.ensure_image(CFG, self.paths.images, Path(deps), scope,
                                       images.base_date(self.paths.mirror, task["base_commit"]))

    def test_an_image_is_removed_after_the_last_cell_that_needs_it_and_a_later_need_builds_it_again(self):
        """Before the fix no image was removed until the command ended, so a run of many base commits filled the disk."""
        self.run_git("checkout", "--quiet", "-B", "other-base", self.base)
        self.write({"pyproject.toml": "[project]\nname = 'pkg'\n"})
        other_base = self.commit("Another dependency set")
        tasks = [self.pull_request(number, LOAD_ALL, *CompletedStatement.REQUEST) for number in (80, 81)]
        for task in tasks:
            statement.settle(CFG, self.paths.mirror, task, StatementKind.PULL_REQUEST_WITH_INTERFACE, [])
        tasks[1]["base_commit"] = other_base
        self.save(*tasks)
        write_json(self.paths.run_file, {**read_json(self.paths.run_file), "statement_kind": "PullRequestWithInterface"})
        tag_a, tag_b = (images.image_tag(CFG, images.image_key_at(CFG, self.paths.mirror, t["base_commit"])) for t in tasks)
        self.assertNotEqual(tag_a, tag_b)

        def attempt(cfg, agent, paths, task, spec, scope, cancel, replaces):
            self.assertEqual(self.ensure(task, scope).state, states.ImageState.READY)
            self.events.append(("cell", task["id"], spec.number))
            return {"id": f"attempt-{len(self.events)}", "status": {"state": "Errored", "reason": "EngineError"},
                    "cost": {"kind": "Measured", "usd": 0.0}, "total_seconds": 1}

        none = variants.load_variant(variants.NONE)
        arms = [runset.Arm(label, none, states.ShellAccess.TEST_COMMAND_ONLY, states.TestCommandInPrompt.NAMED)
                for label in ("x", "y")]
        binary = mock.Mock(version="2.1.326", path="/made-up/claude", sha256="0" * 64, record=dict)
        scope = images.ImageScope(keep=False)
        with mock.patch.object(runset, "run_attempt", attempt), \
                mock.patch.object(runset.hostprograms, "versions", dict), \
                mock.patch.object(runset.hostprograms, "summary", lambda host: "-"), \
                mock.patch.object(runset.sandbox, "blamingo_containers", list), \
                contextlib.redirect_stdout(io.StringIO()), made_up_key_file():
            runset.run_set(CFG, load_agent_config("claude-code"), self.paths, [t["id"] for t in tasks], arms,
                           "claude-opus-5-5", states.Effort.HIGH, binary, Limits(30, 1.0, 900), 2, 1, 10.0,
                           runset.ErrorStop(99, 99), scope)
            a, b = (t["id"] for t in tasks)
            # Each image is built once and removed right after the last of the 4 cells (2 arms x 2 rounds) of its task.
            self.assertEqual(self.events, [
                ("build", tag_a), ("cell", a, 1), ("build", tag_b), ("cell", b, 1), ("cell", a, 1), ("cell", b, 1),
                ("cell", a, 2), ("cell", b, 2), ("cell", a, 2), ("rmi", tag_a), ("cell", b, 2), ("rmi", tag_b)])
            self.assertEqual((scope.built, self.on_machine), ([], set()))
            log = self.paths.run_set_log.read_text()
            self.assertIn(f"removed image {tag_a} (pass --keep-images to keep it)", log)
            self.assertIn(f"removed image {tag_b}", log)
            # A need after the removal builds the image again rather than taking it for Ready or BuildFailed.
            self.assertEqual(self.ensure(tasks[0], scope).state, states.ImageState.READY)
            self.assertEqual((self.events[-1], scope.built), (("build", tag_a), [tag_a]))

    def test_the_bare_image_of_a_prepared_image_is_removed_with_it(self):
        scope = images.ImageScope(keep=False)
        with contextlib.redirect_stdout(io.StringIO()), tempfile.TemporaryDirectory() as checkout:
            prepared = images.ensure_image(CFG, self.paths.images, Path(checkout), scope, "2026-06-01T00:00:00Z")
            bare =images.ensure_bare_image(CFG, self.paths.images, Path(checkout), scope, prepared)
            self.assertEqual(scope.children, {prepared.tag: [bare.tag]})
            scope.release(prepared.tag)
        self.assertEqual(self.events[-2:], [("rmi", bare.tag), ("rmi", prepared.tag)])
        self.assertEqual((scope.built, scope.children, self.on_machine), ([], {}, set()))

    def test_with_keep_images_nothing_is_removed(self):
        scope = images.ImageScope(keep=True)
        with contextlib.redirect_stdout(io.StringIO()), tempfile.TemporaryDirectory() as checkout:
            prepared = images.ensure_image(CFG, self.paths.images, Path(checkout), scope, "2026-06-01T00:00:00Z")
            scope.release(prepared.tag)
        self.assertEqual(self.on_machine, {prepared.tag})


class TestSupportFiles(MadeUpRepo):
    """A file outside the test globs that only the tests read is hidden test material, not part of the fix."""

    TEST = LOAD_ALL["tests/test_core.py"] + ("\n\ndef test_fixture():\n"
                                             "    assert open('fixtures/names.env').read() == 'NAMES=a,b\\n'\n")
    FILES = {**LOAD_ALL, "tests/test_core.py": TEST, "fixtures/names.env": "NAMES=a,b\n", "docs/usage.md": "Use load_all.\n"}

    def kinds(self, task: dict) -> dict[str, str]:
        return {change["path"]: change["kind"] for change in task["changes"]}

    def test_a_file_only_the_hidden_tests_name_travels_in_the_test_patch(self):
        task = self.pull_request(40, self.FILES, "Add load_all", "Adds `load_all(names)`.")
        self.assertEqual(self.kinds(task), {"docs/usage.md": "other", "fixtures/names.env": "test_support",
                                            "pkg/core.py": "source", "tests/test_core.py": "test"})
        support = next(c for c in task["changes"] if c["path"] == "fixtures/names.env")["test_support"]
        self.assertEqual(support, {"rule": "NamedByHiddenTestsOnly", "named_in": "tests/test_core.py"})
        self.assertIn("fixtures/names.env", task["test_patch"])
        self.assertNotIn("fixtures/names.env", task["gold_patch"])
        self.assertIn("docs/usage.md", task["gold_patch"])
        self.assertEqual(task["tests_to_run"], ["tests/test_core.py"])

    def test_a_file_that_source_code_names_too_stays_in_the_fix(self):
        files = {**self.FILES, "pkg/cli.py": BASE_FILES["pkg/cli.py"] + "DEFAULTS = 'fixtures/names.env'\n"}
        task = self.pull_request(41, files, "Add load_all", "Adds `load_all(names)`.")
        self.assertEqual(self.kinds(task)["fixtures/names.env"], "other")
        self.assertIn("fixtures/names.env", task["gold_patch"])

    def test_a_document_a_test_names_stays_in_the_fix(self):
        test = LOAD_ALL["tests/test_core.py"] + "\n\ndef test_docs():\n    assert 'load_all' in open('docs/usage.md').read()\n"
        task = self.pull_request(44, {**self.FILES, "tests/test_core.py": test}, "Add load_all", "Adds `load_all(names)`.")
        self.assertEqual(self.kinds(task)["docs/usage.md"], "other")
        self.assertIn("docs/usage.md", task["gold_patch"])

    def test_a_file_the_tests_read_without_naming_it_is_test_support_by_the_config_glob(self):
        files = {**LOAD_ALL, "test.env": "TOKEN=made-up\n"}
        by_rule = mine.split_change(CFG, self.pull_request_mirror(42, files), self.base, self.head)
        self.assertEqual({c["path"]: c["kind"] for c in by_rule["changes"]}["test.env"], "other")
        cfg = dataclasses.replace(CFG, test_support_globs=["test.env"])
        by_glob = mine.split_change(cfg, self.paths.mirror, self.base, self.head)
        change = next(c for c in by_glob["changes"] if c["path"] == "test.env")
        self.assertEqual((change["kind"], change["test_support"]), ("test_support", {"rule": "ConfigGlob", "glob": "test.env"}))
        self.assertIn("test.env", by_glob["test_patch"])
        self.assertNotIn("test.env", by_glob["gold_patch"])

    def pull_request_mirror(self, number: int, files: dict[str, str]) -> Path:
        self.head = self.pull_request(number, files, "Add load_all", "Adds `load_all(names)`.")["pr"]["head_sha"]
        return self.paths.mirror

    def test_recheck_moves_the_file_in_a_stored_task_and_sends_the_task_back_to_validate(self):
        task = self.pull_request(43, self.FILES, "Add load_all", "Adds `load_all(names)`.")
        new_test_patch = task["test_patch"]
        # As a run mined before the rule stored it: the fixture was part of the gold patch, and GOLD passed with it.
        old = mine.split_change(dataclasses.replace(CFG, source_globs=["pkg/*", "fixtures/*"]), self.paths.mirror,
                                task["base_commit"], task["pr"]["head_sha"])
        self.assertIn("fixtures/names.env", old["gold_patch"])
        task |= old
        next(c for c in task["changes"] if c["path"] == "fixtures/names.env")["kind"] = "other"
        states.accept(task)
        task["validation"] = PASSED_VALIDATION
        self.save(task)

        result = recheck.recheck(CFG, self.paths, dry_run=False, say=lambda text: None)

        row = result["tasks"][0]
        self.assertEqual((row["change"], row["after"], row["moved"]),
                         (recheck.Change.TO_VALIDATE_AGAIN, "Candidate", ["fixtures/names.env"]))
        stored = self.task(43)
        self.assertEqual(stored["test_patch"], new_test_patch)
        self.assertEqual(stored["history"][-1]["step"], "revalidate")
        self.assertFalse(states.validation_holds(stored))
        again = recheck.recheck(CFG, self.paths, dry_run=False, say=lambda text: None)
        self.assertEqual((again["tasks"][0]["change"], again["tasks"][0]["moved"]), (recheck.Change.KEPT, []))


class TestingModule(MadeUpRepo):
    """A package's testing module holds shared test classes. The human's new tests there are hidden test material."""

    CHECKS = ("from pkg.core import load\n\n\nclass LoadChecks:\n    def test_one(self):\n"
              "        assert load('a') == 'a'\n")
    NEW_CHECKS = CHECKS + "\n    def test_several(self):\n        from pkg.core import load_all\n" \
                          "        assert load_all(['a', 'a']) == ['a']\n"
    TEST = "from pkg.testing.checks import LoadChecks\n\n\nclass TestLoad(LoadChecks):\n    pass\n"

    def setUp(self):
        super().setUp()
        self.write({"pkg/testing/__init__.py": "", "pkg/testing/checks.py": self.CHECKS, "tests/test_checks.py": self.TEST})
        self.base = self.commit("Testing module")

    def test_a_changed_file_of_the_testing_module_only_tests_import_travels_in_the_test_patch(self):
        files = {"pkg/core.py": LOAD_ALL["pkg/core.py"], "pkg/testing/checks.py": self.NEW_CHECKS,
                 "tests/test_checks.py": self.TEST + "\n# same\n"}
        task = self.pull_request(50, files, "Load several names", "Loading several names should take one call.")
        change = next(c for c in task["changes"] if c["path"] == "pkg/testing/checks.py")
        self.assertEqual((change["kind"], change["test_support"]), ("test_support", {
            "rule": "TestingModule", "folder": "pkg/testing", "module": "pkg.testing", "imported_in": "tests/test_checks.py"}))
        self.assertIn("def test_several", task["test_patch"])
        self.assertNotIn("pkg/testing/checks.py", task["gold_patch"])
        # Its tests are read like the test modules': they need `load_all`, which only the fix has.
        statement.settle(CFG, self.paths.mirror, task, StatementKind.PULL_REQUEST_WITH_INTERFACE, [])
        self.assertIn("pkg/testing/checks.py", [e["test"]["path"] for e in task["fairness_check"]["evidence"]])

    def test_a_testing_module_that_source_code_imports_stays_in_the_fix(self):
        files = {**LOAD_ALL, "pkg/testing/checks.py": self.NEW_CHECKS, "tests/test_checks.py": self.TEST + "\n# same\n",
                 "pkg/cli.py": BASE_FILES["pkg/cli.py"] + "from pkg.testing import checks\n"}
        task = self.pull_request(51, files, "Add load_all", "Loading several names should take one call.")
        self.assertEqual(next(c for c in task["changes"] if c["path"] == "pkg/testing/checks.py")["kind"], "source")

    def test_a_folder_the_config_names_is_a_testing_module_too(self):
        self.write({"pkg/helpers/__init__.py": "", "pkg/helpers/checks.py": self.CHECKS,
                    "tests/test_checks.py": self.TEST.replace("pkg.testing", "pkg.helpers")})
        self.base = self.commit("Helpers")
        files = {**LOAD_ALL, "pkg/helpers/checks.py": self.NEW_CHECKS,
                 "tests/test_checks.py": self.TEST.replace("pkg.testing", "pkg.helpers") + "\n# same\n"}
        self.pull_request(52, files, "Add load_all", "Loading several names should take one call.")
        head = self.run_git("rev-parse", "HEAD")
        kinds = {c["path"]: c["kind"] for c in mine.split_change(CFG, self.paths.mirror, self.base, head)["changes"]}
        self.assertEqual(kinds["pkg/helpers/checks.py"], "source")
        cfg = dataclasses.replace(CFG, testing_folders=["pkg/helpers"])
        kinds = {c["path"]: c["kind"] for c in mine.split_change(cfg, self.paths.mirror, self.base, head)["changes"]}
        self.assertEqual(kinds["pkg/helpers/checks.py"], "test_support")

    def test_recheck_rejects_a_task_whose_only_source_file_moves_to_the_tests(self):
        files = {"pkg/testing/checks.py": self.NEW_CHECKS.replace("load_all(['a', 'a']) == ['a']", "load('b') == 'b'"),
                 "tests/test_checks.py": self.TEST + "\n# same\n"}
        task = self.pull_request(53, files, "More checks", "Check one more name.")
        self.assertEqual(task["status"]["reason"], RejectReason.NO_SOURCE_CHANGE)
        # As a run mined before the rule stored it: the testing module was the fix, and the task was Validated.
        def diff(path: str) -> str:
            return git.git("--git-dir", self.paths.mirror, "diff", "--binary", task["base_commit"], task["pr"]["head_sha"],
                           "--", path)

        task["changes"] = [{"path": "pkg/testing/checks.py", "status": "M", "kind": "source"},
                           {"path": "tests/test_checks.py", "status": "M", "kind": "test"}]
        task["gold_patch"], task["test_patch"] = diff("pkg/testing/checks.py"), diff("tests/test_checks.py")
        task["status"] = {"state": "Validated"}
        task["validation"] = PASSED_VALIDATION
        self.save(task)
        row = recheck.recheck(CFG, self.paths, dry_run=False, say=lambda text: None)["tasks"][0]
        self.assertEqual((row["change"], row["after"]), (recheck.Change.REJECTED, "Rejected(NoSourceChange)"))


CHUNKS = ("def load(name):\n    if not isinstance(name, str):\n        raise TypeError(\n"
          "            f\"A name must be a text or a list of texts; got \"\n"
          "            f\"{name!r} of type {type(name).__name__}.\"\n        )\n    return name\n")


class MessageTemplate(MadeUpRepo):
    """A message the fix formats at run time. A test that checks the value in it needs the whole message."""

    def settle(self, number: int, source: str, test_lines: str) -> tuple[dict, tuple | None]:
        test = BASE_FILES["tests/test_core.py"].replace("from pkg.core import load", "import pytest\n\nfrom pkg.core import load")
        task = self.pull_request(number, {"pkg/core.py": source, "tests/test_core.py": test + test_lines},
                                 "Refuse a name that is not a text", "Loading a number should fail with a clear message.")
        verdict = statement.settle(CFG, self.paths.mirror, task, StatementKind.PULL_REQUEST_WITH_INTERFACE, [])
        lines = [item["line"] for part in task["statement"]["parts"] if part["source"] == "interface_requirements"
                 for item in part["items"]]
        return {"task": task, "lines": lines}, verdict

    def test_a_message_built_from_an_f_string_is_given_whole_with_its_placeholders_in_words(self):
        tests = ("\n\ndef test_number():\n    with pytest.raises(TypeError, match='A name must be a text or a list'):\n"
                 "        load(1)\n    with pytest.raises(TypeError, match='must be a text or a list of texts; got 2.5 of "
                 "type float'):\n        load(2.5)\n")
        found, verdict = self.settle(60, CHUNKS, tests)
        self.assertIsNone(verdict)
        self.assertEqual(found["lines"], [
            "The exact text `A name must be a text or a list of texts; got {repr of name} of type {type name of name}.`, "
            "where each part in braces stands for the value it names."])
        # The template is a message: it holds no line of the fix and no code of it.
        self.assertNotIn("__name__", found["task"]["statement"]["text"])

    def test_percent_and_format_messages_are_given_as_templates_too(self):
        for number, raise_line in ((61, "raise TypeError('cannot load %r, a %s' % (name, type(name).__name__))"),
                                   (62, "raise TypeError('cannot load {!r}, a {}'.format(name, type(name).__name__))")):
            source = (f"def load(name):\n    if not isinstance(name, str):\n        {raise_line}\n"
                      "    filler_a = 1\n    filler_b = 2\n    return name\n")
            found, verdict = self.settle(number, source, "\n\ndef test_number():\n    with pytest.raises(TypeError, "
                                         "match=\"cannot load 2.5, a float\"):\n        load(2.5)\n")
            self.assertIsNone(verdict)
            self.assertEqual(found["lines"], ["The exact text `cannot load {repr of name}, a {type name of name}`, where "
                                              "each part in braces stands for the value it names."])

    def test_a_placeholder_without_words_rejects_only_a_task_whose_test_checks_its_value(self):
        source = CHUNKS.replace("{name!r} of type {type(name).__name__}", "{n!r} of type {kind(name)}").replace(
            "    if not", "    n = name\n    if not")
        tests = "\n\ndef test_number():\n    with pytest.raises(TypeError, match='texts; got 2.5 of type float'):\n" \
                "        load(2.5)\n"
        _, verdict = self.settle(63, source, tests.replace("texts; got", "A name must be a text or a list of texts; got"))
        self.assertEqual(verdict[0], RejectReason.MESSAGE_CANNOT_BE_STATED)
        self.assertIn("`n!r`, `kind(name)`", verdict[1])
        found, verdict = self.settle(64, source, "\n\ndef test_number():\n    with pytest.raises(TypeError, "
                                     "match='A name must be a text or a list of texts'):\n        load(2.5)\n")
        self.assertIsNone(verdict)
        self.assertEqual(found["lines"], ["The exact text `A name must be a text or a list of texts`."])


class IssueFetch(MadeUpRepo):
    """GitHub sometimes answers the read of an issue with HTTP 502. A request without its issue is half a statement."""

    def test_gh_api_tries_again_after_a_server_error(self):
        calls = []

        def run(args, **kw):
            calls.append(args)
            if len(calls) < 3:
                raise subprocess.CalledProcessError(1, args, "", "gh: Server Error (HTTP 502)")
            return subprocess.CompletedProcess(args, 0, '{"number": 7}', "")

        with mock.patch.object(mine.subprocess, "run", run):
            self.assertEqual(mine.gh_api("repos/made-up/pkg/issues/7", waits=(0, 0, 0)), {"number": 7})
            self.assertEqual(len(calls), 3)
            calls.clear()
            with self.assertRaises(subprocess.CalledProcessError):
                mine.gh_api("repos/made-up/pkg/issues/7", waits=(0,))

    def gh(self, answer):
        def fake(path):
            if answer is None:
                raise subprocess.CalledProcessError(1, ["gh", "api", path], "", "gh: Server Error (HTTP 502)")
            return answer
        return mock.patch.object(mine, "gh_api", fake)

    ISSUE = {"number": 7, "html_url": "https://example.invalid/7", "title": "Loading many names is slow",
             "body": "Each name takes a call of its own."}

    def test_a_task_whose_issue_cannot_be_fetched_is_left_out_by_name_and_recheck_fetches_it_again(self):
        with self.gh(None):
            task = self.pull_request(70, LOAD_ALL, "Add load_all", "Fixes #7. Adds `load_all(names)`.")
        self.assertEqual(task["linked_issue"]["state"], LinkedIssue.FETCH_FAILED)
        self.assertEqual(task["status"]["reason"], RejectReason.ISSUE_NOT_FETCHED)
        self.assertIn("issue #7", task["status"]["detail"])
        # As Validate stored a task under the rule before, with half a statement.
        with self.gh(None):
            stored = self.pull_request(71, LOAD_ALL, "Add load_all", "Fixes #7. Adds `load_all(names)`.")
        stored["linked_issue"] = {"state": "FetchFailed", "number": 7, "detail": "gh: Server Error (HTTP 502)"}
        stored["status"] = {"state": "Candidate"}
        states.accept(stored)
        stored["validation"] = PASSED_VALIDATION
        self.save(task, stored)
        with self.gh(None):
            rows = {row["id"]: row for row in recheck.recheck(CFG, self.paths, dry_run=False, say=lambda t: None)["tasks"]}
        self.assertEqual(rows[stored["id"]]["after"], "Rejected(IssueNotFetched)")
        with self.gh(self.ISSUE):
            rows = {row["id"]: row for row in recheck.recheck(CFG, self.paths, dry_run=False, say=lambda t: None)["tasks"]}
        self.assertEqual((rows[task["id"]]["change"], rows[task["id"]]["after"]), (recheck.Change.REOPENED, "Candidate"))
        self.assertEqual((rows[stored["id"]]["change"], rows[stored["id"]]["after"]), (recheck.Change.RESTORED, "Validated"))
        self.assertIn("Each name takes a call of its own.", statement.text(self.task(71)))


class PublicNames(MadeUpRepo):
    """A made-up public API source: one JSON file at one tag, as a repo config would name it."""

    API = {"operations": {"CreateAgentSpace": {"name": "CreateAgentSpace"}},
           "shapes": {"AgentSpaceNotFound": {"documentation": "<p>Raised when verify_totp finds no agent space.</p>"}}}
    CLIENT = ("class Client:\n    def create_agent_space(self, name):\n        if not name:\n"
              "            raise KeyError(\"AgentSpaceNotFound\")\n        return {\"name\": name}\n")
    TEST = ("import pytest\n\nfrom pkg.client import Client\n\n\ndef test_create():\n"
            "    assert Client().create_agent_space(\"a\") == {\"name\": \"a\"}\n\n\ndef test_missing():\n"
            "    with pytest.raises(KeyError, match=\"AgentSpaceNotFound\"):\n        Client().create_agent_space(\"\")\n")

    def api_source(self) -> fairness.PublicSource:
        repo = Path(self.tmp.name) / "api"
        (repo / "data" / "svc").mkdir(parents=True)
        (repo / "data" / "svc" / "service-2.json").write_text(json.dumps(self.API))
        for args in (["init", "--quiet"], ["add", "--all"], [*git.SEAL_IDENTITY, "commit", "--quiet", "-m", "models"],
                     ["tag", "1.0"]):
            subprocess.run(["git", *args], cwd=repo, env=git.GIT_ENV, check=True)
        return fairness.PublicSource("made-up/api@1.0", repo / ".git", "refs/tags/1.0", ("data",))

    def test_names_the_public_api_fixes_are_not_hidden_and_are_listed_with_their_source(self):
        task = self.pull_request(12, {"pkg/client.py": self.CLIENT, "tests/test_client.py": self.TEST},
                                 "Add agent spaces", "Implement the agent space operations of the service.")
        self.assertEqual(fairness.rejection(fairness.check(self.paths.mirror, task, []))[0], RejectReason.HIDDEN_NAME)
        result = fairness.check(self.paths.mirror, task, [self.api_source()])
        self.assertIsNone(fairness.rejection(result))
        self.assertEqual({(e["text"], e["source"], e["matched"]) for e in result["public"]}, {
            ("create_agent_space", "made-up/api@1.0", "JsonStringWithoutUnderscoresAndCase"),
            ("AgentSpaceNotFound", "made-up/api@1.0", "JsonString")})

    def test_a_name_that_is_only_inside_a_longer_string_of_the_source_stays_hidden(self):
        client = self.CLIENT + "\n\ndef verify_totp(code):\n    return code == \"000000\"\n"
        test = self.TEST + "\n\ndef test_totp():\n    from pkg.client import verify_totp\n    assert verify_totp(\"000000\")\n"
        task = self.pull_request(13, {"pkg/client.py": client, "tests/test_client.py": test},
                                 "Add agent spaces", "Implement the agent space operations of the service.")
        result = fairness.check(self.paths.mirror, task, [self.api_source()])
        self.assertEqual([e["text"] for e in result["evidence"]], ["verify_totp"])
        self.assertEqual(fairness.rejection(result)[0], RejectReason.HIDDEN_NAME)


class ImportedNames(MadeUpRepo):
    """A name the tests import from a new module is a word the base tree has anyway (`filters`, in `policy.yml`),
    as `read` and `Event` are in MadHacks."""

    # A method of the same name comes first: the line must still give the module level function.
    POLICY = ("class Policy:\n    def filters(self):\n        return []\n\n\n"
              "def filters(policy):\n    return policy.get('filters', [])\n")
    CALL = "\n\ndef test_filters():\n    assert {}({{'filters': [1]}}) == [1]\n"
    REQUEST = ("Read a policy's filter list", "A policy's filter list should be readable on its own.")
    LINE = ("A function named `filters`, importable from `pkg.policy`. The tests call it with 1 positional argument. "
            "The change does not annotate the types of its parameters. The tests use what it returns, and the change "
            "does not annotate its type.")

    def settle(self, number: int, files: dict[str, str], kind: StatementKind) -> tuple[dict, tuple | None]:
        task = self.pull_request(number, {"pkg/policy.py": self.POLICY, **files}, *self.REQUEST)
        return task, statement.settle(CFG, self.paths.mirror, task, kind, [])

    def test_a_name_imported_from_a_module_the_base_lacks_is_hidden_though_the_word_is_in_the_base_tree(self):
        test = "from pkg.policy import filters" + self.CALL.format("filters")
        task, verdict = self.settle(70, {"tests/test_policy.py": test}, StatementKind.PULL_REQUEST_TEXT)
        self.assertEqual(verdict, (RejectReason.HIDDEN_NAME, (
            "tests need `filters` (new function) at tests/test_policy.py:1 (`from pkg.policy import filters`), which the "
            "fix adds at pkg/policy.py:6 (`def filters(policy):`); `pkg.policy` does not define it at the base commit")))
        task, verdict = self.settle(71, {"tests/test_policy.py": test}, StatementKind.PULL_REQUEST_WITH_INTERFACE)
        self.assertIsNone(verdict)
        self.assertEqual([item["line"] for item in task["statement"]["parts"][1]["items"]], [self.LINE])

    def test_a_name_read_as_an_attribute_of_an_imported_module_or_through_a_relative_import_is_hidden_too(self):
        for number, path, test in (
                (72, "tests/test_policy.py", "import pkg.policy" + self.CALL.format("pkg.policy.filters")),
                (73, "tests/test_policy.py", "from pkg import policy" + self.CALL.format("policy.filters")),
                (74, "tests/test_policy.py", "import pkg.policy as p" + self.CALL.format("p.filters")),
                (75, "pkg/tests/test_policy.py", "from ..policy import filters" + self.CALL.format("filters"))):
            inside = dataclasses.replace(CFG, test_globs=["tests/*", "pkg/tests/*"],
                                         runnable_test_globs=["tests/test_*.py", "pkg/tests/test_*.py"])
            with mock.patch.dict(globals(), {"CFG": inside}):
                task, verdict = self.settle(number, {path: test, "pkg/tests/__init__.py": ""},
                                            StatementKind.PULL_REQUEST_WITH_INTERFACE)
            self.assertIsNone(verdict, number)
            self.assertEqual([item["line"] for item in task["statement"]["parts"][1]["items"]], [self.LINE], number)

    def test_a_name_the_base_module_defines_or_a_library_gives_follows_the_whole_word_rule(self):
        # `load` is defined by `pkg.core` at the base commit, and the fix only gives it a new parameter.
        files = {"pkg/core.py": "def load(name, strict=False):\n    return name\n",
                 "tests/test_core.py": "from pkg.core import load\n\n\ndef test_load():\n    assert load('a', True)\n"}
        task, verdict = self.settle(76, files, StatementKind.PULL_REQUEST_TEXT)
        self.assertNotIn("load", [e["text"] for e in task["fairness_check"]["evidence"]])
        # `typing` is no module of the repo, so `filters` read from it is decided by the word, which the base has.
        library = "import typing" + self.CALL.format("typing.filters")
        task, verdict = self.settle(77, {"tests/test_policy.py": library}, StatementKind.PULL_REQUEST_TEXT)
        self.assertIsNone(verdict)

    def test_the_names_a_module_binds_include_its_imports_and_all_and_a_star_import_cannot_be_read(self):
        source = ("from .core import load\nimport pkg.client\ntry:\n    from ._fast import speed as SPEED\n"
                  "except ImportError:\n    SPEED = None\n__all__ = ['load', 'Exported']\n\n\nclass Client:\n"
                  "    inner = 1\n\n\ndef make():\n    local = 2\n")
        self.assertEqual(fairness.python_module_names(ast.parse(source)),
                         {"load", "pkg", "SPEED", "__all__", "Exported", "Client", "make"})
        self.assertIsNone(fairness.python_module_names(ast.parse("from .core import *\n")))
        self.assertIsNone(fairness.python_module_names(ast.parse("def __getattr__(name):\n    return name\n")))


class VariantPaths(unittest.TestCase):
    def section(self, path: str) -> str:
        return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1,2 @@\n context\n+added\n"

    def test_a_path_with_spaces_is_one_of_the_paths_grade_leaves_out(self):
        patch = self.section("AGENTS.md") + self.section("docs/agent notes.md")
        self.assertEqual(variants.patch_paths(patch), ["AGENTS.md", "docs/agent notes.md"])

    def test_a_rename_gives_both_paths(self):
        patch = ("diff --git a/old name.md b/new name.md\nsimilarity index 100%\nrename from old name.md\n"
                 "rename to new name.md\n")
        self.assertEqual(variants.patch_paths(patch), ["new name.md", "old name.md"])

    def test_a_header_that_cannot_be_read_is_refused(self):
        with self.assertRaises(ValueError):
            variants.patch_paths('diff --git "a/tab\\there.md" b/other.md\n')


class OddPaths(MadeUpRepo):
    """Audit of 2026-11-19, part 4, item 7 (synthetic_gate.py cases 2 and 6): paths git quotes, and paths with `[ ]`."""

    def agent_diff(self, task: dict, files: dict[str, str]) -> str:
        workspace = Path(self.tmp.name) / "workspace"
        git.materialize(self.paths.mirror, task["base_commit"], workspace, {})
        for path, content in files.items():
            (workspace / path).parent.mkdir(parents=True, exist_ok=True)
            (workspace / path).write_text(content)
        diff = git.working_diff(workspace)
        git.remove_checkout(workspace)
        return diff

    def test_a_non_ascii_path_is_read_from_a_diff_and_kept_by_mine(self):
        task = self.pull_request(1, {"docs/über.rst": "Text.\n", "pkg/core.py": "def load(name):\n    return 2\n"},
                                 "Add a page", "Add it.")
        self.assertIn("docs/über.rst", [c["path"] for c in task["changes"]])
        self.assertIn('"b/docs/\\303\\274ber.rst"', task["gold_patch"], "git quotes the path in the patch")
        self.assertEqual(variants.patch_paths(task["gold_patch"]), ["docs/über.rst", "pkg/core.py"])
        diff = self.agent_diff(task, {"docs/über.rst": "Mine.\n"})
        self.assertEqual(variants.patch_paths(diff), ["docs/über.rst"])
        self.assertEqual(list(fairness.added_lines(diff)), ["docs/über.rst"])

    def test_a_hidden_test_path_with_brackets_wins_over_the_agents_edit(self):
        self.write({"tests/data[1].txt": "old\n"})
        self.base = self.commit("A data file")
        task = self.pull_request(1, {"tests/data[1].txt": "hidden\n", "pkg/core.py": "def load(name):\n    return 2\n"},
                                 "Change the data", "Change it.")
        diff = self.agent_diff(task, {"tests/data[1].txt": "agent\n", "tests/data1.txt": "kept\n"})
        checkout = Path(self.tmp.name) / "checkout"
        git.materialize(self.paths.mirror, task["base_commit"], checkout, {})
        self.assertEqual(git.apply_patch(checkout, diff, exclude=["tests/data[1].txt"]), (True, "applied"))
        self.assertEqual((checkout / "tests/data[1].txt").read_text(), "old\n")
        self.assertEqual((checkout / "tests/data1.txt").read_text(), "kept\n", "the pattern names only itself")
        self.assertEqual(git.changed_paths(checkout, ["tests/data[1].txt"]), [])
        self.assertEqual(git.apply_patch(checkout, task["test_patch"])[0], True)
        self.assertEqual(git.changed_paths(checkout, ["tests/data[1].txt"]), ["tests/data[1].txt"])


class WholeSuiteSample(unittest.TestCase):
    def test_the_whole_suite_is_measured_at_a_seeded_sample_of_bases_not_one(self):
        # Audit of 2026-11-19, part 4, item 4 (tox_whole_suite.py): tox's clean whole suite was measured at task 4449
        # alone, and 23 of 57 agents' whole-suite runs at other bases saw failures that were not of their change.
        tasks = [{"id": f"r-{n}", "status": {"state": "Validated" if n % 3 else "Rejected"}} for n in range(60)]
        chosen = suite.sample(tasks, suite.SAMPLE, suite.SEED)
        self.assertEqual(len(chosen), suite.SAMPLE)
        self.assertEqual(chosen, suite.sample(list(reversed(tasks)), suite.SAMPLE, suite.SEED), "the seed decides")
        self.assertTrue(all(t["status"]["state"] == "Validated" for t in chosen))
        self.assertEqual(suite.suite_folders(load_repo_config("tox-dev/tox")), ["tests"])


class RemovalVariant(MadeUpRepo):
    """A variant that deletes files, for a repo whose file changed between the base commits of its tasks."""

    def removal(self, text: str) -> variants.Variant:
        listing = Path(self.tmp.name) / "no-policy.remove"
        listing.write_text(text)
        return variants.variant_from_remove_list("no-policy", listing)

    def test_a_patch_that_deletes_a_file_applies_only_where_the_file_is_the_same_and_a_removal_list_everywhere(self):
        old = self.pull_request(1, LOAD_ALL, "Add load_all", "Add it.")
        self.run_git("checkout", "--quiet", "main")
        self.write({"policy.yml": "filters:\n  - type: value\n    key: Tag\n"})
        self.base = self.commit("Change the policy")
        new = self.pull_request(2, LOAD_ALL, "Add load_all again", "Add it.")
        self.run_git("rm", "--quiet", "policy.yml")
        patch = self.run_git("diff", "--cached") + "\n"
        index = Path(self.tmp.name) / "apply.index"
        self.assertTrue(git.applies_at(self.paths.mirror, new["base_commit"], patch, index))
        self.assertFalse(git.applies_at(self.paths.mirror, old["base_commit"], patch, index))

        variant = self.removal("# the policy file\npolicy.yml\ndocs/never-there.md\n")
        self.assertEqual(variant.paths, ["docs/never-there.md", "policy.yml"])
        for task in (old, new):
            dest = Path(self.tmp.name) / "workspace"
            workspace.build_sealed(self.paths.mirror, task, dest, {}, variant)
            self.assertFalse((dest / "policy.yml").exists())
            self.assertTrue((dest / "pkg" / "core.py").exists())
            # The removal is in the workspace's one commit, so it is never part of the agent's diff.
            self.assertEqual(git.working_diff(dest), "")
            git.remove_checkout(dest)

    def test_grade_keeps_a_file_the_agent_writes_where_the_base_does_not_have_the_listed_file(self):
        # A removal list that deletes the release notes of later commits must not drop the agent's own note of that name.
        old = self.pull_request(1, LOAD_ALL, "Add load_all", "Add it.")
        self.run_git("checkout", "--quiet", "main")
        self.write({"changes/7.feature.md": "A note.\n"})
        self.base = self.commit("A release note")
        new = self.pull_request(2, LOAD_ALL, "Add load_all again", "Add it.")
        variant = self.removal("changes/7.feature.md\n")
        self.assertEqual(variant.paths_at(self.paths.mirror, old["base_commit"]), [])
        self.assertEqual(variant.paths_at(self.paths.mirror, new["base_commit"]), ["changes/7.feature.md"])
        note = ("diff --git a/changes/7.feature.md b/changes/7.feature.md\nnew file mode 100644\n--- /dev/null\n"
                "+++ b/changes/7.feature.md\n@@ -0,0 +1 @@\n+My note.\n")
        checkout = Path(self.tmp.name) / "checkout"
        git.materialize(self.paths.mirror, old["base_commit"], checkout, {})
        applied, _ = git.apply_patch(checkout, note, exclude=variant.paths_at(self.paths.mirror, old["base_commit"]))
        self.assertTrue(applied)
        self.assertEqual((checkout / "changes" / "7.feature.md").read_text(), "My note.\n")

    def test_a_path_outside_the_repo_and_an_empty_list_are_refused(self):
        for text in ("../outside.md\n", "/etc/passwd\n", "docs/\n", "# nothing\n"):
            with self.assertRaises(ValueError, msg=text):
                self.removal(text)

    def test_the_madhacks_removal_names_the_two_root_instruction_files(self):
        variant = variants.load_variant("madhacks-no-agent-files")
        self.assertEqual(variant.removes, ("AGENTS.md", "CLAUDE.md"))
        self.assertEqual(variant.patch, "")

    def test_a_removal_list_and_a_patch_of_one_name_delete_the_files_then_add_the_patch(self):
        task = self.pull_request(1, LOAD_ALL, "Add load_all", "Add it.")
        folder = Path(self.tmp.name) / "variants"
        folder.mkdir()
        (folder / "both.remove").write_text("tests/conftest.py\n")
        (folder / "both.patch").write_text("diff --git a/AGENTS.md b/AGENTS.md\nnew file mode 100644\n--- /dev/null\n"
                                           "+++ b/AGENTS.md\n@@ -0,0 +1 @@\n+One rule.\n")
        with mock.patch.object(variants, "ENGINE_DIR", Path(self.tmp.name)):
            variant = variants.load_variant("both")
        self.assertEqual(variant.paths, ["AGENTS.md", "tests/conftest.py"])
        self.assertEqual(variant.removes, ("tests/conftest.py",))
        self.assertEqual(len(variant.sha256), 64)
        dest = Path(self.tmp.name) / "workspace"
        workspace.build_sealed(self.paths.mirror, task, dest, {}, variant)
        self.assertFalse((dest / "tests" / "conftest.py").exists())
        self.assertEqual((dest / "AGENTS.md").read_text(), "One rule.\n")
        self.assertEqual(git.working_diff(dest), "")


class Authorship(MadeUpRepo):
    def test_mine_records_it_and_recheck_records_it_on_a_stored_task_without_changing_anything_else(self):
        task = self.pull_request(20, LOAD_ALL, "Add load_all",
                                 "Adds `load_all(names)`.\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)")
        self.assertEqual((task["authorship"]["state"], task["authorship"]["agent"]), ("AgentWritten", "Claude"))
        del task["authorship"]
        self.save(task)
        before = read_json(self.paths.task_file(task["id"]))
        ended, counts = recheck.record_authorship(self.paths)
        self.assertEqual(ended, "Completed")
        after = read_json(self.paths.task_file(task["id"]))
        self.assertEqual(after.pop("authorship")["source"], "pr_body")
        self.assertEqual(after, before)
        self.assertEqual(counts["all tasks"], "AgentWritten 1 (Claude 1)")


class LongPrompt(unittest.TestCase):
    """The agent's prompt is one argument of its command line. No container, no agent."""

    def test_one_argument_longer_than_linux_takes_fails_before_the_program_starts(self):
        subprocess.run(["/bin/true", "a" * statement.MAX_ARGUMENT_BYTES], check=True)
        with self.assertRaises(OSError):
            subprocess.run(["/bin/true", "a" * (statement.MAX_ARGUMENT_BYTES + 1)], check=True)

    def test_validate_and_recheck_reject_a_statement_that_leaves_the_fixed_lines_no_room(self):
        agent = load_agent_config("claude-code")
        fits = {"statement": {"text": "x" * statement.MAX_STATEMENT_BYTES}}
        self.assertIsNone(statement.too_long(fits))
        for environment in states.Environment:
            spec = AttemptSpec("label", 1, agent.model, agent.effort, None, Limits(30, 1.0, 900), None,
                               states.ShellAccess.CONTAINER_SHELL, states.TestCommandInPrompt.NAMED, environment)
            self.assertLessEqual(len(prompt_for(fits, agent, load_repo_config("getmoto/moto"), spec).encode()),
                                 statement.MAX_ARGUMENT_BYTES)
        # Bytes, not characters: each of these takes two.
        characters = statement.MAX_STATEMENT_BYTES // 2 + 1
        reason, detail = statement.too_long({"statement": {"text": "é" * characters}})
        self.assertEqual(reason, RejectReason.PROMPT_TOO_LONG)
        self.assertIn(f"the statement is {2 * characters} bytes", detail)
        self.assertIn(RejectReason.PROMPT_TOO_LONG, states.PROMPT_REASONS)


if __name__ == "__main__":
    unittest.main()
