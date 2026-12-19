import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

import yaml

from tests.test_scripts import (
    AUDITOR, BAD_BANK, BASE_BANK, GOOD_BANK, GREEN, TASK, TEMPLATE, TEST_REPO, TICKET, WRAPPER_COLOURS, add_test_target,
    git, make_target, make_vault_data,
)

FOLDER = Path(__file__).resolve().parents[1]
ROOT = FOLDER.parent
SECRET_LINE = "probe-secret-line-7f3a9c2e51"
TARGET_KEY = f"-----BEGIN OPENSSH PRIVATE KEY-----\n{SECRET_LINE}\n-----END OPENSSH PRIVATE KEY-----\n"


def run(vault_main: Path, vault_data: Path, work: Path, script: str, *arguments: str, **variables: str):
    environment = {
        name: value for name, value in os.environ.items()
        if name not in {"TARGET_DEPLOY_KEY", "FOUNDRY_ENV", "VAULT_PRIVATE_KEY", "SIGNING_KEY", "REPO", "BASE", "HEAD"}
    }
    environment.update(VAULT_MAIN=str(vault_main), VAULT_DATA=str(vault_data), WORK=str(work), **variables)
    return subprocess.run(["bash", str(vault_main / "scripts" / script), *arguments], env=environment,
                          capture_output=True, text=True, timeout=600)


def model_arguments_of(vault_main: Path, work: str, job: str, fixture: str,
                       path: str = os.environ["PATH"]) -> subprocess.CompletedProcess:
    """`set_model_arguments JOB` of common.sh, with FOUNDRY_ENV set: prints the arguments, the mode of the Foundry
    file while the shell runs, then the environment."""
    return subprocess.run(
        ["bash", "-c", 'source "$1"; set_model_arguments "$2"; printf "%s\\n" "${model_arguments[@]}"; '
         'if [[ -f "$WORK/foundry.env" ]]; then stat -c "foundry.env mode %a" "$WORK/foundry.env"; fi; env',
         "probe", str(TEMPLATE / "scripts" / "common.sh"), job],
        env={"PATH": path, "VAULT_MAIN": str(vault_main), "VAULT_DATA": work, "WORK": work,
             "REPLIES_FIXTURE": fixture, "FOUNDRY_ENV": f"FOUNDRY_KEY={SECRET_LINE}"},
        capture_output=True, text=True)


class ScriptsProbe(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch, ignore_errors=True)
        self.url, self.commits = make_target(self.scratch / "target")
        self.vault_main = self.scratch / "main"
        shutil.copytree(TEMPLATE, self.vault_main)
        add_test_target(self.vault_main, self.url)
        self.remote, self.vault_data = make_vault_data(self.scratch)

    def work(self) -> Path:
        return Path(tempfile.mkdtemp(dir=self.scratch))

    def write_request(self, repo: str, base: str) -> None:
        (self.vault_data / "open" / TASK).mkdir(parents=True, exist_ok=True)
        (self.vault_data / "open" / TASK / "request.json").write_text(
            json.dumps({"repo": repo, "base": base, "requested_by": "probe"}))

    def test_a_target_whose_runner_is_local_or_missing_stops_seal_before_the_auditor(self):
        self.write_request(TEST_REPO, self.commits["base"])
        target = self.vault_main / "targets" / "test__bank.toml"
        for request, text in (("p1", target.read_text().replace('runner = "split"', 'runner = "local"')),
                              ("p2", target.read_text().replace('runner = "split"\n', ""))):
            with self.subTest(request=request):
                target.write_text(text)
                work = self.work()
                prepared = run(self.vault_main, self.vault_data, work, "prepare.sh", "seal", TASK=TASK, REQUEST=request)
                done = run(self.vault_main, self.vault_data, work, "seal.sh", TASK=TASK, REQUEST=request,
                           ANSWERS="{}", REPLIES_FIXTURE="bank.json", VAULT_PRIVATE_KEY="made-up")
                self.assertEqual(done.returncode, 2, prepared.stderr + done.stdout + done.stderr)
                # The reason, so a set_runner that cannot run at all does not pass for it.
                self.assertRegex(done.stderr, r"must be split or container|has no runner")
                self.assertFalse((self.vault_data / "vault").exists(), "the auditor ran")

    def test_seal_and_judge_take_repo_and_base_from_request_json_and_leave_no_deploy_key_behind(self):
        self.write_request(TEST_REPO, self.commits["base"])
        work = self.work()
        prepared = run(self.vault_main, self.vault_data, work, "prepare.sh", "seal", TASK=TASK, REQUEST="p1",
                       REPO="someone/else", BASE=self.commits["bad"], REPLIES_FIXTURE="", TARGET_DEPLOY_KEY=TARGET_KEY)
        self.assertEqual(prepared.returncode, 0, prepared.stderr)
        self.assertEqual((work / "base" / "bank.py").read_text(), BASE_BANK)

        work = self.work()
        prepared = run(self.vault_main, self.vault_data, work, "prepare.sh", "judge", TASK=TASK, REQUEST="p2",
                       BASE=self.commits["good"], HEAD=self.commits["bad"], TARGET_DEPLOY_KEY=TARGET_KEY)
        self.assertEqual(prepared.returncode, 0, prepared.stderr)
        self.assertEqual((work / "base" / "bank.py").read_text(), BASE_BANK)
        self.assertEqual((work / "head" / "bank.py").read_text(), BAD_BANK)
        self.assertNotIn(SECRET_LINE, prepared.stdout + prepared.stderr)
        for path in work.rglob("*"):
            if path.is_file() and not path.is_symlink():
                self.assertNotIn(SECRET_LINE.encode(), path.read_bytes(), f"{path} holds the deploy key")

        self.write_request("someone/else", self.commits["base"])
        work = self.work()
        refused = run(self.vault_main, self.vault_data, work, "prepare.sh", "seal", TASK=TASK, REQUEST="p3",
                      REPO=TEST_REPO, REPLIES_FIXTURE="")
        self.assertEqual(refused.returncode, 0 if WRAPPER_COLOURS["RepoNotAllowed"] == GREEN else 1, refused.stderr)
        self.assertEqual(json.loads((self.vault_data / "open" / TASK / "seal-p3.json").read_text())["state"], "RepoNotAllowed")

    def test_ids_repo_and_commits_with_a_trailing_newline_are_refused(self):
        start = {"REPO": TEST_REPO, "BASE": self.commits["base"], "TICKET": TICKET, "REPLIES_FIXTURE": ""}
        refused = run(self.vault_main, self.vault_data, self.work(), "prepare.sh", "start",
                      TASK=TASK + "\n", REQUEST="p1", **start)
        self.assertEqual(refused.returncode, 2, refused.stderr)
        for request, changed, state in (("p2", {"REPO": TEST_REPO + "\n"}, "RepoNotAllowed"),
                                        ("p3", {"BASE": self.commits["base"] + "\n"}, "BaseNotFound"),
                                        ("p4", {"REPLIES_FIXTURE": "bank.json\n"}, "FixtureNotFound")):
            with self.subTest(state=state):
                done = run(self.vault_main, self.vault_data, self.work(), "prepare.sh", "start",
                           TASK=TASK, REQUEST=request, **{**start, **changed})
                self.assertEqual(done.returncode, 0 if WRAPPER_COLOURS[state] == GREEN else 1, done.stderr)
                result = json.loads((self.vault_data / "open" / TASK / f"start-{request}.json").read_text())
                self.assertEqual(result["state"], state)

    @unittest.skipUnless(shutil.which("uv"), "needs uv")
    def test_a_start_run_again_never_reads_one_base_while_request_json_names_another(self):
        # A start that timed out or was cancelled after start.sh wrote request.json leaves it, with no record in the
        # vault, and commit.sh (if: always()) pushes it; this is that state.
        keys = json.loads(subprocess.run(
            ["uv", "run", "--quiet", "--frozen", "--project", str(AUDITOR), "python", "-c",
             "import json\nfrom blamingo_auditor import sealedvault\nprint(json.dumps(sealedvault.new_keys()))"],
            capture_output=True, text=True, check=True).stdout)
        self.vault_main = self.scratch / "built"
        built = subprocess.run(["bash", str(FOLDER / "build.sh"), str(self.vault_main)], capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        add_test_target(self.vault_main, self.url)
        (self.vault_main / "keys").mkdir()
        (self.vault_main / "keys" / "vault.public.pem").write_text(keys[1])
        self.write_request(TEST_REPO, self.commits["base"])
        other_base = self.commits["good"]
        work = self.work()
        start = {"TASK": TASK, "REQUEST": "p1", "REPO": TEST_REPO, "BASE": other_base, "TICKET": TICKET,
                 "REQUESTED_BY": "probe", "REPLIES_FIXTURE": "bank.json"}
        prepared = run(self.vault_main, self.vault_data, work, "prepare.sh", "start", **start)
        done = run(self.vault_main, self.vault_data, work, "start.sh", **start) if prepared.returncode == 0 else prepared
        recorded = json.loads((self.vault_data / "open" / TASK / "request.json").read_text())
        record_put = subprocess.run(
            ["uv", "run", "--quiet", "--frozen", "--project", str(AUDITOR), "python", "-c",
             "import sys\nfrom pathlib import Path\nfrom blamingo_auditor import sealedvault\n"
             "print(sealedvault.has_record(Path(sys.argv[1]), sys.argv[2]))", str(self.vault_data / "vault"), TASK],
            capture_output=True, text=True).stdout.strip() == "True"
        self.assertIn(done.returncode, (0, 1), done.stderr)
        if record_put:
            self.assertEqual(recorded["base"], other_base,
                             f"job-start read the base {other_base[:8]} and request.json, which seal and judge "
                             f"use, names {recorded['base'][:8]} ({done.returncode})")

    def test_commit_pushes_only_vault_and_open(self):
        (self.vault_data / ".github" / "workflows").mkdir(parents=True)
        (self.vault_data / ".github" / "workflows" / "x.yml").write_text("on: push\n")
        (self.vault_data / "open" / TASK).mkdir(parents=True)
        (self.vault_data / "open" / TASK / "start-p1.json").write_text('{"state": "RepoNotAllowed"}')
        done = run(self.vault_main, self.vault_data, self.work(), "commit.sh", "start", TASK=TASK, REQUEST="p1",
                   GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@example.com")
        self.assertEqual(done.returncode, 0, done.stderr)
        files = git(self.scratch, "--git-dir", str(self.remote), "ls-tree", "-r", "--name-only", "vault-data").split()
        self.assertEqual(files, [f"open/{TASK}/start-p1.json"])


class WorkflowsProbe(unittest.TestCase):
    def test_foundry_env_reaches_no_auditor_run_and_reaches_a_file_only_when_no_fixture_is_named(self):
        # #352, Secrets: FOUNDRY_ENV is given "when no fixture is named". The frozen workflow test lets an input reach
        # a step only as itself, so the scripts hold this line, before any auditor run.
        for job in ("start", "seal", "judge"):
            for fixture in ("bank.json", ""):
                with self.subTest(job=job, fixture=fixture), tempfile.TemporaryDirectory() as work:
                    shown = model_arguments_of(TEMPLATE, work, job, fixture)
                    self.assertEqual(shown.returncode, 0, shown.stderr)
                    self.assertNotIn(SECRET_LINE, shown.stdout, "an auditor run would inherit FOUNDRY_ENV")
                    if fixture:
                        self.assertIn("--replies", shown.stdout)
                        self.assertNotIn("foundry.env mode", shown.stdout)
                    else:
                        self.assertIn("--foundry-file", shown.stdout)
                        self.assertIn("foundry.env mode 600", shown.stdout)
                    self.assertFalse((Path(work) / "foundry.env").exists(), "the Foundry file outlived its script")

    def test_foundry_env_is_unset_before_any_child_process_of_set_model_arguments(self):
        real_jq = shutil.which("jq")
        for job in ("start", "seal", "judge"):
            with self.subTest(job=job), tempfile.TemporaryDirectory() as work:
                fake = Path(work) / "bin"
                fake.mkdir()
                (fake / "jq").write_text(f'#!/usr/bin/env bash\nenv > "$WORK/jq.environment"\nexec {real_jq} "$@"\n')
                (fake / "jq").chmod(0o755)
                shown = model_arguments_of(TEMPLATE, work, job, "bank.json", f"{fake}:{os.environ['PATH']}")
                self.assertEqual(shown.returncode, 0, shown.stderr)
                self.assertNotIn(SECRET_LINE, (Path(work) / "jq.environment").read_text(), "jq inherited FOUNDRY_ENV")

    def test_each_job_gets_only_the_replies_of_its_own_calls_and_a_fixture_with_an_unknown_kind_is_refused(self):
        # job-start and job-seal refuse a replies file with a key of the proofs, and job-judge one with a key of the
        # suite's calls, so one fixture can hold the replies of all three only when each job gets its own part.
        start_kinds = {"prepare", "requirements", "reading", "grouping", "writing", "rules"}
        judge_kinds = {"translate", "state", "prove", "predicate"}
        with tempfile.TemporaryDirectory() as main:
            (Path(main) / "fixtures").mkdir()
            (Path(main) / "fixtures" / "all.json").write_text(json.dumps({kind: [kind] for kind in start_kinds | judge_kinds}))
            (Path(main) / "fixtures" / "typo.json").write_text(json.dumps({"writting": ["x"]}))
            for job, kinds in (("start", start_kinds), ("seal", start_kinds), ("judge", judge_kinds)):
                with self.subTest(job=job), tempfile.TemporaryDirectory() as work:
                    shown = model_arguments_of(Path(main), work, job, "all.json")
                    self.assertEqual(shown.returncode, 0, shown.stderr)
                    given = shown.stdout.splitlines()[1]
                    self.assertEqual(json.loads(Path(given).read_text()), {kind: [kind] for kind in kinds})
                with self.subTest(job=job, fixture="typo.json"), tempfile.TemporaryDirectory() as work:
                    refused = model_arguments_of(Path(main), work, job, "typo.json")
                    self.assertEqual(refused.returncode, 2, refused.stdout)
                    self.assertIn("writting", refused.stderr)

    def test_judge_and_seal_get_what_is_left_of_the_task_cap_and_the_replies_or_the_foundry_file(self):
        # Without --cap-usd job-judge's cap is 0, so every rule to prove would end CapReached.
        scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, scratch, ignore_errors=True)
        url, commits = make_target(scratch / "target")
        vault_main = scratch / "main"
        shutil.copytree(TEMPLATE, vault_main)
        add_test_target(vault_main, url)
        cap = tomllib.loads((vault_main / "vault.toml").read_text())["cap_usd_per_task"]
        fake = scratch / "bin"
        fake.mkdir()
        (fake / "uv").write_text(
            '#!/usr/bin/env bash\nprintf "%s\\n" "$@" > "$WORK/uv.arguments"\nenv > "$WORK/uv.environment"\n'
            'if [[ -f "$WORK/foundry.env" ]]; then echo present > "$WORK/uv.foundry"; fi\n')
        (fake / "uv").chmod(0o755)
        earlier = {"judge-e1": {"state": "Passed", "proofs_spend_usd": 1.25}, "judge-e2": {"state": "HeadNotFound", "task": TASK},
                   "judge-e3": {"state": "Failed", "proofs_spend_usd": 0},
                   "seal-e4": {"state": "Sealed", "rules_to_prove": [], "spend_usd": 0}}
        for job, fixture in (("judge", "bank.json"), ("judge", ""), ("seal", "bank.json")):
            with self.subTest(job=job, fixture=fixture):
                work = Path(tempfile.mkdtemp(dir=scratch))
                vault_data = Path(tempfile.mkdtemp(dir=scratch))
                (vault_data / "open" / TASK).mkdir(parents=True)
                (vault_data / "open" / TASK / "request.json").write_text(
                    json.dumps({"repo": TEST_REPO, "base": commits["base"], "requested_by": "probe"}))
                for name, result in earlier.items():
                    (vault_data / "open" / TASK / f"{name}.json").write_text(json.dumps(result))
                git(scratch, "clone", "-q", "--bare", url, str(work / "git"))
                # As prepare.sh leaves it for a judge: the commit the change is taken from.
                (work / "change-base-commit").write_text(commits["base"] + "\n")
                done = run(vault_main, vault_data, work, f"{job}.sh", TASK=TASK, REQUEST="p1", HEAD=commits["good"],
                           AGENT="-made-up-agent", MODEL="--made-up-model", ANSWERS="{}", REPLIES_FIXTURE=fixture,
                           FOUNDRY_ENV=f"FOUNDRY_KEY={SECRET_LINE}", PATH=f"{fake}:{os.environ['PATH']}")
                # The stand-in writes no result, so RunStarted stays and the script ends red at its last line.
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertIn("did not reach an outcome (auditor exit status 0)", done.stderr)
                arguments = (work / "uv.arguments").read_text().splitlines()
                self.assertIn(f"job-{job}", arguments)
                self.assertEqual(float(arguments[arguments.index("--cap-usd") + 1]), cap - 1.25)
                self.assertNotIn(SECRET_LINE, (work / "uv.environment").read_text(), "the auditor inherits FOUNDRY_ENV")
                if fixture:
                    replies = Path(arguments[arguments.index("--replies") + 1])
                    self.assertEqual(json.loads(replies.read_text()) == {}, job == "judge")
                    self.assertNotIn("--foundry-file", arguments)
                else:
                    self.assertEqual(arguments[arguments.index("--foundry-file") + 1], str(work / "foundry.env"))
                    self.assertNotIn("--replies", arguments)
                    self.assertTrue((work / "uv.foundry").exists(), "the Foundry file was gone while the auditor ran")
                    self.assertFalse((work / "foundry.env").exists(), "the Foundry file outlived judge.sh")
                if job == "judge":
                    self.assertIn("--agent=-made-up-agent", arguments)
                    self.assertIn("--model=--made-up-model", arguments)
                    if shutil.which("uv"):
                        self.assert_job_judge_reads(arguments[arguments.index("blamingo-auditor") + 1:])

    def test_no_child_process_of_a_job_script_inherits_foundry_env_and_the_open_result_is_the_auditors_as_written(self):
        scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, scratch, ignore_errors=True)
        url, commits = make_target(scratch / "target")
        vault_main = scratch / "main"
        shutil.copytree(TEMPLATE, vault_main)
        add_test_target(vault_main, url)
        fake = scratch / "bin"
        fake.mkdir()
        # Each program a job script runs before or around the auditor records the environment it was given.
        for program in ("dirname", "jq", "python3", "git", "date", "stat"):
            real = shutil.which(program)
            (fake / program).write_text(f'#!/bin/bash\nenv >> "$WORK/children.environment"\nexec {real} "$@"\n')
            (fake / program).chmod(0o755)
        # The auditor stands in: it writes an open result with no spend, which no script may change.
        (fake / "uv").write_text(
            '#!/bin/bash\nenv >> "$WORK/children.environment"\n'
            'for argument; do [[ "$argument" == --out=* ]] && printf \'{"state": "Made", "task": "x"}\' > "${argument#--out=}"; done\n'
            'exit 0\n')
        (fake / "uv").chmod(0o755)
        for job in ("start", "seal", "judge"):
            for fixture in ("", "bank.json"):
                with self.subTest(job=job, fixture=fixture):
                    work = Path(tempfile.mkdtemp(dir=scratch))
                    vault_data = Path(tempfile.mkdtemp(dir=scratch))
                    (vault_data / "open" / TASK).mkdir(parents=True)
                    if job != "start":
                        (vault_data / "open" / TASK / "request.json").write_text(
                            json.dumps({"repo": TEST_REPO, "base": commits["base"], "requested_by": "probe"}))
                    git(scratch, "clone", "-q", "--bare", url, str(work / "git"))
                    # As prepare.sh leaves it for a judge: the commit the change is taken from.
                    (work / "change-base-commit").write_text(commits["base"] + "\n")
                    done = run(vault_main, vault_data, work, f"{job}.sh", TASK=TASK, REQUEST="p1", HEAD=commits["good"],
                               REPO=TEST_REPO, BASE=commits["base"], TICKET=TICKET, AGENT="a", MODEL="m", ANSWERS="{}",
                               REPLIES_FIXTURE=fixture, FOUNDRY_ENV=f"FOUNDRY_KEY={SECRET_LINE}",
                               PATH=f"{fake}:{os.environ['PATH']}")
                    # "Made" is no state the vault knows, so the script ends red at its last line, the result unchanged.
                    self.assertEqual(done.returncode, 1, done.stderr)
                    self.assertIn("did not reach an outcome (auditor exit status 0)", done.stderr)
                    children = (work / "children.environment").read_text()
                    self.assertIn("VAULT_MAIN=", children)
                    self.assertNotIn(SECRET_LINE, children, f"a child process of {job}.sh inherited FOUNDRY_ENV")
                    result = json.loads((vault_data / "open" / TASK / f"{job}-p1.json").read_text())
                    self.assertEqual(result, {"state": "Made", "task": "x"})

    def assert_job_judge_reads(self, arguments: list[str]) -> None:
        """The auditor's own parser takes the values that start with a dash as the agent and the model."""
        parsed = subprocess.run(
            ["uv", "run", "--quiet", "--frozen", "--project", str(AUDITOR), "python", "-I", "-c",
             "import json, sys\nfrom blamingo_auditor.cli import build_parser\n"
             "parsed = build_parser().parse_args(json.loads(sys.argv[1]))\nprint(json.dumps([parsed.agent, parsed.model]))",
             json.dumps(arguments)], capture_output=True, text=True)
        self.assertEqual(parsed.returncode, 0, parsed.stderr)
        self.assertEqual(json.loads(parsed.stdout), ["-made-up-agent", "--made-up-model"])


class BuildProbe(unittest.TestCase):
    def test_build_ships_only_what_is_committed_under_template(self):
        with tempfile.TemporaryDirectory() as scratch:
            # A clone of this HEAD takes the stray file, never this checkout's template/: test_build.py reads every
            # file under it, and the two run at once under tools/run_tests.py.
            clone = Path(scratch) / "clone"
            head = git(ROOT, "rev-parse", "HEAD")
            git(ROOT, "clone", "-q", "--shared", "--no-checkout", str(ROOT), str(clone))
            git(clone, "sparse-checkout", "set", FOLDER.name)
            git(clone, "checkout", "-q", "--detach", head)
            # The build.sh under test is this checkout's, edits and all, as when the probe ran it in place.
            shutil.copy2(FOLDER / "build.sh", clone / FOLDER.name / "build.sh")
            stray = clone / FOLDER.name / "template" / "scripts" / "probe-stray-key.pem"
            self.assertFalse(stray.exists())
            stray.write_text(TARGET_KEY)
            out = Path(scratch) / "main"
            built = subprocess.run(["bash", str(clone / FOLDER.name / "build.sh"), str(out)], capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            self.assertFalse((out / "scripts" / stray.name).exists(),
                             "an untracked file under template/ would be pushed to the vault's main")


FAKE_GH = r'''#!/usr/bin/env python3
import json, os, re, subprocess, sys
arguments = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a") as log:
    log.write(json.dumps(arguments) + "\n")
state_path = os.environ["FAKE_GH_STATE"]
state = json.load(open(state_path))
mode = os.environ.get("FAKE_GH_MODE", "normal")
VAULT = "Arunjay4213/blamingo-vault"

def save():
    json.dump(state, open(state_path, "w"))

def flag(name):
    return arguments[arguments.index(name) + 1] if name in arguments else None

def answer(value):
    query = flag("--jq") or flag("-q")
    text = json.dumps(value)
    if query is None:
        print(text)
    else:
        sys.stdout.write(subprocess.run(["jq", "-r", query], input=text, capture_output=True, text=True, check=True).stdout)
    save()
    sys.exit(0)

def refuse(code, message):
    sys.stderr.write(f"gh: {message} (HTTP {code})\n")
    sys.exit(1)

if arguments[:2] == ["auth", "token"]:
    print(os.environ["FAKE_GH_TOKEN"])
    sys.exit(0)
if arguments[:2] == ["repo", "create"]:
    state["repos"][arguments[2]] = {"visibility": "private" if "--private" in arguments else "public", "default_branch": "master"}
    save()
    sys.exit(0)
if arguments[:2] in (["secret", "list"], ["secret", "set"]):
    scope = flag("--env") or "repo"
    names = state["secrets"].setdefault(scope, {})
    if arguments[1] == "list":
        answer([{"name": name} for name in names])
    value = sys.stdin.read()
    names[arguments[2]] = True
    with open(os.environ["FAKE_GH_VALUES"], "a") as values:
        values.write(json.dumps({"name": arguments[2], "value": value}) + "\n")
    save()
    sys.exit(0)
if arguments[0] != "api":
    refuse(400, f"the fake gh does not know {arguments}")

taking_value = {"-X", "--jq", "-q", "-f", "-F", "--input", "-H", "--method"}
path, fields, index = None, {}, 1
while index < len(arguments):
    part = arguments[index]
    if part in taking_value:
        if part in ("-f", "-F"):
            key, _, value = arguments[index + 1].partition("=")
            fields[key] = {"true": True, "false": False}.get(value, value) if part == "-F" else value
        index += 2
        continue
    if path is None:
        path = part
    index += 1
method = flag("-X") or ("POST" if fields or "--input" in arguments else "GET")
body = json.loads(sys.stdin.read() or "{}") if flag("--input") == "-" else {}

if re.fullmatch(r"repos/[^/]+/[^/]+", path):
    repo = state["repos"].get(path[6:])
    if repo is None:
        refuse(404, "Not Found")
    if method == "PATCH":
        repo.update(fields)
    answer(repo)
if path == f"repos/{VAULT}/environments/vault":
    if mode == "env_error":
        refuse(500, "Server Error")
    if method == "PUT":
        state["environment"] = body["deployment_branch_policy"]
        answer({})
    if state["environment"] is None:
        refuse(404, "Not Found")
    answer({"deployment_branch_policy": state["environment"]})
if path == f"repos/{VAULT}/environments/vault/deployment-branch-policies":
    if method == "POST":
        state["policies"].append(fields["name"])
        answer({})
    answer({"branch_policies": [{"name": name} for name in state["policies"]]})
match = re.fullmatch(r"repos/([^/]+/[^/]+)/keys(?:/(\d+))?", path)
if match:
    keys = state["keys"].setdefault(match.group(1), [])
    if method == "DELETE":
        state["keys"][match.group(1)] = [key for key in keys if str(key["id"]) != match.group(2)]
        answer({})
    if method == "POST":
        keys.append({"id": len(keys) + 100, **fields})
        answer({})
    answer(keys)
if path == f"repos/{VAULT}/rulesets":
    if method == "POST":
        state["rulesets"].append(body)
        answer({})
    answer(state["rulesets"])
refuse(404, "Not Found")
'''

# Stands in for ssh: runs the git command it is given against bare repos under FAKE_REMOTES.
FAKE_SSH = r'''#!/usr/bin/env bash
set -euo pipefail
echo "$*" >> "$FAKE_SSH_LOG"
cd "$FAKE_REMOTES"
exec sh -c "${@: -1}"
'''

CHANGING = {"create", "set", "edit", "delete", "POST", "PUT", "PATCH", "DELETE", "-f", "-F", "--input"}


@unittest.skipUnless(shutil.which("jq") and shutil.which("uv"), "needs jq and uv")
class SetupProbe(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch, ignore_errors=True)
        self.home = self.scratch / "home"
        self.config = self.home / ".config" / "blamingo"
        self.config.mkdir(parents=True)
        (self.config / "foundry.env").write_text(f"FOUNDRY_KEY={SECRET_LINE}-foundry\n")
        (self.config / "foundry.env").chmod(0o600)
        bin_folder = self.scratch / "bin"
        bin_folder.mkdir()
        for name, text in (("gh", FAKE_GH), ("ssh", FAKE_SSH)):
            (bin_folder / name).write_text(text)
            (bin_folder / name).chmod(0o755)
        self.remotes = self.scratch / "remotes"
        for repo in ("blamingo-vault", "blamingo"):
            git(self.scratch, "init", "-q", "--bare", str(self.remotes / "Arunjay4213" / f"{repo}.git"))
        self.state = self.scratch / "state.json"
        self.state.write_text(json.dumps({"repos": {}, "environment": None, "policies": [], "secrets": {}, "keys": {}, "rulesets": []}))
        self.log = self.scratch / "gh.log"
        self.values = self.scratch / "values.jsonl"
        self.token = "gho_probeTokenValue1234567890abcdef"
        self.environment = {
            **{name: value for name, value in os.environ.items() if not name.startswith("GIT_")},
            "HOME": str(self.home), "PATH": f"{bin_folder}:{os.environ['PATH']}",
            "FAKE_GH_LOG": str(self.log), "FAKE_GH_STATE": str(self.state), "FAKE_GH_VALUES": str(self.values),
            "FAKE_GH_TOKEN": self.token, "FAKE_SSH_LOG": str(self.scratch / "ssh.log"), "FAKE_REMOTES": str(self.remotes),
            "UV_CACHE_DIR": os.environ.get("UV_CACHE_DIR", str(Path.home() / ".cache" / "uv")),
            "UV_PYTHON_INSTALL_DIR": str(Path.home() / ".local" / "share" / "uv" / "python"),
        }

    def setup(self, folder: Path = FOLDER, **variables: str) -> subprocess.CompletedProcess:
        self.log.write_text("")
        return subprocess.run(["bash", str(folder / "setup.sh")], env={**self.environment, **variables},
                              capture_output=True, text=True, timeout=600)

    def calls(self) -> list[list[str]]:
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_setup_prints_no_secret_keeps_keys_out_of_repos_and_a_second_run_changes_nothing(self):
        # setup.sh runs in a clone of this HEAD that no other test writes in: under tools/run_tests.py other tests add
        # ignored folders to this checkout while it runs, such as the connector's __pycache__ (issue #569).
        clone = self.scratch / "clone"
        git(ROOT, "clone", "-q", "--shared", "--no-checkout", str(ROOT), str(clone))
        git(clone, "sparse-checkout", "set", FOLDER.name, "auditor")
        git(clone, "checkout", "-q", "--detach", git(ROOT, "rev-parse", "HEAD"))
        # The scripts under test are this checkout's, edits and all, as when the probe ran them in place.
        for script in ("setup.sh", "build.sh"):
            shutil.copy2(FOLDER / script, clone / FOLDER.name / script)
        # The auditor's environment is made first, as in a checkout where the auditor ran before; otherwise setup.sh's
        # own uv run of the auditor makes auditor/.venv and its __pycache__, which are not what this probe looks for.
        ready = subprocess.run(["uv", "run", "--quiet", "--frozen", "--project", str(clone / "auditor"), "python", "-I",
                                "-c", "from blamingo_auditor import certificate, sealedvault"],
                               env=self.environment, capture_output=True, text=True, timeout=600)
        self.assertEqual(ready.returncode, 0, ready.stderr)
        worktree_before = git(clone, "status", "--porcelain", "--ignored")
        first = self.setup(clone / FOLDER.name)
        printed = first.stdout + first.stderr
        self.assertEqual(first.returncode, 0, printed)
        values = [json.loads(line) for line in self.values.read_text().splitlines()]
        self.assertEqual(sorted(value["name"] for value in values),
                         ["FOUNDRY_ENV", "SIGNING_KEY", "TARGET_DEPLOY_KEY", "VAULT_PRIVATE_KEY"])
        for call in self.calls():
            if call[:2] == ["secret", "set"]:
                self.assertIn("--env", call, f"{call[2]} was set at repo level")
        secret_lines = [line for value in values for line in value["value"].splitlines()
                        if "-----" not in line and len(line) >= 12]
        self.assertTrue(secret_lines)
        for line in (*secret_lines, self.token):
            self.assertNotIn(line, printed, "setup.sh printed a secret or the token")
        for name in ("vault-token", "vault-admin-key"):
            mode = stat.S_IMODE((self.config / name).stat().st_mode)
            self.assertEqual(mode, 0o600, name)
        self.assertEqual((self.config / "vault-token").read_text().strip(), self.token)
        state = json.loads(self.state.read_text())
        self.assertEqual(state["repos"]["Arunjay4213/blamingo-vault"]["visibility"], "private")
        self.assertEqual(state["policies"], ["main"])
        self.assertEqual([key["read_only"] for key in state["keys"]["Arunjay4213/blamingo"]], [True])

        vault = self.remotes / "Arunjay4213" / "blamingo-vault.git"
        main = git(vault, "rev-parse", "main")
        tree = git(vault, "ls-tree", "-r", "--name-only", "main").split()
        for path in tree:
            text = subprocess.run(["git", "--git-dir", str(vault), "show", f"main:{path}"], capture_output=True).stdout
            for line in (*secret_lines, self.token):
                self.assertNotIn(line.encode(), text, f"main's {path} holds a secret")
        self.assertEqual(sorted(path for path in tree if path.startswith("keys/")),
                         ["keys/signing.public.pem", "keys/vault.public.pem"])
        self.assertEqual(git(clone, "status", "--porcelain", "--ignored"), worktree_before, "setup.sh left a file in the repo")

        second = self.setup(clone / FOLDER.name)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        changing = [call for call in self.calls() if set(call) & CHANGING and call[:2] != ["secret", "list"]]
        self.assertEqual(changing, [], "a second run changed something")
        self.assertEqual(git(vault, "rev-parse", "main"), main, "a second run pushed main again")

    def test_a_server_error_on_the_environment_never_moves_the_secrets_to_repo_level(self):
        state = json.loads(self.state.read_text())
        state["repos"]["Arunjay4213/blamingo-vault"] = {"visibility": "private", "default_branch": "main"}
        self.state.write_text(json.dumps(state))
        done = self.setup(FAKE_GH_MODE="env_error")
        repo_level = [call[2] for call in self.calls() if call[:2] == ["secret", "set"] and "--env" not in call]
        self.assertEqual(repo_level, [], "an HTTP 500, not a plan refusal, put the secrets where every branch can read "
                                         f"them; setup exited {done.returncode}")


if __name__ == "__main__":
    unittest.main()
