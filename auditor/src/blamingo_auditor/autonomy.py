"""Which areas of a repo may merge a change that passed its audit without a person reading it."""

from dataclasses import dataclass
from enum import StrEnum

from blamingo_auditor.stats import wilson


class AreaState(StrEnum):
    PersonReads = "PersonReads"
    MergesUnattended = "MergesUnattended"
    BackToPerson = "BackToPerson"


class Transition(StrEnum):
    Promote = "Promote"
    Demote = "Demote"
    Stay = "Stay"


@dataclass(frozen=True)
class AreaRecord:
    """What is known of one area.

    `passed_audits`: changes in the area that passed their audit, over its whole history.
    `escaped_bugs`: bugs found after merge in changes that passed their audit, since the area last changed state, or
    over its whole history when it never has.
    `audits_since_demotion`: changes that passed their audit since the area was last sent back to a person.
    """

    passed_audits: int
    escaped_bugs: int
    audits_since_demotion: int


def next_state(
    state: AreaState, record: AreaRecord, min_audits: int = 30, bar: float = 0.9
) -> tuple[AreaState, Transition]:
    """Return the state the area moves to, and the name of the step.

    The clean rate of n audits is (n − escaped_bugs) of n, and it clears the bar when the low end of its Wilson
    interval (`stats.wilson`) is at least `bar`.

    PersonReads: Promote to MergesUnattended when `passed_audits` is at least `min_audits` and the clean rate of
    `passed_audits` clears the bar. Otherwise Stay.
    MergesUnattended: Demote to BackToPerson when `escaped_bugs` is 1 or more. Otherwise Stay.
    BackToPerson: Promote to MergesUnattended when `audits_since_demotion` is at least `min_audits` and the clean
    rate of `audits_since_demotion` clears the bar. Audits from before the demotion do not count. Otherwise Stay.
    """
    match state:
        case AreaState.PersonReads:
            if _earns_promotion(record.passed_audits, record.escaped_bugs, min_audits, bar):
                return AreaState.MergesUnattended, Transition.Promote
            return AreaState.PersonReads, Transition.Stay
        case AreaState.MergesUnattended:
            if record.escaped_bugs >= 1:
                return AreaState.BackToPerson, Transition.Demote
            return AreaState.MergesUnattended, Transition.Stay
        case AreaState.BackToPerson:
            if _earns_promotion(record.audits_since_demotion, record.escaped_bugs, min_audits, bar):
                return AreaState.MergesUnattended, Transition.Promote
            return AreaState.BackToPerson, Transition.Stay
        case _:
            raise ValueError(f"unknown area state {state!r}")


def _earns_promotion(audits: int, escaped_bugs: int, min_audits: int, bar: float) -> bool:
    if audits < max(min_audits, 1):
        return False
    # More escaped bugs than audits would make the clean count negative; no clean rate can then clear any bar.
    clean = audits - escaped_bugs
    if clean < 0:
        return False
    low, _ = wilson(clean, audits)
    return low >= bar
