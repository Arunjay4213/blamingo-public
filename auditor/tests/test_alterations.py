"""Deliberate edits to what a change adds, on a tiny made-up repo in a temporary folder, with pytest run for real.

No model is called. Nothing here is a result.
"""

import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.alterations import EditKind, EditsState, EditState, ScopeKind, run_edits
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.vault import SealedSuite, tree_sha256
from blamingo_auditor.verdict import VerdictState

CANARY = "blamingo-canary-" + "0" * 32
TIMEOUT_S = 120.0

BASE_BANK = """\
def balance(accounts, name):
    return accounts[name]
"""

# Lines 6 to 9 are added. No sealed test sends a negative amount, so the branch of line 7 is never taken.
CHANGED_BANK = """\
def balance(accounts, name):
    return accounts[name]


def transfer(accounts, source, target, amount):
    if amount < 0:
        raise ValueError("negative")
    accounts[source] -= amount
    accounts[target] += amount
"""

# Takes the money out and never puts it in, so it fails the sealed test.
FAILING_BANK = """\
def balance(accounts, name):
    return accounts[name]


def transfer(accounts, source, target, amount):
    accounts[source] -= amount
"""

# A module constant, a class attribute and a method, none of which a sealed test uses.
LEDGER = """\
LIMIT = 1000


class Ledger:
    kind = "ledger"

    def add(self, entry):
        self.entries.append(entry)
"""

CHANGES_OWN_TEST = '''\
import bank


def test_transfer():
    accounts = {"a": 1, "b": 0}
    bank.transfer(accounts, "a", "b", 1)
    assert accounts == {"a": 0, "b": 1}
'''

SEALED = '''\
import bank


def test_transfer_keeps_the_total():
    """A transfer leaves the sum of the two balances unchanged.

    Checks the ticket.
    """
    accounts = {"a": 100, "b": 20}
    bank.transfer(accounts, "a", "b", 30)
    assert accounts["a"] + accounts["b"] == 120
'''

# Takes the branch of line 7, so taking that line out is noticed.
SEALED_NEGATIVE = '''

def test_a_negative_amount_is_refused():
    """A negative amount is refused.

    Checks the ticket.
    """
    accounts = {"a": 100, "b": 20}
    try:
        bank.transfer(accounts, "a", "b", -5)
    except ValueError:
        return
    raise AssertionError("a negative amount was moved")
'''

SUITE = SealedSuite("T-1", {"auditor_tests/test_transfer.py": SEALED}, CANARY)


class AlterationsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.base = self.workspace("base", {"bank.py": BASE_BANK})

    def workspace(self, name: str, files: dict[str, str]) -> Path:
        for path, source in files.items():
            target = self.root / name / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(source, encoding="utf-8")
        return self.root / name

    def edits_of(self, changed: Path, max_edits: int = 50):
        return run_edits(SUITE, self.base, changed, LocalRunner(), TIMEOUT_S, max_edits=max_edits)

    def test_each_added_statement_is_edited_in_a_fixed_order_and_one_no_sealed_test_takes_is_unnoticed(self):
        report = self.edits_of(self.workspace("changed", {"bank.py": CHANGED_BANK}))
        self.assertEqual((report.state, report.verdict), (EditsState.Ran, VerdictState.Passed))
        self.assertEqual(
            [
                (edit.path, edit.scope_kind, edit.scope, edit.first_line, edit.last_line, edit.kind, edit.state)
                for edit in report.edits
            ],
            [
                ("bank.py", ScopeKind.Function, "transfer", 6, 6, EditKind.Negated, EditState.Noticed),
                ("bank.py", ScopeKind.Function, "transfer", 7, 7, EditKind.Removed, EditState.Unnoticed),
                ("bank.py", ScopeKind.Function, "transfer", 8, 8, EditKind.Removed, EditState.Noticed),
                ("bank.py", ScopeKind.Function, "transfer", 9, 9, EditKind.Removed, EditState.Noticed),
            ],
        )
        self.assertEqual(report.left_out, ())

    def test_the_same_edit_is_noticed_once_a_sealed_test_takes_its_branch(self):
        suite = SealedSuite("T-1", {"auditor_tests/test_transfer.py": SEALED + SEALED_NEGATIVE}, CANARY)
        changed = self.workspace("changed", {"bank.py": CHANGED_BANK})
        report = run_edits(suite, self.base, changed, LocalRunner(), TIMEOUT_S, max_edits=50)
        self.assertEqual((report.state, report.verdict), (EditsState.Ran, VerdictState.Passed))
        self.assertEqual(
            [(edit.first_line, edit.kind, edit.state) for edit in report.edits],
            [
                (6, EditKind.Negated, EditState.Noticed),
                (7, EditKind.Removed, EditState.Noticed),
                (8, EditKind.Removed, EditState.Noticed),
                (9, EditKind.Removed, EditState.Noticed),
            ],
        )

    def test_neither_workspace_given_is_written_to(self):
        changed = self.workspace("changed", {"bank.py": CHANGED_BANK})
        before = (tree_sha256(self.base), tree_sha256(changed))
        report = self.edits_of(changed)
        self.assertEqual(report.state, EditsState.Ran)
        self.assertEqual((tree_sha256(self.base), tree_sha256(changed)), before)

    def test_no_edit_runs_for_a_change_that_does_not_pass_its_sealed_tests(self):
        report = self.edits_of(self.workspace("changed", {"bank.py": FAILING_BANK}))
        self.assertEqual(
            (report.state, report.verdict, report.edits), (EditsState.NotRunVerdictNotPassed, VerdictState.Failed, ())
        )

    def test_edits_past_the_limit_are_not_run_and_say_so(self):
        report = self.edits_of(self.workspace("changed", {"bank.py": CHANGED_BANK}), max_edits=2)
        self.assertEqual(
            [(edit.first_line, edit.state) for edit in report.edits],
            [(6, EditState.Noticed), (7, EditState.Unnoticed), (8, EditState.NotRun), (9, EditState.NotRun)],
        )

    def test_a_test_file_the_change_adds_is_not_edited_and_is_named_as_left_out(self):
        changed = self.workspace("changed", {"bank.py": CHANGED_BANK, "tests/test_bank.py": CHANGES_OWN_TEST})
        report = self.edits_of(changed)
        self.assertEqual(report.left_out, ("tests/test_bank.py",))
        self.assertEqual({edit.path for edit in report.edits}, {"bank.py"})

    def test_each_edit_names_the_innermost_function_or_class_it_is_in_or_the_module(self):
        changed = self.workspace("changed", {"bank.py": CHANGED_BANK, "shop/ledger.py": LEDGER})
        report = self.edits_of(changed)
        self.assertEqual(
            [
                (edit.scope_kind, edit.scope, edit.first_line, edit.kind, edit.state)
                for edit in report.edits if edit.path == "shop/ledger.py"
            ],
            [
                (ScopeKind.Module, "shop.ledger", 1, EditKind.Removed, EditState.Unnoticed),
                (ScopeKind.Class, "Ledger", 5, EditKind.Removed, EditState.Unnoticed),
                (ScopeKind.Function, "Ledger.add", 8, EditKind.Removed, EditState.Unnoticed),
            ],
        )


if __name__ == "__main__":
    unittest.main()
