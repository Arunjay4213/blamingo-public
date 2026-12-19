"""The vault serves two repos, Arunjay4213/blamingo and Arunjay4213/blamingo-demo (issue #643), each with a deploy key of
its own, since GitHub refuses one deploy key on two repos: a job offers GitHub only its own target's key. No network; a
stand-in for ssh serves repos on disk, and stand-ins for gh play GitHub's answers to setup.sh."""

import json
import re
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path

from tests import test_probe_independent as probe
from tests.test_scripts import TASK, TEMPLATE, git, make_target, make_vault_data, run_script
from tests.test_template import JOBS, WORKFLOWS

TARGET = "Arunjay4213/blamingo"
DEMO = "Arunjay4213/blamingo-demo"
TARGET_KEY = "made-up-key-of-the-target"
DEMO_KEY = "made-up-key-of-the-demo"

# Stands in for ssh: logs the key it is offered and its environment, refuses any key but FAKE_SSH_ACCEPTS, and otherwise
# runs the git command it is given against the bare repos under FAKE_REMOTES.
FAKE_SSH = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
arguments = sys.argv[1:]
key = open(arguments[arguments.index("-i") + 1]).read().strip() if "-i" in arguments else None
with open(os.environ["FAKE_SSH_LOG"], "a") as log:
    log.write(json.dumps({"key": key, "environment": {k: v for k, v in os.environ.items() if k != "FAKE_SSH_ACCEPTS"}}) + "\n")
if key != os.environ["FAKE_SSH_ACCEPTS"]:
    sys.exit("git@github.com: Permission denied (publickey).")
sys.exit(subprocess.run(["sh", "-c", arguments[-1]], cwd=os.environ["FAKE_REMOTES"]).returncode)
'''


class TargetKeyTest(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch, ignore_errors=True)
        _, commits = make_target(self.scratch / "target")
        self.base = commits["base"]
        self.remotes = self.scratch / "remotes"
        for repo in (TARGET, DEMO):
            git(self.scratch, "clone", "-q", "--bare", str(self.scratch / "target"), str(self.remotes / f"{repo}.git"))
        self.vault_main = self.scratch / "main"
        shutil.copytree(TEMPLATE, self.vault_main)
        _, self.vault_data = make_vault_data(self.scratch)
        self.bin = self.scratch / "bin"
        self.bin.mkdir()
        (self.bin / "ssh").write_text(FAKE_SSH)
        (self.bin / "ssh").chmod(0o755)
        self.log = self.scratch / "ssh.log"

    def prepare(self, request: str, repo: str, accepts: str, **keys: str):
        """prepare.sh start of `repo`, with ssh taking only the key `accepts`: how it ended, its WORK, and ssh's calls."""
        self.log.write_text("")
        work = Path(tempfile.mkdtemp(dir=self.scratch))
        done = run_script(self.vault_main, self.vault_data, self.scratch, ["prepare.sh", "start"], work=work,
                          TASK=TASK, REQUEST=request, REPO=repo, BASE=self.base, TICKET="A made-up ticket.",
                          REPLIES_FIXTURE="", FAKE_SSH_LOG=str(self.log), FAKE_SSH_ACCEPTS=accepts,
                          FAKE_REMOTES=str(self.remotes), PATH=f"{self.bin}:/usr/local/bin:/usr/bin:/bin", **keys)
        return done, work, [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_a_job_offers_github_only_its_own_targets_key_and_no_child_process_is_given_any_key(self):
        both = {"TARGET_DEPLOY_KEY": TARGET_KEY, "DEMO_DEPLOY_KEY": DEMO_KEY}
        # GitHub gives a step an empty text for a secret that does not exist yet.
        before_the_second_secret = {"TARGET_DEPLOY_KEY": TARGET_KEY, "DEMO_DEPLOY_KEY": ""}
        for request, repo, own, keys in (("k1", DEMO, DEMO_KEY, both), ("k2", TARGET, TARGET_KEY, both),
                                         ("k3", TARGET, TARGET_KEY, before_the_second_secret)):
            with self.subTest(request=request, repo=repo):
                done, work, calls = self.prepare(request, repo, own, **keys)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertTrue((work / "base" / "bank.py").is_file())
                self.assertTrue(calls)
                self.assertEqual({call["key"] for call in calls}, {own})
                for call in calls:
                    self.assertFalse({TARGET_KEY, DEMO_KEY} & set(call["environment"].values()), "a child has a key")
                for path in work.rglob("*"):
                    if path.is_file():
                        self.assertNotRegex(path.read_bytes().decode(errors="replace"), f"{TARGET_KEY}|{DEMO_KEY}", path)

    def test_a_target_whose_own_key_is_not_set_is_never_given_the_other_targets_key_and_the_log_names_the_secret(self):
        done, _, calls = self.prepare("k4", DEMO, DEMO_KEY, TARGET_DEPLOY_KEY=TARGET_KEY, DEMO_DEPLOY_KEY="")
        self.assertEqual(done.returncode, 3, done.stderr)
        self.assertIn("DEMO_DEPLOY_KEY is not set", done.stderr)
        self.assertNotIn(TARGET_KEY, {call["key"] for call in calls})
        self.assertFalse((self.vault_data / "open" / TASK / "start-k4.json").exists())

    def test_a_key_github_refuses_is_named_by_its_secret_and_never_shown(self):
        done, _, _ = self.prepare("k6", DEMO, "another-key", TARGET_DEPLOY_KEY=TARGET_KEY, DEMO_DEPLOY_KEY=DEMO_KEY)
        self.assertEqual(done.returncode, 3, done.stderr)
        self.assertIn("DEMO_DEPLOY_KEY is set", done.stderr)
        self.assertNotRegex(done.stdout + done.stderr, f"{TARGET_KEY}|{DEMO_KEY}")

    def test_a_target_file_that_names_another_secret_as_its_key_is_refused_before_github_is_asked(self):
        target = self.vault_main / "targets" / "Arunjay4213__blamingo-demo.toml"
        target.write_text(target.read_text().replace("DEMO_DEPLOY_KEY", "SIGNING_KEY"))
        done, _, calls = self.prepare("k5", DEMO, "made-up-signing-key", SIGNING_KEY="made-up-signing-key")
        self.assertEqual((done.returncode, calls), (2, []), done.stderr)


class TwoTargetsTest(unittest.TestCase):
    def test_each_target_clones_its_own_repo_with_a_key_of_its_own(self):
        keys = set()
        for repo in (TARGET, DEMO):
            target = tomllib.loads((TEMPLATE / "targets" / f"{repo.replace('/', '__')}.toml").read_text())
            self.assertEqual((target["url"], target["runner"]), (f"git@github.com:{repo}.git", "split"))
            keys.add(target.get("deploy_key", "TARGET_DEPLOY_KEY"))
        self.assertEqual(keys, {"TARGET_DEPLOY_KEY", "DEMO_DEPLOY_KEY"})

    def test_the_end_to_end_run_expects_exactly_the_secrets_the_workflows_name_with_or_without_the_demos(self):
        named = {name for job in JOBS for name in re.findall(r"secrets\.([A-Z_]+)", (WORKFLOWS / f"{job}.yml").read_text())}
        run = (probe.FOLDER / "e2e" / "run.sh").read_text()
        [with_demo] = re.findall(r'^SECRETS_WITH_DEMO="([A-Z_,]+)"$', run, re.M)
        [without] = re.findall(r'^SECRETS="([A-Z_,]+)"$', run, re.M)
        self.assertEqual(with_demo.split(","), sorted(named))
        self.assertEqual(without.split(","), sorted(named - {"DEMO_DEPLOY_KEY"}))


@unittest.skipUnless(shutil.which("jq") and shutil.which("uv"), "needs jq and uv")
class SetupTest(unittest.TestCase):
    """setup.sh against the stand-ins of SetupProbe, which holds the runs without the demo repo."""

    calls = probe.SetupProbe.calls
    setup = probe.SetupProbe.setup

    def setUp(self):
        probe.SetupProbe.setUp(self)

    def keys_set(self) -> dict[str, str]:
        return {entry["name"]: entry["value"] for entry in map(json.loads, self.values.read_text().splitlines())
                if entry["name"].endswith("_DEPLOY_KEY")}

    def test_the_demos_key_is_made_once_the_demo_repo_exists_read_only_and_the_targets_key_is_left_as_it_is(self):
        before = self.setup()
        self.assertEqual(before.returncode, 0, before.stdout + before.stderr)
        self.assertEqual(set(self.keys_set()), {"TARGET_DEPLOY_KEY"})
        self.assertIn(f"{DEMO} does not exist", before.stdout)

        state = json.loads(self.state.read_text())
        state["repos"][DEMO] = {"visibility": "private", "default_branch": "main"}
        self.state.write_text(json.dumps(state))
        self.values.write_text("")
        after = self.setup()
        self.assertEqual(after.returncode, 0, after.stdout + after.stderr)
        self.assertEqual(set(self.keys_set()), {"DEMO_DEPLOY_KEY"}, "setup.sh set another deploy key again")
        for line in self.keys_set()["DEMO_DEPLOY_KEY"].splitlines():
            self.assertNotIn(line, after.stdout + after.stderr)
        keys = json.loads(self.state.read_text())["keys"]
        self.assertEqual([key["read_only"] for key in keys[DEMO]], [True])
        self.assertEqual([key["read_only"] for key in keys[TARGET]], [True])
        self.assertNotEqual(keys[DEMO][0]["key"], keys[TARGET][0]["key"])

        again = self.setup()
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        changing = [call for call in self.calls() if set(call) & probe.CHANGING and call[:2] != ["secret", "list"]]
        self.assertEqual(changing, [], "a run after that changed something")


if __name__ == "__main__":
    unittest.main()
