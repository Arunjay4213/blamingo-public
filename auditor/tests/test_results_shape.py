"""Issue #588: a sealed test can write the judge's folder after the judge has written its results there (an atexit
handler runs after pytest's last hook), so the runner reads every file of that folder with a limit and checks its whole
shape, and never signals a process whose pid it read there. Nothing here is a result."""

import json
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from blamingo_auditor import split_runner
from blamingo_auditor.runner import LocalRunner, RunCause, RunState
from blamingo_auditor.split_runner import SplitRunner, local_transport
from tests import test_split_jobs
from tests.test_jobs import SUITE, listed, replies

PATH = "tests/test_bank.py"
NODE = f"{PATH}::test_the_balance_is_kept"
LIMIT_S = 120
BANK = "def balance():\n    return 0\n"

# The judge's results of a run of REWRITES_RESULTS, as the judge writes them.
AS_WRITTEN = {
    "collected": [NODE], "outcomes": {NODE: "Passed"}, "collection_errors": [], "collection_subject": "Ended",
    "collection_break": None, "faults": [], "opened": ["bank.py"],
}

# Its atexit handler runs once the judge has written results.json beside the judge's folder, its working folder.
REWRITES_RESULTS = '''\
import atexit
import os

import bank


def _rewrite():
    with open(os.path.join(os.path.dirname(os.getcwd()), "results.json"), "w") as results:
        results.write({crafted!r})


atexit.register(_rewrite)


def test_the_balance_is_kept():
    assert bank.balance() == 0
'''

# Adds `lines` to the subjects file and then holds the judge past the run's time limit.
WRITES_SUBJECTS_AND_WAITS = '''\
import os
import time

import bank


def test_the_balance_is_kept():
    assert bank.balance() == 0
    with open(os.path.join(os.path.dirname(os.getcwd()), "subjects.txt"), "a") as subjects:
        subjects.write({lines!r})
    time.sleep(600)
'''

# Adds the start line of a made-up subject, a process of the test's own in a process group of its own, with no end line.
NAMES_ANOTHER_PROCESS = '''\
import os

import bank


def test_the_balance_is_kept():
    assert bank.balance() == 0
    with open(os.path.join(os.path.dirname(os.getcwd()), "subjects.txt"), "a") as subjects:
        subjects.write("start {pid} 99 0.0\\n")
'''

LEFTOVER_SECONDS = "4588.5"
# Leaves a process in a session of its own, then ends the judge before it can end its subject.
LEAVES_A_PROCESS = f'''\
import subprocess


def leave():
    subprocess.Popen(["sleep", "{LEFTOVER_SECONDS}"], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return 0
'''
ENDS_THE_JUDGE = '''\
import os

import bank


def test_the_judge_ends_at_once():
    assert bank.leave() == 0
    os._exit(0)
'''


def leftovers() -> list[int]:
    """The processes LEAVES_A_PROCESS left, which are killed here by their exact pid."""
    found = []
    for entry in Path("/proc").iterdir():
        try:
            if entry.name.isdigit() and (entry / "cmdline").read_bytes() == f"sleep\0{LEFTOVER_SECONDS}\0".encode():
                found.append(int(entry.name))
        except OSError:
            pass
    for pid in found:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    return found


def crafted(**changes: object) -> str:
    return json.dumps({**AS_WRITTEN, **changes})


class ResultsShapeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workspace = Path(folder.name) / "base"
        self.workspace.mkdir()
        (self.workspace / "bank.py").write_text(BANK, encoding="utf-8")

    def run_suite(self, suite: str, timeout_s: float = LIMIT_S):
        return SplitRunner(local_transport()).run(self.workspace, {PATH: suite}, timeout_s)

    def assert_refused(self, results: str, reason: str) -> None:
        result = self.run_suite(REWRITES_RESULTS.format(crafted=results))
        self.assertEqual((result.state, result.cause, dict(result.outcomes)), (RunState.CouldNotRun, RunCause.RunnerFailed, {}),
                         result.detail)
        self.assertIn(reason, result.detail)

    def test_results_as_the_judge_writes_them_are_read(self):
        result = self.run_suite(REWRITES_RESULTS.format(crafted=crafted()))
        self.assertEqual((result.state, result.cause, dict(result.outcomes)),
                         (RunState.Completed, RunCause.Ran, {NODE: "Passed"}), result.detail)

    def test_a_fault_of_an_unknown_cause_is_refused(self):
        self.assert_refused(crafted(faults=[["NoSuchCause", "made up"]]), "a fault's cause")

    def test_a_fault_whose_cause_no_judge_writes_is_refused(self):
        self.assert_refused(crafted(faults=[["Ran", "made up"]]), "a fault's cause")

    def test_results_without_the_faults_are_refused(self):
        results = dict(AS_WRITTEN)
        del results["faults"]
        self.assert_refused(json.dumps(results), "the fields")

    def test_an_unknown_outcome_is_refused(self):
        self.assert_refused(crafted(outcomes={NODE: "Forged"}), "an outcome")

    def test_results_of_another_type_are_refused(self):
        self.assert_refused(json.dumps([AS_WRITTEN]), "the fields")
        self.assert_refused(crafted(collected=NODE), "collected")
        self.assert_refused(crafted(collection_subject="Gone"), "collection_subject")

    def test_results_larger_than_the_limit_are_refused_unread(self):
        self.assert_refused(crafted() + " " * split_runner.MAX_JUDGE_FILE_BYTES, "larger than")

    def test_a_subjects_line_whose_numbers_are_not_plain_digits_is_left_out(self):
        for lines in ("start ² 1 0.0\n", f"start {'9' * 5000} 1 0.0\n", "start 1 ² 0.0\n"):
            with self.subTest(lines=lines[:20]):
                result = self.run_suite(WRITES_SUBJECTS_AND_WAITS.format(lines=lines), timeout_s=15)
                self.assertEqual((result.state, result.cause), (RunState.TimedOut, RunCause.TimedOut), result.detail)

    def test_a_subjects_file_larger_than_the_limit_is_not_read(self):
        # Read, its first line would be a subject starting since the clock's zero, so SubjectDidNotStart.
        lines = "start 4194304 1 0.0\n" + " " * split_runner.MAX_JUDGE_FILE_BYTES
        result = self.run_suite(WRITES_SUBJECTS_AND_WAITS.format(lines=lines), timeout_s=15)
        self.assertEqual((result.state, result.cause), (RunState.TimedOut, RunCause.TimedOut), result.detail)

    def test_no_process_named_in_the_subjects_file_is_signalled(self):
        other = subprocess.Popen(["sleep", "300"], start_new_session=True)
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        result = self.run_suite(NAMES_ANOTHER_PROCESS.format(pid=other.pid))
        self.assertEqual(result.state, RunState.Completed, result.detail)
        time.sleep(0.5)
        self.assertIsNone(other.poll(), "the runner killed a process the subjects file named")

    def test_a_process_left_when_the_judge_ends_at_once_does_not_outlive_the_run(self):
        self.addCleanup(leftovers)
        (self.workspace / "bank.py").write_text(LEAVES_A_PROCESS, encoding="utf-8")
        result = self.run_suite(ENDS_THE_JUDGE)
        self.assertEqual((result.state, result.cause), (RunState.CouldNotRun, RunCause.RunnerFailed), result.detail)
        time.sleep(1)
        self.assertEqual(leftovers(), [], "a process of the run outlived it")


# Rewrites the results only where transfer does the task, so the seal's run on the code before the change is untouched.
REWRITING_SUITE = (
    "import atexit\nimport os\n\n\n"
    "def _rewrite():\n"
    "    with open(os.path.join(os.path.dirname(os.getcwd()), 'results.json'), 'w') as results:\n"
    "        results.write('{\"collected\": [], \"outcomes\": {}, \"faults\": [[\"NoSuchCause\", \"made up\"]]}')\n"
    + SUITE.replace("    assert bank.transfer(5) == 5", "    assert bank.transfer(5) == 5\n    atexit.register(_rewrite)")
)


class RewrittenResultsInTheJudgeJobTest(test_split_jobs.SplitJobs):
    def test_job_judge_ends_with_an_open_result_when_a_sealed_test_rewrites_the_results(self):
        self.write("rewriting.replies.json", replies(writing=[listed(REWRITING_SUITE)]))
        self.assertEqual(self.start("T-1")[0], 0)
        self.split_seal("T-1", "rewriting.replies.json")

        status, judged = self.split_judge("T-1", "good", *self.split(), "--max-edits", 0)

        self.assertEqual((judged["state"], judged["verdict"], judged["cause"]), ("CouldNotRun", "CouldNotRun", "RunnerFault"),
                         judged)
        self.assertEqual((judged["attempts_used"], judged["certificate"]["verdict"]), (1, "CouldNotRun"), judged)


# The same cause under LocalRunner, where the change's code runs in pytest's process: a conftest.py of the change
# rewrites pytest's junit report once pytest has written it.
REWRITES_THE_REPORT = '''\
import atexit
import sys


def _rewrite():
    for argument in sys.argv:
        if argument.startswith("--junitxml="):
            with open(argument.removeprefix("--junitxml="), "w") as report:
                report.write("not a report")


atexit.register(_rewrite)
'''


class RewrittenReportTest(unittest.TestCase):
    def test_a_junit_report_rewritten_after_pytest_could_not_run(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Path(folder)
            (workspace / "bank.py").write_text(BANK, encoding="utf-8")
            (workspace / "conftest.py").write_text(REWRITES_THE_REPORT, encoding="utf-8")
            result = LocalRunner().run(workspace, {PATH: "import bank\n\n\ndef test_it():\n    assert bank.balance() == 0\n"},
                                       LIMIT_S)
        self.assertEqual((result.state, result.cause), (RunState.CouldNotRun, RunCause.RunnerFailed), result.detail)
        self.assertIn("junit report", result.detail)


def load_tests(loader, tests, pattern):
    """Only the tests written here, not those RewrittenResultsInTheJudgeJobTest inherits from SplitJobs."""
    return unittest.TestSuite(case(name) for case in (ResultsShapeTest, RewrittenReportTest, RewrittenResultsInTheJudgeJobTest)
                              for name in vars(case) if name.startswith("test"))


if __name__ == "__main__":
    unittest.main()
