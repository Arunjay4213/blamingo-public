"""The checks at the seal, on tiny made-up repos in a temporary folder, with pytest run for real where a run is needed.

No model is called. Nothing here is a result.
"""

import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.questions import Decision
from blamingo_auditor.runner import LocalRunner, RunResult, RunState, TestOutcome
from blamingo_auditor.suitechecks import (
    CheckState,
    ChecksAnAnswer,
    ChecksTheTicket,
    Role,
    SuiteChecksState,
    SuiteFaultKind,
    check_checks_something,
    check_claims,
    check_names,
    check_steady,
    check_suite,
    claim_faults,
    read_claim,
)
from blamingo_auditor.testwriter import Refusal, TestsRefused, write_tests_with_claims
from blamingo_auditor.vault import SealedSuite, tree_sha256
from blamingo_auditor.verdict import VerdictState, decide, feedback

TICKET = (
    "Add transfer(accounts, source, target, amount) to bank.py. It moves the amount from one account to another."
)
ANSWERS = (Decision("same account", "do nothing"), Decision("large amount", "refuse above 1000"))
PATH = "auditor_tests/test_transfer.py"
CANARY = "blamingo-canary-" + "0" * 32
TIMEOUT_S = 120.0

BASE_BANK = """\
def balance(accounts, name):
    return accounts[name]
"""

SENTENCE = "A transfer leaves the sum of the two balances unchanged."

# Two tests of new behaviour that say what they check, which fail before the change, as they should.
CLEAN = f'''\
import bank


def test_transfer_keeps_the_total():
    """{SENTENCE}

    Checks the ticket.
    """
    accounts = {{"a": 100, "b": 20}}
    bank.transfer(accounts, "a", "b", 30)
    assert accounts["a"] + accounts["b"] == 120


def test_a_transfer_to_the_same_account_changes_nothing():
    """A transfer from an account to itself leaves its balance as it was.

    Checks the answer on: same account
    """
    accounts = {{"a": 100}}
    bank.transfer(accounts, "a", "a", 30)
    assert accounts == {{"a": 100}}


def test_a_large_amount_is_refused():
    """A transfer above 1000 is refused and moves nothing.

    Checks the answer on: large amount
    """
    accounts = {{"a": 5000, "b": 0}}
    try:
        bank.transfer(accounts, "a", "b", 2000)
    except ValueError:
        pass
    assert accounts == {{"a": 5000, "b": 0}}
'''


class SuiteChecksTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_a_docstring_says_what_its_test_checks_and_the_agent_is_told_the_behaviour_sentence_only(self):
        claim = read_claim(f"{SENTENCE}\n\nChecks the answer on:  Same   Account ")
        self.assertEqual(claim.behaviour, SENTENCE)
        self.assertEqual(claim.checks, (ChecksAnAnswer("Same   Account"),))
        self.assertEqual(claim.role, Role.NewBehaviour)
        self.assertEqual(claim_faults(f"{PATH}::test_x", claim, ANSWERS), ())

        guard = read_claim("A balance is read\nas it is stored.\n\nChecks the ticket.\nGuards existing behaviour.")
        self.assertEqual(guard.behaviour, "A balance is read as it is stored.")
        self.assertEqual(guard.checks, (ChecksTheTicket(),))
        self.assertEqual(guard.role, Role.Guard)

        self.write("before/bank.py", BASE_BANK)
        suite = SealedSuite("T-1", {PATH: CLEAN}, CANARY)
        verdict = decide(suite, self.root / "before", LocalRunner(), TIMEOUT_S)
        self.assertEqual(verdict.state, VerdictState.Failed)
        told = feedback(verdict, suite)
        self.assertIn(SENTENCE, told.splitlines())
        for claim_text in ("Checks", "same account", "large amount", "Guards"):
            self.assertNotIn(claim_text, told)

    def test_a_test_that_names_nothing_or_an_unknown_topic_and_an_answer_no_test_names_are_faults(self):
        source = '''\
def test_names_the_ticket():
    """A transfer moves the amount.

    Checks the ticket.
    """


def test_names_nothing():
    """A transfer moves the amount."""


def test_names_an_unknown_topic():
    """An overdraft is refused.

    Checks the answer on: overdraft
    """


def test_names_two():
    """A transfer to the same account changes nothing.

    Checks the answer on: same account
    Checks the ticket.
    """


def test_has_a_line_that_is_no_claim():
    """A transfer moves the amount.

    Checks the ticket.
    Checks it quickly.
    """
'''
        result = check_claims({PATH: source}, ANSWERS)
        self.assertEqual(result.state, CheckState.Faults)
        self.assertEqual(
            [(fault.kind, fault.subject, fault.detail) for fault in result.faults],
            [
                (SuiteFaultKind.UnreadableClaim, f"{PATH}::test_has_a_line_that_is_no_claim", "Checks it quickly."),
                (SuiteFaultKind.UnknownTopic, f"{PATH}::test_names_an_unknown_topic", "overdraft"),
                (SuiteFaultKind.NamesNothing, f"{PATH}::test_names_nothing", ""),
                (SuiteFaultKind.NamesMoreThanOne, f"{PATH}::test_names_two", ""),
                (SuiteFaultKind.AnswerNotNamed, "large amount", ""),
            ],
        )
        self.assertEqual(check_claims({PATH: CLEAN}, ANSWERS).state, CheckState.Held)

    def test_a_test_may_use_only_names_of_the_repo_that_exist_before_the_change_or_that_the_ticket_names(self):
        self.write("before/bank.py", BASE_BANK + "\nRATE = 2\n")
        self.write("before/shop/__init__.py", "")
        self.write("before/shop/cart.py", "def total(items):\n    return sum(items)\n")
        source = '''\
import importlib
import json

import pytest

import bank
import ledger
from bank import balance, history, transfer
from shop import cart


def test_uses_names():
    """A transfer moves the amount.

    Checks the ticket.
    """
    bank.audit()
    assert getattr(bank, "RATE") == 2
    name = "RATE"
    getattr(bank, name)
    json.dumps(cart.total([1]))
    pytest.approx(balance({"a": 1}, "a"))
    transfer({"a": 1, "b": 0}, "a", "b", 1)
'''
        result = check_names({PATH: source}, TICKET, ANSWERS, self.root / "before")
        self.assertEqual(result.state, CheckState.Faults)
        self.assertEqual({fault.subject for fault in result.faults}, {PATH})
        self.assertEqual(
            {(fault.kind, fault.detail) for fault in result.faults},
            {
                (SuiteFaultKind.UnknownModule, "ledger"),
                (SuiteFaultKind.UnknownName, "bank.history"),
                (SuiteFaultKind.UnknownName, "bank.audit"),
                (SuiteFaultKind.CannotFollow, "import importlib"),
                (SuiteFaultKind.CannotFollow, "getattr(bank, name)"),
            },
        )
        self.assertEqual(check_names({PATH: CLEAN}, TICKET, ANSWERS, self.root / "before").state, CheckState.Held)

    def test_a_test_of_new_behaviour_that_passes_before_the_change_and_a_guard_that_fails_are_faults(self):
        before = self.write("before/bank.py", BASE_BANK).parent
        source = '''\
import bank


def test_new_and_failing_before():
    """A transfer moves the amount.

    Checks the ticket.
    """
    accounts = {"a": 10, "b": 0}
    bank.transfer(accounts, "a", "b", 5)
    assert accounts == {"a": 5, "b": 0 + 5}


def test_new_and_passing_before():
    """A balance is read as it is stored.

    Checks the answer on: same account
    """
    assert bank.balance({"a": 10}, "a") == 10


def test_guard_that_passes():
    """A balance is read as it is stored.

    Checks the ticket.
    Guards existing behaviour.
    """
    assert bank.balance({"a": 10}, "a") == 10


def test_guard_that_fails():
    """A balance is read with interest.

    Checks the answer on: large amount
    Guards existing behaviour.
    """
    assert bank.balance({"a": 10}, "a") == 11
'''
        hash_before = tree_sha256(before)
        result = check_checks_something({PATH: source}, before, LocalRunner(), TIMEOUT_S)
        self.assertEqual(result.state, CheckState.Faults, result.reason)
        self.assertEqual(
            {(fault.kind, fault.subject) for fault in result.faults},
            {
                (SuiteFaultKind.PassesBeforeChange, f"{PATH}::test_new_and_passing_before"),
                (SuiteFaultKind.GuardDoesNotPass, f"{PATH}::test_guard_that_fails"),
            },
        )
        self.assertEqual(tree_sha256(before), hash_before)

    def test_a_run_that_could_not_run_is_never_taken_for_a_check_that_held(self):
        broken = self.write("before/bank.py", "def balance(accounts, name:\n").parent
        report = check_suite({PATH: CLEAN}, TICKET, ANSWERS, broken, LocalRunner(), TIMEOUT_S, runs=2)
        self.assertEqual(report.claims.state, CheckState.Held)
        self.assertEqual(report.checks_something.state, CheckState.CouldNotBeChecked)
        self.assertEqual(report.steady.state, CheckState.CouldNotBeChecked)
        self.assertTrue(report.checks_something.reason)
        self.assertTrue(report.steady.reason)
        self.assertEqual(report.state, SuiteChecksState.CouldNotBeChecked)

    def test_a_test_whose_outcome_changes_between_runs_is_unsteady_and_names_the_outcomes_seen(self):
        steady_id, unsteady_id = f"{PATH}::test_transfer_keeps_the_total", f"{PATH}::test_a_large_amount_is_refused"

        class AlternatingRunner:
            def __init__(self, could_not_run_on: int = 0):
                self.calls = 0
                self.could_not_run_on = could_not_run_on

            def run(self, workspace, test_files, timeout_s):
                self.calls += 1
                if self.calls == self.could_not_run_on:
                    return RunResult(RunState.CouldNotRun, {}, "made-up collection error")
                flips = TestOutcome.Passed if self.calls % 2 else TestOutcome.Failed
                return RunResult(RunState.Completed, {steady_id: TestOutcome.Failed, unsteady_id: flips}, "")

        before = self.write("before/bank.py", BASE_BANK).parent
        runner = AlternatingRunner()
        result = check_steady({PATH: CLEAN}, before, runner, TIMEOUT_S, runs=4)
        self.assertEqual(runner.calls, 4)
        self.assertEqual(result.state, CheckState.Faults)
        self.assertEqual(
            [(fault.kind, fault.subject, fault.detail) for fault in result.faults],
            [(SuiteFaultKind.Unsteady, unsteady_id, "Failed, Passed")],
        )

        stopped = check_steady({PATH: CLEAN}, before, AlternatingRunner(could_not_run_on=2), TIMEOUT_S, runs=3)
        self.assertEqual(stopped.state, CheckState.CouldNotBeChecked)
        self.assertEqual(stopped.faults, ())

    def test_the_writer_states_the_form_and_refuses_tests_that_do_not_say_what_they_check(self):
        prompts = []

        def ask(reply: str):
            def answer(prompt: str) -> str:
                prompts.append(prompt)
                return json.dumps({"files": {PATH: reply}})
            return answer

        written = write_tests_with_claims(TICKET, ANSWERS, "", ask(CLEAN))
        self.assertEqual(written.behaviours[f"{PATH}::test_transfer_keeps_the_total"], SENTENCE)
        for line in ("Checks the ticket.", "Checks the answer on:", "Guards existing behaviour."):
            self.assertIn(line, prompts[0])

        unnamed = CLEAN.replace("\n\n    Checks the answer on: large amount\n    ", "")
        with self.assertRaises(TestsRefused) as refused:
            write_tests_with_claims(TICKET, ANSWERS, "", ask(unnamed))
        self.assertEqual(refused.exception.reason, Refusal.FaultFound)
        self.assertEqual(
            {(fault.kind, fault.subject) for fault in refused.exception.claim_faults},
            {
                (SuiteFaultKind.NamesNothing, f"{PATH}::test_a_large_amount_is_refused"),
                (SuiteFaultKind.AnswerNotNamed, "large amount"),
            },
        )


if __name__ == "__main__":
    unittest.main()
