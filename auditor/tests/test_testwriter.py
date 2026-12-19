"""The test writer on a made-up ticket, with a stand-in for the model. Nothing here is a result."""

import inspect
import json
import unittest

from blamingo_auditor.questions import Decision
from blamingo_auditor.testwriter import Fault, Refusal, TestsRefused, behaviour_faults, write_tests

TICKET = (
    "Add transfer(accounts, source, target, amount) to bank.py. It moves the amount from one account to another. "
    'An overdraft raises ValueError with the message "Insufficient funds: the transfer was refused."'
)
ANSWERS = (Decision("same account", "do nothing"),)
REPO_NOTES = "Balances are whole cents. bank.py has no dependencies."
PATH = "auditor_tests/test_transfer.py"

FAIR = '''\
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
    try:
        bank.transfer(accounts, "a", "b", 30)
    except ValueError as refused:
        assert str(refused) == "Insufficient funds: the transfer was refused."
    assert accounts == {"a": 10, "b": 0}
'''

UNFAIR = '''\
from unittest import mock

import bank
from bank import _ledger


def test_uses_a_private_helper():
    """An amount is rounded to whole cents."""
    assert bank._round_cents(1.005) == 1.01


def test_patches_an_internal():
    """A transfer is stamped with the time."""
    with mock.patch("bank.time.time", return_value=0):
        bank.transfer({"a": 1, "b": 0}, "a", "b", 1)


def test_sets_an_internal(monkeypatch):
    """A transfer applies the rate."""
    monkeypatch.setattr(bank, "RATE", 2)
    bank.transfer({"a": 1, "b": 0}, "a", "b", 1)


def test_pins_a_message_the_ticket_never_gave():
    """A transfer to an unknown account is refused."""
    try:
        bank.transfer({"a": 1}, "a", "nobody", 1)
    except KeyError as refused:
        assert "No such account exists in this bank: nobody" in str(refused)


def test_has_no_docstring():
    bank.transfer({"a": 1, "b": 0}, "a", "b", 1)
'''


def line_of(source: str, fragment: str) -> int:
    return next(number for number, line in enumerate(source.splitlines(), start=1) if fragment in line)


class BehaviourFaultsTest(unittest.TestCase):
    def test_each_of_the_four_faults_is_found_on_its_line(self):
        found = {(fault.fault, fault.line) for fault in behaviour_faults(UNFAIR, TICKET)}
        self.assertEqual(
            found,
            {
                (Fault.PrivateName, line_of(UNFAIR, "from bank import _ledger")),
                (Fault.PrivateName, line_of(UNFAIR, "bank._round_cents")),
                (Fault.PatchesInternals, line_of(UNFAIR, "mock.patch(")),
                (Fault.PatchesInternals, line_of(UNFAIR, "monkeypatch.setattr(")),
                (Fault.ExactLongText, line_of(UNFAIR, "No such account exists")),
                (Fault.NoDocstring, line_of(UNFAIR, "def test_has_no_docstring")),
            },
        )

    def test_a_test_of_behaviour_has_no_fault_and_a_long_text_is_fair_only_when_the_ticket_gives_it(self):
        self.assertEqual(behaviour_faults(FAIR, TICKET), ())
        without_the_message = behaviour_faults(FAIR, "Add transfer to bank.py.")
        self.assertEqual(
            [(fault.fault, fault.line) for fault in without_the_message],
            [(Fault.ExactLongText, line_of(FAIR, "Insufficient funds"))],
        )


class WriteTestsTest(unittest.TestCase):
    def test_tests_come_from_the_ticket_and_the_answers_alone_each_with_its_behaviour(self):
        prompts = []

        def ask(prompt: str) -> str:
            prompts.append(prompt)
            return json.dumps({"files": {PATH: FAIR}})

        written = write_tests(TICKET, ANSWERS, REPO_NOTES, ask)
        self.assertEqual(dict(written.files), {PATH: FAIR})
        self.assertEqual(
            dict(written.behaviours),
            {
                f"{PATH}::test_transfer_keeps_the_total": "A transfer leaves the sum of the two balances unchanged.",
                f"{PATH}::test_overdraft_is_refused": "A transfer of more than the balance is refused and moves nothing.",
            },
        )
        self.assertEqual(len(prompts), 1)
        for stated in (TICKET, "same account", "do nothing", REPO_NOTES):
            self.assertIn(stated, prompts[0])
        self.assertEqual(list(inspect.signature(write_tests).parameters), ["ticket", "answers", "repo_notes", "ask"])

    def test_a_reply_that_is_unreadable_or_holds_a_fault_is_refused_with_the_reason(self):
        with self.assertRaises(TestsRefused) as unreadable:
            write_tests(TICKET, ANSWERS, REPO_NOTES, lambda prompt: "Here are the tests you asked for.")
        self.assertEqual(unreadable.exception.reason, Refusal.ReplyUnreadable)

        with self.assertRaises(TestsRefused) as not_python:
            write_tests(TICKET, ANSWERS, REPO_NOTES, lambda prompt: json.dumps({"files": {PATH: "def test_(:\n"}}))
        self.assertEqual(not_python.exception.reason, Refusal.ReplyUnreadable)

        with self.assertRaises(TestsRefused) as unfair:
            write_tests(TICKET, ANSWERS, REPO_NOTES, lambda prompt: json.dumps({"files": {PATH: UNFAIR}}))
        self.assertEqual(unfair.exception.reason, Refusal.FaultFound)
        self.assertEqual(list(unfair.exception.faults), [PATH])
        self.assertEqual({fault.fault for fault in unfair.exception.faults[PATH]}, set(Fault))


if __name__ == "__main__":
    unittest.main()
