"""Probes of the runner, the verdict and the feedback, with inputs the frozen tests do not use. Nothing here is a result."""

import os
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.runner import LocalRunner, RunResult, RunState, TestOutcome
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import FeedbackLeak, Verdict, VerdictState, decide, feedback

CANARY = "blamingo-canary-" + "cd" * 16

STOCK = """\
def take(shelf, item, count):
    if shelf.get(item, 0) < count:
        raise ValueError("not enough on the shelf")
    shelf[item] -= count
"""

CLASS_AND_PARAMETERS = '''\
import pytest

import stock


class TestTake:
    @pytest.mark.parametrize("count", [1, 2])
    def test_take_lowers_the_count(self, count):
        """Taking items lowers the count on the shelf by that many."""
        shelf = {"pen": 5}
        stock.take(shelf, "pen", count)
        assert shelf["pen"] == 4


def test_take_refuses_too_many():
    """Taking more items than the shelf holds is refused."""
    shelf = {"pen": 1}
    with pytest.raises(ValueError):
        stock.take(shelf, "pen", 2)
'''

TWO_TESTS = '''\
import stock


def test_take_lowers_the_count():
    """Taking items lowers the count on the shelf by that many."""
    shelf = {"pen": 5}
    stock.take(shelf, "pen", 2)
    assert shelf["pen"] == 3


def test_take_keeps_a_log():
    """Taking items writes one line to the shelf's log."""
    shelf = {"pen": 5}
    stock.take(shelf, "pen", 2)
    assert shelf["log"] == ["pen 2"]
'''

DESELECTS_THE_LOG_TEST = """\
def pytest_collection_modifyitems(config, items):
    items[:] = [item for item in items if "log" not in item.name]
"""


def files_under(folder: Path) -> dict[str, bytes]:
    return {str(path.relative_to(folder)): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


class StandInRunner:
    def __init__(self, result: RunResult):
        self.result = result

    def run(self, workspace, test_files, timeout_s):
        return self.result


class ProbeWithRepo(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.parent = Path(folder.name)
        self.workspace = self.parent / "shop"
        self.workspace.mkdir()
        (self.workspace / "stock.py").write_text(STOCK, encoding="utf-8")

    def test_probe_runner_writes_nothing_beside_the_workspace_through_a_link_in_it(self):
        """LocalRunner docstring: Nothing is written into `workspace` or beside it."""
        beside = self.parent / "beside"
        beside.mkdir()
        os.symlink(beside, self.workspace / "sealed", target_is_directory=True)
        before = files_under(self.parent)
        LocalRunner().run(self.workspace, {"sealed/test_take.py": TWO_TESTS}, timeout_s=120)
        self.assertEqual(sorted(files_under(self.parent)), sorted(before))

    def test_probe_class_and_parametrised_tests_reach_their_behaviour_once(self):
        """Test ids are the path then the names that lead to the test; failed_behaviours is in test id order."""
        path = "shop_tests/test_take.py"
        suite = SealedSuite("T-9", {path: CLASS_AND_PARAMETERS}, CANARY)
        verdict = decide(suite, self.workspace, LocalRunner(), timeout_s=120)
        self.assertEqual(verdict.state, VerdictState.Failed, dict(verdict.outcomes))
        self.assertEqual(
            dict(verdict.outcomes),
            {
                f"{path}::TestTake::test_take_lowers_the_count[1]": TestOutcome.Passed,
                f"{path}::TestTake::test_take_lowers_the_count[2]": TestOutcome.Failed,
                f"{path}::test_take_refuses_too_many": TestOutcome.Passed,
            },
        )
        self.assertEqual(verdict.failed_behaviours, ("Taking items lowers the count on the shelf by that many.",))

    def test_probe_one_uncollectable_file_among_good_ones_could_not_run(self):
        """CouldNotRun: a test file could not be collected; a run that did not complete is never Failed."""
        files = {"shop_tests/test_take.py": TWO_TESTS, "shop_tests/test_broken.py": "from stock import restock\n"}
        suite = SealedSuite("T-9", files, CANARY)
        result = LocalRunner().run(self.workspace, files, timeout_s=120)
        self.assertEqual((result.state, dict(result.outcomes)), (RunState.CouldNotRun, {}))
        verdict = decide(suite, self.workspace, LocalRunner(), timeout_s=120)
        self.assertEqual((verdict.state, verdict.failed_behaviours), (VerdictState.CouldNotRun, ()))

    def test_probe_a_change_that_drops_a_sealed_test_from_the_run_does_not_pass(self):
        """decide: Passed only when the run is Completed and every test Passed."""
        (self.workspace / "conftest.py").write_text(DESELECTS_THE_LOG_TEST, encoding="utf-8")
        suite = SealedSuite("T-9", {"shop_tests/test_take.py": TWO_TESTS}, CANARY)
        verdict = decide(suite, self.workspace, LocalRunner(), timeout_s=120)
        self.assertNotEqual(verdict.state, VerdictState.Passed, dict(verdict.outcomes))


class ProbeWithStandIn(unittest.TestCase):
    def test_probe_a_run_missing_a_sealed_test_does_not_pass(self):
        """decide: Passed only when the run is Completed and every test Passed."""
        path = "shop_tests/test_take.py"
        suite = SealedSuite("T-9", {path: TWO_TESTS}, CANARY)
        only_one = RunResult(RunState.Completed, {f"{path}::test_take_lowers_the_count": TestOutcome.Passed}, "1 passed")
        verdict = decide(suite, Path("/made-up/shop"), StandInRunner(only_one), timeout_s=30)
        self.assertNotEqual(verdict.state, VerdictState.Passed)

    def test_probe_feedback_refuses_parts_of_a_second_file(self):
        """feedback raises FeedbackLeak for a test function's name, a file's path or a line outside a docstring."""
        suite = SealedSuite("T-9", {"shop_tests/test_take.py": TWO_TESTS, "shop_tests/test_more.py": CLASS_AND_PARAMETERS}, CANARY)
        would_leak = {
            "a method's name in a class": "The check test_take_refuses_too_many did not hold.",
            "the second file's path": "See shop_tests/test_more.py for what is expected.",
            "a decorator line": 'It ran @pytest.mark.parametrize("count", [1, 2]) and failed.',
        }
        for name, sentence in would_leak.items():
            with self.subTest(leak=name):
                verdict = Verdict(VerdictState.Failed, (sentence,), {})
                with self.assertRaises(FeedbackLeak):
                    feedback(verdict, suite)


if __name__ == "__main__":
    unittest.main()
