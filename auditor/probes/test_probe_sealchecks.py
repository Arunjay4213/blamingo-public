"""Probes of the checks at the seal, by a reviewer who did not write them, on inputs the frozen tests do not use.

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
    SuiteChecksState,
    SuiteFaultKind,
    check_checks_something,
    check_claims,
    check_names,
    check_suite,
)
from blamingo_auditor.testwriter import Refusal, TestsRefused, write_tests_with_claims
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import decide, feedback

TICKET = "Add a discount to the cart total."
ANSWERS = (Decision("Coupon Codes", "one per order"),)
TIMEOUT_S = 120.0
CANARY = "blamingo-canary-" + "1" * 32
CLAIM = '    """The cart total is the sum of its items.\n\n    Checks the ticket.\n    """\n'


def suite_source(body: str, header: str = "") -> str:
    return f"{header}\n\ndef test_probe():\n{CLAIM}{body}"


class ScriptedRunner:
    """Gives the scripted results in order, one per call of `run`."""

    def __init__(self, results):
        self.results = list(results)
        self.calls = 0

    def run(self, workspace, test_files, timeout_s):
        self.calls += 1
        return self.results[self.calls - 1]


class SealChecksProbe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name) / "base"
        (self.base / "shop").mkdir(parents=True)
        (self.base / "bank.py").write_text("def balance(accounts, name):\n    return accounts[name]\n", encoding="utf-8")
        (self.base / "shop" / "__init__.py").write_text("", encoding="utf-8")
        (self.base / "shop" / "cart.py").write_text("def total(items):\n    return sum(items)\n", encoding="utf-8")

    def assert_not_held(self, files):
        result = check_names(files, TICKET, ANSWERS, self.base)
        self.assertNotEqual(result.state, CheckState.Held, "a use of a name the base workspace lacks was not seen")
        return result

    def test_a_test_file_placed_inside_a_repo_package_still_has_that_packages_names_checked(self):
        """Contract: the modules of the repo are those not of the standard library, not pytest, and not one of `files`.
        `shop` is a package of the base workspace and no file of the suite, so its names are checked."""
        files = {"shop/test_more.py": suite_source("    shop.cart.refund()\n", "import shop.cart")}
        result = self.assert_not_held(files)
        self.assertIn((SuiteFaultKind.UnknownName, "shop.cart.refund"), {(f.kind, f.detail) for f in result.faults})

    def test_a_repo_module_bound_to_a_second_name_by_assignment_still_has_its_attributes_checked(self):
        """Contract: an attribute read on a name bound to a module of the repo is checked."""
        for header, use in (
            ("import bank\nledger_module = bank", "    ledger_module.audit()\n"),
            ("import bank", "    (alias := bank).audit()\n"),
        ):
            with self.subTest(use=use.strip()):
                result = self.assert_not_held({"t/test_a.py": suite_source(use, header)})
                self.assertIn((SuiteFaultKind.UnknownName, "bank.audit"), {(f.kind, f.detail) for f in result.faults})

    def test_a_call_of_import_through_builtins_cannot_be_followed(self):
        """Contract: a call of `__import__` is CannotFollow, whatever module it is about.
        In a module pytest imports, `__builtins__` is the dict of the builtins, so these calls import `ledger`."""
        for use in (
            "    __builtins__['__import__']('ledger').audit()\n",
            "    __builtins__.get('__import__')('ledger').audit()\n",
            "    import builtins as b\n    b.__import__('ledger')\n",
        ):
            with self.subTest(use=use.strip()):
                result = self.assert_not_held({"t/test_a.py": suite_source(use)})
                self.assertIn(SuiteFaultKind.CannotFollow, {f.kind for f in result.faults})

    def test_every_case_of_a_test_and_every_test_of_a_class_is_judged_against_its_role(self):
        """Contract: a test function passes when every case the run reports for it is Passed; a test of new behaviour
        that passes, and a guard that does not, are faults. Run with pytest for real."""
        path = "checks/test_roles.py"
        source = '''\
import pytest

import shop.cart


@pytest.mark.parametrize("items", [[1, 2], [3]])
def test_new_but_every_case_passes(items):
    """The cart total is the sum of its items.

    Checks the ticket.
    """
    assert shop.cart.total(items) == sum(items)


@pytest.mark.parametrize("items, expected", [([1, 2], 3), ([3], 4)])
def test_guard_with_one_failing_case(items, expected):
    """The cart total is the sum of its items.

    Checks the ticket.
    Guards existing behaviour.
    """
    assert shop.cart.total(items) == expected


class TestCart:
    def test_new_in_a_class_that_passes(self):
        """An empty cart costs nothing.

        Checks the answer on: coupon codes
        """
        assert shop.cart.total([]) == 0

    def test_guard_in_a_class_that_passes(self):
        """A cart of one item costs that item.

        Checks the ticket.
        Guards existing behaviour.
        """
        assert shop.cart.total([5]) == 5
'''
        result = check_checks_something({path: source}, self.base, LocalRunner(), TIMEOUT_S)
        self.assertEqual(result.state, CheckState.Faults, result.reason)
        self.assertEqual(
            [(f.kind, f.subject, f.detail) for f in result.faults],
            [
                (SuiteFaultKind.PassesBeforeChange, f"{path}::TestCart::test_new_in_a_class_that_passes", ""),
                (SuiteFaultKind.GuardDoesNotPass, f"{path}::test_guard_with_one_failing_case", "Failed, Passed"),
                (SuiteFaultKind.PassesBeforeChange, f"{path}::test_new_but_every_case_passes", ""),
            ],
        )

    def test_a_test_that_passes_nine_runs_of_ten_or_is_missing_from_one_run_is_unsteady(self):
        """Contract: the suite is run `runs` times (default 10); a test id whose outcome is not the same in every run,
        or that some runs report and others do not, is Unsteady with the outcomes seen."""
        path = "t/test_a.py"
        files = {path: suite_source("    assert True\n")}
        flaky, sometimes = f"{path}::test_probe", f"{path}::test_extra[1]"
        results = [
            RunResult(RunState.Completed, {flaky: TestOutcome.Failed, sometimes: TestOutcome.Failed}, "")
            for _ in range(9)
        ]
        results.insert(6, RunResult(RunState.Completed, {flaky: TestOutcome.Passed}, ""))
        runner = ScriptedRunner(results)
        report = check_suite(files, TICKET, (), self.base, runner, TIMEOUT_S)
        self.assertEqual(runner.calls, 10)
        self.assertEqual(report.steady.state, CheckState.Faults)
        self.assertEqual(
            [(f.kind, f.subject, f.detail) for f in report.steady.faults],
            [
                (SuiteFaultKind.Unsteady, sometimes, "Failed, NotReported"),
                (SuiteFaultKind.Unsteady, flaky, "Failed, Passed"),
            ],
        )
        self.assertEqual(report.state, SuiteChecksState.FaultsFound)

    def test_a_run_that_timed_out_late_or_could_not_run_first_never_makes_the_report_clean(self):
        """Contract: when a run could not run or timed out, the check's state says so and is not a success."""
        path = "t/test_a.py"
        files = {path: suite_source("    assert shop.cart.total([1]) == 2\n", "import shop.cart")}
        failed = RunResult(RunState.Completed, {f"{path}::test_probe": TestOutcome.Failed}, "")
        late = check_suite(
            files, TICKET, (), self.base,
            ScriptedRunner([failed] * 4 + [RunResult(RunState.TimedOut, {}, "stopped")]), TIMEOUT_S, runs=5,
        )
        self.assertEqual(late.checks_something.state, CheckState.Held)
        self.assertEqual(late.steady.state, CheckState.CouldNotBeChecked)
        self.assertIn("5", late.steady.reason)
        self.assertEqual(late.state, SuiteChecksState.CouldNotBeChecked)

        first = check_suite(
            files, TICKET, (), self.base,
            ScriptedRunner([RunResult(RunState.CouldNotRun, {}, "no python")] + [failed] * 2), TIMEOUT_S, runs=3,
        )
        self.assertEqual(first.checks_something.state, CheckState.CouldNotBeChecked)
        self.assertEqual(first.state, SuiteChecksState.CouldNotBeChecked)

        single = check_suite(files, TICKET, (), self.base, ScriptedRunner([failed]), TIMEOUT_S, runs=1)
        self.assertEqual(single.steady.state, CheckState.CouldNotBeChecked)
        self.assertNotEqual(single.state, SuiteChecksState.AllHeld)

    def test_a_topic_that_differs_only_by_case_or_spaces_names_the_answer_and_the_agent_never_sees_the_claim(self):
        """Contract: a topic names an answer when `questions.normalise` of both is equal; the behaviour a coding agent
        is told is the docstring without its claim block."""
        path = "t/test_coupon.py"
        source = '''\
import shop.cart


def test_one_coupon_per_order():
    """An order takes
       at most one coupon.

    Checks the answer on:\tcoupon   CODES
    """
    assert shop.cart.total([1], coupons=["A", "B"]) == 1


def test_an_item_costs_its_price():
    """A cart of one item costs that item.

    Guards existing behaviour.
    Checks the ticket.
    """
    assert shop.cart.total([5]) == 5
'''
        self.assertEqual(check_claims({path: source}, ANSWERS).state, CheckState.Held)
        suite = SealedSuite("T-9", {path: source}, CANARY)
        told = feedback(decide(suite, self.base, LocalRunner(), TIMEOUT_S), suite)
        self.assertEqual(told, "An order takes at most one coupon.")

    def test_the_writer_refuses_an_unknown_topic_and_two_checks_lines(self):
        """Contract: `write_tests_with_claims` refuses a reply with the faults of `check_claims`."""
        path = "t/test_coupon.py"
        source = '''\
def test_coupons():
    """An order takes at most one coupon.

    Checks the answer on: coupon code
    """


def test_total():
    """The total is the sum.

    Checks the ticket.
    Checks the answer on: Coupon Codes
    """
'''
        with self.assertRaises(TestsRefused) as refused:
            write_tests_with_claims(TICKET, ANSWERS, "", lambda prompt: json.dumps({"files": {path: source}}))
        self.assertEqual(refused.exception.reason, Refusal.FaultFound)
        self.assertEqual(
            {(f.kind, f.subject, f.detail) for f in refused.exception.claim_faults},
            {
                (SuiteFaultKind.UnknownTopic, f"{path}::test_coupons", "coupon code"),
                (SuiteFaultKind.NamesMoreThanOne, f"{path}::test_total", ""),
            },
        )


if __name__ == "__main__":
    unittest.main()
