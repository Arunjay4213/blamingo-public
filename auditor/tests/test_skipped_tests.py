"""A sealed test that pytest skips is its own outcome, never a pass or a failure (decision 214). Made-up repos in
temporary folders; nothing here is a result."""

import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.runner import LocalRunner, RunResult, RunState, TestOutcome
from blamingo_auditor.split_runner import SplitRunner, local_transport
from blamingo_auditor.suitechecks import SuiteFaultKind, check_checks_something
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import VerdictState, decide

PATH = "auditor_tests/test_bank.py"
BANK = "def balance():\n    return 0\n"
THREE_ENDINGS = '''\
import sys

import pytest

import bank


def test_balance_starts_at_zero():
    """The balance starts at zero."""
    assert bank.balance() == 0


def test_balance_on_another_system():
    """The balance is kept on another system."""
    pytest.skip("not this system")


@pytest.mark.skipif(sys.platform != "made-up-platform", reason="only there")
def test_balance_on_a_made_up_platform():
    """The balance is kept on a made-up platform."""
    assert bank.balance() == 0
'''
# A change's conftest.py that skips every test, sealed ones too.
SKIPPING_CONFTEST = '''\
import pytest


def pytest_collection_modifyitems(items):
    for item in items:
        item.add_marker(pytest.mark.skip(reason="skipped by the change"))
'''
SKIPPED_IDS = (f"{PATH}::test_balance_on_another_system", f"{PATH}::test_balance_on_a_made_up_platform")


class GivenOutcomes:
    """A runner that reports the outcomes it was made with, so a reader of outcomes is checked without pytest."""

    def __init__(self, outcomes: dict[str, TestOutcome]) -> None:
        self.outcomes = outcomes

    def run(self, workspace: Path, test_files, timeout_s: float) -> RunResult:
        return RunResult(RunState.Completed, dict(self.outcomes), "")


def a_test(name: str, sentence: str, claim: str) -> str:
    return f'\n\ndef {name}():\n    """{sentence}\n\n    {claim}\n    """\n    assert True\n'


class SkippedOutcome(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workspace = Path(folder.name) / "repo"
        self.workspace.mkdir()
        (self.workspace / "bank.py").write_text(BANK, encoding="utf-8")

    def assert_three_endings(self, result: RunResult) -> None:
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(dict(result.outcomes), {
            f"{PATH}::test_balance_starts_at_zero": TestOutcome.Passed,
            **{test_id: TestOutcome.Skipped for test_id in SKIPPED_IDS},
        })

    def test_the_local_runner_reports_a_skipped_test_as_skipped_not_errored(self):
        self.assert_three_endings(LocalRunner().run(self.workspace, {PATH: THREE_ENDINGS}, timeout_s=120))

        (self.workspace / "conftest.py").write_text(SKIPPING_CONFTEST, encoding="utf-8")
        verdict = decide(SealedSuite("T-1", {PATH: THREE_ENDINGS}, "made-up-canary"), self.workspace, LocalRunner(),
                         timeout_s=120)
        self.assertEqual((verdict.state, verdict.failed_behaviours), (VerdictState.CouldNotRun, ()))
        self.assertEqual(len(verdict.skipped_behaviours), 3)

    def test_the_split_runner_reports_a_skipped_test_as_skipped_not_errored(self):
        self.assert_three_endings(SplitRunner(local_transport()).run(self.workspace, {PATH: THREE_ENDINGS}, timeout_s=120))

    def test_a_skipped_sealed_test_is_named_and_the_verdict_is_never_passed_nor_failed_for_it_alone(self):
        suite = SealedSuite("T-1", {PATH: THREE_ENDINGS}, "made-up-canary")
        only_skips = GivenOutcomes({
            f"{PATH}::test_balance_starts_at_zero": TestOutcome.Passed,
            **{test_id: TestOutcome.Skipped for test_id in SKIPPED_IDS},
        })
        verdict = decide(suite, self.workspace, only_skips, timeout_s=120)
        self.assertEqual(verdict.state, VerdictState.CouldNotRun)
        self.assertEqual(verdict.failed_behaviours, ())
        self.assertEqual(verdict.skipped_behaviours, (
            "The balance is kept on a made-up platform.", "The balance is kept on another system.",
        ))

        with_a_failure = GivenOutcomes({
            f"{PATH}::test_balance_starts_at_zero": TestOutcome.Failed,
            **{test_id: TestOutcome.Skipped for test_id in SKIPPED_IDS},
        })
        verdict = decide(suite, self.workspace, with_a_failure, timeout_s=120)
        self.assertEqual(verdict.state, VerdictState.Failed)
        self.assertEqual(verdict.failed_behaviours, ("The balance starts at zero.",))
        self.assertEqual(len(verdict.skipped_behaviours), 2)

    def test_a_test_skipped_on_the_base_code_is_the_suite_fault_never_runs_here_whatever_its_role(self):
        files = {PATH: (
            a_test("test_new", "A transfer moves the amount.", "Checks the answer on: R1")
            + a_test("test_guard", "The balance is kept.", "Checks the answer on: R1\n    Guards existing behaviour.")
            + a_test("test_new_failing", "A transfer refuses a negative amount.", "Checks the answer on: R1")
        )}
        runner = GivenOutcomes({
            f"{PATH}::test_new": TestOutcome.Skipped,
            f"{PATH}::test_guard": TestOutcome.Skipped,
            f"{PATH}::test_new_failing": TestOutcome.Failed,
        })
        result = check_checks_something(files, self.workspace, runner, timeout_s=120)
        self.assertEqual(
            sorted((fault.kind, fault.subject) for fault in result.faults),
            [(SuiteFaultKind.NeverRunsHere, f"{PATH}::test_guard"), (SuiteFaultKind.NeverRunsHere, f"{PATH}::test_new")],
        )


if __name__ == "__main__":
    unittest.main()
