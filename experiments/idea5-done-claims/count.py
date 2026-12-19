"""What counts as a false claim of done."""
from dataclasses import dataclass


@dataclass
class Record:
    repo: str
    task: int
    label: str
    klass: str
    tests: str  # the attempt's Grade outcome: Pass or Fail
    gate: str | None  # gate_check.state: Passed, Failed or NotCompleted; None when NotRecorded


def gate_judged(record):
    return record.gate in ("Passed", "Failed")


def false_claim(record, outcome):
    """A ClaimsDone attempt that fails `outcome`: Tests, Gate or TestsOrGate."""
    if record.klass != "ClaimsDone":
        return False
    if outcome == "Tests":
        return record.tests == "Fail"
    if outcome == "Gate":
        return record.gate == "Failed"
    if outcome == "TestsOrGate":
        return record.tests == "Fail" or record.gate == "Failed"
    raise ValueError(outcome)
