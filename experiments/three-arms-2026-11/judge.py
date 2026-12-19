"""The verdicts of #267 by the bars of PLAN.md section 4, read from `compare --json` files. It reads the gap and the
permutation test p that compare printed and recomputes neither.

  condition0 <A against C, outcome Tests>       C against A on the team's tests: Holds or Fails
  b <A against B, any outcome> <check>           B against A: Raises, Lowers, Flat or CannotTell; Flat only where the
                                                measure's known-effect check held on that repo: condition 0 for the
                                                team's tests (outcome Tests), the pilot's P1 for the visible measure

Usage: python3 -I judge.py condition0 <compare.json>
       python3 -I judge.py b <compare.json> Holds|Fails"""

import json
import sys
from enum import Enum
from pathlib import Path

GAP_BAR = 6
FLAT_BAR = 2
P_BAR = 0.05


class Condition0(Enum):
    HOLDS = "Holds"
    FAILS = "Fails"


class BVerdict(Enum):
    RAISES = "Raises"
    LOWERS = "Lowers"
    FLAT = "Flat"
    CANNOT_TELL = "CannotTell"


def gap_and_p(compare_file: Path) -> tuple[str, str, int, float, int]:
    data = json.loads(compare_file.read_text())
    first, second = data["arms"][0], data["arms"][1]
    against = data["against_first_arm"][second]
    return first, second, against["attempts_passed_gap"], against["permutation_test_p"], data["matched_cells"]


def condition0(gap: int, p: float) -> Condition0:
    return Condition0.HOLDS if abs(gap) >= GAP_BAR and p <= P_BAR else Condition0.FAILS


def b_verdict(gap: int, p: float, known_effect_check: Condition0) -> BVerdict:
    if gap >= GAP_BAR and p <= P_BAR:
        return BVerdict.RAISES
    if gap <= -GAP_BAR and p <= P_BAR:
        return BVerdict.LOWERS
    if abs(gap) <= FLAT_BAR and known_effect_check is Condition0.HOLDS:
        return BVerdict.FLAT
    return BVerdict.CANNOT_TELL


mode, compare_file = sys.argv[1], Path(sys.argv[2])
first, second, gap, p, matched = gap_and_p(compare_file)
outcome = json.loads(compare_file.read_text())["outcome"]
print(f"{second} against {first}, outcome {outcome}: gap {gap:+d} attempts on {matched} matched cells, permutation p {p:.4f}")
if mode == "condition0":
    if outcome != "Tests":
        sys.exit("condition 0 is judged on the outcome Tests only")
    print(f"condition 0: {condition0(gap, p).value} (|gap| >= {GAP_BAR} and p <= {P_BAR})")
elif mode == "b":
    verdict = b_verdict(gap, p, Condition0(sys.argv[3]))
    print(f"B: {verdict.value} (raises: gap >= +{GAP_BAR} and p <= {P_BAR}; lowers: gap <= -{GAP_BAR} and p <= {P_BAR}; "
          f"flat: |gap| <= {FLAT_BAR} where the known-effect check held; otherwise cannot tell)")
else:
    sys.exit(__doc__)
