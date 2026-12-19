"""demo-repo/make.sh, which makes the demo repo of issue #643, against a stand-in for gh and a bare repo on disk in place
of GitHub's: what it makes, that a second run changes nothing, and where it stops before changing anything."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_scripts import git

ROOT = Path(__file__).resolve().parents[2]
REPO = "Arunjay4213/blamingo-demo"
CHANGING = {"create", "set", "edit", "delete", "POST", "PUT", "PATCH", "DELETE", "-f", "-F", "--input"}

# Stands in for gh: the demo repo's visibility, default branch and rulesets live in the JSON file FAKE_GH_STATE, and each
# call is logged. state["refuses"] is the error text a POST of a ruleset gets; state["drops"] makes GitHub forget the app.
FAKE_GH = r'''#!/usr/bin/env python3
import json, os, re, subprocess, sys
REPO = "Arunjay4213/blamingo-demo"
arguments = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a") as log:
    log.write(json.dumps(arguments) + "\n")
state = json.load(open(os.environ["FAKE_GH_STATE"]))
bare = os.path.join(os.environ["FAKE_REMOTES"], REPO + ".git")

def save():
    json.dump(state, open(os.environ["FAKE_GH_STATE"], "w"))

def answer(value):
    if "--jq" in arguments:
        done = subprocess.run(["jq", "-r", arguments[arguments.index("--jq") + 1]], input=json.dumps(value), capture_output=True, text=True)
        sys.stdout.write(done.stdout)
    sys.exit(0) if "--jq" in arguments else sys.exit(print(json.dumps(value)))

def refuse(code, message):
    sys.exit(f"gh: {message} (HTTP {code})")

if arguments[:2] == ["repo", "create"]:
    state["repo"] = {"visibility": "private" if "--private" in arguments else "public", "default_branch": "main"}
    subprocess.run(["git", "init", "-q", "--bare", bare], check=True)
    save()
    sys.exit(0)
assert arguments[0] == "api", arguments
path = next(part for part in arguments[1:] if part.startswith("repos/"))
method = arguments[arguments.index("-X") + 1] if "-X" in arguments else "GET"
if path == f"repos/{REPO}":
    if state["repo"] is None:
        refuse(404, "Not Found")
    answer(state["repo"])
if path == f"repos/{REPO}/rulesets":
    if method == "POST":
        if state.get("refuses"):
            refuse(422, state["refuses"])
        body = json.load(sys.stdin)
        state["main_when_made"] = subprocess.run(["git", "--git-dir", bare, "rev-parse", "main"], capture_output=True, text=True).stdout
        # What GitHub adds of its own.
        made = {**body, "id": 77, "source": REPO, "current_user_can_bypass": "never"}
        for rule in made["rules"]:
            if rule["type"] == "pull_request":
                rule["parameters"] |= {"required_reviewers": [], "allowed_merge_methods": ["merge", "squash", "rebase"]}
            if rule["type"] == "required_status_checks":
                rule["parameters"]["do_not_enforce_on_create"] = False
                if state.get("drops"):
                    del rule["parameters"]["required_status_checks"][0]["integration_id"]
        state["rulesets"].append(made)
        save()
        answer(made)
    answer([{"id": rule["id"], "name": rule["name"]} for rule in state["rulesets"]])
match = re.fullmatch(f"repos/{REPO}/rulesets/(\\d+)", path)
if match:
    answer(next(rule for rule in state["rulesets"] if rule["id"] == int(match.group(1))))
refuse(404, "Not Found")
'''


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class MakeDemoRepoTest(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch, ignore_errors=True)
        bin_folder = self.scratch / "bin"
        bin_folder.mkdir()
        (bin_folder / "gh").write_text(FAKE_GH)
        (bin_folder / "gh").chmod(0o755)
        self.remotes = self.scratch / "remotes"
        self.bare = self.remotes / f"{REPO}.git"
        self.state = self.scratch / "state.json"
        self.log = self.scratch / "gh.log"
        self.set_state(repo=None, rulesets=[])
        self.environment = {
            **{name: value for name, value in os.environ.items() if not name.startswith("GIT_")},
            "PATH": f"{bin_folder}:{os.environ['PATH']}", "FAKE_GH_STATE": str(self.state), "FAKE_GH_LOG": str(self.log),
            "FAKE_REMOTES": str(self.remotes),
            # Every https://github.com/ URL git is given is the bare repo of that name instead.
            "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"url.{self.remotes.as_uri()}/.insteadOf",
            "GIT_CONFIG_VALUE_0": "https://github.com/",
        }

    def set_state(self, **changed) -> None:
        state = json.loads(self.state.read_text()) if self.state.exists() else {}
        self.state.write_text(json.dumps({**state, **changed}))

    def make(self) -> subprocess.CompletedProcess:
        self.log.write_text("")
        return subprocess.run(["bash", str(ROOT / "demo-repo" / "make.sh")], env=self.environment,
                              capture_output=True, text=True, timeout=120)

    def refs(self) -> str:
        return git(self.bare, "for-each-ref", "--format=%(refname) %(objectname)")

    def assert_changes_nothing(self, done: subprocess.CompletedProcess, refs_before: str) -> None:
        calls = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual([call for call in calls if set(call) & CHANGING], [], done.stdout + done.stderr)
        self.assertEqual(self.refs(), refs_before)

    def private_repo_with(self, branch: str, author: str = "t@example.com") -> None:
        git(self.scratch, "init", "-q", "--bare", str(self.bare))
        seed = self.scratch / "seed"
        git(self.scratch, "init", "-q", "-b", branch, str(seed))
        git(seed, "-c", f"user.email={author}", "commit", "-q", "--allow-empty", "-m", "The tool hire desk")
        git(seed, "push", "-q", str(self.bare), branch)
        self.set_state(repo={"visibility": "private", "default_branch": branch})

    def test_it_makes_the_private_repo_the_first_commit_and_then_the_rule(self):
        made = self.make()
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        state = json.loads(self.state.read_text())
        self.assertEqual(state["repo"]["visibility"], "private")

        self.assertEqual(git(self.bare, "rev-list", "--count", "main"), "1")
        project = git(ROOT, "ls-tree", "-r", "--format=%(objectmode) %(objectname) %(path)", "HEAD:demo-repo/project").splitlines()
        held = git(self.bare, "ls-tree", "-r", "--format=%(objectmode) %(objectname) %(path)", "main").splitlines()
        self.assertEqual([line for line in held if not line.endswith(" CLAUDE.md")], project)
        self.assertEqual(git(self.bare, "show", "main:CLAUDE.md"), "@AGENTS.md")
        self.assertEqual(state["main_when_made"].strip(), git(self.bare, "rev-parse", "main"), "the rule came before main")

        [rule] = state["rulesets"]
        self.assertEqual((rule["target"], rule["enforcement"], rule["bypass_actors"]), ("branch", "active", []))
        self.assertEqual(rule["conditions"], {"ref_name": {"include": ["refs/heads/main"], "exclude": []}})
        rules = {one["type"]: one.get("parameters", {}) for one in rule["rules"]}
        self.assertEqual(set(rules), {"pull_request", "required_status_checks", "deletion", "non_fast_forward"})
        self.assertEqual(rules["pull_request"]["required_approving_review_count"], 0)
        self.assertEqual(rules["required_status_checks"]["required_status_checks"],
                         [{"context": "Blamingo", "integration_id": 5790531}])
        # A branch behind main is judged again on the merged result (docs/DECISIONS.md, decision 206, B6).
        self.assertIs(rules["required_status_checks"]["strict_required_status_checks_policy"], True)

    def test_a_second_run_after_a_merged_change_changes_nothing_and_says_what_exists(self):
        self.assertEqual(self.make().returncode, 0)
        work = self.scratch / "work"
        git(self.scratch, "clone", "-q", "-b", "main", str(self.bare), str(work))
        git(work, "commit", "-q", "--allow-empty", "-m", "a merged change")
        git(work, "push", "-q", "origin", "main")
        refs = self.refs()
        again = self.make()
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assert_changes_nothing(again, refs)
        for step in ("repo", "main", "default branch", "ruleset"):
            self.assertRegex(again.stdout, rf"(?m)^{step}: .*already")

    def test_it_stops_changing_nothing_at_a_repo_that_is_public_or_holds_another_history(self):
        cases = (
            ("a public repo", "main", "public", "not private"),
            ("another first commit on main", "main", "private", "history"),
            ("a branch and no main", "master", "private", "history"),
        )
        for name, branch, visibility, reason in cases:
            with self.subTest(name):
                self.setUp()
                self.private_repo_with(branch)
                self.set_state(repo={"visibility": visibility, "default_branch": branch})
                refs = self.refs()
                done = self.make()
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn(reason, done.stderr)
                self.assert_changes_nothing(done, refs)

    def test_a_rule_that_is_weaker_than_the_wanted_one_stops_it_and_is_left_as_it_is(self):
        self.assertEqual(self.make().returncode, 0)
        made = json.loads(self.state.read_text())["rulesets"][0]

        def weakened(**changed) -> dict:
            return {**made, **changed}

        def with_check_parameters(**parameters) -> dict:
            return weakened(rules=[{**rule, "parameters": {**rule["parameters"], **parameters}}
                                   if rule["type"] == "required_status_checks" else rule for rule in made["rules"]])

        def with_checks(checks: list[dict]) -> dict:
            return with_check_parameters(required_status_checks=checks)

        cases = {
            "switched off": weakened(enforcement="disabled"),
            "an admin may bypass it": weakened(bypass_actors=[{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}]),
            "the check from anybody": with_checks([{"context": "Blamingo"}]),
            "another check": with_checks([{"context": "Blamingo review", "integration_id": 5790531}]),
            "a branch behind main": with_check_parameters(strict_required_status_checks_policy=False),
            "force-push allowed": weakened(rules=[rule for rule in made["rules"] if rule["type"] != "non_fast_forward"]),
            "another branch": weakened(conditions={"ref_name": {"include": ["refs/heads/other"], "exclude": []}}),
        }
        refs = self.refs()
        for name, ruleset in cases.items():
            with self.subTest(name):
                self.set_state(rulesets=[ruleset])
                done = self.make()
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn("make.sh stopped at the step ruleset", done.stderr)
                self.assert_changes_nothing(done, refs)

    def test_a_rule_github_refuses_or_gives_back_weaker_is_never_called_made(self):
        for changed, reason in (({"refuses": "Validation Failed"}, "NOT protected"), ({"drops": True}, "other rules")):
            with self.subTest(reason):
                self.setUp()
                self.set_state(**changed)
                done = self.make()
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn(reason, done.stderr)
                self.assertNotIn("ruleset: made", done.stdout)

    def test_the_check_is_pinned_to_the_app_the_server_is_registered_as(self):
        [registered] = re.findall(r"^\| App id \| (\d+) \|$", (ROOT / "server" / "REGISTER.md").read_text(), re.M)
        [pinned] = re.findall(r"^APP_ID=(\d+)$", (ROOT / "demo-repo" / "make.sh").read_text(), re.M)
        self.assertEqual(pinned, registered)


if __name__ == "__main__":
    unittest.main()
