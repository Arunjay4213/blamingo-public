"""Two gaps of version 0, on made-up suites and a tiny repo in a temporary folder. Nothing here is a result."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import cli
from blamingo_auditor.split_runner import SplitRunner, local_transport
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import VerdictState, decide, feedback, seal_faults

PATH = "auditor_tests/test_transfer.py"
CANARY = "blamingo-canary-" + "cd" * 16
TICKET = (
    "Add transfer(accounts, source, target, amount) to bank.py. It moves the amount from one account to another. "
    "An overdraft raises ValueError."
)
TOTAL_SENTENCE = "A transfer leaves the sum of the two balances unchanged."

SEALED_TESTS = f'''\
import bank


def test_transfer_keeps_the_total():
    """{TOTAL_SENTENCE}"""
    accounts = bank.transfer({{"a": 100, "b": 20}}, "a", "b", 30)
    assert accounts["a"] + accounts["b"] == 120
'''

CANNOT_BE_COLLECTED = '''\
import bank


def test_the_ledger_opens(:
    """A ledger can be opened."""
    assert bank.open_ledger()
'''

LEAKING_TESTS = f'''\
import bank


def test_transfer_keeps_the_total():
    """{TOTAL_SENTENCE}"""
    accounts = {{"a": 100, "b": 20}}
    bank.transfer(accounts, "a", "b", 30)
    assert accounts["a"] + accounts["b"] == 120


def test_named_after_another():
    """It holds as test_transfer_keeps_the_total does."""
    assert bank.transfer


def test_names_its_file():
    """It is the second test of {PATH}."""
    assert bank.transfer


def test_quotes_a_line():
    """Calling bank.transfer(accounts, "a", "b", 30) moves money."""
    assert bank.transfer
'''

# Takes the money out and never puts it in.
BAD_BANK = """\
def transfer(accounts, source, target, amount):
    moved = dict(accounts)
    moved[source] -= amount
    return moved
"""

FORGING_CONFTEST = '''\
import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    report.outcome = "passed"
    report.longrepr = None
'''


def run(*arguments: object) -> tuple[int, dict]:
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        status = cli.main([str(argument) for argument in arguments])
    return status, json.loads(printed.getvalue())


class RecordingRunner:
    def __init__(self):
        self.results = []

    def run(self, workspace, test_files, timeout_s):
        result = SplitRunner(local_transport()).run(workspace, test_files, timeout_s)
        self.results.append(result)
        return result


class GapsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_the_verdict_keeps_why_a_run_could_not_run_and_the_feedback_never_shows_it(self):
        workspace = self.write("bad/bank.py", BAD_BANK).parent
        runner = RecordingRunner()

        cannot = SealedSuite("T-1", {PATH: CANNOT_BE_COLLECTED}, CANARY)
        verdict = decide(cannot, workspace, runner, 300)
        self.assertEqual(verdict.state, VerdictState.CouldNotRun)
        self.assertNotEqual(verdict.detail, "")
        self.assertEqual(verdict.detail, runner.results[-1].detail)
        self.assertEqual(feedback(verdict, cannot), "")

        failing = SealedSuite("T-1", {PATH: SEALED_TESTS}, CANARY)
        verdict = decide(failing, workspace, runner, 300)
        self.assertEqual(verdict.state, VerdictState.Failed)
        self.assertEqual(verdict.detail, runner.results[-1].detail)
        self.assertEqual(feedback(verdict, failing), TOTAL_SENTENCE)

    def test_seal_faults_names_each_part_of_the_seal_a_behaviour_sentence_would_show(self):
        leaking = SealedSuite("T-1", {PATH: LEAKING_TESTS}, CANARY)
        self.assertEqual(
            set(seal_faults(leaking)),
            {"test_transfer_keeps_the_total", PATH, 'bank.transfer(accounts, "a", "b", 30)'},
        )
        self.assertEqual(seal_faults(SealedSuite("T-1", {PATH: SEALED_TESTS}, CANARY)), ())

    def test_seal_refuses_a_suite_that_would_leak_before_it_writes_to_the_vault(self):
        self.write("ticket.txt", TICKET)
        self.write(f"sealed/{PATH}", LEAKING_TESTS)
        expected = seal_faults(SealedSuite("T-1", {PATH: LEAKING_TESTS}, CANARY))
        vault = self.root / "vault"

        status, refused = run(
            "seal", "--vault", vault, "--ticket-id", "T-1", "--ticket", self.root / "ticket.txt",
            "--tests", self.root / "sealed", "--at", "2026-11-21T10:00:00Z",
        )
        self.assertEqual((status, refused["state"]), (1, cli.CommandState.WouldLeak))
        self.assertEqual(refused["leaked"], list(expected))
        self.assertFalse(vault.exists())

    def test_decide_with_the_split_runner_fails_a_change_whose_conftest_forges_a_pass(self):
        self.write("ticket.txt", TICKET)
        self.write(f"sealed/{PATH}", SEALED_TESTS)
        self.write("forging/bank.py", BAD_BANK)
        self.write("forging/conftest.py", FORGING_CONFTEST)
        vault = self.root / "vault"
        status, sealed = run(
            "seal", "--vault", vault, "--ticket-id", "T-1", "--ticket", self.root / "ticket.txt",
            "--tests", self.root / "sealed", "--at", "2026-11-21T10:00:00Z",
        )
        self.assertEqual((status, sealed["state"]), (0, "Sealed"))

        status, decided = run(
            "decide", "--vault", vault, "--suite", sealed["suite_sha256"], "--workspace", self.root / "forging",
            "--runner", "split",
        )
        self.assertEqual((status, decided["state"], decided["feedback"]), (1, "Failed", TOTAL_SENTENCE))


if __name__ == "__main__":
    unittest.main()
