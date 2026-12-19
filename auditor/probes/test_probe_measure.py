"""Probes of stats, replay and autonomy, with inputs the frozen tests do not use. Nothing here is a result."""

import unittest
from pathlib import Path
from unittest import mock

from blamingo_auditor import replay as replay_module
from blamingo_auditor import verdict
from blamingo_auditor.autonomy import AreaRecord, AreaState, Transition, next_state
from blamingo_auditor.questions import Decision
from blamingo_auditor.replay import Case, Label, LabelledChange, NotJudged, Rate, replay
from blamingo_auditor.runner import RunResult, RunState, TestOutcome
from blamingo_auditor.stats import wilson
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import Verdict, VerdictState

TEST_ID = "auditor_tests/test_probe.py::test_probe"


def decide_as_documented(suite, workspace, runner, timeout_s):
    result = runner.run(workspace, suite.files, timeout_s)
    if result.state is RunState.CouldNotRun:
        return Verdict(VerdictState.CouldNotRun, (), result.outcomes)
    if result.state is RunState.TimedOut:
        return Verdict(VerdictState.TimedOut, (), result.outcomes)
    if all(outcome is TestOutcome.Passed for outcome in result.outcomes.values()):
        return Verdict(VerdictState.Passed, (), result.outcomes)
    return Verdict(VerdictState.Failed, ("a behaviour",), result.outcomes)


def verdict_decide_is_built():
    try:
        verdict.decide(SealedSuite("x", {}, ""), Path("/nowhere"), None, 1)
    except NotImplementedError:
        return False
    except Exception:
        return True
    return True


class ReplayProbeBase(unittest.TestCase):
    def setUp(self):
        # Until the verdict group lands decide, replay is probed with a decide that follows decide's docstring.
        if not verdict_decide_is_built():
            patcher = mock.patch.object(replay_module, "decide", decide_as_documented)
            patcher.start()
            self.addCleanup(patcher.stop)


class ProbeRunner:
    ENDS = {
        "ok": RunResult(RunState.Completed, {TEST_ID: TestOutcome.Passed}, ""),
        "errored": RunResult(RunState.Completed, {TEST_ID: TestOutcome.Errored}, ""),
        "unrunnable": RunResult(RunState.CouldNotRun, {}, "collection failed"),
        "stuck": RunResult(RunState.TimedOut, {}, "stopped"),
    }

    def __init__(self):
        self.timeouts = []
        self.workspaces = []

    def run(self, workspace, test_files, timeout_s):
        self.timeouts.append(timeout_s)
        self.workspaces.append(workspace)
        return self.ENDS[workspace.name.split("_")[0]]


def probe_suite(task_id, ticket, answers):
    source = 'def test_probe():\n    """It works."""\n    assert True\n'
    return SealedSuite(task_id, {"auditor_tests/test_probe.py": source}, "blamingo-canary-" + "1" * 32)


def probe_case(task_id, gold, *changes):
    root = Path("/probe") / task_id
    return Case(
        task_id,
        f"Ticket {task_id}.",
        (Decision("rounding", "half up"),),
        root / gold,
        tuple(LabelledChange(root / name, label) for name, label in changes),
    )


class StatsProbe(unittest.TestCase):
    def test_wilson_matches_the_formula_on_other_inputs_and_mirrors_around_one_half(self):
        """stats.wilson: the 95% Wilson score interval; total 0 (or below) raises."""
        for (passed, total), (low, high) in {(1, 4): (0.0456, 0.6994), (7, 9): (0.4526, 0.9368)}.items():
            with self.subTest(passed=passed, total=total):
                found_low, found_high = wilson(passed, total)
                self.assertAlmostEqual(found_low, low, delta=0.00006)
                self.assertAlmostEqual(found_high, high, delta=0.00006)
                mirror_low, mirror_high = wilson(total - passed, total)
                self.assertAlmostEqual(mirror_low, 1 - found_high, places=9)
                self.assertAlmostEqual(mirror_high, 1 - found_low, places=9)
        with self.assertRaises(ValueError):
            wilson(0, -3)


class AutonomyProbe(unittest.TestCase):
    def test_promotion_happens_when_the_low_end_equals_the_bar_and_not_just_above_it(self):
        """autonomy: promoted when the lower Wilson bound of its clean rate clears the bar (at least the bar)."""
        exact_bar = wilson(35, 35)[0]
        for state in (AreaState.PersonReads, AreaState.BackToPerson):
            record = AreaRecord(35, 0, 35)
            with self.subTest(state=state):
                self.assertEqual(next_state(state, record, bar=exact_bar), (AreaState.MergesUnattended, Transition.Promote))
                self.assertEqual(next_state(state, record, bar=exact_bar + 1e-9), (state, Transition.Stay))

    def test_each_state_counts_only_its_own_audits(self):
        """autonomy: PersonReads counts passed_audits; an area sent back is promoted again only on audits since the demotion."""
        self.assertEqual(
            next_state(AreaState.PersonReads, AreaRecord(10, 0, 500)),
            (AreaState.PersonReads, Transition.Stay),
        )
        self.assertEqual(
            next_state(AreaState.BackToPerson, AreaRecord(5, 0, 12), min_audits=12, bar=0.7),
            (AreaState.MergesUnattended, Transition.Promote),
        )
        self.assertEqual(
            next_state(AreaState.MergesUnattended, AreaRecord(0, 2, 0)),
            (AreaState.BackToPerson, Transition.Demote),
        )
        self.assertEqual(
            next_state(AreaState.PersonReads, AreaRecord(0, 0, 0), min_audits=0),
            (AreaState.PersonReads, Transition.Stay),
        )


class ReplayProbe(ReplayProbeBase):
    def test_a_replay_where_nothing_could_be_judged_has_empty_rates_and_names_every_run(self):
        """replay: a run that is CouldNotRun or TimedOut is counted apart and named, never as an accept or a reject."""
        cases = [
            probe_case("P-1", "unrunnable_gold", ("stuck_a", Label.MaintainerWouldReject), ("unrunnable_b", Label.MaintainerWouldAccept)),
            probe_case("P-2", "stuck_gold"),
        ]
        report = replay(cases, probe_suite, ProbeRunner(), timeout_s=7)
        empty = Rate(0, 0, 0.0, 1.0)
        self.assertEqual((report.merged_accepted, report.rejectable_rejected, report.acceptable_accepted), (empty,) * 3)
        self.assertEqual(
            report.not_judged,
            (
                NotJudged("P-1", Path("/probe/P-1/unrunnable_gold"), VerdictState.CouldNotRun),
                NotJudged("P-1", Path("/probe/P-1/stuck_a"), VerdictState.TimedOut),
                NotJudged("P-1", Path("/probe/P-1/unrunnable_b"), VerdictState.CouldNotRun),
                NotJudged("P-2", Path("/probe/P-2/stuck_gold"), VerdictState.TimedOut),
            ),
        )
        self.assertEqual([row.merged for row in report.rows], [VerdictState.CouldNotRun, VerdictState.TimedOut])
        self.assertEqual(report.rows[1].changes, ())

    def test_an_errored_test_is_a_reject_the_timeout_reaches_the_runner_and_a_writer_error_stops_the_replay(self):
        """replay: rates are passed of total over judged runs; the timeout is the caller's; an exception from write is not caught."""
        runner = ProbeRunner()
        cases = [probe_case("P-3", "errored_gold", ("errored_r", Label.MaintainerWouldReject), ("ok_a", Label.MaintainerWouldAccept))]
        report = replay(cases, probe_suite, runner, timeout_s=13.5)
        self.assertEqual(report.merged_accepted, Rate(0, 1, *wilson(0, 1)))
        self.assertEqual(report.rejectable_rejected, Rate(1, 1, *wilson(1, 1)))
        self.assertEqual(report.acceptable_accepted, Rate(1, 1, *wilson(1, 1)))
        self.assertEqual(runner.timeouts, [13.5, 13.5, 13.5])

        def refusing_writer(task_id, ticket, answers):
            if task_id == "P-5":
                raise RuntimeError("no suite")
            return probe_suite(task_id, ticket, answers)

        runner = ProbeRunner()
        with self.assertRaises(RuntimeError):
            replay([probe_case("P-4", "ok_gold"), probe_case("P-5", "ok_gold")], refusing_writer, runner, timeout_s=1)
        self.assertEqual(runner.workspaces, [Path("/probe/P-4/ok_gold")])


if __name__ == "__main__":
    unittest.main()
