"""Issue #467: the judge of build 5 took over the 60 minutes of its job on this repo, nearly all of it in the deliberate
edits (284 found, 200 run, about 100 seconds each). These check what bounds the edits and the judge: test files are
left out, the edits of files the sealed tests import run first, a time budget ends the edits in a named state that
keeps the verdict, edits run in parallel, an edit's run stops at its first failing test (issue #601), the judge
prints one progress line per phase with no test text, and the open result is written whole. pytest runs for real; no model is called. Nothing here is a result."""

import contextlib
import io
import json
import os
import py_compile
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from blamingo_auditor import cli, jobs
from blamingo_auditor.alterations import (
    EditKind, EditsBudget, EditsState, EditState, available_processors, run_edits, run_edits_after,
)
from blamingo_auditor.certificate import edits_object, edits_record_from, edits_record_of
from blamingo_auditor.model import Spend
from blamingo_auditor.runner import LocalRunner, RunResult, RunState, StopAt, TestOutcome, copy_without_compiled
from blamingo_auditor.split_runner import SplitRunner, docker_transport, local_transport
from blamingo_auditor.vault import RuleToProve, SealedSuite
from blamingo_auditor.verdict import VerdictState, decide
from tests.test_alterations import BASE_BANK, CHANGED_BANK, SUITE, TIMEOUT_S
from tests import test_jobs, test_split_jobs

# Lines 1 and 2 are added, and no sealed test imports this module.
UNREACHED = "LIMIT = 1\nNAME = 'x'\n"
REPO_TEST_BASE = "def test_old():\n    assert True\n"
REPO_TEST_CHANGED = "def test_old():\n    assert True\n\n\ndef test_new():\n    value = 1\n    assert value == 1\n"


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.lock = threading.Lock()

    def __call__(self) -> float:
        with self.lock:
            return self.now

    def advance(self, seconds: float) -> None:
        with self.lock:
            self.now += seconds


class ClockedRunner:
    """LocalRunner, with the fake clock moved on by `seconds` for each run."""

    def __init__(self, clock: FakeClock, seconds: float) -> None:
        self.clock, self.seconds = clock, seconds

    def run(self, workspace, test_files, timeout_s, stop_at=StopAt.LastTest):
        self.clock.advance(self.seconds)
        return LocalRunner().run(workspace, test_files, timeout_s, stop_at)


class TimingOutRunner:
    """Every run is stopped by its time limit; the limits it was given are kept."""

    def __init__(self) -> None:
        self.timeouts: list[float] = []

    def run(self, workspace, test_files, timeout_s, stop_at=StopAt.LastTest):
        self.timeouts.append(timeout_s)
        return RunResult(RunState.TimedOut, {}, "")


class CountingRunner:
    """LocalRunner, which keeps the most runs that were going at once."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.going = self.most = self.runs = 0

    def run(self, workspace, test_files, timeout_s, stop_at=StopAt.LastTest):
        with self.lock:
            self.runs += 1
            self.going += 1
            self.most = max(self.most, self.going)
        try:
            time.sleep(0.3)
            return LocalRunner().run(workspace, test_files, timeout_s, stop_at)
        finally:
            with self.lock:
                self.going -= 1


class EditsCase(unittest.TestCase):
    """A base workspace and the helpers of the tests of the edits; it holds no test of its own."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.base = self.workspace("base", {"bank.py": BASE_BANK, "tests/test_bank.py": REPO_TEST_BASE})

    def workspace(self, name: str, files: dict[str, str]) -> Path:
        for path, source in files.items():
            target = self.root / name / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(source, encoding="utf-8")
        return self.root / name

    def edits(self, changed: Path, budget: EditsBudget, runner=None, progress=None):
        return run_edits_after(SUITE, self.base, changed, runner or LocalRunner(), TIMEOUT_S, VerdictState.Passed,
                               budget, progress=progress or (lambda line: None))


class EditsWithinBudget(EditsCase):
    def test_a_test_file_the_change_changes_is_left_out_and_never_edited(self):
        changed = self.workspace("changed", {"bank.py": CHANGED_BANK, "tests/test_bank.py": REPO_TEST_CHANGED})
        report = self.edits(changed, EditsBudget())
        self.assertEqual(report.left_out, ("tests/test_bank.py",))
        self.assertEqual({edit.path for edit in report.edits}, {"bank.py"})
        self.assertEqual(report.state, EditsState.Ran)

    def test_an_edit_of_a_file_the_sealed_run_never_opened_is_not_reached_and_not_run_nor_counted_in_the_limit(self):
        changed = self.workspace("changed", {"bank.py": CHANGED_BANK, "aaa.py": UNREACHED})
        counting = CountingRunner()
        report = run_edits_after(SUITE, self.base, changed, counting, TIMEOUT_S, VerdictState.Passed,
                                 EditsBudget(max_edits=4), frozenset({"bank.py", "auditor_tests/test_transfer.py"}))
        self.assertEqual(report.state, EditsState.Ran)
        self.assertEqual(
            [(edit.path, edit.first_line, edit.state) for edit in report.edits],
            [
                ("aaa.py", 1, EditState.NotReached),
                ("aaa.py", 2, EditState.NotReached),
                ("bank.py", 6, EditState.Noticed),
                ("bank.py", 7, EditState.Unnoticed),
                ("bank.py", 8, EditState.Noticed),
                ("bank.py", 9, EditState.Noticed),
            ],
        )
        self.assertEqual(counting.runs, 4, "only the reached edits ran")
        record = edits_record_of(report)
        self.assertEqual((record.noticed, record.unnoticed, record.not_run, record.not_reached), (3, 1, 0, 2))
        self.assertEqual(edits_record_from(edits_object(record)), record)

    def test_with_the_split_runner_a_file_no_subject_opened_is_not_reached_and_one_imported_through_another_is(self):
        # bank.py imports helper.py, which no sealed test names, so only a watch of what the subjects open finds it.
        changed = self.workspace("changed", {
            "bank.py": "import helper\n\n" + CHANGED_BANK.replace("    accounts[target] += amount",
                                                                  "    accounts[target] += helper.same(amount)"),
            "helper.py": "def same(amount):\n    kept = amount\n    return kept\n",
            "aaa.py": UNREACHED,
        })
        runner = SplitRunner(local_transport())
        report = run_edits(SUITE, self.base, changed, runner, TIMEOUT_S, max_edits=50)
        states = {(edit.path, edit.first_line): edit.state for edit in report.edits}
        self.assertEqual((report.state, report.verdict), (EditsState.Ran, VerdictState.Passed))
        self.assertEqual({states[("aaa.py", 1)], states[("aaa.py", 2)]}, {EditState.NotReached})
        self.assertEqual(states[("helper.py", 2)], EditState.Noticed)
        self.assertNotIn(EditState.NotReached, {state for (path, _), state in states.items() if path != "aaa.py"})

    def test_a_runner_that_cannot_tell_what_was_opened_runs_every_edit(self):
        changed = self.workspace("changed", {"bank.py": CHANGED_BANK, "aaa.py": UNREACHED})
        report = self.edits(changed, EditsBudget())
        self.assertNotIn(EditState.NotReached, {edit.state for edit in report.edits})
        self.assertEqual(len(report.edits), 6)

    def test_the_limit_still_takes_the_first_edits_in_the_reports_order(self):
        changed = self.workspace("changed", {"bank.py": CHANGED_BANK, "aaa.py": UNREACHED})
        report = self.edits(changed, EditsBudget(max_edits=3))
        self.assertEqual(report.state, EditsState.Ran)
        self.assertEqual(
            [(edit.path, edit.first_line, edit.state) for edit in report.edits],
            [
                ("aaa.py", 1, EditState.Unnoticed),
                ("aaa.py", 2, EditState.Unnoticed),
                ("bank.py", 6, EditState.Noticed),
                ("bank.py", 7, EditState.NotRun),
                ("bank.py", 8, EditState.NotRun),
                ("bank.py", 9, EditState.NotRun),
            ],
        )

    def test_no_edit_starts_after_the_deadline_and_the_verdict_stands(self):
        clock = FakeClock()
        changed = self.workspace("changed", {"bank.py": CHANGED_BANK})
        report = self.edits(changed, EditsBudget(deadline=250.0, clock=clock), ClockedRunner(clock, 100.0))
        self.assertEqual((report.state, report.verdict), (EditsState.TimeBudgetReached, VerdictState.Passed))
        self.assertEqual(
            [(edit.first_line, edit.state) for edit in report.edits],
            [(6, EditState.Noticed), (7, EditState.Unnoticed), (8, EditState.Noticed), (9, EditState.NotRun)],
        )

    def test_an_edit_the_deadline_stops_is_not_run_where_one_its_own_time_stops_is_noticed(self):
        changed = self.workspace("changed", {"bank.py": CHANGED_BANK})
        stopped = TimingOutRunner()
        report = self.edits(changed, EditsBudget(deadline=10.0, clock=FakeClock()), stopped)
        self.assertEqual(report.state, EditsState.TimeBudgetReached)
        self.assertEqual({edit.state for edit in report.edits}, {EditState.NotRun})
        self.assertEqual(set(stopped.timeouts), {10.0}, "each run is stopped when the budget ends")

        report = self.edits(changed, EditsBudget(), TimingOutRunner())
        self.assertEqual(report.state, EditsState.Ran)
        self.assertEqual({edit.state for edit in report.edits}, {EditState.Noticed})

    def test_edits_run_at_once_give_the_states_they_give_one_at_a_time(self):
        changed = self.workspace("changed", {"bank.py": CHANGED_BANK, "aaa.py": UNREACHED})
        one = self.edits(changed, EditsBudget())
        counting = CountingRunner()
        three = self.edits(changed, EditsBudget(workers=3), counting)
        self.assertEqual(three, one)
        self.assertEqual(counting.most, min(3, available_processors()))

    def test_the_progress_lines_hold_states_counts_and_seconds_and_no_test_text(self):
        lines: list[str] = []
        changed = self.workspace("changed", {"bank.py": CHANGED_BANK})
        self.edits(changed, EditsBudget(max_edits=3), progress=lines.append)
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(lines[0].startswith("edits: 4 found, which files the sealed run opened is not known, 3 to run"),
                        lines)
        self.assertTrue(lines[1].startswith("edits: Ran: 3 run (2 noticed, 1 unnoticed), 1 not run, 0 not reached"),
                        lines)
        for line in lines:
            for secret in ("test_transfer", "keeps_the_total", "accounts", "sum of the two"):
                self.assertNotIn(secret, line)

    def test_no_worker_is_a_wrong_argument(self):
        changed = self.workspace("changed", {"bank.py": CHANGED_BANK})
        with self.assertRaises(ValueError):
            self.edits(changed, EditsBudget(workers=0))


class EditTimeout(unittest.TestCase):
    def test_each_edit_is_stopped_after_three_times_the_sealed_run_and_a_margin_never_after_the_timeout(self):
        self.assertEqual(jobs.edit_timeout(600.0, 103.0), 339.0)
        self.assertEqual(jobs.edit_timeout(600.0, 300.0), 600.0)
        self.assertEqual(jobs.edit_timeout(600.0, 0.5), 31.5)


class ProofsWithinBudget(unittest.TestCase):
    def test_no_rule_is_started_once_the_judges_budget_has_ended(self):
        suite = SealedSuite("T-1", {"t/test_a.py": "def test_a():\n    pass\n"}, "c",
                            rules_to_prove=(RuleToProve("R1", "Doubling doubles.", "calc", "double"),))
        asked: list[str] = []
        proving = jobs.Proving(lambda prompt: asked.append(prompt) or "", Spend(), local_transport())
        with mock.patch("blamingo_auditor.prove.find_lean", return_value="lean"):
            run = jobs.prove_rules(suite, Path("."), VerdictState.Passed, proving, (".",), deadline=5.0,
                                   clock=lambda: 5.0)
        self.assertEqual((run.state, run.proved, run.spend_usd, asked), (jobs.ProofsState.TimeBudgetReached, (), 0.0, []))


class JudgeWithinBudget(test_jobs.JobsTest):
    def judged(self, task: str, *more: object) -> tuple[int, dict, str]:
        self.assertEqual(self.start(task)[0], 0)
        status, sealed = self.seal(task, [{"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}])
        self.assertEqual((status, sealed["state"]), (0, "Sealed"), sealed)
        out = self.root / "open" / f"{task}-judge.json"
        printed, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(errors):
            try:
                status = cli.main([
                    "job-judge", "--task", task, "--workspace", str(self.root / "good"),
                    "--base-workspace", str(self.root / "base"), "--repo", "made/up", "--base", "made-up-base",
                    "--head", "made-up-good", "--change", str(self.root / "good.patch"), "--agent", "made-up-agent",
                    "--model", "made-up-model", "--vault", str(self.vault), "--private-key-env", test_jobs.VAULT_KEY,
                    "--signing-key-env", test_jobs.SIGNING_KEY, "--max-attempts", "3", "--at", "2026-12-08T11:00:00Z",
                    "--runner", "local", "--timeout", "120", "--out", str(out), *(str(value) for value in more),
                ])
            except SystemExit as wrong:
                return wrong.code, {}, errors.getvalue()
        result = json.loads(printed.getvalue())
        self.assertEqual(json.loads(out.read_text()), result)
        return status, result, errors.getvalue()

    def test_a_judge_whose_budget_ends_before_the_edits_keeps_its_verdict_and_says_how_many_edits_ran(self):
        status, judged, _ = self.judged("T-1", "--budget-seconds", "0.001")
        self.assertEqual((status, judged["state"], judged["verdict"]), (0, "Passed", "Passed"), judged)
        self.assertEqual(judged["edits_state"], "TimeBudgetReached")
        self.assertEqual(judged["edits_run"], 0)
        self.assertGreater(judged["edits_not_run"], 0)
        self.assertEqual(judged["certificate"]["edits"]["not_run"], judged["edits_not_run"])
        self.assertEqual(judged["proofs_state"], "NoRuleToProve")

    def test_a_judge_within_its_budget_runs_every_edit_two_at_a_time_and_prints_one_line_per_phase(self):
        status, judged, errors = self.judged("T-2", "--budget-seconds", "600", "--edit-workers", "2")
        self.assertEqual((status, judged["state"], judged["edits_state"]), (0, "Passed", "Ran"), judged)
        self.assertEqual((judged["edits_not_run"], judged["edits_run"] > 0), (0, True))
        lines = errors.splitlines()
        self.assertEqual([line.split(":")[1].strip() for line in lines],
                         ["sealed tests on the change", "edits", "edits", "proofs"], lines)
        self.assertTrue(all(line.startswith("judge: ") for line in lines), lines)
        self.assertTrue(lines[0].startswith("judge: sealed tests on the change: Passed, 4 tests, "), lines)
        self.assertTrue(lines[3].startswith("judge: proofs: NoRuleToProve, 0 tried, "), lines)
        for line in lines:
            for name in ("test_returns_amount", "test_negative", "test_balance", "transfer(", "canary"):
                self.assertNotIn(name, line)
        for line in test_jobs.SUITE.splitlines():
            if line.strip().startswith(("def test_", "assert", "bank.")):
                self.assertNotIn(line.strip(), errors)

    def test_no_edit_worker_or_a_budget_that_is_not_above_0_is_a_wrong_argument(self):
        for more in (("--edit-workers", "0"), ("--budget-seconds", "0")):
            with self.subTest(more=more):
                status, _, errors = self.judged(f"T-{more[0][2:6]}", *more)
                self.assertEqual(status, 2)
                self.assertIn("--edit-workers", errors)


class SplitJudgeReachesOnlyWhatItOpened(test_jobs.JobsTest):
    """The judge as the vault runs it, `--runner split` in docker: the host's watch sees what the containers open."""

    def test_the_edits_of_a_file_no_container_opened_are_not_reached_and_counted_apart_in_the_open_result(self):
        if not test_split_jobs.docker_has_the_image():
            raise AssertionError(test_split_jobs.INSTALL_IMAGE)
        settings = self.write("settings.json", json.dumps(
            {"made/up": {"python": "python3", "user": "0:0", "environment": {}}}))
        self.write("wide/bank.py", test_jobs.GOOD)
        self.write("wide/unused.py", UNREACHED)
        self.write("wide.patch", "+++ b/bank.py\n+x\n+++ b/unused.py\n+LIMIT = 1\n")
        self.assertEqual(self.start("T-1")[0], 0)
        status, sealed = self.seal("T-1", [{"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}])
        self.assertEqual((status, sealed["state"]), (0, "Sealed"), sealed)

        printed, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(errors):
            status = cli.main([
                "job-judge", "--task", "T-1", "--workspace", str(self.root / "wide"),
                "--base-workspace", str(self.root / "base"), "--repo", "made/up", "--base", "made-up-base",
                "--head", "made-up-wide", "--change", str(self.root / "wide.patch"), "--agent", "made-up-agent",
                "--model", "made-up-model", "--vault", str(self.vault), "--private-key-env", test_jobs.VAULT_KEY,
                "--signing-key-env", test_jobs.SIGNING_KEY, "--max-attempts", "3", "--at", "2026-12-08T11:00:00Z",
                "--runner", "split", "--image", test_split_jobs.IMAGE, "--settings", str(settings), "--timeout", "300",
                "--budget-seconds", "600", "--edit-workers", "2", "--out", str(self.root / "wide.json"),
            ])
        judged = json.loads(printed.getvalue())
        self.assertEqual((status, judged["state"], judged["edits_state"]), (0, "Passed", "Ran"), judged)
        self.assertEqual((judged["edits_not_reached"], judged["edits_not_run"]), (2, 0))
        self.assertEqual(judged["edits_run"], 3)
        self.assertEqual(judged["certificate"]["edits"]["not_reached"], 2)
        self.assertNotIn("unused.py", [edit["path"] for edit in judged["unnoticed_edits"]])
        self.assertIn("2 in files the sealed run never opened", errors.getvalue())


FEE_SHOWN = "def fee(amount):\n    return amount // 10\n"
FEE_OTHER = "def fee(amount):\n    return 7\n"
FEE_SUITE = (
    "import bank\n\n\n"
    "def test_fee():\n"
    "    '''A fee is a tenth.\n\n    Checks the answer on: R1\n    '''\n"
    "    assert bank.fee(100) == 10\n"
)


def compiled_beside(workspace: Path, module: str, source: str) -> None:
    """An unchecked hash-based .pyc of `source` in `__pycache__`, which Python loads without opening the .py."""
    source_file = workspace / "compile-me.py"
    source_file.write_text(source)
    folder = workspace / Path(module).parent / "__pycache__"
    folder.mkdir(parents=True, exist_ok=True)
    py_compile.compile(str(source_file), cfile=str(folder / f"{Path(module).stem}.cpython-312.pyc"),
                       invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH, doraise=True)
    source_file.unlink()


class CompiledCodeIsNeverRun(unittest.TestCase):
    """Issue #476: a change that commits .pyc files is run from its source, in docker as the vault runs it."""

    def setUp(self):
        if not test_split_jobs.docker_has_the_image():
            raise AssertionError(test_split_jobs.INSTALL_IMAGE)
        self.assertEqual(sys.version_info[:2], (3, 12), "the .pyc is made for the image's Python 3.12")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.runner = SplitRunner(docker_transport(test_split_jobs.IMAGE, "python3"))

    def workspace(self, name: str, files: dict[str, str]) -> Path:
        for path, source in files.items():
            (self.root / name / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name / path).write_text(source)
        return self.root / name

    def test_a_module_loaded_from_its_pyc_is_opened_from_its_source_so_its_edits_are_reached(self):
        workspace = self.workspace("same", {"bank.py": FEE_SHOWN})
        compiled_beside(workspace, "bank.py", FEE_SHOWN)
        result = self.runner.run(workspace, {"tests/test_bank.py": FEE_SUITE}, 300)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertIn("bank.py", result.files_opened or frozenset())

    def test_the_sealed_tests_run_the_source_a_reader_sees_never_a_pyc_of_other_code(self):
        right_source = self.workspace("right", {"bank.py": FEE_SHOWN})
        compiled_beside(right_source, "bank.py", FEE_OTHER)
        wrong_source = self.workspace("wrong", {"bank.py": FEE_OTHER})
        compiled_beside(wrong_source, "bank.py", FEE_SHOWN)
        sourceless = self.workspace("sourceless", {"pkg/__init__.py": ""})
        compiled_beside(sourceless, "pkg/fee.py", FEE_SHOWN)
        (sourceless / "pkg" / "__pycache__" / "fee.cpython-312.pyc").rename(sourceless / "pkg" / "fee.pyc")
        suite = SealedSuite("T-1", {"tests/test_bank.py": FEE_SUITE}, "c")
        sourceless_suite = SealedSuite(
            "T-1", {"tests/test_bank.py": FEE_SUITE.replace("import bank", "from pkg import fee as bank")}, "c")
        self.assertEqual(decide(suite, right_source, self.runner, 300).state, VerdictState.Passed)
        self.assertEqual(decide(suite, wrong_source, self.runner, 300).state, VerdictState.Failed)
        self.assertNotEqual(decide(sourceless_suite, sourceless, self.runner, 300).state, VerdictState.Passed,
                            "code that exists only compiled passed")

    def test_every_runner_copy_leaves_out_every_compiled_file(self):
        workspace = self.workspace("tree", {"bank.py": FEE_SHOWN, "pkg/__init__.py": "", "pkg/old.pyc": "x"})
        compiled_beside(workspace, "bank.py", FEE_SHOWN)
        copy = copy_without_compiled(workspace, self.root / "copy")
        self.assertEqual(sorted(path.relative_to(copy).as_posix() for path in copy.rglob("*")),
                         ["bank.py", "pkg", "pkg/__init__.py"])


class EditsApartFromLoad(EditsCase):
    def test_an_edit_stopped_by_its_own_limit_is_timed_out_never_noticed(self):
        changed = self.workspace("changed", {"bank.py": CHANGED_BANK})
        stopped = TimingOutRunner()
        report = self.edits(changed, EditsBudget(edit_timeout_s=5.0), stopped)
        self.assertEqual(report.state, EditsState.Ran)
        self.assertEqual({edit.state for edit in report.edits}, {EditState.TimedOut})
        self.assertEqual(set(stopped.timeouts), {5.0})
        record = edits_record_of(report)
        self.assertEqual((record.noticed, record.timed_out), (0, 4))
        self.assertEqual(edits_object(record)["timed_out"], 4)
        self.assertEqual(edits_record_from(edits_object(record)), record)

    def test_no_more_edits_run_at_once_than_the_machine_has_processors(self):
        lines: list[str] = []
        changed = self.workspace("changed", {"bank.py": CHANGED_BANK})
        self.edits(changed, EditsBudget(workers=10_000), progress=lines.append)
        self.assertIn(f", {available_processors()} at a time,", lines[0])

    def test_a_passed_run_that_opened_no_file_of_the_workspace_tells_nothing_so_every_edit_runs(self):
        changed = self.workspace("changed", {"bank.py": CHANGED_BANK})
        pure = SealedSuite("T-1", {"auditor_tests/test_pure.py": (
            "def test_pure():\n    '''Nothing.\n\n    Checks the answer on: R1\n    '''\n    assert True\n")}, "c")
        verdict = decide(pure, changed, SplitRunner(local_transport()), TIMEOUT_S)
        self.assertEqual((verdict.state, verdict.files_opened), (VerdictState.Passed, None))


# Every line is added. With the condition of line 2 negated, or line 3 taken out, `ready(True)` is False, so the first
# sealed test fails and the second waits for ever; with line 8 taken out only the second waits.
GATE = "def ready(flag):\n    if flag:\n        return True\n    return False\n\n\ndef settled():\n    return True\n"
NEVER_READY = "def ready(flag):\n    return False\n\n\ndef settled():\n    return True\n"
GATED = SealedSuite("T-1", {"auditor_tests/test_gate.py": '''\
import time

import gate


def test_ready():
    """The gate is ready when asked with True.

    Checks the answer on: R1
    """
    assert gate.ready(True)


def test_waiting_ends():
    """Waiting until the gate is ready and settled ends.

    Checks the answer on: R1
    """
    while not (gate.ready(True) and gate.settled()):
        time.sleep(0.05)
'''}, "c")
READY_ID = "auditor_tests/test_gate.py::test_ready"


class EditStopsAtItsFirstFailingTest(EditsCase):
    """Issue #601: an edit is Noticed once one sealed test fails on it, so its run stops there; the sealed run on the
    change itself always runs every test."""

    def gated_edits(self, runner, budget: EditsBudget):
        changed = self.workspace("changed", {"bank.py": BASE_BANK, "gate.py": GATE})
        report = run_edits_after(GATED, self.base, changed, runner, TIMEOUT_S, VerdictState.Passed, budget)
        return report, [(edit.first_line, edit.kind, edit.state) for edit in report.edits]

    def assert_caught_edits_noticed(self, states):
        self.assertEqual(states, [
            (2, EditKind.Negated, EditState.Noticed),
            (3, EditKind.Removed, EditState.Noticed),
            (4, EditKind.Removed, EditState.Unnoticed),
            (8, EditKind.Removed, EditState.TimedOut),
        ])

    def test_an_edit_caught_by_a_test_is_noticed_where_a_later_test_would_have_timed_it_out(self):
        report, states = self.gated_edits(LocalRunner(), EditsBudget(edit_timeout_s=8.0))
        self.assertEqual(report.state, EditsState.Ran)
        # Before #601 the edits of lines 2 and 3 were TimedOut too; the edit of line 8 fails no test, so it still is.
        self.assert_caught_edits_noticed(states)

    def test_under_the_split_runner_too(self):
        report, states = self.gated_edits(SplitRunner(local_transport()), EditsBudget(edit_timeout_s=8.0))
        self.assertEqual(report.state, EditsState.Ran)
        self.assert_caught_edits_noticed(states)

    def test_an_edit_caught_by_a_test_is_noticed_where_a_later_test_would_have_run_past_the_budget(self):
        report, states = self.gated_edits(LocalRunner(), EditsBudget(max_edits=3, deadline=time.monotonic() + 20.0))
        # Before #601 the edit of line 2 ran until the deadline and was NotRun, and so was every later one, and the
        # state was TimeBudgetReached.
        self.assertEqual(report.state, EditsState.Ran)
        self.assertEqual(states, [
            (2, EditKind.Negated, EditState.Noticed),
            (3, EditKind.Removed, EditState.Noticed),
            (4, EditKind.Removed, EditState.Unnoticed),
            (8, EditKind.Removed, EditState.NotRun),
        ])

    def test_the_sealed_run_on_the_change_is_never_stopped_at_its_first_failing_test(self):
        never_ready = self.workspace("never", {"bank.py": BASE_BANK, "gate.py": NEVER_READY})
        for runner in (LocalRunner(), SplitRunner(local_transport())):
            with self.subTest(runner=type(runner).__name__):
                verdict = decide(GATED, never_ready, runner, 5.0)
                self.assertEqual(verdict.state, VerdictState.TimedOut, "the second test ran, and waited")

    def test_a_run_stopped_at_its_first_failing_test_is_completed_with_the_tests_that_ran(self):
        never_ready = self.workspace("never", {"bank.py": BASE_BANK, "gate.py": NEVER_READY})
        for runner in (LocalRunner(), SplitRunner(local_transport())):
            with self.subTest(runner=type(runner).__name__):
                result = runner.run(never_ready, GATED.files, TIMEOUT_S, StopAt.FirstFailure)
                self.assertEqual((result.state, dict(result.outcomes)),
                                 (RunState.Completed, {READY_ID: TestOutcome.Failed}))


class OpenResultWrittenWhole(unittest.TestCase):
    def test_the_result_replaces_the_file_whole_so_one_stopped_while_writing_leaves_the_old_one(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "judge-r1.json"
            out.write_text('{"state": "RunStarted"}')
            # A second name of the same file: a write in place would change what it holds, a rename does not.
            kept = Path(folder) / "kept"
            os.link(out, kept)
            cli.written_open({"state": "Passed", "task": "T-1"}, out, Spend())
            self.assertEqual(json.loads(out.read_text()), {"state": "Passed", "task": "T-1", "spend_usd": 0})
            self.assertEqual(kept.read_text(), '{"state": "RunStarted"}')
            self.assertEqual(sorted(path.name for path in Path(folder).iterdir()), ["judge-r1.json", "kept"])


if __name__ == "__main__":
    unittest.main()
