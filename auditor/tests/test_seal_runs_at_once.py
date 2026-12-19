"""The seal's runs of the suite on the base workspace go at the same time only under a runner whose runs share nothing:
the container runner, and the split runner whose judge has namespaces of its own (`JudgeSide.OwnNamespaces`); under a
split runner whose judge shares the host they go one after another, so a suite that uses a fixed path or port there
stays steady (PR #568's review). The checks that run no code are made while the
runs go, and the report is the one the runs give one after another (issue #543, decision 220). job-seal prints each
phase's seconds on standard error and nowhere else.
pytest and docker run for real on a made-up repo where a test says so; nothing here is a result."""

import secrets
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from blamingo_auditor import split_runner, suitechecks
from blamingo_auditor.questions import Decision
from blamingo_auditor.runner import (
    ContainerRunner, Inherits, LocalRunner, RunCause, RunResult, RunState, TestOutcome, runs_apart,
)
from blamingo_auditor.split_runner import (
    JudgeSide, SplitRunner, available_judge_side, docker_transport, local_transport,
)
from blamingo_auditor.suitechecks import CheckState, SuiteChecksState, check_seal, check_suite
from tests import test_jobs
from tests.test_import_paths import BASE_IMAGE, docker_has, write_tree

TICKET = "A new account's balance is 0."
TEST_ID = "tests/test_bank.py::test_new_balance"
FILES = {"tests/test_bank.py": (
    '\n\ndef test_new_balance():\n    """A new account\'s balance is 0.\n\n    Checks the answer on: R1\n'
    '    Guards existing behaviour.\n    """\n    import bank\n    assert bank.balance() == 0\n'
)}
ANSWERS = [Decision("R1", TICKET)]
PASSED = RunResult(RunState.Completed, {TEST_ID: TestOutcome.Passed}, "1 passed in 0.01s", RunCause.Ran)


class TogetherRunner:
    """Gives PASSED to each run, and fails a run that does not meet `together` other runs at once."""

    def __init__(self, together: int) -> None:
        self.barrier = threading.Barrier(together, timeout=10)
        self.calls = 0
        self.lock = threading.Lock()

    def run(self, workspace: Path, test_files, timeout_s: float) -> RunResult:
        with self.lock:
            self.calls += 1
        self.barrier.wait()
        return PASSED


class OneAtATimeRunner:
    """Gives PASSED to each run, and counts how many ran at once at most."""

    def __init__(self) -> None:
        self.running = 0
        self.most = 0
        self.lock = threading.Lock()

    def run(self, workspace: Path, test_files, timeout_s: float) -> RunResult:
        with self.lock:
            self.running += 1
            self.most = max(self.most, self.running)
        threading.Event().wait(0.05)
        with self.lock:
            self.running -= 1
        return PASSED


class WhichRunnersRunApart(unittest.TestCase):
    def test_the_container_runner_and_a_split_runner_whose_judge_has_its_own_namespaces_run_apart(self):
        docker = docker_transport(BASE_IMAGE, "/usr/local/bin/python", ())
        self.assertTrue(runs_apart(ContainerRunner(BASE_IMAGE, "/usr/local/bin/python", "1000:1000", ())))
        self.assertTrue(runs_apart(SplitRunner(docker, judge_side=JudgeSide.OwnNamespaces)))
        self.assertFalse(runs_apart(SplitRunner(docker, judge_side=JudgeSide.SharedHost)))
        self.assertFalse(runs_apart(SplitRunner(local_transport())))
        self.assertFalse(runs_apart(LocalRunner()))
        self.assertFalse(runs_apart(OneAtATimeRunner()))


# Steady one run after another, and not when two runs overlap on this machine with nothing of their own: the split
# runner runs the sealed tests in a judge's pytest here, so a fixed path under /tmp or /dev/shm and a fixed loopback
# port are shared by two runs at once whose judge shares the host (PR #568's review, PR #573's review).
# The names are this test process's own, so that a second run of the auditor's tests on the machine does not meet them.
MARKER_NAME = f"blamingo-seal-runs-at-once-{secrets.token_hex(8)}.marker"
PORT = 20000 + secrets.randbelow(10000)
SHARES_THE_HOST = {"tests/test_bank.py": f'''\
import socket
import time
from pathlib import Path

import bank


def test_a_transfer_returns_the_amount():
    """A transfer returns the amount moved."""
    marker = Path("/tmp/{MARKER_NAME}")
    assert not marker.exists()
    marker.write_text("busy")
    try:
        time.sleep(3)
        assert bank.transfer(5) == 5
    finally:
        marker.unlink()


def test_a_deposit_returns_the_amount():
    """A deposit returns the amount added."""
    marker = Path("/dev/shm/{MARKER_NAME}")
    assert not marker.exists()
    marker.write_text("busy")
    try:
        time.sleep(3)
        assert bank.transfer(7) == 7
    finally:
        marker.unlink()


def test_the_balance_is_kept():
    """The balance stays as it is."""
    listening = socket.socket()
    listening.bind(("127.0.0.1", {PORT}))
    listening.listen(1)
    try:
        time.sleep(3)
        assert bank.balance() == 0
    finally:
        listening.close()
'''}


class CountingSplitRunner(SplitRunner):
    """A split runner that counts how many of its runs went at once at most."""

    def __init__(self, *arguments, **keywords) -> None:
        super().__init__(*arguments, **keywords)
        self.running = 0
        self.most = 0
        self.count_lock = threading.Lock()

    def run(self, workspace: Path, test_files, timeout_s: float) -> RunResult:
        with self.count_lock:
            self.running += 1
            self.most = max(self.most, self.running)
        try:
            return super().run(workspace, test_files, timeout_s)
        finally:
            with self.count_lock:
                self.running -= 1


class SplitRunsAtTheSeal(unittest.TestCase):
    # Having setUpClass makes tools/run_tests.py run this class's tests one after another in one worker: those on the
    # shared host use the suite's fixed paths and port there, so two of them at once would clash with each other.
    @classmethod
    def setUpClass(cls):
        if not docker_has(BASE_IMAGE):
            raise AssertionError(f"These tests need docker and the image {BASE_IMAGE}: docker pull {BASE_IMAGE}")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = write_tree(Path(folder.name) / "base", {
            "bank.py": "def balance():\n    return 0\n\n\ndef transfer(amount):\n    return amount\n",
        })

    def runner(self, side: JudgeSide | None) -> CountingSplitRunner:
        if side is JudgeSide.SharedHost:
            # Only the local transport shares the host: under docker_transport such a run is refused.
            return CountingSplitRunner(local_transport())
        return CountingSplitRunner(docker_transport(BASE_IMAGE, "/usr/local/bin/python", ()),
                                   inherits=Inherits.OnlyPlainVariables, judge_side=side)

    def steady(self, runner: SplitRunner) -> None:
        with mock.patch.object(suitechecks, "available_processors", return_value=2):
            report = check_suite(SHARES_THE_HOST, TICKET, (), self.base, runner, 300.0, runs=2)
        self.assertEqual((report.steady.state, report.steady.faults), (CheckState.Held, ()), report.steady)
        self.assertFalse(Path("/tmp", MARKER_NAME).exists())
        self.assertFalse(Path("/dev/shm", MARKER_NAME).exists())

    @unittest.skipUnless(available_judge_side() is JudgeSide.OwnNamespaces, "this machine cannot give the judge namespaces")
    def test_with_namespaces_of_their_own_the_runs_overlap_and_the_suite_stays_steady_twice_in_a_row(self):
        runner = self.runner(None)
        for _ in range(2):
            self.steady(runner)
        self.assertEqual((runner.most, runner.judge_side), (2, JudgeSide.OwnNamespaces))

    def test_on_the_shared_host_the_runs_go_one_at_a_time_and_the_suite_stays_steady(self):
        runner = self.runner(JudgeSide.SharedHost)
        self.steady(runner)
        self.assertEqual(runner.most, 1)

    def test_runs_whose_namespaces_cannot_be_made_are_not_checked_and_never_share_the_host(self):
        runner = self.runner(JudgeSide.OwnNamespaces)
        with (
            mock.patch.object(split_runner, "NAMESPACES_COMMAND", ("false",)),
            mock.patch.object(suitechecks, "available_processors", return_value=2),
        ):
            report = check_suite(SHARES_THE_HOST, TICKET, (), self.base, runner, 300.0, runs=2)
        self.assertEqual(report.steady.state, CheckState.CouldNotBeChecked, report.steady)
        self.assertIn("never shares the host", report.steady.reason)
        self.assertEqual(runner.most, 2, "both runs were asked for, and neither shared the host")
        self.assertIs(runner.judge_side, JudgeSide.OwnNamespaces)


class RunsAtTheSeal(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        (self.base / "bank.py").write_text("def balance():\n    return 0\n")

    def sealed(self, runner, runs: int, lines: list[str]):
        return check_seal(FILES, TICKET, ANSWERS, [], self.base, runner, 60.0, runs=runs, progress=lines.append)

    def test_runs_that_run_apart_go_at_once_up_to_one_per_processor(self):
        runner = TogetherRunner(3)
        with mock.patch.object(suitechecks, "runs_apart", return_value=True), \
                mock.patch.object(suitechecks, "available_processors", return_value=3):
            report = self.sealed(runner, 3, [])

        self.assertEqual((runner.calls, report.suite.state), (3, SuiteChecksState.AllHeld))

    def test_runs_that_do_not_run_apart_go_one_after_another(self):
        runner = OneAtATimeRunner()
        report = self.sealed(runner, 3, [])

        self.assertEqual((runner.most, report.suite.state), (1, SuiteChecksState.AllHeld))

    def test_never_more_at_once_than_the_processors(self):
        runner = OneAtATimeRunner()
        with mock.patch.object(suitechecks, "runs_apart", return_value=True), \
                mock.patch.object(suitechecks, "available_processors", return_value=1):
            self.sealed(runner, 2, [])

        self.assertEqual(runner.most, 1)

    def test_the_report_at_once_is_the_report_one_after_another_with_real_pytest(self):
        one_after_another = self.sealed(LocalRunner(), 2, [])
        with mock.patch.object(suitechecks, "runs_apart", return_value=True), \
                mock.patch.object(suitechecks, "available_processors", return_value=2):
            at_once = self.sealed(LocalRunner(), 2, [])
            suite_at_once = check_suite(FILES, TICKET, ANSWERS, self.base, LocalRunner(), 60.0, runs=2)

        self.assertEqual(at_once.checks(), one_after_another.checks())
        self.assertEqual(at_once.suite.state, SuiteChecksState.AllHeld)
        self.assertEqual(suite_at_once, one_after_another.suite)

    def test_progress_gives_each_check_and_each_run_in_order_with_seconds_and_no_test_name(self):
        lines: list[str] = []
        self.sealed(OneAtATimeRunner(), 2, lines)

        self.assertEqual(len(lines), 3, lines)
        self.assertRegex(lines[0], r"^checks that run no code: claims \d+\.\d s, names \d+\.\d s, sentences \d+\.\d s, "
                                   r"literals \d+\.\d s, absences \d+\.\d s, calls \d+\.\d s$")
        self.assertRegex(lines[1], r"^run 1 of 2 on the base: Completed, 1 tests, \d+\.\d s$")
        self.assertRegex(lines[2], r"^run 2 of 2 on the base: Completed, 1 tests, \d+\.\d s$")
        self.assertFalse([line for line in lines if "test_new_balance" in line or "bank" in line])


class SealJobPhases(unittest.TestCase):
    setUp = test_jobs.JobsTest.setUp
    write = test_jobs.JobsTest.write
    job = test_jobs.JobsTest.job
    start = test_jobs.JobsTest.start
    seal = test_jobs.JobsTest.seal

    def test_job_seal_prints_its_phases_on_standard_error_and_not_in_its_result(self):
        self.assertEqual(self.start("T-1")[0], 0)
        status, sealed = self.seal("T-1", [{"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}])

        self.assertEqual((status, sealed["state"]), (0, "Sealed"), sealed)
        errors = next(text for text in self.open_texts if text.startswith("seal: "))
        phases = [line.removeprefix("seal: ") for line in errors.splitlines()]
        self.assertRegex(phases[0], r"^writer, attempt First: Done, \d+\.\d s$")
        self.assertTrue(phases[1].startswith("checks that run no code: claims "), phases)
        self.assertRegex(phases[2], r"^run 1 of 2 on the base: Completed, \d+ tests, \d+\.\d s$")
        self.assertRegex(phases[3], r"^run 2 of 2 on the base: Completed, \d+ tests, \d+\.\d s$")
        self.assertRegex(phases[4], r"^checks at the seal, attempt First: AllHeld, \d+\.\d s$")
        self.assertRegex(phases[5], r"^sealed and the record put: \d+\.\d s$")
        self.assertRegex(phases[6], r"^Sealed, \d+\.\d s in all$")
        self.assertEqual(len(phases), 7, phases)
        self.assertFalse([key for key in sealed if "second" in key or "phase" in key])


if __name__ == "__main__":
    unittest.main()
