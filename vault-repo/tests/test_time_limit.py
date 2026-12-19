"""Issue #467: a judge stopped by a time limit leaves a result that counts as the whole cap, and nothing writes into
vault-data after commit.sh. When GitHub's timeout-minutes ended build 5's judge, it ended the step's shell and left
judge.sh's auditor running while commit.sh ran (the job log names them as orphans after the commit). Here uv stands in
for the auditor, so no model and no docker are needed."""

import json
import os
import shutil
import subprocess
import tempfile
import time
import tomllib
import unittest
from decimal import Decimal
from pathlib import Path

from tests.test_scripts import (
    TASK, TEMPLATE, TEST_REPO, add_test_target, git, make_target, make_vault_data, open_result, run_script,
)

STAND_IN = (
    '#!/usr/bin/env bash\n'
    'printf "%s\\0" "$@" > "$WORK/auditor.arguments"\n'
    'for argument; do [[ "$argument" != --out=* ]] || out=${argument#--out=}; done\n'
    'if [[ -z "${out:-}" ]]; then echo NotRecorded; exit 0; fi\n'
    'echo $$ > "$WORK/stand-in.pid"\n'
    'sleep "${STAND_IN_SECONDS:-0}"\n'
    'printf \'{"state": "Passed", "task": "%s", "head_commit": "x", "spend_usd": 0}\' "$TASK" > "$out"\n'
)


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A zombie writes nothing; only a process that still runs counts.
    with open(f"/proc/{pid}/stat") as stat:
        return stat.read().split(") ")[1][0] != "Z"


class TimeLimitTest(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch)
        url, self.commits = make_target(self.scratch / "target")
        self.vault_main = self.scratch / "main"
        shutil.copytree(TEMPLATE, self.vault_main)
        add_test_target(self.vault_main, url)
        self.remote, self.vault_data = make_vault_data(self.scratch)
        folder = self.vault_data / "open" / TASK
        folder.mkdir(parents=True)
        (folder / "request.json").write_text(
            json.dumps({"repo": TEST_REPO, "base": self.commits["base"], "requested_by": "made-up-person"}))
        self.fake = self.scratch / "bin"
        self.fake.mkdir()
        (self.fake / "uv").write_text(STAND_IN)
        (self.fake / "uv").chmod(0o755)
        self.work = Path(tempfile.mkdtemp(dir=self.scratch))
        self.common = {"TASK": TASK, "REQUEST": "r1", "REPLIES_FIXTURE": "", "HEAD": self.commits["good"],
                       "AGENT": "made-up-agent", "MODEL": "made-up-model"}
        prepared = run_script(self.vault_main, self.vault_data, self.scratch, ["prepare.sh", "judge"], work=self.work,
                              **self.common)
        self.assertEqual(prepared.returncode, 0, prepared.stderr)

    def judge_environment(self, **more: str) -> dict:
        return {**os.environ, "VAULT_MAIN": str(self.vault_main), "VAULT_DATA": str(self.vault_data),
                "WORK": str(self.work), "PATH": f"{self.fake}:{os.environ['PATH']}", "FOUNDRY_ENV": "FOUNDRY_KEY=made-up",
                **self.common, **more}

    def committed(self) -> subprocess.CompletedProcess:
        return run_script(self.vault_main, self.vault_data, self.scratch, ["commit.sh", "judge"], work=self.work,
                          TASK=TASK, REQUEST="r1")

    def assert_run_started_pushed_and_the_whole_cap_counted(self) -> None:
        started = {"state": "RunStarted", "task": TASK, "head_commit": self.commits["good"]}
        self.assertEqual(open_result(self.vault_data, "judge", "r1"), started)
        pushed = git(self.scratch, "--git-dir", str(self.remote), "show", f"vault-data:open/{TASK}/judge-r1.json")
        self.assertEqual(json.loads(pushed), started)
        left = subprocess.run(
            ["bash", "-c", 'source "$1"; cap_left', "cap", str(self.vault_main / "scripts" / "common.sh")],
            env={"PATH": os.environ["PATH"], "VAULT_MAIN": str(self.vault_main), "VAULT_DATA": str(self.vault_data),
                 "WORK": str(self.work), "TASK": TASK},
            capture_output=True, text=True)
        self.assertEqual(Decimal(left.stdout.strip()), 0, left.stderr)

    def test_the_judge_gets_its_budget_its_workers_and_its_limit_on_edits_from_vault_toml(self):
        done = subprocess.run(["bash", str(self.vault_main / "scripts" / "judge.sh")], env=self.judge_environment(),
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        arguments = (self.work / "auditor.arguments").read_text().split("\0")
        settings = tomllib.loads((TEMPLATE / "vault.toml").read_text())
        for option, key in (("--budget-seconds", "judge_budget_seconds"), ("--edit-workers", "edit_workers"),
                            ("--max-edits", "max_edits"), ("--timeout", "timeout_seconds"),
                            ("--lean-image", "lean_image")):
            with self.subTest(option=option):
                self.assertEqual(arguments[arguments.index(option) + 1], str(settings[key]))

    def test_an_auditor_the_time_limit_left_running_is_stopped_by_commit_so_run_started_is_what_is_pushed(self):
        judge = subprocess.Popen(["bash", str(self.vault_main / "scripts" / "judge.sh")],
                                 env=self.judge_environment(STAND_IN_SECONDS="30"),
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        pid_file = self.work / "stand-in.pid"
        for _ in range(300):
            if pid_file.exists() and pid_file.read_text().strip():
                break
            time.sleep(0.1)
        stand_in = int(pid_file.read_text())
        self.addCleanup(lambda: alive(stand_in) and os.kill(stand_in, 9))
        # What GitHub does at timeout-minutes: the step's shell ends, and what it started keeps running.
        judge.kill()
        judge.wait()
        self.assertTrue(alive(stand_in), "the stand-in should outlive the step's shell, as the auditor did on GitHub")

        committed = self.committed()

        for _ in range(50):
            if not alive(stand_in):
                break
            time.sleep(0.1)
        self.assertFalse(alive(stand_in), "the auditor still runs after the commit and may write what is never pushed")
        self.assertEqual(committed.returncode, 0, committed.stderr)
        self.assertIn("still runs, so it is stopped before the commit", committed.stderr)
        self.assert_run_started_pushed_and_the_whole_cap_counted()

    def test_an_auditor_past_auditor_stop_seconds_is_stopped_and_leaves_run_started(self):
        toml = self.vault_main / "vault.toml"
        toml.write_text(toml.read_text().replace("auditor_stop_seconds = 3000", "auditor_stop_seconds = 1"))
        started = time.monotonic()
        done = subprocess.run(["bash", str(self.vault_main / "scripts" / "judge.sh")],
                              env=self.judge_environment(STAND_IN_SECONDS="60"), capture_output=True, text=True,
                              timeout=120)
        self.assertEqual(done.returncode, 124, done.stderr)
        self.assertLess(time.monotonic() - started, 30)
        self.assertFalse(alive(int((self.work / "stand-in.pid").read_text())))

        committed = self.committed()

        self.assertEqual(committed.returncode, 0, committed.stderr)
        self.assertNotIn("still runs", committed.stderr)
        self.assert_run_started_pushed_and_the_whole_cap_counted()


class LimitsFitTest(unittest.TestCase):
    def test_the_auditor_is_stopped_well_before_each_workflows_time_limit_and_the_judge_budget_fits_inside(self):
        settings = tomllib.loads((TEMPLATE / "vault.toml").read_text())
        kill_after = int(next(line.split("=")[1] for line in (TEMPLATE / "scripts" / "common.sh").read_text().splitlines()
                              if line.startswith("AUDITOR_KILL_AFTER_SECONDS=")))
        for workflow in ("start", "seal", "judge"):
            with self.subTest(workflow=workflow):
                text = (TEMPLATE / ".github" / "workflows" / f"{workflow}.yml").read_text()
                minutes = int(next(line.split(":")[1] for line in text.splitlines() if "timeout-minutes:" in line))
                # At least 5 minutes stay for the steps before the job's script and for commit.sh.
                self.assertLessEqual(settings["auditor_stop_seconds"] + kill_after + 300, minutes * 60)
        self.assertLessEqual(settings["judge_budget_seconds"] + settings["timeout_seconds"], settings["auditor_stop_seconds"])


if __name__ == "__main__":
    unittest.main()
