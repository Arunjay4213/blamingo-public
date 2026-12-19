"""The explain job of the vault (issue #626), on a made-up vault: no model, no GitHub and no real key.

Its log, its open result and its colour may say that a head was explained and never anything of the run."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

from tests import test_second_target as second_target
from tests.test_probe_independent import SetupProbe as _SetupProbe
from tests.test_run_colour import STAND_IN, enum_members
from tests.test_scripts import (
    ANSWERS, AUDITOR, FOLDER, GREEN, RED, TASK, TEMPLATE, TEST_REPO, TICKET, add_test_target, auditor_has_split_runner,
    git, make_target, make_vault_data, open_result, run_script,
)
from tests.test_template import steps, workflow

# The table of vault-repo/README.md, "A run's colour".
COLOURS = {
    "Explained": GREEN, "HeadNotJudged": GREEN, "TaskNotStarted": GREEN, "TaskNotSealed": GREEN,
    "NoExplainKey": RED, "ExplainKeyUnusable": RED, "ExplainBroke": RED, "TaskCannotBeRead": RED,
    "SuiteCannotBeOpened": RED, "SuiteOfAnotherTask": RED, "VaultUnusable": RED,
}
AUDITOR_PYTHON = ["uv", "run", "--quiet", "--frozen", "--project", str(AUDITOR), "python", "-I"]


def openssl(*arguments: str) -> None:
    subprocess.run(["openssl", *arguments], check=True, capture_output=True)


class ExplainWorkflowTest(unittest.TestCase):
    """What explain.yml shares with judge.yml and what it may not hold; test_template.py checks the rest."""

    def test_the_person_types_only_the_task_and_the_head_and_no_step_gets_a_models_or_a_signing_key(self):
        text = (TEMPLATE / ".github" / "workflows" / "explain.yml").read_text()
        loaded, judge = workflow("explain"), workflow("judge")
        inputs = loaded.get("on", loaded.get(True))["workflow_dispatch"]["inputs"]
        self.assertEqual({name for name, given in inputs.items() if given["required"]}, {"task", "head"})
        self.assertEqual(inputs["request"]["default"], "")
        for absent in ("FOUNDRY_ENV", "SIGNING_KEY", "lean", "Lean"):
            self.assertNotIn(absent, text)
        ours, theirs = loaded["jobs"]["explain"], judge["jobs"]["judge"]
        for key in ("runs-on", "environment", "env", "timeout-minutes"):
            self.assertEqual(ours[key], theirs[key], key)
        self.assertEqual((loaded["permissions"], loaded["concurrency"]), (judge["permissions"], judge["concurrency"]))
        used = [(step["uses"], step.get("with")) for step in steps(loaded) if "uses" in step]
        self.assertEqual(used, [(step["uses"], step.get("with")) for step in steps(judge) if "uses" in step][:len(used)])
        self.assertEqual(len(used), 4)

    def test_the_limits_of_the_auditor_fit_in_the_workflows_time(self):
        settings = tomllib.loads((TEMPLATE / "vault.toml").read_text())
        minutes = workflow("explain")["jobs"]["explain"]["timeout-minutes"]
        self.assertLessEqual(settings["auditor_stop_seconds"] + 30 + 300, minutes * 60)


class ExplainScriptsTest(unittest.TestCase):
    """The scripts with uv standing in for the auditor, so no docker is needed."""

    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch)
        self.url, self.commits = make_target(self.scratch / "target")
        self.vault_main = self.scratch / "main"
        shutil.copytree(TEMPLATE, self.vault_main)
        add_test_target(self.vault_main, self.url)
        self.remote, self.vault_data = make_vault_data(self.scratch)
        self.fake = self.scratch / "bin"
        self.fake.mkdir()
        (self.fake / "uv").write_text(STAND_IN)
        (self.fake / "uv").chmod(0o755)
        self.open = self.vault_data / "open" / TASK
        self.open.mkdir(parents=True)

    def started(self) -> None:
        (self.open / "request.json").write_text(
            json.dumps({"repo": TEST_REPO, "base": self.commits["base"], "requested_by": "made-up-person"}))

    def prepare(self, request: str, head: str, **variables: str) -> tuple[subprocess.CompletedProcess, Path, dict]:
        """explain_step.sh prepare as the workflow runs it: the run, its WORK, and what it gave the steps after it."""
        work = Path(tempfile.mkdtemp(dir=self.scratch))
        github = {name: work / f"{name}.txt" for name in ("GITHUB_OUTPUT", "GITHUB_ENV")}
        done = run_script(self.vault_main, self.vault_data, self.scratch, ["explain_step.sh", "prepare"], work=work,
                          TASK=TASK, REQUEST=request, HEAD=head, **{name: str(path) for name, path in github.items()},
                          **variables)
        given = "".join(path.read_text() for path in github.values() if path.exists())
        return done, work, dict(line.split("=", 1) for line in given.splitlines())

    def test_a_request_that_does_not_fit_ends_as_a_judges_would_and_leaves_no_judge_result(self):
        head = self.commits["bad"]
        done, _, given = self.prepare("r1", head)
        self.assertEqual((done.returncode, given), (0, {"REQUEST": "r1", "ready": "false"}), done.stderr)
        self.assertEqual(open_result(self.vault_data, "explain", "r1"),
                         {"state": "TaskNotStarted", "task": TASK, "head_commit": head})
        self.started()
        for request, missing in (("r2", "f" * 40), ("r3", "not-a-commit")):
            done, _, given = self.prepare(request, missing)
            self.assertEqual((done.returncode, given["ready"]), (0, "false"), done.stderr)
            self.assertEqual(open_result(self.vault_data, "explain", request),
                             {"state": "HeadNotFound", "task": TASK, "head_commit": missing})
        done, work, given = self.prepare("r4", head)
        self.assertEqual((done.returncode, given), (0, {"REQUEST": "r4", "ready": "true"}), done.stderr)
        self.assertEqual((work / "head" / "bank.py").read_text(), git(self.scratch / "target", "show", "bad:bank.py") + "\n")
        self.assertEqual(sorted(path.name for path in self.open.iterdir()),
                         ["explain-r1.json", "explain-r2.json", "explain-r3.json", "request.json"])

        for step in ("plan", "build"):
            image = run_script(self.vault_main, self.vault_data, self.scratch, ["explain_step.sh", step], work=work,
                               TASK=TASK, REQUEST="r4", HEAD=head)
            self.assertEqual(image.returncode, 0, image.stderr)
        self.assertEqual((work / "image").read_text(), "python:3.12-slim\n")

    def test_the_request_id_is_the_runs_own_unless_one_is_given_and_is_used_once(self):
        run = {"GITHUB_RUN_ID": "4711", "GITHUB_RUN_ATTEMPT": "2"}
        self.assertEqual(self.prepare("", self.commits["bad"], **run)[2]["REQUEST"], "run-4711-2")
        again, _, given = self.prepare("", self.commits["bad"], **run)
        self.assertEqual((again.returncode, given), (2, {}), again.stderr)
        self.assertEqual(self.prepare("mine", self.commits["bad"], **run)[2]["REQUEST"], "mine")
        for request, task in (("../x", TASK), ("a\nready=true", TASK), ("r1", "../x")):
            done = run_script(self.vault_main, self.vault_data, self.scratch, ["explain_step.sh", "prepare"],
                              TASK=task, REQUEST=request, HEAD=self.commits["bad"])
            self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(run_script(self.vault_main, self.vault_data, self.scratch, ["explain_step.sh", "judge"],
                                    TASK=TASK, REQUEST="r1").returncode, 2)

    def test_an_image_that_cannot_be_planned_is_the_explain_jobs_own_state(self):
        self.started()
        _, work, _ = self.prepare("r1", self.commits["bad"])
        target = self.vault_main / "targets" / "test__bank.toml"
        target.write_text('lock_folders = [".."]\n' + target.read_text())
        done = run_script(self.vault_main, self.vault_data, self.scratch, ["explain_step.sh", "plan"], work=work,
                          TASK=TASK, REQUEST="r1", HEAD=self.commits["bad"])
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(open_result(self.vault_data, "explain", "r1"),
                         {"state": "ImageNotBuilt", "task": TASK, "reason": "PlanFailed", "head_commit": self.commits["bad"]})
        self.assertEqual(list(self.open.glob("judge-*")), [])

    def test_each_state_has_its_colour_and_a_run_stopped_in_the_middle_is_red(self):
        self.assertEqual(set(COLOURS), enum_members("explain.py", "ExplainState"))
        self.started()
        _, work, _ = self.prepare("p", self.commits["bad"])
        cases = [(state, json.dumps({"state": state, "task": TASK}), 0 if state == "Explained" else 1,
                  0 if colour == GREEN else 1) for state, colour in COLOURS.items()]
        cases += [("a verdict", json.dumps({"state": "Failed"}), 0, 1), ("no result", "", 1, 1), ("stopped", "", 137, 137),
                  ("stopped with a result", json.dumps({"state": "Explained"}), 124, 124)]
        for number, (case, written, status, expected) in enumerate(cases):
            with self.subTest(case=case):
                done = run_script(self.vault_main, self.vault_data, self.scratch, ["explain.sh"], work=work, TASK=TASK,
                                  REQUEST=f"c{number}", HEAD=self.commits["bad"], PATH=f"{self.fake}:{os.environ['PATH']}",
                                  STAND_IN_RESULT=written, STAND_IN_STATUS=str(status))
                self.assertEqual(done.returncode, expected, done.stderr)
                left = open_result(self.vault_data, "explain", f"c{number}")
                self.assertEqual(left, json.loads(written) if written else
                                 {"state": "RunStarted", "task": TASK, "head_commit": self.commits["bad"]})

    def test_an_explain_run_takes_nothing_from_the_tasks_cap_whatever_it_ended_in(self):
        for number, state in enumerate(("RunStarted", "Explained", "ExplainBroke")):
            (self.open / f"explain-r{number}.json").write_text(json.dumps({"state": state, "task": TASK}))
        shown = subprocess.run(
            ["bash", "-c", 'source "$1"; cap_left', "cap", str(self.vault_main / "scripts" / "common.sh")],
            env={"PATH": os.environ["PATH"], "VAULT_MAIN": str(self.vault_main), "VAULT_DATA": str(self.vault_data),
                 "WORK": str(self.scratch), "TASK": TASK}, capture_output=True, text=True)
        cap = tomllib.loads((TEMPLATE / "vault.toml").read_text())["cap_usd_per_task"]
        self.assertEqual(float(shown.stdout), cap, shown.stderr)


class ExplainDeployKeyTest(unittest.TestCase):
    """An explain of a task of either repo (issue #643), against the stand-in for ssh of test_second_target.py."""

    def setUp(self):
        second_target.TargetKeyTest.setUp(self)

    def test_an_explain_offers_github_only_the_key_of_its_tasks_repo_and_no_child_process_is_given_any_key(self):
        keys = {"TARGET_DEPLOY_KEY": second_target.TARGET_KEY, "DEMO_DEPLOY_KEY": second_target.DEMO_KEY}
        # Each program explain_step.sh itself runs notes that it was given a key.
        noted = self.scratch / "given-a-key"
        for program in ("cp", "jq", "mkdir"):
            (self.bin / program).write_text(
                f'#!/bin/bash\n[[ -z "${{TARGET_DEPLOY_KEY:-}}${{DEMO_DEPLOY_KEY:-}}" ]] || echo {program} >> {noted}\n'
                f'exec {shutil.which(program, path="/usr/bin:/bin")} "$@"\n')
            (self.bin / program).chmod(0o755)
        folder = self.vault_data / "open" / TASK
        folder.mkdir(parents=True)
        head = git(self.scratch / "target", "rev-parse", "bad")
        for repo, secret in ((second_target.DEMO, "DEMO_DEPLOY_KEY"), (second_target.TARGET, "TARGET_DEPLOY_KEY")):
            (folder / "request.json").write_text(json.dumps({"repo": repo, "base": self.base, "requested_by": "p"}))
            # A head that does not exist also runs what follows a step that stops.
            for request, given, state in (("r1", head, None), ("r2", "f" * 40, "HeadNotFound")):
                with self.subTest(repo=repo, state=state):
                    self.log.write_text("")
                    work = Path(tempfile.mkdtemp(dir=self.scratch))
                    request = f"{request}-{repo.split('/')[1]}"
                    done = run_script(self.vault_main, self.vault_data, self.scratch, ["explain_step.sh", "prepare"],
                                      work=work, TASK=TASK, REQUEST=request, HEAD=given, FAKE_SSH_LOG=str(self.log),
                                      FAKE_SSH_ACCEPTS=keys[secret], FAKE_REMOTES=str(self.remotes),
                                      PATH=f"{self.bin}:/usr/local/bin:/usr/bin:/bin", **keys)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    calls = [json.loads(line) for line in self.log.read_text().splitlines()]
                    self.assertEqual({call["key"] for call in calls}, {keys[secret]})
                    for call in calls:
                        self.assertFalse(set(keys.values()) & set(call["environment"].values()), "a child has a key")
                    if state is None:
                        self.assertTrue((work / "head" / "bank.py").is_file())
                    else:
                        self.assertEqual(open_result(self.vault_data, "explain", request)["state"], state)
        self.assertFalse(noted.exists(), noted.read_text() if noted.exists() else "")


class ExplainEndToEndTest(unittest.TestCase):
    def test_a_failed_and_a_passed_head_are_explained_to_the_admin_alone_and_leave_the_same_log(self):
        if not auditor_has_split_runner():
            raise AssertionError("This test needs docker, uv and the auditor's split runner")
        scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, scratch, ignore_errors=True)
        url, commits = make_target(scratch / "target")
        vault_main = scratch / "main"
        built = subprocess.run(["bash", str(FOLDER / "build.sh"), str(vault_main)], capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        add_test_target(vault_main, url)
        remote, vault_data = make_vault_data(scratch)
        keys = json.loads(subprocess.run(
            [*AUDITOR_PYTHON, "-c", "import json\nfrom blamingo_auditor import certificate, sealedvault\n"
             "print(json.dumps({'vault': sealedvault.new_keys(), 'signing': certificate.generate_keys()}))"],
            capture_output=True, text=True, check=True).stdout)
        admin_key = scratch / "admin" / "explain.private.pem"
        admin_key.parent.mkdir()
        openssl("genpkey", "-algorithm", "X25519", "-aes-256-cbc", "-pass", "pass:made-up", "-out", str(admin_key))
        (vault_main / "keys").mkdir()
        (vault_main / "keys" / "vault.public.pem").write_text(keys["vault"][1])
        openssl("pkey", "-in", str(admin_key), "-passin", "pass:made-up", "-pubout", "-out",
                str(vault_main / "keys" / "explain.public.pem"))
        secrets = {"VAULT_PRIVATE_KEY": keys["vault"][0], "SIGNING_KEY": keys["signing"][0]}
        suite = json.loads(json.loads((vault_main / "fixtures" / "bank.json").read_text())["writing"][0])["files"][0]
        test_names = re.findall(r"def (test_\w+)", suite["source"])
        self.assertTrue(test_names)

        def job(name: str, request: str, **variables: str) -> dict:
            common = {"TASK": TASK, "REQUEST": request, "REPLIES_FIXTURE": "bank.json", "AGENT": "a", "MODEL": "m",
                      **variables}
            work = Path(tempfile.mkdtemp(dir=scratch))
            for arguments, given in (["prepare.sh", name], {}), ([f"{name}.sh"], secrets), (["commit.sh", name], {}):
                done = run_script(vault_main, vault_data, scratch, arguments, work=work, **common, **given)
                self.assertEqual(done.returncode, 0, f"{arguments}: {done.stderr}")
            return open_result(vault_data, name, request)

        def explain(run: str, head: str) -> tuple[dict, str, Path]:
            """The steps of explain.yml, as a run started by hand: the open result, the run's whole log, and WORK."""
            work = Path(tempfile.mkdtemp(dir=scratch))
            github = {"GITHUB_RUN_ID": run, "GITHUB_RUN_ATTEMPT": "1", "GITHUB_OUTPUT": str(work / "github-output"),
                      "GITHUB_ENV": str(work / "github-env")}
            common = {"TASK": TASK, "HEAD": head, **github}
            log = ""
            request = ""
            for arguments, given in ((["explain_step.sh", "prepare"], {}), (["explain_step.sh", "plan"], {}),
                                     (["explain_step.sh", "build"], {}),
                                     (["explain.sh"], {"VAULT_PRIVATE_KEY": keys["vault"][0]}),
                                     (["commit.sh", "explain"], {})):
                done = run_script(vault_main, vault_data, scratch, arguments, work=work, REQUEST=request, **common, **given)
                log += f"{arguments}: {done.returncode}\n{done.stdout}{done.stderr}"
                request = request or (work / "github-env").read_text().strip().removeprefix("REQUEST=")
            self.assertEqual(request, f"run-{run}-1")
            return open_result(vault_data, "explain", request), log, work

        self.assertEqual(job("start", "r1", REPO=TEST_REPO, BASE=commits["base"], TICKET=TICKET,
                             REQUESTED_BY="made-up-person")["state"], "ReadyForAnswers")
        self.assertEqual(job("seal", "r2", ANSWERS=json.dumps(ANSWERS))["state"], "Sealed")

        # A head no judge run has judged is told nothing about.
        result, log, _ = explain("10", commits["bad"])
        self.assertEqual(result, {"state": "HeadNotJudged", "task": TASK, "head_commit": commits["bad"], "spend_usd": 0.0})
        self.assertFalse((vault_data / "explained").is_dir() and any((vault_data / "explained").rglob("*.json")))

        verdicts = {"bad": job("judge", "r3", HEAD=commits["bad"]), "good": job("judge", "r4", HEAD=commits["good"])}
        self.assertEqual({name: judged["state"] for name, judged in verdicts.items()}, {"bad": "Failed", "good": "Passed"})

        before = {path: path.read_bytes() for path in scratch.rglob("*") if path.is_file() and not path.is_symlink()}
        told, explained = {}, {}
        for run, name in (("11", "bad"), ("12", "good")):
            result, log, work = explain(run, commits[name])
            self.assertEqual(result, {"state": "Explained", "task": TASK, "head_commit": commits[name], "spend_usd": 0.0},
                             log)
            explained[name] = vault_data / "explained" / TASK / f"run-{run}-1.json"
            text = log + json.dumps(result)
            for word in ("Passed", "Failed", "passed", "failed", "Errored"):
                self.assertNotIn(word, text)
            for given, shown in ((commits[name], "HEAD"), (f"run-{run}-1", "REQUEST"), (str(work), "WORK")):
                text = text.replace(given, shown)
            told[name] = re.sub(r"[0-9a-f]{7,40}\b|\d+", "N", text)
        self.assertEqual(told["bad"], told["good"], "the log or the open result tells the two heads apart")
        self.assertEqual(explained["bad"].stat().st_size, explained["good"].stat().st_size)

        # The vault, the record of the attempts among it, is as the last judge left it.
        for path, content in before.items():
            if (vault_data / "vault") in path.parents:
                self.assertEqual(path.read_bytes(), content, path)
        # Everything the two runs wrote anywhere, but the encrypted files: no test's name, line or output.
        secret = [*test_names, "DID NOT RAISE", suite["path"],
                  *(line.strip() for line in suite["source"].splitlines() if len(line.strip()) >= 16)]
        for path in scratch.rglob("*"):
            if path.is_file() and not path.is_symlink() and path not in explained.values():
                content = path.read_bytes()
                if before.get(path) != content:
                    for text in secret:
                        self.assertNotIn(text.encode(), content, f"{path} holds {text!r}")
        for text in (*secret, *keys["vault"][0].splitlines()[1:-1]):
            self.assertNotIn(text, "".join(told.values()))

        # What was pushed is what the admin reads, with the private key and its passphrase.
        for name, path in explained.items():
            pushed = subprocess.run(["git", "--git-dir", str(remote), "show", f"vault-data:explained/{TASK}/{path.name}"],
                                    capture_output=True, check=True).stdout
            self.assertEqual(pushed, path.read_bytes())
        read = {name: subprocess.run(
            [*AUDITOR_PYTHON, "-c", "import sys\nfrom pathlib import Path\nfrom blamingo_auditor import explain\n"
             "state, text = explain.open_explanation(Path(sys.argv[1]).read_bytes(), Path(sys.argv[2]).read_bytes(), "
             "lambda: 'made-up')\nprint(state, text)", str(path), str(admin_key)],
            capture_output=True, text=True, check=True).stdout for name, path in explained.items()}
        for text in ("Opened", "The verdict of judge-r3: Failed (Ran)", "The verdict of this run: Failed (Ran)",
                     "A negative amount raises ValueError.", "DID NOT RAISE", commits["bad"]):
            self.assertIn(text, read["bad"])
        self.assertTrue(any(f"def {test}(" in read["bad"] for test in test_names))
        self.assertIn("The verdict of this run: Passed (Ran)", read["good"])

        # A key that is missing or of another kind: a named state, red, and nothing written for anyone.
        key_file = vault_main / "keys" / "explain.public.pem"
        for run, state in (("13", "ExplainKeyUnusable"), ("14", "NoExplainKey")):
            if state == "NoExplainKey":
                key_file.unlink()
            else:
                key_file.write_text(keys["signing"][1])
            result, log, _ = explain(run, commits["bad"])
            self.assertEqual(result["state"], state)
            self.assertIn("['explain.sh']: 1\n", log)
            self.assertFalse((vault_data / "explained" / TASK / f"run-{run}-1.json").exists())


class SetupExplainKeyTest(_SetupProbe):
    """setup.sh with and without the admin's public key, against SetupProbe's made-up GitHub."""

    # SetupProbe's own tests run in its own module.
    test_setup_prints_no_secret_keeps_keys_out_of_repos_and_a_second_run_changes_nothing = None
    test_a_server_error_on_the_environment_never_moves_the_secrets_to_repo_level = None

    def keys_on_main(self) -> dict[str, str]:
        vault = self.remotes / "Arunjay4213" / "blamingo-vault.git"
        names = git(vault, "ls-tree", "-r", "--name-only", "main", "keys/").split()
        return {name: git(vault, "show", f"main:{name}") for name in names}

    def test_the_explain_key_reaches_main_when_it_is_there_and_a_private_key_in_its_place_never_does(self):
        without = self.setup()
        self.assertEqual(without.returncode, 0, without.stdout + without.stderr)
        self.assertEqual(sorted(self.keys_on_main()), ["keys/signing.public.pem", "keys/vault.public.pem"])
        self.assertIn("no explain key", without.stdout)

        private = self.scratch / "explain.private.pem"
        openssl("genpkey", "-algorithm", "X25519", "-out", str(private))
        key_file = self.config / "explain.public.pem"
        main_before = git(self.remotes / "Arunjay4213" / "blamingo-vault.git", "rev-parse", "main")
        signing = (self.config / "signing.public.pem").read_text()
        for case, text in (("a private key", private.read_text()), ("another kind of key", signing), ("no key", "x\n")):
            with self.subTest(case=case):
                key_file.write_text(text)
                refused = self.setup()
                printed = refused.stdout + refused.stderr
                self.assertEqual(refused.returncode, 1, printed)
                self.assertIn("explain.public.pem", printed)
                self.assertNotIn(private.read_text().splitlines()[1], printed)
                self.assertEqual(git(self.remotes / "Arunjay4213" / "blamingo-vault.git", "rev-parse", "main"), main_before)

        openssl("pkey", "-in", str(private), "-pubout", "-out", str(key_file))
        public = key_file.read_text().strip()
        # Only the key itself is copied, never what else the file holds.
        key_file.write_text("a note of my own\n" + public + "\n")
        done = self.setup()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.keys_on_main()["keys/explain.public.pem"], public)
        again = self.setup()
        self.assertIn("main: already holds this build", again.stdout)


# The inherited class would otherwise be found here too, and its tests run twice.
del _SetupProbe


if __name__ == "__main__":
    unittest.main()
