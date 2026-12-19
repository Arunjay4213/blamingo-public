"""LocalRunner on a throwaway repo in a temporary folder. Nothing here is a result."""

import tempfile
import time
import unittest
from pathlib import Path

from blamingo_auditor.runner import LocalRunner, RunState, TestOutcome

BANK = """\
def transfer(accounts, source, target, amount):
    if accounts[source] < amount:
        raise ValueError("Insufficient funds: the transfer was refused.")
    accounts[source] -= amount
    accounts[target] += amount
"""

PATH = "auditor_tests/test_transfer.py"

FOUR_ENDINGS = '''\
import pytest

import bank


@pytest.fixture
def ledger():
    raise RuntimeError("the ledger could not be opened")


def test_transfer_keeps_the_total():
    """A transfer leaves the sum of the two balances unchanged."""
    accounts = {"a": 100, "b": 20}
    bank.transfer(accounts, "a", "b", 30)
    assert accounts["a"] + accounts["b"] == 120


def test_transfer_pays_interest():
    """A transfer adds one cent of interest."""
    accounts = {"a": 100, "b": 20}
    bank.transfer(accounts, "a", "b", 30)
    assert accounts["b"] == 51


def test_transfer_is_written_to_the_ledger(ledger):
    """A transfer is written to the ledger."""
    assert ledger


def test_transfer_on_another_system():
    """A transfer works on another system."""
    pytest.skip("not this system")
'''


def files_under(folder: Path) -> dict[str, bytes]:
    return {str(path.relative_to(folder)): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


class LocalRunnerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.parent = Path(folder.name)
        self.workspace = self.parent / "repo"
        self.workspace.mkdir()
        (self.workspace / "bank.py").write_text(BANK, encoding="utf-8")

    def test_each_test_ends_passed_failed_or_errored_under_its_test_id(self):
        result = LocalRunner().run(self.workspace, {PATH: FOUR_ENDINGS}, timeout_s=120)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(
            dict(result.outcomes),
            {
                f"{PATH}::test_transfer_keeps_the_total": TestOutcome.Passed,
                f"{PATH}::test_transfer_pays_interest": TestOutcome.Failed,
                f"{PATH}::test_transfer_is_written_to_the_ledger": TestOutcome.Errored,
                f"{PATH}::test_transfer_on_another_system": TestOutcome.Skipped,
            },
        )

    def test_nothing_is_written_into_the_workspace_or_beside_it(self):
        before = files_under(self.parent)
        completed = LocalRunner().run(self.workspace, {PATH: FOUR_ENDINGS}, timeout_s=120)
        self.assertEqual(completed.state, RunState.Completed, completed.detail)
        self.assertEqual(files_under(self.parent), before)

        outside = LocalRunner().run(self.workspace, {"../test_outside.py": FOUR_ENDINGS}, timeout_s=120)
        self.assertEqual(outside.state, RunState.CouldNotRun)
        self.assertEqual(files_under(self.parent), before)

    def test_tests_that_cannot_be_collected_could_not_run_and_are_never_a_failed_test(self):
        cannot_be_collected = {
            "a syntax error": "def test_transfer(:\n",
            "an import the change does not have": "from bank import open_ledger\n\n\ndef test_ledger():\n    assert open_ledger\n",
            "no test in the file": "import bank\n",
        }
        for name, source in cannot_be_collected.items():
            with self.subTest(source=name):
                result = LocalRunner().run(self.workspace, {PATH: source}, timeout_s=120)
                self.assertEqual(result.state, RunState.CouldNotRun)
                self.assertEqual(dict(result.outcomes), {})

    def test_a_run_past_its_time_limit_is_stopped_and_timed_out(self):
        sleeps = "import time\n\n\ndef test_sleeps():\n    time.sleep(120)\n"
        started = time.monotonic()
        result = LocalRunner().run(self.workspace, {PATH: sleeps}, timeout_s=3)
        self.assertEqual(result.state, RunState.TimedOut)
        self.assertEqual(dict(result.outcomes), {})
        self.assertLess(time.monotonic() - started, 60)


if __name__ == "__main__":
    unittest.main()
