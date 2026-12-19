"""An exception class of the change that derives from another of the change's own (review A4): under the split runner a
sealed test that expects the base class catches the subclass, as it does in one process. Made-up module; nothing here
is a result."""

import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.runner import LocalRunner, RunState, TestOutcome
from blamingo_auditor.split_runner import SplitRunner, local_transport

PATH = "auditor_tests/test_bank.py"
LIMIT_S = 300

BANK = """\
class BankError(Exception):
    pass


class InsufficientFunds(BankError):
    def __init__(self, needed):
        super().__init__(f"need {needed} more")
        self.needed = needed


class Overdrawn(InsufficientFunds):
    pass


class BadAmount(BankError, ValueError):
    pass


class Frozen(BankError):
    pass


def withdraw(balance, amount):
    if amount < 0:
        raise BadAmount("negative")
    if amount > 2 * balance:
        raise Overdrawn(amount - balance)
    if amount > balance:
        raise InsufficientFunds(amount - balance)
    return balance - amount


def is_bank_error(cls):
    return issubclass(cls, BankError)


class LimitError(Exception):
    pass


class DailyLimit(LimitError):
    pass


def spend(amount):
    raise DailyLimit(amount)
"""

TESTS = """\
import pytest

import bank
from bank import BankError, DailyLimit


def test_the_base_class_imported_at_collection_catches_a_subclass():
    with pytest.raises(BankError):
        bank.withdraw(1, 2)


def test_the_base_class_by_attribute_catches_a_subclass():
    with pytest.raises(bank.BankError):
        bank.withdraw(1, 2)


def test_the_base_class_catches_a_subclass_of_a_subclass():
    with pytest.raises(bank.InsufficientFunds, match="need 4 more") as caught:
        bank.withdraw(1, 5)
    assert isinstance(caught.value, BankError)


def test_an_except_of_the_base_class_catches_a_subclass():
    try:
        bank.withdraw(1, 2)
    except bank.BankError as error:
        assert str(error) == "need 1 more"
    else:
        raise AssertionError("nothing raised")


def test_a_class_with_two_bases_is_caught_by_each():
    with pytest.raises(ValueError):
        bank.withdraw(1, -1)
    with pytest.raises(BankError):
        bank.withdraw(1, -1)


def test_the_mirrors_keep_the_hierarchy():
    assert issubclass(bank.Overdrawn, bank.InsufficientFunds)
    assert issubclass(bank.InsufficientFunds, BankError)
    assert not issubclass(bank.Frozen, bank.InsufficientFunds)
    assert not issubclass(BankError, bank.InsufficientFunds)


def test_a_sibling_class_does_not_catch():
    with pytest.raises(bank.InsufficientFunds):
        try:
            bank.withdraw(1, 2)
        except bank.Frozen:
            pass


def test_a_mirror_crosses_back_as_the_change_s_class():
    assert bank.is_bank_error(bank.Overdrawn)


def test_a_base_named_only_inside_the_test_catches_a_subclass_named_at_collection():
    with pytest.raises(bank.LimitError):
        bank.spend(5)
    with pytest.raises(DailyLimit):
        bank.spend(5)
"""


class ExceptionBasesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workspace = Path(folder.name) / "workspace"
        self.workspace.mkdir()
        (self.workspace / "bank.py").write_text(BANK, encoding="utf-8")

    def test_every_form_passes_under_the_split_runner_as_it_does_in_one_process(self):
        local = LocalRunner().run(self.workspace, {PATH: TESTS}, LIMIT_S)
        split = SplitRunner(local_transport()).run(self.workspace, {PATH: TESTS}, LIMIT_S)
        self.assertEqual(local.state, RunState.Completed, local.detail)
        self.assertEqual(split.state, RunState.Completed, split.detail)
        self.assertEqual(len(local.outcomes), 9, local.detail)
        self.assertEqual(set(local.outcomes.values()), {TestOutcome.Passed}, local.detail)
        self.assertEqual(dict(split.outcomes), dict(local.outcomes), split.detail)


if __name__ == "__main__":
    unittest.main()
