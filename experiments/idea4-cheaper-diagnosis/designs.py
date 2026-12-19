"""The full design and two cheaper designs for proving a fix, and the cheaper way to set the per-area labels.

A task holds, per arm, one cell per attempt number 1..R in the order the attempts would be run. A cell is
("P" | "F" | "E", cost or None) for a Graded pass, a Graded fail or an attempt with no grade, or None when no attempt
was stored for that number. Every cell that a design runs counts as one attempt, graded or not.
"""

import random
import sys
from math import sqrt
from pathlib import Path
from statistics import NormalDist

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "engine" / "src"))

from blamingo_engine.prove import (COST_TEST_LEVEL, COST_TOLERANCE, MIN_MATCHED_SHARE, MIN_POWER, MIN_ROUNDS,  # noqa: E402
                                   NOISE_LEVEL, PASS_TEST_LEVEL, POWER_RUNS, POWER_SEED, never_to_always)
from blamingo_engine.report import permutation_test_p, sign_test_p  # noqa: E402
from blamingo_engine.result import merge_rule_label  # noqa: E402
from blamingo_engine.states import VERDICT_OF, VerdictReason  # noqa: E402

BASE, FIX = "base", "fix"
FULL, ADAPTIVE, SEQUENTIAL = "Full", "OneThenMoreWhereArmsDiffer", "GroupSequential"

# Group sequential design: looks after round 2 and after round 3 of 3. Round 2 is the first look because the accept
# rule needs 2 rounds. The first look spends the Lan-DeMets O'Brien-Fleming share of the two-sided 0.05 at
# information 2/3; the last look gets the rest. P(accept) <= alpha_1 + alpha_2 = 0.05 under no effect for any two
# valid p-values, whatever their correlation, so no joint distribution is needed.
SEQ_INFORMATION = 2 / 3
SEQ_ALPHA_1 = 2 * (1 - NormalDist().cdf(NormalDist().inv_cdf(1 - PASS_TEST_LEVEL / 2) / sqrt(SEQ_INFORMATION)))
SEQ_ALPHA_2 = PASS_TEST_LEVEL - SEQ_ALPHA_1


def graded(cell) -> bool:
    return cell is not None and cell[0] in "PF"


def passes(cells) -> int:
    return sum(1 for c in cells if c[0] == "P")


def stratum(task: dict, numbers: list[int]) -> tuple[tuple[int, int, int], list[int]] | None:
    """(matched attempts per arm, base passes, fix passes) over the numbers graded in both arms, and those numbers."""
    matched = [n for n in numbers if graded(task[BASE][n - 1]) and graded(task[FIX][n - 1])]
    if not matched:
        return None
    return (len(matched), passes(task[BASE][n - 1] for n in matched), passes(task[FIX][n - 1] for n in matched)), matched


def stored(task: dict, arm: str, numbers) -> set:
    return {(task["id"], arm, n) for n in numbers if task[arm][n - 1] is not None}


def full_design(tasks: list[dict], rounds: int) -> dict:
    """Every task, every round, both arms; the engine's test, stratified by task."""
    numbers = list(range(1, rounds + 1))
    run, strata, matched = set(), [], {}
    for t in tasks:
        run |= stored(t, BASE, numbers) | stored(t, FIX, numbers)
        s = stratum(t, numbers)
        if s:
            strata.append(s[0])
            matched[t["id"]] = s[1]
    return {"run": run, "strata": strata, "matched": matched, "planned_cells": len(tasks) * rounds,
            "level": PASS_TEST_LEVEL, "rounds": rounds, "stopped_at_round": rounds}


def adaptive_design(tasks: list[dict], rounds: int) -> dict:
    """Attempt 1 of every task in both arms; attempts 2..R in both arms only on tasks whose two first attempts did not
    give the same grade.

    The test is the engine's permutation test with one stratum per (task, stage). Whether a task goes on depends only
    on the two first grades as a pair, not on which arm had which, so under no effect the two arm labels of stage 1
    are still equally likely, and the attempts of stage 2 are exchangeable among themselves. Pooling stage 1 and
    stage 2 of a task into one stratum, as the engine does for a full design, would not be exact: knowing that the two
    first grades differ makes a split of the passes across arms more likely than the hypergeometric says.
    """
    run, strata, matched, planned = set(), [], {}, 0
    for t in tasks:
        run |= stored(t, BASE, [1]) | stored(t, FIX, [1])
        planned += 1
        first = stratum(t, [1])
        numbers = []
        if first:
            strata.append(first[0])
            numbers += first[1]
        same_first = first is not None and t[BASE][0][0] == t[FIX][0][0]
        if not same_first and rounds > 1:
            later = list(range(2, rounds + 1))
            run |= stored(t, BASE, later) | stored(t, FIX, later)
            planned += len(later)
            second = stratum(t, later)
            if second:
                strata.append(second[0])
                numbers += second[1]
        if numbers:
            matched[t["id"]] = numbers
    return {"run": run, "strata": strata, "matched": matched, "planned_cells": planned,
            "level": PASS_TEST_LEVEL, "rounds": rounds, "stopped_at_round": None}


def gain(strata: list[tuple[int, int, int]]) -> tuple[int, float]:
    return sum(f - b for _, b, f in strata), permutation_test_p(strata)


def sequential_design(tasks: list[dict], rounds: int) -> dict:
    """Rounds 1 and 2 first. Stop and accept at that look when the gap is above 0 and p <= SEQ_ALPHA_1; stop for no
    gain when the gap is 0 or below; otherwise run round 3 and accept when p <= SEQ_ALPHA_2. Needs 3 rounds; with
    fewer it is the full design. Stopping for no gain never adds a chance to accept, so it does not raise the false
    accept rate."""
    if rounds < 3:
        return full_design(tasks, rounds)
    first = full_design(tasks, 2)
    gap, p = gain(first["strata"])
    if gap <= 0 or p <= SEQ_ALPHA_1:
        return {**first, "level": SEQ_ALPHA_1, "planned_rounds": rounds}
    return {**full_design(tasks, rounds), "level": SEQ_ALPHA_2}


DESIGNS = {FULL: full_design, ADAPTIVE: adaptive_design, SEQUENTIAL: sequential_design}


def simulate_tasks(rng: random.Random, shares: list[tuple[float, float]], rounds: int) -> list[dict]:
    """Tasks whose attempts are drawn on their own from (base share, fix share); every attempt Graded, cost 1."""
    def draw(share: float) -> list:
        return [("P" if rng.random() < share else "F", 1.0) for _ in range(rounds)]
    return [{"id": f"t{i:03d}", BASE: draw(b), FIX: draw(f)} for i, (b, f) in enumerate(shares)]


def accepts(design: dict) -> bool:
    gap, p = gain(design["strata"])
    return gap > 0 and p <= design["level"]


def design_power(name: str, shares: list[float], rounds: int, runs: int = POWER_RUNS, seed: int = POWER_SEED) -> float:
    """The share of simulated runs of the design in which the pass rate condition holds, under the rule's effect
    NeverToAlways and with the baseline pass shares given, as prove.power does for the full design."""
    rng = random.Random(seed)
    pairs = list(zip(shares, never_to_always(shares)))
    return sum(accepts(DESIGNS[name](simulate_tasks(rng, pairs, rounds), rounds)) for _ in range(runs)) / runs


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 6) if values else None


def verdict(tasks: list[dict], design: dict, name: str, settings_ok: bool, min_tasks: int,
            base_cells_run: set) -> dict:
    """The accept rule of prove.judge, applied to what the design ran. Every condition is the engine's, with two
    readings for a design that does not run every cell: EnoughRounds asks for the planned rounds, and
    EnoughMatchedCells is over the cells the design planned to run. Power is the power of this design."""
    by_id = {t["id"]: t for t in tasks}
    matched = design["matched"]
    gap, p = gain(design["strata"])
    costs = {arm: [by_id[t][arm][n - 1][1] for t, ns in matched.items() for n in ns
                   if by_id[t][arm][n - 1][1] is not None] for arm in (BASE, FIX)}
    cost_base, cost_fix = _mean(costs[BASE]), _mean(costs[FIX])
    higher = lower = 0
    for t, ns in matched.items():
        per = [_mean([by_id[t][arm][n - 1][1] for n in ns if by_id[t][arm][n - 1][1] is not None]) for arm in (BASE, FIX)]
        if None not in per:
            higher += per[1] > per[0]
            lower += per[1] < per[0]
    cost_known = cost_base is not None and cost_fix is not None and cost_base > 0
    matched_cells = sum(len(ns) for ns in matched.values())
    data = [(settings_ok, VerdictReason.SETTINGS_DIFFER),
            (len(matched) >= min_tasks, VerdictReason.TOO_FEW_TASKS),
            (design.get("planned_rounds", design["rounds"]) >= MIN_ROUNDS, VerdictReason.TOO_FEW_ROUNDS),
            (design["planned_cells"] and matched_cells / design["planned_cells"] >= MIN_MATCHED_SHARE,
             VerdictReason.TOO_FEW_MATCHED_CELLS),
            (cost_known, VerdictReason.COST_NOT_MEASURED)]
    power = None
    failed = next((reason for holds, reason in data if not holds), None)
    if failed:
        reason = failed
    else:
        cost_change = cost_fix / cost_base - 1
        cost_p = sign_test_p(lower, higher)
        gain_ok = gap > 0 and p <= design["level"]
        cost_rise = cost_change > COST_TOLERANCE and higher > lower and cost_p <= COST_TEST_LEVEL
        if not gain_ok:
            seen: dict[str, list] = {}
            for tid, arm, n in base_cells_run:
                if arm == BASE and tid in matched and graded(by_id[tid][BASE][n - 1]):
                    seen.setdefault(tid, []).append(by_id[tid][BASE][n - 1])
            shares = [passes(seen[t]) / len(seen[t]) if seen.get(t) else 0.0 for t in matched]
            power = design_power(name, shares, design.get("planned_rounds", design["rounds"]))
            cheaper = p > NOISE_LEVEL and cost_change < -COST_TOLERANCE and lower > higher and cost_p <= COST_TEST_LEVEL
            if gap < 0 and p <= PASS_TEST_LEVEL:
                reason = VerdictReason.PASS_RATE_LOWER
            elif power < MIN_POWER:
                reason = VerdictReason.TOO_LITTLE_POWER_TO_RULE_OUT_A_GAIN
            elif cheaper:
                reason = VerdictReason.SAME_PASS_RATE_LOWER_COST
            elif gap > 0 and p <= NOISE_LEVEL:
                reason = VerdictReason.GAIN_NOT_ESTABLISHED
            else:
                reason = VerdictReason.NO_PASS_RATE_GAIN
        elif cost_rise:
            reason = VerdictReason.PASS_RATE_HIGHER_COST_HIGHER
        else:
            reason = VerdictReason.PASS_RATE_HIGHER_COST_NOT_HIGHER
    return {"verdict": str(VERDICT_OF[reason]), "reason": str(reason), "gap": gap, "p": p, "level": design["level"],
            "power": power, "matched_tasks": len(matched), "matched_cells": matched_cells}


def _labels_possible(known_pass: int, known_total: int, open_tasks: int, can_be_absent: int) -> set[str]:
    """Every label the area can still end with: each open task ends passed, failed, or (if it has no grade yet)
    with no grade at all."""
    out = set()
    for a in range(open_tasks + 1):
        for b in range(open_tasks - a + 1):
            if open_tasks - a - b <= can_be_absent:
                out.add(merge_rule_label(known_pass + a, known_total + a + b))
    return out


def _task_state(cells: list, ran: set, task_id: str, arm: str) -> tuple[str, int | None]:
    """("fail" | "pass" | "none" | "open", next number to run). A task passes only when every graded attempt passed."""
    seen = [cells[n - 1] for n in range(1, len(cells) + 1) if (task_id, arm, n) in ran and graded(cells[n - 1])]
    if any(c[0] == "F" for c in seen):
        return "fail", None
    left = [n for n in range(1, len(cells) + 1) if cells[n - 1] is not None and (task_id, arm, n) not in ran]
    if not left:
        return ("pass" if seen else "none"), None
    return "open", left[0]


def curtailed_labels(tasks: list[dict], arm: str, area_of: dict[str, str], ran: set) -> tuple[dict[str, str], set]:
    """The per-area labels of one arm with the fewest added attempts this procedure finds: an area's label is final
    as soon as every way its open tasks can still end gives the same label, and until then the next attempt of its
    first open task is run. The label is the one the full design gives on this arm's own cells, by construction."""
    ran = set(ran)
    by_area: dict[str, list[dict]] = {}
    for t in tasks:
        by_area.setdefault(area_of[t["id"]], []).append(t)
    labels = {}
    for area, members in sorted(by_area.items()):
        while True:
            states = [(t, *_task_state(t[arm], ran, t["id"], arm)) for t in sorted(members, key=lambda t: t["id"])]
            known_pass = sum(1 for _, s, _ in states if s == "pass")
            known_total = known_pass + sum(1 for _, s, _ in states if s == "fail")
            open_ = [(t, n) for t, s, n in states if s == "open"]
            absent = sum(1 for t, s, _ in states if s == "open"
                         and not any(graded(t[arm][n - 1]) for n in range(1, len(t[arm]) + 1) if (t["id"], arm, n) in ran))
            possible = _labels_possible(known_pass, known_total, len(open_), absent)
            if len(possible) == 1:
                labels[area] = possible.pop()
                break
            t, n = open_[0]
            ran.add((t["id"], arm, n))
    return labels, ran


def full_labels(tasks: list[dict], arm: str, area_of: dict[str, str], numbers_of: dict[str, list[int]]) -> dict[str, str]:
    """The labels of the full design: per area, the tasks whose every counted cell passed, over the tasks with one."""
    counts: dict[str, list[int]] = {}
    for t in tasks:
        cells = [t[arm][n - 1] for n in numbers_of.get(t["id"], []) if graded(t[arm][n - 1])]
        row = counts.setdefault(area_of[t["id"]], [0, 0])
        if cells:
            row[0] += all(c[0] == "P" for c in cells)
            row[1] += 1
    return {area: merge_rule_label(p, n) for area, (p, n) in sorted(counts.items())}
