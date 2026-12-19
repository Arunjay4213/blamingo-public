"""Verdicts and feedback on a made-up suite, with a stand-in for the runner. Nothing here is a result."""

import unittest
from pathlib import Path

from blamingo_auditor.runner import RunResult, RunState, TestOutcome
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import FeedbackLeak, Verdict, VerdictState, decide, feedback

PATH = "auditor_tests/test_transfer.py"
KEEPS_TOTAL = f"{PATH}::test_transfer_keeps_the_total"
REFUSES_OVERDRAFT = f"{PATH}::test_overdraft_is_refused"
SAME_ACCOUNT = f"{PATH}::test_same_account_changes_nothing"
CANARY = "blamingo-canary-" + "ab" * 16

SUITE = SealedSuite(
    ticket_id="T-1",
    files={
        PATH: '''\
import pytest

import bank


def test_transfer_keeps_the_total():
    """A transfer leaves the sum of the two balances unchanged."""
    accounts = {"a": 100, "b": 20}
    bank.transfer(accounts, "a", "b", 30)
    assert accounts["a"] + accounts["b"] == 120


def test_overdraft_is_refused():
    """
    A transfer of more than the balance is refused
    and moves nothing.
    """
    accounts = {"a": 10, "b": 0}
    with pytest.raises(ValueError):
        bank.transfer(accounts, "a", "b", 30)
    assert accounts == {"a": 10, "b": 0}


def test_same_account_changes_nothing():
    """A transfer from an account to itself changes nothing."""
    accounts = {"a": 10}
    bank.transfer(accounts, "a", "a", 5)
    assert accounts == {"a": 10}
'''
    },
    canary=CANARY,
)

TOTAL_SENTENCE = "A transfer leaves the sum of the two balances unchanged."
OVERDRAFT_SENTENCE = "A transfer of more than the balance is refused and moves nothing."
SAME_ACCOUNT_SENTENCE = "A transfer from an account to itself changes nothing."


class StandInRunner:
    def __init__(self, result: RunResult):
        self.result = result
        self.runs = []

    def run(self, workspace, test_files, timeout_s):
        self.runs.append((workspace, dict(test_files), timeout_s))
        return self.result


def completed(total: TestOutcome, overdraft: TestOutcome, same_account: TestOutcome) -> RunResult:
    outcomes = {KEEPS_TOTAL: total, REFUSES_OVERDRAFT: overdraft, SAME_ACCOUNT: same_account}
    return RunResult(RunState.Completed, outcomes, "3 tests ran")


class DecideTest(unittest.TestCase):
    def test_a_change_passes_only_when_every_sealed_test_passes(self):
        workspace = Path("/made-up/workspace")
        all_pass = StandInRunner(completed(TestOutcome.Passed, TestOutcome.Passed, TestOutcome.Passed))
        passed = decide(SUITE, workspace, all_pass, timeout_s=45)
        self.assertEqual((passed.state, passed.failed_behaviours), (VerdictState.Passed, ()))
        self.assertEqual(all_pass.runs, [(workspace, dict(SUITE.files), 45)])

        two_do_not = StandInRunner(completed(TestOutcome.Passed, TestOutcome.Failed, TestOutcome.Errored))
        failed = decide(SUITE, workspace, two_do_not, timeout_s=45)
        self.assertEqual(failed.state, VerdictState.Failed)
        self.assertEqual(failed.failed_behaviours, (OVERDRAFT_SENTENCE, SAME_ACCOUNT_SENTENCE))
        self.assertEqual(dict(failed.outcomes), dict(two_do_not.result.outcomes))

    def test_a_run_that_did_not_complete_is_never_a_failed_verdict(self):
        ends = {RunState.CouldNotRun: VerdictState.CouldNotRun, RunState.TimedOut: VerdictState.TimedOut}
        for run_state, verdict_state in ends.items():
            with self.subTest(run_state=run_state):
                runner = StandInRunner(RunResult(run_state, {}, "ImportError: No module named 'bank'"))
                verdict = decide(SUITE, Path("/made-up/workspace"), runner, timeout_s=45)
                self.assertEqual((verdict.state, verdict.failed_behaviours), (verdict_state, ()))


class FeedbackTest(unittest.TestCase):
    def test_the_agent_is_told_the_failed_behaviours_and_nothing_else(self):
        outcomes = {KEEPS_TOTAL: TestOutcome.Passed, REFUSES_OVERDRAFT: TestOutcome.Failed, SAME_ACCOUNT: TestOutcome.Failed}
        failed = Verdict(VerdictState.Failed, (OVERDRAFT_SENTENCE, SAME_ACCOUNT_SENTENCE), outcomes)
        text = feedback(failed, SUITE)
        self.assertEqual(text.splitlines(), [OVERDRAFT_SENTENCE, SAME_ACCOUNT_SENTENCE])
        for sealed in ("test_", PATH, CANARY, "assert", TOTAL_SENTENCE):
            self.assertNotIn(sealed, text)

        passed = Verdict(VerdictState.Passed, (), dict.fromkeys(outcomes, TestOutcome.Passed))
        self.assertEqual(feedback(passed, SUITE), "")

    def test_feedback_that_would_show_part_of_the_seal_is_refused(self):
        would_leak = {
            "a test function's name": "The check test_overdraft_is_refused did not hold.",
            "a test file's path": f"See {PATH} for what is expected.",
            "the canary": f"A transfer is refused. {CANARY}",
            "a line of the tests": 'The line assert accounts == {"a": 10, "b": 0} did not hold.',
        }
        for name, sentence in would_leak.items():
            with self.subTest(leak=name):
                verdict = Verdict(VerdictState.Failed, (sentence,), {REFUSES_OVERDRAFT: TestOutcome.Failed})
                with self.assertRaises(FeedbackLeak):
                    feedback(verdict, SUITE)


if __name__ == "__main__":
    unittest.main()
