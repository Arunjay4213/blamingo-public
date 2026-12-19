"""Issue #594: a vault run is green when its job reached an outcome and wrote its whole result, and red only when the
job itself broke. uv stands in for the auditor and writes each state's result, so no model and no docker are needed."""

import ast
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_scripts import (
    ANSWERS, AUDITOR, GREEN, RED, TASK, TEMPLATE, TEST_REPO, TICKET, WRAPPER_COLOURS, add_test_target, make_target,
    make_vault_data, run_script,
)

# The table of vault-repo/README.md, "A run's colour", with WRAPPER_COLOURS. CouldNotRun, TimedOut and FeedbackWithheld
# are green only for a cause of the change's doing (VERDICT_CAUSES), StepFailed only for the step state BudgetSpent.
AUDITOR_COLOURS = {
    "start": {
        "ReadyForAnswers": GREEN, "NotAuditable": GREEN, "TaskAlreadyStarted": GREEN, "StepFailed": RED,
        "TaskAlreadyInTheLog": RED, "VaultLogBroken": RED, "VaultUnusable": RED,
    },
    "seal": {
        "Sealed": GREEN, "Refused": GREEN, "AlreadyHoldsOnTheBase": GREEN, "NothingToTest": GREEN, "WouldLeak": GREEN,
        "AnswersRefused": GREEN, "TaskNotStarted": GREEN, "TaskAlreadySealed": GREEN, "TaskNotReadyForAnswers": GREEN,
        "ChecksCouldNotBeMade": RED, "StepFailed": RED, "TaskCannotBeRead": RED, "KeysDoNotMatch": RED,
        "VaultLogBroken": RED, "TaskAlreadyInTheLog": RED, "VaultUnusable": RED,
    },
    "judge": {
        "Passed": GREEN, "Failed": GREEN, "CouldNotRun": GREEN, "TimedOut": GREEN, "FeedbackWithheld": GREEN,
        "AgreedShapeMissing": GREEN, "NoAttemptLeft": GREEN, "TaskNotStarted": GREEN, "TaskNotSealed": GREEN,
        "TaskCannotBeRead": RED, "SuiteCannotBeOpened": RED, "SuiteOfAnotherTask": RED,
        "WorkspaceChangedDuringRun": RED, "VaultUnusable": RED,
    },
}
VERDICT_CAUSES = {"Ran", "CollectionFailedOnChange", "CollectionTimeLimit", "TestSkippedOnChange", "TestsTimeLimit"}
SETUP_CAUSES = {"SubjectDidNotStart", "WireBroken", "WorkspaceUnusable", "TestFilePathRefused", "RunnerFault",
                "CallbacksBeyondLimit", "NotGiven"}
BY_CAUSE = {"CouldNotRun", "TimedOut", "FeedbackWithheld"}
# The auditor's exit status 0 (cli.STATES_OF_EXIT_0 among the job states); 1 for every other state.
EXIT_0 = {"ReadyForAnswers", "Sealed", "Passed"}

STAND_IN = (
    '#!/usr/bin/env bash\n'
    'for argument; do [[ "$argument" != --out=* ]] || out=${argument#--out=}; done\n'
    'if [[ -z "${out:-}" ]]; then echo NotRecorded; exit 0; fi\n'
    'if [[ -n "$STAND_IN_RESULT" ]]; then printf "%s" "$STAND_IN_RESULT" > "$out"; fi\n'
    'exit "$STAND_IN_STATUS"\n'
)


def enum_members(module: str, name: str) -> set[str]:
    tree = ast.parse((AUDITOR / "src" / "blamingo_auditor" / module).read_text())
    [found] = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == name]
    return {target.id for node in found.body if isinstance(node, ast.Assign) for target in node.targets}


def cases_of(job: str) -> list[tuple[str, dict, str]]:
    """Each result the auditor can write for the job, named, with its colour."""
    cases = []
    for state, colour in AUDITOR_COLOURS[job].items():
        if job == "judge" and state in BY_CAUSE:
            cases += [(f"{state} {cause}", {"state": state, "cause": cause}, GREEN) for cause in sorted(VERDICT_CAUSES)]
            cases += [(f"{state} {cause}", {"state": state, "cause": cause}, RED) for cause in sorted(SETUP_CAUSES)]
            cases.append((f"{state} with no cause", {"state": state}, RED))
        elif state == "StepFailed":
            for step_state in sorted(enum_members("pipeline.py", "StepState") - {"Done"}):
                colour = GREEN if step_state == "BudgetSpent" else RED
                cases.append((f"StepFailed {step_state}", {"state": state, "step": "Prepare", "step_state": step_state}, colour))
        else:
            cases.append((state, {"state": state}, colour))
    return cases


class TableTest(unittest.TestCase):
    def test_the_table_names_every_state_the_auditor_and_the_scripts_write_and_every_cause(self):
        for job, enum in (("start", "StartState"), ("seal", "SealJobState"), ("judge", "JudgeState")):
            with self.subTest(job=job):
                self.assertEqual(set(AUDITOR_COLOURS[job]), enum_members("jobs.py", enum))
        stops = set(re.findall(r"\bstop ([A-Z]\w+)", (TEMPLATE / "scripts" / "prepare.sh").read_text()))
        self.assertIn("ImageNotBuilt", (TEMPLATE / "scripts" / "build_image.sh").read_text())
        self.assertEqual(set(WRAPPER_COLOURS), stops | {"ImageNotBuilt"})
        self.assertEqual(VERDICT_CAUSES | SETUP_CAUSES, enum_members("verdict.py", "VerdictCause"))


class JobScriptExitTest(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch)
        url, self.commits = make_target(self.scratch / "target")
        self.vault_main = self.scratch / "main"
        shutil.copytree(TEMPLATE, self.vault_main)
        add_test_target(self.vault_main, url)
        _, self.vault_data = make_vault_data(self.scratch)
        self.fake = self.scratch / "bin"
        self.fake.mkdir()
        (self.fake / "uv").write_text(STAND_IN)
        (self.fake / "uv").chmod(0o755)

    def prepared(self, job: str) -> tuple[Path, dict[str, str]]:
        """prepare.sh for one task of the job; the WORK and the variables the job's script runs with after it."""
        task = f"{TASK}-{job}"
        variables = {
            "start": {"REPO": TEST_REPO, "BASE": self.commits["base"], "TICKET": TICKET, "REQUESTED_BY": "made-up-person"},
            "seal": {"ANSWERS": json.dumps(ANSWERS)},
            "judge": {"HEAD": self.commits["bad"], "AGENT": "made-up-agent", "MODEL": "made-up-model"},
        }[job] | {"TASK": task, "REPLIES_FIXTURE": "bank.json"}
        if job != "start":
            folder = self.vault_data / "open" / task
            folder.mkdir(parents=True)
            (folder / "request.json").write_text(
                json.dumps({"repo": TEST_REPO, "base": self.commits["base"], "requested_by": "made-up-person"}))
        work = Path(tempfile.mkdtemp(dir=self.scratch))
        output = self.scratch / f"{job}.github-output"
        done = run_script(self.vault_main, self.vault_data, self.scratch, ["prepare.sh", job], work=work,
                          REQUEST="p", GITHUB_OUTPUT=str(output), **variables)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(output.read_text(), "ready=true\n")
        return work, variables

    def run_job(self, job: str, work: Path, variables: dict[str, str], request: str, result: str,
                status: int) -> subprocess.CompletedProcess:
        return run_script(self.vault_main, self.vault_data, self.scratch, [f"{job}.sh"], work=work, REQUEST=request,
                          PATH=f"{self.fake}:{os.environ['PATH']}", STAND_IN_RESULT=result,
                          STAND_IN_STATUS=str(status), **variables)

    def test_a_job_script_exits_0_for_each_outcome_and_1_for_each_state_in_which_the_job_broke_leaving_the_result_as_written(self):
        for job in ("start", "seal", "judge"):
            work, variables = self.prepared(job)
            for number, (case, result, colour) in enumerate(cases_of(job)):
                with self.subTest(job=job, case=case):
                    request = f"c{number}"
                    written = json.dumps({**result, "task": variables["TASK"], "spend_usd": 0})
                    done = self.run_job(job, work, variables, request, written, 0 if result["state"] in EXIT_0 else 1)
                    self.assertEqual(done.returncode, 0 if colour == GREEN else 1, done.stderr)
                    self.assertEqual((self.vault_data / "open" / variables["TASK"] / f"{job}-{request}.json").read_text(),
                                     written)

    def test_a_job_whose_auditor_wrote_no_whole_result_fails_with_its_own_status(self):
        cases = [
            ("a traceback that left RunStarted", "", 1, 1),
            ("a wrong argument that left RunStarted", "", 2, 2),
            ("a result cut off", '{"state": "Passed", "task": "x", "spend_', 1, 1),
            ("a state the vault does not know", '{"state": "Someday", "task": "x"}', 1, 1),
            ("a result that is not an object", '["Passed"]', 0, 1),
            ("an outcome whose auditor was stopped at auditor_stop_seconds", '{"state": "Failed", "task": "x"}', 124, 124),
        ]
        for job in ("start", "seal", "judge"):
            work, variables = self.prepared(job)
            for number, (case, written, status, expected) in enumerate(cases):
                with self.subTest(job=job, case=case):
                    done = self.run_job(job, work, variables, f"b{number}", written, status)
                    self.assertEqual(done.returncode, expected, done.stderr)
                    self.assertIn("did not reach an outcome", done.stderr)


class PrepareReadyTest(unittest.TestCase):
    """prepare.sh tells the workflow whether the job's steps run, and its own exit gives the run's colour."""

    def test_a_wrapper_state_ends_prepare_with_ready_false_and_exit_0_unless_the_job_broke(self):
        scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, scratch)
        url, commits = make_target(scratch / "target")
        vault_main = scratch / "main"
        shutil.copytree(TEMPLATE, vault_main)
        add_test_target(vault_main, url)
        _, vault_data = make_vault_data(scratch)
        start = {"TASK": TASK, "REPO": TEST_REPO, "BASE": commits["base"], "TICKET": TICKET, "REPLIES_FIXTURE": ""}
        cases = [("r1", "RepoNotAllowed", {"REPO": "someone/else"}), ("r2", "BaseNotFound", {"BASE": "0" * 40}),
                 ("r3", "FixtureNotFound", {"REPLIES_FIXTURE": "missing.json"})]
        for request, state, changed in cases:
            with self.subTest(state=state):
                output = scratch / f"{request}.github-output"
                done = run_script(vault_main, vault_data, scratch, ["prepare.sh", "start"], REQUEST=request,
                                  GITHUB_OUTPUT=str(output), **{**start, **changed})
                self.assertEqual(done.returncode, 0 if WRAPPER_COLOURS[state] == GREEN else 1, done.stderr)
                self.assertEqual(output.read_text(), "ready=false\n")
                self.assertEqual(json.loads((vault_data / "open" / TASK / f"start-{request}.json").read_text()),
                                 {"state": state, "task": TASK})


if __name__ == "__main__":
    unittest.main()
