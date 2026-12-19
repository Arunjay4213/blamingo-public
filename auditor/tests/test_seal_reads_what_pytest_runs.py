"""The seal's reader of a suite's tests and pytest agree on which tests exist, or the suite is refused (review A10, A12
and A24). Made-up repos in temporary folders; nothing here is a result."""

import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.questions import Decision
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.split_runner import SplitRunner, local_transport
from blamingo_auditor.suitechecks import SuiteChecksState, SuiteFaultKind, check_checks_something, check_seal
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import VerdictState, decide

PATH = "auditor_tests/test_bank.py"
LIMIT_S = 120
BASE = "def balance(account):\n    return account['balance']\n"
CORRECT = BASE + (
    "\n\ndef transfer(source, target, amount):\n"
    "    if amount <= 0:\n        raise ValueError('amount must be positive')\n"
    "    source['balance'] -= amount\n    target['balance'] += amount\n"
)
TICKET = "Add `transfer(source, target, amount)` to bank.py. It moves amount from source to target."
ANSWERS = [Decision("negative amount", "A transfer of a negative amount raises ValueError.")]

GUARD = '''\
import sys

import pytest

import bank


def test_balance_reads_the_account():
    """The balance of an account is the amount it holds.

    Checks the answer on: negative amount
    Guards existing behaviour.
    """
    assert bank.balance({"balance": 5}) == 5


'''
NEW_TEST = '''\
def test_transfer_moves_the_amount({self}):
    """A transfer moves the amount from the source to the target.

    Checks the answer on: negative amount
    """
    source, target = {{"balance": 10}}, {{"balance": 0}}
    bank.transfer(source, target, 4)
    assert (source["balance"], target["balance"]) == (6, 4)
'''


def indented(text: str) -> str:
    return "".join(f"    {line}" if line.strip() else line for line in text.splitlines(keepends=True))


def in_class(header: str, extra: str = "") -> str:
    return GUARD + header + "\n" + extra + indented(NEW_TEST.format(self="self"))


SUITES = {
    "a class pytest collects": (in_class("class TestTransfer:"), []),
    "a class not named Test": (
        in_class("class TransferChecks:"),
        [(SuiteFaultKind.NotCollected, f"{PATH}::TransferChecks::test_transfer_moves_the_amount")],
    ),
    "a Test class with __init__": (
        in_class("class TestTransfer:", "    def __init__(self):\n        self.ready = True\n\n"),
        [(SuiteFaultKind.NotCollected, f"{PATH}::TestTransfer::test_transfer_moves_the_amount")],
    ),
    "a Test class with __test__ = False": (
        in_class("class TestTransfer:", "    __test__ = False\n\n"),
        [(SuiteFaultKind.NotCollected, f"{PATH}::TestTransfer::test_transfer_moves_the_amount")],
    ),
    "a test under if": (
        GUARD + "if sys.version_info >= (3, 8):\n" + indented(NEW_TEST.format(self="")),
        [(SuiteFaultKind.UnreadTest, f"{PATH}::test_transfer_moves_the_amount")],
    ),
    "a test a Test class inherits": (
        in_class("class TestTransfer:") + "\n\nclass TestTransferAgain(TestTransfer):\n    pass\n",
        [(SuiteFaultKind.UnreadTest, f"{PATH}::TestTransferAgain::test_transfer_moves_the_amount")],
    ),
}


class SealReadsWhatPytestRunsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base, self.changed = Path(folder.name, "base"), Path(folder.name, "changed")
        for where, source in ((self.base, BASE), (self.changed, CORRECT)):
            where.mkdir()
            (where / "bank.py").write_text(source, encoding="utf-8")

    def faults(self, source: str, runner) -> list:
        result = check_checks_something({PATH: source}, self.base, runner, LIMIT_S)
        return sorted((fault.kind, fault.subject) for fault in result.faults)

    def test_a_test_pytest_and_the_reader_see_differently_is_a_fault_at_the_seal(self):
        for label, (source, expected) in SUITES.items():
            with self.subTest(label):
                self.assertEqual(self.faults(source, LocalRunner()), expected)

    def test_the_split_runner_gives_the_same_faults(self):
        for label in ("a class pytest collects", "a class not named Test", "a test under if"):
            source, expected = SUITES[label]
            with self.subTest(label):
                self.assertEqual(self.faults(source, SplitRunner(local_transport())), expected)

    def test_a_suite_the_seal_accepts_passes_a_correct_change(self):
        for label, (source, expected) in SUITES.items():
            with self.subTest(label):
                files = {PATH: source}
                report = check_seal(files, TICKET, ANSWERS, (), self.base, LocalRunner(), LIMIT_S, runs=2)
                if expected:
                    self.assertEqual(report.state, SuiteChecksState.FaultsFound)
                    continue
                self.assertEqual(report.state, SuiteChecksState.AllHeld, report.checks())
                suite = SealedSuite("T-1", files, "blamingo-canary-" + "0" * 32)
                self.assertEqual(decide(suite, self.changed, LocalRunner(), LIMIT_S).state, VerdictState.Passed)


if __name__ == "__main__":
    unittest.main()
