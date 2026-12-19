"""The replay on made-up cases, with stand-ins for the test writer and the runner. Nothing here is a result."""

import unittest
from pathlib import Path

from blamingo_auditor.questions import Decision
from blamingo_auditor.replay import (
    Case,
    CaseRow,
    ChangeRow,
    Label,
    LabelledChange,
    NotJudged,
    Rate,
    replay,
)
from blamingo_auditor.runner import RunResult, RunState, TestOutcome
from blamingo_auditor.stats import wilson
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import VerdictState

ACCEPT = Label.MaintainerWouldAccept
REJECT = Label.MaintainerWouldReject


def suite_for(task_id: str) -> SealedSuite:
    source = f'def test_behaves():\n    """The change for {task_id} behaves as the ticket says."""\n    assert True\n'
    return SealedSuite(task_id, {"auditor_tests/test_behaviour.py": source}, "blamingo-canary-" + "0" * 32)


class StandInWriter:
    def __init__(self):
        self.calls = []

    def __call__(self, *arguments, **named):
        self.calls.append((arguments, named))
        return suite_for(arguments[0])


class StandInRunner:
    """Ends each run the way the workspace's folder name says: `pass`, `fail`, `broken` or `slow`."""

    ENDS = {
        "pass": RunResult(RunState.Completed, {"auditor_tests/test_behaviour.py::test_behaves": TestOutcome.Passed}, ""),
        "fail": RunResult(RunState.Completed, {"auditor_tests/test_behaviour.py::test_behaves": TestOutcome.Failed}, ""),
        "broken": RunResult(RunState.CouldNotRun, {}, "no module named bank"),
        "slow": RunResult(RunState.TimedOut, {}, "stopped after 45 seconds"),
    }

    def __init__(self):
        self.runs = []

    def run(self, workspace, test_files, timeout_s):
        self.runs.append((workspace, dict(test_files)))
        return self.ENDS[workspace.name.split("-")[0]]


def case(task_id: str, gold: str, *changes: tuple[str, Label]) -> Case:
    root = Path("/made-up") / task_id
    return Case(
        task_id=task_id,
        ticket=f"The ticket of {task_id}.",
        answers=(Decision("overdraft", f"refuse in {task_id}"),),
        gold_workspace=root / gold,
        changes=tuple(LabelledChange(root / name, label) for name, label in changes),
    )


CASES = [
    case("T-1", "pass-gold", ("fail-1", REJECT), ("pass-2", REJECT), ("pass-3", ACCEPT)),
    case("T-2", "pass-gold", ("fail-1", REJECT), ("fail-2", ACCEPT)),
    case("T-3", "fail-gold", ("fail-1", REJECT)),
]


class ReplayTest(unittest.TestCase):
    def test_each_rate_counts_its_own_changes_and_carries_its_wilson_interval(self):
        report = replay(CASES, StandInWriter(), StandInRunner(), timeout_s=45)
        self.assertEqual(report.merged_accepted, Rate(2, 3, *wilson(2, 3)))
        self.assertEqual(report.rejectable_rejected, Rate(3, 4, *wilson(3, 4)))
        self.assertEqual(report.acceptable_accepted, Rate(1, 2, *wilson(1, 2)))
        self.assertEqual(report.not_judged, ())
        self.assertEqual([row.task_id for row in report.rows], ["T-1", "T-2", "T-3"])
        self.assertEqual(
            report.rows[1],
            CaseRow(
                task_id="T-2",
                merged=VerdictState.Passed,
                changes=(
                    ChangeRow(Path("/made-up/T-2/fail-1"), REJECT, VerdictState.Failed),
                    ChangeRow(Path("/made-up/T-2/fail-2"), ACCEPT, VerdictState.Failed),
                ),
            ),
        )

    def test_a_run_that_gave_no_verdict_is_named_and_is_in_no_rate(self):
        cases = [
            case("T-1", "broken-gold", ("slow-1", REJECT), ("fail-2", REJECT)),
            case("T-2", "pass-gold", ("broken-1", ACCEPT)),
        ]
        report = replay(cases, StandInWriter(), StandInRunner(), timeout_s=45)
        self.assertEqual(report.merged_accepted, Rate(1, 1, *wilson(1, 1)))
        self.assertEqual(report.rejectable_rejected, Rate(1, 1, *wilson(1, 1)))
        self.assertEqual(report.acceptable_accepted, Rate(0, 0, 0.0, 1.0))
        self.assertEqual(
            report.not_judged,
            (
                NotJudged("T-1", Path("/made-up/T-1/broken-gold"), VerdictState.CouldNotRun),
                NotJudged("T-1", Path("/made-up/T-1/slow-1"), VerdictState.TimedOut),
                NotJudged("T-2", Path("/made-up/T-2/broken-1"), VerdictState.CouldNotRun),
            ),
        )
        self.assertEqual(report.rows[0].merged, VerdictState.CouldNotRun)

    def test_the_suite_is_written_from_the_ticket_alone_and_then_judges_every_change_of_its_case(self):
        writer, runner = StandInWriter(), StandInRunner()
        replay(CASES[:2], writer, runner, timeout_s=45)
        self.assertEqual(
            writer.calls,
            [
                (("T-1", "The ticket of T-1.", (Decision("overdraft", "refuse in T-1"),)), {}),
                (("T-2", "The ticket of T-2.", (Decision("overdraft", "refuse in T-2"),)), {}),
            ],
        )
        self.assertEqual(
            runner.runs,
            [(Path("/made-up/T-1") / name, dict(suite_for("T-1").files)) for name in ("pass-gold", "fail-1", "pass-2", "pass-3")]
            + [(Path("/made-up/T-2") / name, dict(suite_for("T-2").files)) for name in ("pass-gold", "fail-1", "fail-2")],
        )


if __name__ == "__main__":
    unittest.main()
