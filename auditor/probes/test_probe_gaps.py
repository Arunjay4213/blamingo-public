"""Probes of the verdict's detail, seal_faults and the command line's seal and decide, with inputs the frozen tests do not use. Nothing here is a result."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import cli
from blamingo_auditor.runner import RunResult, RunState, TestOutcome
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import FeedbackLeak, VerdictState, decide, feedback, seal_faults

CANARY = "blamingo-canary-" + "ef" * 16
SHELF = "checks/test_shelf.py"
LEDGER = "checks/deep/test_ledger.py"

SHELF_TESTS = '''\
import stock


class TestTake:
    def test_take_lowers_the_count(self):
        """Taking items lowers the count on the shelf by that many."""
        shelf = {"pen": 5}
        stock.take(shelf, "pen", 2)
        assert shelf["pen"] == 3


def test_take_refuses_too_many():
    """Taking more than test_ledger_records_each_take allows is refused, as checks/deep/test_ledger.py says."""
    assert stock.take
'''

LEDGER_TESTS = f'''\
import stock


def test_ledger_records_each_take():
    """Each take writes one row: assert ledger.rows[-1] == ("pen", 2, "taken")"""
    ledger = stock.Ledger()
    assert ledger.rows[-1] == ("pen", 2, "taken")


def test_ledger_names_itself():
    """The ledger keeps the mark {CANARY} and test_ledger_names_itself in its header."""
    assert stock.Ledger
'''

CLEAN_TESTS = '''\
import pytest

import stock


class TestShelf:
    @pytest.mark.parametrize("count", [1, 2])
    def test_take_lowers(self, count):
        """Taking some pens lowers the pen count by that many."""
        shelf = {"pen": 5}
        stock.take(shelf, "pen", count)
        assert shelf["pen"] == 5 - count


def test_take_refuses():
    """Asking for more pens than the shelf holds is refused with ValueError."""
    with pytest.raises(ValueError):
        stock.take({"pen": 1}, "pen", 2)
'''

STOCK = """\
def take(shelf, item, count):
    if shelf.get(item, 0) < count:
        raise ValueError("not enough")
    shelf[item] -= count
"""

BROKEN_STOCK = """\
def take(shelf, item, count):
    shelf[item] = 0
"""

TICKET = "Add take(shelf, item, count) to stock.py. Asking for more than the shelf holds raises ValueError."


class FixedRunner:
    def __init__(self, result: RunResult):
        self.result = result

    def run(self, workspace, test_files, timeout_s):
        return self.result


class EveryTestFails:
    def run(self, workspace, test_files, timeout_s):
        ids = (
            f"{SHELF}::TestTake::test_take_lowers_the_count",
            f"{SHELF}::test_take_refuses_too_many",
            f"{LEDGER}::test_ledger_records_each_take",
            f"{LEDGER}::test_ledger_names_itself",
        )
        return RunResult(RunState.Completed, dict.fromkeys(ids, TestOutcome.Failed), "")


def run_cli(*arguments: object) -> tuple[int, dict]:
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        status = cli.main([str(argument) for argument in arguments])
    return status, json.loads(printed.getvalue())


class ProbeGaps(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_the_verdict_carries_the_runs_detail_in_every_state_and_feedback_never_shows_it(self):
        suite = SealedSuite("S-9", {SHELF: CLEAN_TESTS}, CANARY)
        lowers = f"{SHELF}::TestShelf::test_take_lowers"
        refuses = f"{SHELF}::test_take_refuses"
        cases = [
            (RunResult(RunState.TimedOut, {}, "stopped after 3 s, judge pid 41"), VerdictState.TimedOut),
            (RunResult(RunState.CouldNotRun, {}, "subject would not start: exec format error"), VerdictState.CouldNotRun),
            (RunResult(RunState.Completed, {}, "collected 0 items"), VerdictState.CouldNotRun),
            (RunResult(RunState.Completed, {f"{SHELF}::test_stray": TestOutcome.Failed}, "a stray test"), VerdictState.CouldNotRun),
            (RunResult(RunState.Completed, {f"{lowers}[1]": TestOutcome.Passed, f"{lowers}[2]": TestOutcome.Passed,
                                            refuses: TestOutcome.Passed}, "3 passed in 0.02s"), VerdictState.Passed),
            (RunResult(RunState.Completed, {f"{lowers}[1]": TestOutcome.Passed, f"{lowers}[2]": TestOutcome.Passed,
                                            refuses: TestOutcome.Failed}, "assert 5 == 4 at stock.take(...)"), VerdictState.Failed),
        ]
        for result, state in cases:
            with self.subTest(detail=result.detail):
                verdict = decide(suite, self.root, FixedRunner(result), 3)
                self.assertEqual((verdict.state, verdict.detail), (state, result.detail))
                told = feedback(verdict, suite)
                self.assertNotIn(result.detail, told)
                if state is VerdictState.Failed:
                    self.assertEqual(told, "Asking for more pens than the shelf holds is refused with ValueError.")

    def test_seal_faults_equals_what_feedback_refuses_when_every_test_of_a_two_file_suite_fails(self):
        suite = SealedSuite("S-9", {SHELF: SHELF_TESTS, LEDGER: LEDGER_TESTS}, CANARY)
        verdict = decide(suite, self.root, EveryTestFails(), 3)
        self.assertEqual(verdict.state, VerdictState.Failed)
        with self.assertRaises(FeedbackLeak) as refused:
            feedback(verdict, suite)
        faults = seal_faults(suite)
        self.assertEqual(faults, refused.exception.leaked)
        self.assertEqual(
            set(faults),
            {
                "test_ledger_records_each_take",
                "test_ledger_names_itself",
                LEDGER,
                CANARY,
                'assert ledger.rows[-1] == ("pen", 2, "taken")',
            },
        )

    def test_seal_faults_finds_nothing_in_a_clean_suite_with_a_class_and_parameters(self):
        self.assertEqual(seal_faults(SealedSuite("S-9", {SHELF: CLEAN_TESTS, LEDGER: CLEAN_TESTS}, CANARY)), ())

    def test_seal_refuses_a_leaking_suite_without_touching_a_vault_that_already_holds_seals(self):
        self.write("ticket.txt", TICKET)
        self.write(f"clean/{SHELF}", CLEAN_TESTS)
        self.write(f"leaking/{SHELF}", SHELF_TESTS)
        self.write(f"leaking/{LEDGER}", LEDGER_TESTS.replace(CANARY, "a mark"))
        vault = self.root / "vault"
        common = ("--vault", vault, "--ticket-id", "S-9", "--ticket", self.root / "ticket.txt", "--at", "2026-11-21T11:00:00Z")

        status, sealed = run_cli("seal", *common, "--tests", self.root / "clean")
        self.assertEqual((status, sealed["state"]), (0, "Sealed"))
        before = {path.relative_to(vault): path.read_bytes() for path in vault.rglob("*") if path.is_file()}

        status, refused = run_cli("seal", *common, "--tests", self.root / "leaking")
        self.assertEqual((status, refused["state"]), (1, "WouldLeak"))
        self.assertIn(LEDGER, refused["leaked"])
        after = {path.relative_to(vault): path.read_bytes() for path in vault.rglob("*") if path.is_file()}
        self.assertEqual(after, before)

        status, checked = run_cli("check-vault", "--vault", vault)
        self.assertEqual((status, checked["state"], checked["sound_entries"]), (0, "Intact", 1))

    def test_decide_with_the_local_runner_passes_a_good_change_and_fails_a_bad_one(self):
        self.write("ticket.txt", TICKET)
        self.write(f"sealed/{SHELF}", CLEAN_TESTS)
        self.write("good/stock.py", STOCK)
        self.write("bad/stock.py", BROKEN_STOCK)
        vault = self.root / "vault"
        status, sealed = run_cli(
            "seal", "--vault", vault, "--ticket-id", "S-9", "--ticket", self.root / "ticket.txt",
            "--tests", self.root / "sealed", "--at", "2026-11-21T11:00:00Z",
        )
        self.assertEqual((status, sealed["state"]), (0, "Sealed"))
        on = ("decide", "--vault", vault, "--suite", sealed["suite_sha256"], "--runner", "local", "--workspace")

        status, decided = run_cli(*on, self.root / "good")
        self.assertEqual((status, decided["state"], decided["feedback"]), (0, "Passed", ""))

        status, decided = run_cli(*on, self.root / "bad")
        self.assertEqual((status, decided["state"]), (1, "Failed"))
        self.assertEqual(
            decided["feedback"],
            "Taking some pens lowers the pen count by that many.\n"
            "Asking for more pens than the shelf holds is refused with ValueError.",
        )

    def test_decide_defaults_to_the_split_runner_and_refuses_an_unknown_runner(self):
        parser = cli.build_parser()
        arguments = parser.parse_args(["decide", "--vault", "v", "--suite", "s", "--workspace", "w"])
        self.assertIs(arguments.runner, cli.RunnerChoice.Split)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stopped:
            parser.parse_args(["decide", "--vault", "v", "--suite", "s", "--workspace", "w", "--runner", "docker"])
        self.assertEqual(stopped.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
