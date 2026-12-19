import json
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from decimal import Decimal
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1]
TEMPLATE = FOLDER / "template"
AUDITOR = FOLDER.parent / "auditor"
TEST_REPO = "test/bank"
TEST_IMAGE = "python:3.12-slim"
TASK = "t20261203-1"

BASE_BANK = "def balance():\n    return 0\n"
GOOD_BANK = BASE_BANK + (
    "\n\ndef transfer(amount):\n    if amount < 0:\n        raise ValueError(\"negative amount\")\n    return amount\n"
)
BAD_BANK = BASE_BANK + "\n\ndef transfer(amount):\n    return amount\n"
TICKET = (
    "Transfers are missing.\n"
    "Add transfer(amount) to bank.py, which returns the amount moved.\n"
    "A negative amount is refused with ValueError.\n"
    "The message could be e.g. 'negative amount'.\n"
    "The balance stays as it is.\n"
)
ANSWERS = {"answered_by": "made-up-person", "answers": [{"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}]}
SHAPE_LIMIT_BYTES = 20000
GREEN, RED = "green", "red"
# The colour of a run that ends in each wrapper state (README, "A run's colour"): green, prepare.sh exits 0, for a
# normal outcome of the request; red, exit 1, when the vault's own setup failed.
WRAPPER_COLOURS = {
    "RepoNotAllowed": GREEN, "BaseNotFound": GREEN, "HeadNotFound": GREEN, "TicketTooLong": GREEN,
    "ShapeTooLong": GREEN, "TaskNotStarted": GREEN, "CapReached": GREEN, "FixtureNotFound": RED, "ImageNotBuilt": RED,
}


def git(folder: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *arguments],
        cwd=folder, capture_output=True, text=True, check=True,
    ).stdout.strip()


def make_target(folder: Path) -> tuple[str, dict[str, str]]:
    """A git repo whose base holds bank.py and whose good and bad commits each change it; its URL and the commits."""
    folder.mkdir()
    git(folder, "init", "-q", "-b", "base")
    (folder / "bank.py").write_text(BASE_BANK)
    git(folder, "add", "bank.py")
    git(folder, "commit", "-q", "-m", "base")
    commits = {"base": git(folder, "rev-parse", "HEAD")}
    for name, text in (("good", GOOD_BANK), ("bad", BAD_BANK)):
        git(folder, "checkout", "-q", "-b", name, commits["base"])
        (folder / "bank.py").write_text(text)
        git(folder, "commit", "-q", "-am", name)
        commits[name] = git(folder, "rev-parse", "HEAD")
    return folder.as_uri(), commits


def add_test_target(vault_main: Path, url: str) -> None:
    # split, since python:3.12-slim has no pytest for --runner container; prepare.sh does not read the runner.
    (vault_main / "targets" / "test__bank.toml").write_text(
        f'url = "{url}"\nrunner = "split"\nimage = "{TEST_IMAGE}"\npython = "/usr/local/bin/python"\n'
        f'user = "{os.getuid()}:{os.getgid()}"\n\n[environment]\n'
    )


def make_vault_data(scratch: Path) -> tuple[Path, Path]:
    """A bare repo standing in for the vault repo, with a vault-data branch, and a checkout of that branch."""
    remote = scratch / "remote.git"
    git(scratch, "init", "-q", "--bare", "-b", "vault-data", str(remote))
    seed = scratch / "seed"
    git(scratch, "clone", "-q", str(remote), str(seed))
    git(seed, "commit", "-q", "--allow-empty", "-m", "vault-data")
    git(seed, "push", "-q", "origin", "HEAD:vault-data")
    vault_data = scratch / "data"
    git(scratch, "clone", "-q", "-b", "vault-data", str(remote), str(vault_data))
    return remote, vault_data


def run_script(vault_main: Path, vault_data: Path, scratch: Path, arguments: list[str], work: Path | None = None,
               **variables: str) -> subprocess.CompletedProcess:
    """Runs a script with a new WORK under scratch, or with `work`, which the steps of one CI run share as RUNNER_TEMP."""
    work = work or Path(tempfile.mkdtemp(dir=scratch))
    environment = {
        name: value for name, value in os.environ.items()
        if name not in {"TARGET_DEPLOY_KEY", "FOUNDRY_ENV", "VAULT_PRIVATE_KEY", "SIGNING_KEY"}
    }
    identity = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    environment.update(identity, VAULT_MAIN=str(vault_main), VAULT_DATA=str(vault_data), WORK=str(work), **variables)
    return subprocess.run(["bash", str(vault_main / "scripts" / arguments[0]), *arguments[1:]], env=environment,
                          capture_output=True, text=True, timeout=1800)


def open_result(vault_data: Path, job: str, request: str) -> dict:
    return json.loads((vault_data / "open" / TASK / f"{job}-{request}.json").read_text())


def files_under(folder: Path) -> list[Path]:
    return [path for path in folder.rglob("*") if path.is_file()] if folder.exists() else []


class WrapperStatesTest(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch)
        self.url, self.commits = make_target(self.scratch / "target")
        self.vault_main = self.scratch / "main"
        shutil.copytree(TEMPLATE, self.vault_main)
        add_test_target(self.vault_main, self.url)
        self.remote, self.vault_data = make_vault_data(self.scratch)

    def prepare(self, job: str, request: str, **variables: str) -> subprocess.CompletedProcess:
        return run_script(self.vault_main, self.vault_data, self.scratch, ["prepare.sh", job], TASK=TASK, REQUEST=request, **variables)

    def assert_wrapper_state(self, done: subprocess.CompletedProcess, job: str, request: str, state: str) -> None:
        self.assertEqual(done.returncode, 0 if WRAPPER_COLOURS[state] == GREEN else 1, done.stderr)
        result = open_result(self.vault_data, job, request)
        self.assertEqual((result["state"], result["task"]), (state, TASK))

    def test_start_is_stopped_before_the_auditor_with_a_named_wrapper_state_that_commit_pushes_without_force(self):
        limit = tomllib.loads((self.vault_main / "vault.toml").read_text())["max_ticket_chars"]
        marker = self.scratch / "injected"
        start = {"REPO": TEST_REPO, "BASE": self.commits["base"], "TICKET": TICKET, "REQUESTED_BY": "made-up-person", "REPLIES_FIXTURE": ""}
        cases = [
            ("r1", "RepoNotAllowed", {"REPO": "someone/else"}),
            ("r2", "RepoNotAllowed", {"REPO": f"someone/else$(touch {marker})`touch {marker}`"}),
            ("r3", "FixtureNotFound", {"REPLIES_FIXTURE": "missing.json"}),
            ("r4", "FixtureNotFound", {"REPLIES_FIXTURE": "../vault.toml"}),
            ("r5", "FixtureNotFound", {"REPLIES_FIXTURE": str(self.vault_main / "vault.toml")}),
            ("r6", "TicketTooLong", {"TICKET": f"$(touch {marker})" + "x" * (limit + 1)}),
            ("r7", "BaseNotFound", {"BASE": "0" * 40}),
            ("r10", "ShapeTooLong", {"SHAPE": f"$(touch {marker})" + "x" * SHAPE_LIMIT_BYTES}),
            # 10001 characters, 20002 bytes: the limit is in bytes.
            ("r11", "ShapeTooLong", {"SHAPE": "é" * (SHAPE_LIMIT_BYTES // 2 + 1)}),
        ]
        for request, state, changed in cases:
            with self.subTest(state=state, request=request):
                self.assert_wrapper_state(self.prepare("start", request, **{**start, **changed}), "start", request, state)
        self.assertFalse(marker.exists(), "an input was run as shell")
        self.assertEqual(files_under(self.vault_data / "vault"), [])
        self.assertFalse((self.vault_data / "open" / TASK / "request.json").exists())

        for task in ("../escaped", "-x", ""):
            with self.subTest(task=task):
                refused = run_script(self.vault_main, self.vault_data, self.scratch, ["prepare.sh", "start"],
                                     TASK=task, REQUEST="r8", **start)
                self.assertEqual(refused.returncode, 2, refused.stderr)
        written = {str(path.relative_to(self.vault_data)) for path in files_under(self.vault_data) if ".git" not in path.parts}
        self.assertEqual(written, {f"open/{TASK}/start-{request}.json" for request, _, _ in cases})

        committed = run_script(self.vault_main, self.vault_data, self.scratch, ["commit.sh", "start"], TASK=TASK, REQUEST="r7")
        self.assertEqual(committed.returncode, 0, committed.stderr)
        pushed = git(self.scratch, "--git-dir", str(self.remote), "show", f"vault-data:open/{TASK}/start-r7.json")
        self.assertEqual(json.loads(pushed)["state"], "BaseNotFound")

        other = self.scratch / "other"
        git(self.scratch, "clone", "-q", "-b", "vault-data", str(self.remote), str(other))
        git(other, "commit", "-q", "--allow-empty", "-m", "a run that pushed first")
        git(other, "push", "-q", "origin", "HEAD:vault-data")
        theirs = git(other, "rev-parse", "HEAD")
        (self.vault_data / "open" / TASK / "start-r9.json").write_text(json.dumps({"state": "RepoNotAllowed", "task": TASK}))
        run_script(self.vault_main, self.vault_data, self.scratch, ["commit.sh", "start"], TASK=TASK, REQUEST="r9")
        kept = subprocess.run(["git", "--git-dir", str(self.remote), "merge-base", "--is-ancestor", theirs, "vault-data"])
        self.assertEqual(kept.returncode, 0, "commit.sh pushed over another run's commit")

    def test_seal_and_judge_need_a_started_task_and_a_head_that_exists(self):
        self.assert_wrapper_state(self.prepare("seal", "r1", ANSWERS=json.dumps(ANSWERS), REPLIES_FIXTURE=""), "seal", "r1", "TaskNotStarted")
        judge = {"HEAD": self.commits["good"], "AGENT": "made-up-agent", "MODEL": "made-up-model"}
        self.assert_wrapper_state(self.prepare("judge", "r2", **judge), "judge", "r2", "TaskNotStarted")

        request = {"repo": TEST_REPO, "base": self.commits["base"], "requested_by": "made-up-person"}
        (self.vault_data / "open" / TASK).mkdir(parents=True, exist_ok=True)
        (self.vault_data / "open" / TASK / "request.json").write_text(json.dumps(request))
        self.assert_wrapper_state(self.prepare("judge", "r3", **{**judge, "HEAD": "f" * 40}), "judge", "r3", "HeadNotFound")
        self.assert_wrapper_state(
            self.prepare("seal", "r4", ANSWERS=json.dumps(ANSWERS), REPLIES_FIXTURE="missing.json"), "seal", "r4", "FixtureNotFound",
        )
        self.assert_wrapper_state(
            self.prepare("judge", "r5", **judge, REPLIES_FIXTURE="../vault.toml"), "judge", "r5", "FixtureNotFound",
        )
        self.assertEqual(files_under(self.vault_data / "vault"), [])

    def test_every_wrapper_state_of_a_judge_carries_the_head_as_given(self):
        judge = {"AGENT": "made-up-agent", "MODEL": "made-up-model", "REPLIES_FIXTURE": ""}
        self.assert_wrapper_state(self.prepare("judge", "r1", HEAD=self.commits["good"], **judge), "judge", "r1", "TaskNotStarted")
        self.assertEqual(open_result(self.vault_data, "judge", "r1")["head_commit"], self.commits["good"])

        (self.vault_data / "open" / TASK / "request.json").write_text(
            json.dumps({"repo": TEST_REPO, "base": self.commits["base"], "requested_by": "made-up-person"}))
        cases = [
            ("r2", "HeadNotFound", "f" * 40, {}),
            ("r3", "HeadNotFound", "not-a-commit", {}),
            ("r4", "HeadNotFound", "", {}),
            ("r5", "FixtureNotFound", self.commits["good"], {"REPLIES_FIXTURE": "missing.json"}),
        ]
        for request, state, head, changed in cases:
            with self.subTest(state=state, head=head):
                done = self.prepare("judge", request, HEAD=head, **{**judge, **changed})
                self.assert_wrapper_state(done, "judge", request, state)
                self.assertEqual(open_result(self.vault_data, "judge", request)["head_commit"], head)

    def test_a_url_that_cannot_be_reached_writes_nothing_and_a_judge_names_a_missing_base_before_its_head(self):
        (self.vault_data / "open" / TASK).mkdir(parents=True, exist_ok=True)
        judge = {"AGENT": "made-up-agent", "MODEL": "made-up-model", "REPLIES_FIXTURE": ""}
        missing = "0" * 40
        cases = [
            ("r1", self.commits["good"], {"base": missing}, "BaseNotFound"),
            ("r2", "f" * 40, {"base": missing}, "BaseNotFound"),
            ("r3", "f" * 40, {}, "HeadNotFound"),
            ("r4", self.commits["base"], {}, None),
        ]
        for request, head, changed, state in cases:
            with self.subTest(request=request):
                (self.vault_data / "open" / TASK / "request.json").write_text(json.dumps(
                    {"repo": TEST_REPO, "base": self.commits["base"], "requested_by": "made-up-person", **changed}))
                work = Path(tempfile.mkdtemp(dir=self.scratch))
                done = run_script(self.vault_main, self.vault_data, self.scratch, ["prepare.sh", "judge"], work=work,
                                  TASK=TASK, REQUEST=request, HEAD=head, **judge)
                if state is None:
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertEqual((work / "base" / "bank.py").read_text(), BASE_BANK)
                    self.assertEqual((work / "head" / "bank.py").read_text(), BASE_BANK)
                else:
                    self.assert_wrapper_state(done, "judge", request, state)

        add_test_target(self.vault_main, (self.scratch / "no-such-repo").as_uri())
        start = {"REPO": TEST_REPO, "BASE": self.commits["base"], "TICKET": TICKET, "REQUESTED_BY": "made-up-person", "REPLIES_FIXTURE": ""}
        for job, request, variables in (("start", "r5", start), ("judge", "r6", {"HEAD": self.commits["good"], **judge})):
            with self.subTest(job=job):
                done = self.prepare(job, request, **variables)
                self.assertEqual(done.returncode, 3, done.stderr)
                self.assertIn("cannot be reached", done.stderr)
                self.assertFalse((self.vault_data / "open" / TASK / f"{job}-{request}.json").exists())

    def test_a_job_killed_before_the_auditor_writes_leaves_run_started_which_is_pushed_and_counts_as_the_whole_cap(self):
        # uv stands in for the auditor: it keeps a copy of the open result it finds, then is killed before writing its own.
        fake = self.scratch / "bin"
        fake.mkdir()
        seen = self.scratch / "seen"
        seen.mkdir()
        (fake / "uv").write_text(
            '#!/usr/bin/env bash\n'
            'for argument; do [[ "$argument" != --out=* ]] || out=${argument#--out=}; done\n'
            'if [[ -z "${out:-}" ]]; then echo NotRecorded; exit 0; fi\n'
            f'cp -- "$out" "{seen}/${{out##*/}}" || exit 1\n'
            'kill -KILL $$\n')
        (fake / "uv").chmod(0o755)
        request = {"repo": TEST_REPO, "base": self.commits["base"], "requested_by": "made-up-person"}
        jobs = {
            "start": {"REPO": TEST_REPO, "BASE": self.commits["base"], "TICKET": TICKET, "REQUESTED_BY": "made-up-person"},
            "seal": {"ANSWERS": json.dumps(ANSWERS)},
            "judge": {"HEAD": self.commits["good"], "AGENT": "made-up-agent", "MODEL": "made-up-model"},
        }
        for job, variables in jobs.items():
            with self.subTest(job=job):
                task = f"{TASK}-{job}"
                folder = self.vault_data / "open" / task
                if job != "start":
                    folder.mkdir(parents=True)
                    (folder / "request.json").write_text(json.dumps(request))
                common = {"TASK": task, "REQUEST": "r1", "REPLIES_FIXTURE": "", **variables}
                work = Path(tempfile.mkdtemp(dir=self.scratch))
                prepared = run_script(self.vault_main, self.vault_data, self.scratch, ["prepare.sh", job], work=work, **common)
                self.assertEqual(prepared.returncode, 0, prepared.stderr)
                killed = run_script(self.vault_main, self.vault_data, self.scratch, [f"{job}.sh"], work=work,
                                    PATH=f"{fake}:{os.environ['PATH']}", FOUNDRY_ENV="FOUNDRY_KEY=made-up", **common)
                self.assertEqual(killed.returncode, 137, killed.stderr)

                started = {"state": "RunStarted", "task": task}
                if job == "judge":
                    started["head_commit"] = self.commits["good"]
                self.assertEqual(json.loads((seen / f"{job}-r1.json").read_text()), started, "what the auditor found")
                self.assertEqual(json.loads((folder / f"{job}-r1.json").read_text()), started)
                left = subprocess.run(
                    ["bash", "-c", 'source "$1"; cap_left', "cap", str(self.vault_main / "scripts" / "common.sh")],
                    env={"PATH": os.environ["PATH"], "VAULT_MAIN": str(self.vault_main), "VAULT_DATA": str(self.vault_data),
                         "WORK": str(work), "TASK": task},
                    capture_output=True, text=True)
                self.assertEqual(Decimal(left.stdout.strip()), 0, left.stderr)

                again = run_script(self.vault_main, self.vault_data, self.scratch, ["prepare.sh", job], **common)
                self.assertEqual(again.returncode, 2, again.stderr)
                self.assertEqual(json.loads((folder / f"{job}-r1.json").read_text()), started)

        committed = run_script(self.vault_main, self.vault_data, self.scratch, ["commit.sh", "judge"], TASK=f"{TASK}-judge", REQUEST="r1")
        self.assertEqual(committed.returncode, 0, committed.stderr)
        for job in jobs:
            pushed = git(self.scratch, "--git-dir", str(self.remote), "show", f"vault-data:open/{TASK}-{job}/{job}-r1.json")
            self.assertEqual(json.loads(pushed)["state"], "RunStarted")

    def test_a_task_whose_cap_is_spent_stops_start_and_seal_with_cap_reached_and_a_judge_still_runs(self):
        cap = tomllib.loads((self.vault_main / "vault.toml").read_text())["cap_usd_per_task"]
        request = {"repo": TEST_REPO, "base": self.commits["base"], "requested_by": "made-up-person"}
        (self.vault_data / "open" / TASK).mkdir(parents=True)
        (self.vault_data / "open" / TASK / "request.json").write_text(json.dumps(request))
        (self.vault_data / "open" / TASK / "judge-e1.json").write_text(json.dumps({"state": "Passed", "proofs_spend_usd": cap - 1}))
        (self.vault_data / "open" / TASK / "judge-e2.json").write_text(json.dumps({"state": "HeadNotFound", "task": TASK}))
        seal = {"ANSWERS": json.dumps(ANSWERS), "REPLIES_FIXTURE": "bank.json"}
        self.assertEqual(self.prepare("seal", "r1", **seal).returncode, 0)

        # A judge that ended after its run with no spend key: its spend is not known, so it is the whole cap.
        (self.vault_data / "open" / TASK / "judge-e3.json").write_text(
            json.dumps({"state": "WorkspaceChangedDuringRun", "task": TASK}))
        cases = [
            ("seal", "r2", seal),
            ("start", "r3", {"REPO": TEST_REPO, "BASE": self.commits["base"], "TICKET": TICKET, "REPLIES_FIXTURE": ""}),
        ]
        for job, request_id, variables in cases:
            with self.subTest(job=job):
                work = Path(tempfile.mkdtemp(dir=self.scratch))
                done = run_script(self.vault_main, self.vault_data, self.scratch, ["prepare.sh", job], work=work,
                                  TASK=TASK, REQUEST=request_id, **variables)
                self.assert_wrapper_state(done, job, request_id, "CapReached")
                self.assertFalse((work / "git").exists(), "the target was fetched for a task with no cap left")
        judge = {"HEAD": self.commits["good"], "AGENT": "made-up-agent", "MODEL": "made-up-model", "REPLIES_FIXTURE": ""}
        judged = self.prepare("judge", "r4", **judge)
        self.assertEqual(judged.returncode, 0, judged.stderr)
        self.assertFalse((self.vault_data / "open" / TASK / "judge-r4.json").exists())

    def test_a_request_id_that_already_has_an_open_result_is_refused_and_its_result_kept(self):
        recorded = json.dumps({"state": "Passed", "task": TASK, "spend_usd": 1.5})
        (self.vault_data / "open" / TASK).mkdir(parents=True)
        (self.vault_data / "open" / TASK / "request.json").write_text(
            json.dumps({"repo": TEST_REPO, "base": self.commits["base"], "requested_by": "made-up-person"}))
        (self.vault_data / "open" / TASK / "judge-r1.json").write_text(recorded)
        # A head that is not a commit would otherwise be the wrapper state HeadNotFound, written over the result.
        refused = self.prepare("judge", "r1", HEAD="not-a-commit", AGENT="a", MODEL="m", REPLIES_FIXTURE="")
        self.assertEqual(refused.returncode, 2, refused.stderr)
        self.assertIn("judge-r1.json", refused.stderr)
        self.assertEqual((self.vault_data / "open" / TASK / "judge-r1.json").read_text(), recorded)


def job_start_takes_shape() -> bool:
    if not shutil.which("uv"):
        return False
    usage = subprocess.run(["uv", "run", "--quiet", "--frozen", "--project", str(AUDITOR), "blamingo-auditor", "job-start", "--help"],
                           capture_output=True, text=True)
    return re.search(r"--shape\b", usage.stdout) is not None


class ShapeTest(unittest.TestCase):
    """The start input `shape` reaches job-start only as a file, and only when it is not empty (#352 section 7)."""

    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch)
        self.marker = self.scratch / "injected"
        self.shape = json.dumps([{"name": "bank.transfer_marker_4b7d", "kind": "function", "signature": "(amount: int) -> int",
                                  "change": "New", "note": f"é\n$(touch {self.marker})`touch {self.marker}`"}],
                                ensure_ascii=False, indent=1)
        self.url, self.commits = make_target(self.scratch / "target")
        self.vault_main = self.scratch / "main"
        shutil.copytree(TEMPLATE, self.vault_main)
        add_test_target(self.vault_main, self.url)
        _, self.vault_data = make_vault_data(self.scratch)
        # Each program the two scripts run appends its arguments to argv.log; uv stands in for the auditor and also
        # keeps job-start's arguments.
        self.fake = self.scratch / "bin"
        self.fake.mkdir()
        for program in ("jq", "python3", "git", "date"):
            (self.fake / program).write_text(
                f'#!/bin/bash\nprintf "%s\\0" "$@" >> "$WORK/argv.log"\nexec {shutil.which(program)} "$@"\n')
            (self.fake / program).chmod(0o755)
        (self.fake / "uv").write_text(
            '#!/bin/bash\nprintf "%s\\0" "$@" >> "$WORK/argv.log"\n'
            'for argument; do [[ "$argument" != --out=* ]] || out=${argument#--out=}; done\n'
            'if [[ -z "${out:-}" ]]; then echo NotRecorded; exit 0; fi\n'
            'printf "%s\\0" "$@" > "$WORK/job-start.arguments"\n'
            'printf \'{"state": "ReadyForAnswers", "task": "x", "spend_usd": 0}\' > "$out"\n')
        (self.fake / "uv").chmod(0o755)

    def start(self, request: str, shape: str) -> tuple[Path, list[str]]:
        """Runs prepare.sh start and start.sh with one WORK, as one CI run; the work folder and job-start's arguments."""
        work = Path(tempfile.mkdtemp(dir=self.scratch))
        variables = {"TASK": TASK, "REQUEST": request, "REPO": TEST_REPO, "BASE": self.commits["base"], "TICKET": TICKET,
                     "REQUESTED_BY": "made-up-person", "REPLIES_FIXTURE": "bank.json", "SHAPE": shape,
                     "PATH": f"{self.fake}:{os.environ['PATH']}"}
        for script in (["prepare.sh", "start"], ["start.sh"]):
            done = run_script(self.vault_main, self.vault_data, self.scratch, script, work=work, **variables)
            self.assertEqual(done.returncode, 0, f"{script[0]}: {done.stderr}")
        return work, (work / "job-start.arguments").read_text().split("\0")[:-1]

    def test_a_shape_reaches_job_start_as_a_file_byte_for_byte_and_never_on_a_command_line(self):
        cases = {"a shape": ("r1", self.shape, "bank.transfer_marker_4b7d"),
                 "a shape of exactly the limit": ("r2", "x" * SHAPE_LIMIT_BYTES, "x" * SHAPE_LIMIT_BYTES)}
        for case, (request, shape, marker) in cases.items():
            with self.subTest(case=case):
                work, arguments = self.start(request, shape)
                self.assertIn("job-start", arguments)
                self.assertIn(f"--shape={work / 'shape.json'}", arguments)
                self.assertEqual((work / "shape.json").read_bytes(), shape.encode())
                self.assertNotIn(marker.encode(), (work / "argv.log").read_bytes(), "the shape was put on a command line")
        self.assertFalse(self.marker.exists(), "the shape was run as shell")

    def test_an_empty_shape_passes_no_shape_option(self):
        work, arguments = self.start("r1", "")
        self.assertIn("job-start", arguments)
        self.assertEqual([argument for argument in arguments if argument.startswith("--shape")], [])
        self.assertFalse((work / "shape.json").exists())

    def test_the_auditors_own_parser_reads_the_shape_file_from_start_sh(self):
        if not job_start_takes_shape():
            self.skipTest("the auditor's job-start has no --shape yet (issue #393); this test runs once it does")
        work, arguments = self.start("r1", self.shape)
        parsed = subprocess.run(
            ["uv", "run", "--quiet", "--frozen", "--project", str(AUDITOR), "python", "-I", "-c",
             "import json, sys\nfrom blamingo_auditor.cli import build_parser\n"
             "parsed = build_parser().parse_args(json.loads(sys.argv[1]))\nprint(json.dumps([str(parsed.shape), str(parsed.ticket)]))",
             json.dumps(arguments[arguments.index("blamingo-auditor") + 1:])], capture_output=True, text=True)
        self.assertEqual(parsed.returncode, 0, parsed.stderr)
        self.assertEqual(json.loads(parsed.stdout), [str(work / "shape.json"), str(work / "ticket.txt")])


class CapLeftTest(unittest.TestCase):
    """`cap_left` of common.sh over the open results of one task, for each kind of result."""

    def cap_left(self, results: dict[str, object]) -> Decimal:
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch) / "open" / TASK
            folder.mkdir(parents=True)
            for name, result in results.items():
                (folder / f"{name}.json").write_text(result if isinstance(result, str) else json.dumps(result))
            shown = subprocess.run(
                ["bash", "-c", 'source "$1"; cap_left', "cap", str(TEMPLATE / "scripts" / "common.sh")],
                env={"PATH": os.environ["PATH"], "VAULT_MAIN": str(TEMPLATE), "VAULT_DATA": scratch, "WORK": scratch,
                     "TASK": TASK},
                capture_output=True, text=True)
            self.assertEqual(shown.returncode, 0, shown.stderr)
            return Decimal(shown.stdout.strip())

    def test_each_recorded_spend_is_taken_from_the_cap(self):
        cap = Decimal(str(tomllib.loads((TEMPLATE / "vault.toml").read_text())["cap_usd_per_task"]))
        self.assertEqual(self.cap_left({}), cap)
        recorded = {
            "start-r1": {"state": "ReadyForAnswers", "spend_usd": 0.5},
            "seal-r2": {"state": "Sealed", "spend_usd": 0.25},
            "judge-r3": {"state": "Passed", "proofs_spend_usd": 0.125},
            "judge-r4": {"state": "Failed", "spend_usd": 0.0625, "proofs_spend_usd": 0},
        }
        self.assertEqual(self.cap_left(recorded), cap - Decimal("0.9375"))

    def test_a_judge_counts_the_larger_of_its_spend_and_its_proofs_spend(self):
        cap = Decimal(str(tomllib.loads((TEMPLATE / "vault.toml").read_text())["cap_usd_per_task"]))
        cases = {
            "proofs_spend_usd larger": ({"state": "Passed", "spend_usd": 0.125, "proofs_spend_usd": 0.5}, Decimal("0.5")),
            "spend_usd larger": ({"state": "Passed", "spend_usd": 0.5, "proofs_spend_usd": 0.125}, Decimal("0.5")),
            "proofs_spend_usd not a number": ({"state": "Passed", "spend_usd": 0.5, "proofs_spend_usd": "1"}, cap),
            "spend_usd below 0": ({"state": "Passed", "spend_usd": -1, "proofs_spend_usd": 0.5}, cap),
        }
        for case, (result, counted) in cases.items():
            with self.subTest(case=case):
                self.assertEqual(self.cap_left({"judge-r1": result}), cap - counted)

    def test_a_result_with_no_spend_counts_0_only_when_it_ended_before_any_model_call(self):
        cap = Decimal(str(tomllib.loads((TEMPLATE / "vault.toml").read_text())["cap_usd_per_task"]))
        before_any_call = {
            "start-w1": {"state": "RepoNotAllowed"}, "seal-w2": {"state": "TaskNotStarted"},
            "judge-w3": {"state": "HeadNotFound"}, "seal-w4": {"state": "CapReached"},
            "start-a1": {"state": "TaskAlreadyStarted"}, "start-a2": {"state": "TaskAlreadyInTheLog"},
            "seal-a3": {"state": "AnswersRefused"}, "seal-a4": {"state": "TaskAlreadySealed"},
            "seal-a5": {"state": "KeysDoNotMatch"}, "judge-a6": {"state": "NoAttemptLeft"},
            "judge-a7": {"state": "SuiteCannotBeOpened"}, "judge-a8": {"state": "SuiteOfAnotherTask"},
            "judge-a9": {"state": "TaskNotSealed"}, "judge-a10": {"state": "VaultUnusable"},
            "start-w5": {"state": "ShapeTooLong"}, "judge-a11": {"state": "AgreedShapeMissing"},
        }
        self.assertEqual(self.cap_left(before_any_call), cap)
        not_known = {
            "judge ended after its run": {"judge-r1": {"state": "WorkspaceChangedDuringRun", "task": TASK}},
            "seal stopped before the auditor wrote": {"seal-r1": {"state": "RunStarted", "task": TASK}},
            "judge stopped before the auditor wrote": {"judge-r1": {"state": "RunStarted", "task": TASK, "head_commit": "a" * 40}},
            "judge with a verdict": {"judge-r1": {"state": "Passed"}},
            "start after its read": {"start-r1": {"state": "ReadyForAnswers"}},
            "seal whose vault failed after its calls": {"seal-r1": {"state": "VaultUnusable"}},
            "a result cut off": {"judge-r1": '{"state": "Failed", "proofs_spend_usd": '},
            "a spend that is not a number": {"seal-r1": {"state": "Sealed", "spend_usd": "0"}},
            "a spend below 0": {"seal-r1": {"state": "Sealed", "spend_usd": -1}},
        }
        for case, results in not_known.items():
            with self.subTest(case=case):
                self.assertEqual(self.cap_left(results), 0)


LEAN_RELEASES = {
    "x86_64": ("lean-4.36.0-linux", "2b7ab1ed8b92d2e6abfaf41344823b510064dbc9c0260cac73eb496ab2dea6eb"),
    "aarch64": ("lean-4.36.0-linux_aarch64", "35471998152191ef809418ce5bf61f8fc5f209e5e3be05b48bdc4949fdb3e726"),
}


@unittest.skipUnless(os.uname().machine in LEAN_RELEASES, "Lean 4.36.0 has no release for this machine")
class LeanTest(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch)
        self.vault_main = self.scratch / "main"
        shutil.copytree(TEMPLATE, self.vault_main)
        self.vault_data = self.scratch / "data"
        (self.vault_data / "open" / TASK).mkdir(parents=True)
        self.work = self.scratch / "work"
        self.work.mkdir()
        self.name, self.sha256 = LEAN_RELEASES[os.uname().machine]
        self.fake = self.scratch / "bin"
        self.fake.mkdir()

    def run_lean_script(self, script: str, curl: str = "exit 22") -> tuple[subprocess.CompletedProcess, str]:
        """Runs a script with GITHUB_OUTPUT and GITHUB_PATH as files, and a curl that logs its call, then runs `curl`."""
        (self.fake / "curl").write_text(f'#!/usr/bin/env bash\necho called >> "{self.scratch}/curl.log"\n{curl}\n')
        (self.fake / "curl").chmod(0o755)
        github = {name: self.scratch / f"{name}.txt" for name in ("GITHUB_OUTPUT", "GITHUB_PATH")}
        for path in github.values():
            path.write_text("")
        done = run_script(self.vault_main, self.vault_data, self.scratch, [script], work=self.work, TASK=TASK,
                          PATH=f"{self.fake}:{os.environ['PATH']}", **{name: str(path) for name, path in github.items()})
        written = github["GITHUB_OUTPUT" if script == "needs_lean.sh" else "GITHUB_PATH"].read_text()
        return done, written

    def write_seal(self, request: str, result: dict) -> None:
        (self.vault_data / "open" / TASK / f"seal-{request}.json").write_text(json.dumps(result))

    def test_lean_is_needed_unless_the_sealed_suite_is_known_to_hold_no_rule_to_prove(self):
        rule = {"behaviour": "R2", "function": "shipping.fee"}
        cases = [
            ("no seal result", {}, "true"),
            ("a seal that did not seal", {"r1": {"state": "Refused", "task": TASK}}, "true"),
            ("sealed with no rule", {"r1": {"state": "Refused", "task": TASK}, "r2": {"state": "Sealed", "rules_to_prove": []}}, "false"),
            ("sealed with a rule", {"r2": {"state": "Sealed", "rules_to_prove": [rule]}}, "true"),
            ("sealed before rules were recorded", {"r2": {"state": "Sealed"}}, "true"),
        ]
        for case, seals, needed in cases:
            with self.subTest(case=case):
                for path in (self.vault_data / "open" / TASK).glob("seal-*.json"):
                    path.unlink()
                for request, result in seals.items():
                    self.write_seal(request, result)
                done, written = self.run_lean_script("needs_lean.sh")
                self.assertEqual(done.returncode, 0, done.stderr)
                # The keys come first, so a step that fails after them still names the cache.
                self.assertEqual(written.splitlines(), [
                    f"key=lean-4.36.0-{self.sha256}", f"archive={self.work / 'lean-archive' / self.name}.tar.zst",
                    f"needed={needed}",
                ])

    def test_install_lean_trusts_no_unpacked_tree_and_checks_a_cached_archive_on_every_run(self):
        archive = self.work / "lean-archive" / f"{self.name}.tar.zst"
        tree = self.work / "lean" / self.name / "bin"
        for case in ("an unpacked tree", "an archive whose sha256 differs"):
            with self.subTest(case=case):
                (self.scratch / "curl.log").unlink(missing_ok=True)
                if case == "an unpacked tree":
                    tree.mkdir(parents=True)
                    (tree / "lean").write_text('#!/bin/sh\necho "Lean (version 4.36.0, not checked)"\n')
                    (tree / "lean").chmod(0o755)
                else:
                    archive.parent.mkdir(parents=True, exist_ok=True)
                    archive.write_text("not-lean")
                done, written = self.run_lean_script("install_lean.sh")
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertNotIn("not checked", done.stdout)
                self.assertEqual(written, "")
                self.assertTrue((self.scratch / "curl.log").exists(), "what the cache held was used unchecked")
                self.assertFalse(archive.exists())

    def test_lean_runs_in_an_image_named_by_digest_whose_c_library_its_releases_run_on(self):
        # Review A19: never the target's image, which the base's lock files chose. Needs docker and the network.
        image = tomllib.loads((TEMPLATE / "vault.toml").read_text())["lean_image"]
        self.assertRegex(image, r"^[a-z0-9][a-z0-9._/:-]*@sha256:[0-9a-f]{64}$")
        index = json.loads(subprocess.run(["docker", "buildx", "imagetools", "inspect", "--raw", image],
                                          capture_output=True, text=True, check=True).stdout)
        platforms = {(entry["platform"]["os"], entry["platform"]["architecture"]) for entry in index["manifests"]}
        # Every machine LEAN_RELEASES has a release for: GitHub's runner and a Linux VM.
        self.assertLessEqual({("linux", "amd64"), ("linux", "arm64")}, platforms)
        subprocess.run(["docker", "pull", "--quiet", image], capture_output=True, check=True)
        said = subprocess.run(["docker", "run", "--rm", "--network", "none", "--entrypoint", "ldd", image, "--version"],
                              capture_output=True, text=True, check=True).stdout
        glibc = re.search(r"GLIBC ([0-9]+)\.([0-9]+)", said)
        self.assertIsNotNone(glibc, said)
        self.assertGreaterEqual((int(glibc[1]), int(glibc[2])), (2, 17), "Lean 4.36's releases need glibc 2.17")

    def test_install_lean_exits_1_and_adds_nothing_to_the_path_when_the_download_fails_or_differs(self):
        corrupt = 'while (($#)); do if [[ "$1" == -o ]]; then echo not-lean > "$2"; fi; shift; done'
        for case, curl in (("the download fails", "exit 22"), ("the sha256 differs", corrupt)):
            with self.subTest(case=case):
                done, written = self.run_lean_script("install_lean.sh", curl)
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertTrue((self.scratch / "curl.log").exists())
                self.assertEqual(written, "")
                self.assertEqual(list((self.work / "lean-archive").iterdir()), [])


def auditor_has_split_runner() -> bool:
    if not (shutil.which("docker") and shutil.which("uv")):
        return False
    usage = subprocess.run(["uv", "run", "--quiet", "--project", str(AUDITOR), "blamingo-auditor", "job-judge", "--help"],
                           capture_output=True, text=True)
    return "split" in usage.stdout


class BankFixtureTest(unittest.TestCase):
    def setUp(self):
        if not auditor_has_split_runner():
            self.skipTest("needs docker, uv and job-judge --runner split of the auditor section")

    def test_the_three_scripts_fail_the_bad_change_and_pass_the_good_one_with_a_certificate_verify_accepts(self):
        scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, scratch, ignore_errors=True)
        url, commits = make_target(scratch / "target")
        vault_main = scratch / "main"
        built = subprocess.run(["bash", str(FOLDER / "build.sh"), str(vault_main)], capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        add_test_target(vault_main, url)
        keys = json.loads(subprocess.run(
            ["uv", "run", "--quiet", "--project", str(AUDITOR), "python", "-c",
             "import json\nfrom blamingo_auditor import certificate, sealedvault\n"
             "v = sealedvault.new_keys()\ns = certificate.generate_keys()\n"
             "print(json.dumps({'vault': v, 'signing': s}))"],
            capture_output=True, text=True, check=True,
        ).stdout)
        (vault_main / "keys").mkdir(exist_ok=True)
        (vault_main / "keys" / "vault.public.pem").write_text(keys["vault"][1])
        (vault_main / "keys" / "signing.public.pem").write_text(keys["signing"][1])
        vault_data = scratch / "data"
        vault_data.mkdir()
        secrets = {"VAULT_PRIVATE_KEY": keys["vault"][0], "SIGNING_KEY": keys["signing"][0]}
        # A judge with no fixture gets FOUNDRY_ENV; this one has no rule to prove, so the file is never read.
        made_up_foundry = "FOUNDRY_KEY=made-up-foundry-key-5d1c88e0a7"
        printed: list[str] = []

        def step(job: str, request: str, **variables: str) -> tuple[int, dict]:
            common = {"TASK": TASK, "REQUEST": request, **variables}
            work = Path(tempfile.mkdtemp(dir=scratch))
            prepared = run_script(vault_main, vault_data, scratch, ["prepare.sh", job], work=work, **common)
            self.assertEqual(prepared.returncode, 0, prepared.stderr)
            done = run_script(vault_main, vault_data, scratch, [f"{job}.sh"], work=work, **common, **secrets)
            printed.extend((prepared.stdout, prepared.stderr, done.stdout, done.stderr))
            return done.returncode, open_result(vault_data, job, request)

        requested_by = 'made-up "person" $(x)'
        status, started = step("start", "r1", REPO=TEST_REPO, BASE=commits["base"], TICKET=TICKET,
                               REQUESTED_BY=requested_by, REPLIES_FIXTURE="bank.json")
        # The auditor itself records that prepared replies cost nothing; no script adds a spend.
        self.assertEqual((status, started["state"], len(started["questions"]), started["spend_usd"]), (0, "ReadyForAnswers", 2, 0))
        self.assertEqual(
            json.loads((vault_data / "open" / TASK / "request.json").read_text()),
            {"repo": TEST_REPO, "base": commits["base"], "requested_by": requested_by},
        )

        status, sealed = step("seal", "r2", ANSWERS=json.dumps(ANSWERS), REPLIES_FIXTURE="bank.json")
        self.assertEqual((status, sealed["state"], sealed["spend_usd"]), (0, "Sealed", 0))
        self.assertEqual([question["id"] for question in sealed["unanswered"]], ["q2"])

        judge = {"AGENT": "made-up-agent", "MODEL": "made-up-model"}
        status, bad = step("judge", "r3", HEAD=commits["bad"], REPLIES_FIXTURE="", FOUNDRY_ENV=made_up_foundry, **judge)
        # A Failed verdict is an outcome: the run is green, and the check on the change fails (issue #594).
        self.assertEqual((status, bad["state"]), (0, "Failed"), bad)
        self.assertIn("A negative amount raises ValueError.", bad["failed_behaviours"])
        max_attempts = tomllib.loads((vault_main / "vault.toml").read_text())["max_attempts"]
        self.assertEqual((bad["attempts_used"], bad["attempts_left"]), (1, max_attempts - 1))
        self.assertEqual((bad["proofs_state"], bad["proofs"], bad["proofs_spend_usd"], bad["spend_usd"]), ("NoRuleToProve", [], 0, 0))
        self.assertEqual(bad["head_commit"], commits["bad"])

        status, good = step("judge", "r4", HEAD=commits["good"], REPLIES_FIXTURE="bank.json", **judge)
        self.assertEqual((status, good["state"]), (0, "Passed"), good)
        self.assertEqual((good["proofs_state"], good["proofs"], good["proofs_spend_usd"], good["spend_usd"]), ("NoRuleToProve", [], 0, 0))

        replies = json.loads((vault_main / "fixtures" / "bank.json").read_text())
        suite = json.loads(replies["writing"][0])["files"][0]["source"]
        test_names = re.findall(r"def (test_\w+)", suite)
        self.assertTrue(test_names)
        key_lines = [line for key in secrets.values() for line in key.splitlines() if "-----" not in line and len(line) >= 16]
        key_lines.append(made_up_foundry.split("=", 1)[1])
        everything = "\n".join(printed) + "\n".join(path.read_text() for path in files_under(vault_data / "open"))
        for text in (*test_names, *key_lines):
            self.assertNotIn(text, everything, "a job printed or opened a test name or a key")
        certificate = scratch / "good.certificate.json"
        certificate.write_text(json.dumps(good["certificate"]))
        verified = subprocess.run(
            ["uv", "run", "--quiet", "--project", str(AUDITOR), "blamingo-auditor", "verify",
             "--certificate", str(certificate), "--public-key", str(vault_main / "keys" / "signing.public.pem")],
            capture_output=True, text=True,
        )
        self.assertEqual(verified.returncode, 0, verified.stdout + verified.stderr)


if __name__ == "__main__":
    unittest.main()
