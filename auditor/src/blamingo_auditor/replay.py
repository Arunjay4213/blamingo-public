"""The auditor audited: its verdicts on a repo's merged pull requests, where what a maintainer would say is known."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from blamingo_auditor.questions import Decision
from blamingo_auditor.runner import Runner
from blamingo_auditor.stats import wilson
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import VerdictState, decide


class Label(StrEnum):
    MaintainerWouldAccept = "MaintainerWouldAccept"
    MaintainerWouldReject = "MaintainerWouldReject"


@dataclass(frozen=True)
class LabelledChange:
    """A change other than the merged one, as a workspace with it applied, and what a maintainer would say of it."""

    workspace: Path
    label: Label


@dataclass(frozen=True)
class Case:
    """One merged pull request: its ticket, the answers a person gave, and the changes to judge.

    `gold_workspace` is the repo with the change the team merged.
    """

    task_id: str
    ticket: str
    answers: tuple[Decision, ...]
    gold_workspace: Path
    changes: tuple[LabelledChange, ...]


# Called with a case's task id, ticket and answers, and with nothing that holds a workspace.
SuiteWriter = Callable[[str, str, tuple[Decision, ...]], SealedSuite]


class RateState(StrEnum):
    Measured = "Measured"
    NotMeasured = "NotMeasured"


@dataclass(frozen=True)
class Rate:
    """`passed` of `total`, with the 95% Wilson interval `low` to `high`. With a total of 0 the interval is 0 to 1."""

    passed: int
    total: int
    low: float
    high: float

    @property
    def state(self) -> RateState:
        """NotMeasured when no case counted, so that 0 of 0 is not read as a rate of zero."""
        return RateState.Measured if self.total else RateState.NotMeasured


@dataclass(frozen=True)
class ChangeRow:
    workspace: Path
    label: Label
    state: VerdictState


@dataclass(frozen=True)
class CaseRow:
    """One case: the verdict on the merged change, and one row per labelled change in the case's order."""

    task_id: str
    merged: VerdictState
    changes: tuple[ChangeRow, ...]


@dataclass(frozen=True)
class NotJudged:
    """A run that gave no verdict on its change. `state` is CouldNotRun or TimedOut."""

    task_id: str
    workspace: Path
    state: VerdictState


@dataclass(frozen=True)
class ReplayReport:
    """The auditor's rates on merged history.

    `merged_accepted`: merged changes the suite Passed, of those it Passed or Failed.
    `rejectable_rejected`: changes labelled MaintainerWouldReject the suite Failed, of those it Passed or Failed.
    `acceptable_accepted`: changes labelled MaintainerWouldAccept the suite Passed, of those it Passed or Failed.
    `not_judged`: every run that ended CouldNotRun or TimedOut, in the order run. None of them is in a rate.
    `rows`: one per case, in the order given.
    """

    merged_accepted: Rate
    rejectable_rejected: Rate
    acceptable_accepted: Rate
    not_judged: tuple[NotJudged, ...]
    rows: tuple[CaseRow, ...]


def replay(cases: Sequence[Case], write: SuiteWriter, runner: Runner, timeout_s: float) -> ReplayReport:
    """Judge every case's changes with a suite written from its ticket alone, and report the rates.

    Per case, `write` is called once with the task id, the ticket and the answers.
    The suite it returns is decided (`verdict.decide`) on the gold workspace and then on each labelled change in order.
    An exception from `write` is not caught: a case with no suite stops the replay.
    """
    merged = _Tally()
    rejectable = _Tally()
    acceptable = _Tally()
    not_judged: list[NotJudged] = []
    rows: list[CaseRow] = []

    def judge(case: Case, suite: SealedSuite, workspace: Path, tally: "_Tally", accepting: bool) -> VerdictState:
        state = decide(suite, workspace, runner, timeout_s).state
        match state:
            case VerdictState.Passed:
                tally.add(hit=accepting)
            case VerdictState.Failed:
                tally.add(hit=not accepting)
            case VerdictState.CouldNotRun | VerdictState.TimedOut:
                not_judged.append(NotJudged(case.task_id, workspace, state))
        return state

    for case in cases:
        suite = write(case.task_id, case.ticket, case.answers)
        merged_state = judge(case, suite, case.gold_workspace, merged, accepting=True)
        change_rows = []
        for change in case.changes:
            match change.label:
                case Label.MaintainerWouldAccept:
                    state = judge(case, suite, change.workspace, acceptable, accepting=True)
                case Label.MaintainerWouldReject:
                    state = judge(case, suite, change.workspace, rejectable, accepting=False)
            change_rows.append(ChangeRow(change.workspace, change.label, state))
        rows.append(CaseRow(case.task_id, merged_state, tuple(change_rows)))

    return ReplayReport(
        merged_accepted=merged.rate(),
        rejectable_rejected=rejectable.rate(),
        acceptable_accepted=acceptable.rate(),
        not_judged=tuple(not_judged),
        rows=tuple(rows),
    )


@dataclass
class _Tally:
    passed: int = 0
    total: int = 0

    def add(self, hit: bool) -> None:
        self.total += 1
        if hit:
            self.passed += 1

    def rate(self) -> Rate:
        if self.total == 0:
            return Rate(0, 0, 0.0, 1.0)
        return Rate(self.passed, self.total, *wilson(self.passed, self.total))
