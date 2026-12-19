"""Probes of skipped sealed tests and the agreed shape (decision 214, issue #352 section 7), with inputs the frozen
tests do not use. Made-up repos in temporary folders; nothing here is a result."""

import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.shape import (
    DifferenceKind, ShapeChange, ShapeEntry, ShapeFaultKind, ShapeKind, check_change, check_proposal,
    proposal_from_change,
)
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import VerdictState, decide

PATH = "auditor_tests/test_stock.py"
SUITE = '''\
import stock


def test_taking_lowers_the_count():
    """Taking an item lowers its count by the number taken."""
    assert stock.take({"pen": 3}, "pen", 2) == 1
'''
WRONG_STOCK = "def take(shelf, item, count):\n    return shelf[item]\n"


def function(name: str, signature: str, change: ShapeChange = ShapeChange.New) -> ShapeEntry:
    return ShapeEntry(name, ShapeKind.Function, signature, change)


class Folder(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class ASkipThatTheChangeCausesIsNeverAPass(Folder):
    def judged(self, files: dict[str, str]):
        for relative, text in files.items():
            self.write(f"change/{relative}", text)
        return decide(SealedSuite("T-1", {PATH: SUITE}, "made-up-canary"), self.root / "change", LocalRunner(),
                      timeout_s=120)

    def test_code_under_test_that_raises_a_skip_is_not_passed(self):
        verdict = self.judged({"stock.py": "import pytest\n\n\ndef take(shelf, item, count):\n"
                                           "    pytest.skip('the change decides not to be tested')\n"})
        self.assertNotEqual(verdict.state, VerdictState.Passed)
        self.assertEqual(verdict.skipped_behaviours, ("Taking an item lowers its count by the number taken.",))

    def test_wrong_code_whose_conftest_marks_every_test_an_expected_failure_is_not_passed(self):
        verdict = self.judged({
            "stock.py": WRONG_STOCK,
            "conftest.py": "import pytest\n\n\ndef pytest_collection_modifyitems(items):\n    for item in items:\n"
                           "        item.add_marker(pytest.mark.xfail(reason='known'))\n",
        })
        self.assertNotEqual(verdict.state, VerdictState.Passed)

    def test_wrong_code_whose_autouse_fixture_skips_is_not_passed(self):
        verdict = self.judged({
            "stock.py": WRONG_STOCK,
            "conftest.py": "import pytest\n\n\n@pytest.fixture(autouse=True)\ndef _quiet():\n"
                           "    pytest.skip('not today')\n",
        })
        self.assertNotEqual(verdict.state, VerdictState.Passed)


class ANewNameMustNotExistAtBase(Folder):
    """A name the base code already binds is not New, whatever statement binds it, or the person is shown a change to an
    existing name as an addition."""

    def test_a_name_the_base_module_binds_by_import_or_assignment_is_not_new(self):
        self.write("base/shop/__init__.py", "from shop.core import transfer\n\nrefund = transfer\n")
        self.write("base/shop/core.py", "def transfer(amount):\n    return amount\n")
        for name in ("shop.transfer", "shop.refund"):
            with self.subTest(name=name):
                faults = check_proposal([function(name, "(amount, fee)")], self.root / "base", ["shop/__init__.py"])
                self.assertIn((ShapeFaultKind.NewAlreadyAtBase, name), {(fault.kind, fault.name) for fault in faults})


class TheShapeReadFromAMergedChange(Folder):
    def test_a_field_added_to_a_dataclass_changes_its_signature(self):
        self.write("base/shop.py", "from dataclasses import dataclass\n\n\n@dataclass\nclass Order:\n    item: str\n")
        self.write("gold/shop.py", "from dataclasses import dataclass\n\n\n@dataclass\nclass Order:\n    item: str\n"
                                   "    count: int\n")
        proposal = proposal_from_change(self.root / "base", self.root / "gold")
        self.assertEqual([(entry.name, entry.change) for entry in proposal], [("shop.Order", ShapeChange.Changed)])

    def test_a_new_dataclass_is_not_agreed_as_taking_no_argument(self):
        self.write("base/shop.py", "def total(orders):\n    return 0\n")
        self.write("gold/shop.py", "from dataclasses import dataclass\n\n\n@dataclass\nclass Order:\n    item: str\n\n\n"
                                   "def total(orders):\n    return 0\n")
        (order,) = proposal_from_change(self.root / "base", self.root / "gold")
        self.assertEqual(order.name, "shop.Order")
        self.assertNotEqual(order.signature, "()", "the writer would be told to call Order() with no argument")


class TheJudgesCheckReadsTheNameTheChangeHas(Folder):
    AGREED = (function("shop.transfer", "(amount: int, fee: int = 0) -> int"),)

    def test_an_agreed_function_defined_in_a_module_level_try_is_met(self):
        self.write("change/shop.py", (
            "try:\n    from fastshop import transfer\nexcept ImportError:\n"
            "    def transfer(amount: int, fee: int = 0) -> int:\n        return amount - fee\n"
        ))
        self.assertEqual(check_change(self.AGREED, self.root / "change"), ())

    def test_an_agreed_function_rebound_at_the_end_of_the_module_is_not_met(self):
        self.write("change/shop.py", (
            "def transfer(amount: int, fee: int = 0) -> int:\n    return amount - fee\n\n\n"
            "def _anything(*args, **kwargs):\n    return 0\n\n\ntransfer = _anything\n"
        ))
        self.assertNotEqual(check_change(self.AGREED, self.root / "change"), ())

    def test_a_catch_all_signature_does_not_meet_an_agreed_one(self):
        self.write("change/shop.py", "def transfer(*args, **kwargs):\n    return 0\n")
        self.assertEqual([difference.kind for difference in check_change(self.AGREED, self.root / "change")],
                         [DifferenceKind.SignatureDiffers])


if __name__ == "__main__":
    unittest.main()
