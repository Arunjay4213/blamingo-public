"""The deciding test of this experiment: a permutation test stratified by task. Reads only.

Usage: python3 -I permtest.py <run dir> <baseline label> <fix label> [task numbers, comma separated]

A cell is one (task, attempt number). A matched cell is Graded under both labels (the latest attempt per number counts).
Within each task the arm labels of its matched attempts are shuffled between the two arms. The statistic is the passes
of the fix arm minus the passes of the baseline arm, summed over tasks. The test is two-sided: p is the share of
shuffles whose statistic is at least as far from 0 as the observed one. Nothing is sampled: with n matched cells per
arm in a task and k passes among its 2n attempts, the fix arm's passes under shuffling follow the hypergeometric
distribution, and the per-task distributions are combined exactly with fractions.
Fixed on 2026-11-16 before any held-out attempt of this experiment was judged; level 0.05.
"""
import json
import sys
from fractions import Fraction
from math import comb
from pathlib import Path


def graded_cells(task: dict, label: str) -> dict[int, bool]:
    latest = {}
    for attempt in task.get("attempts", []):
        if attempt.get("label") == label:
            latest[attempt["number"]] = attempt
    return {n: a["status"]["outcome"] == "Pass" for n, a in latest.items() if a["status"]["state"] == "Graded"}


def task_distribution(n: int, k: int) -> dict[int, Fraction]:
    """Difference (fix minus baseline) to probability, when k passes are spread at random over 2n attempts."""
    total = comb(2 * n, n)
    return {2 * x - k: Fraction(comb(k, x) * comb(2 * n - k, n - x), total)
            for x in range(max(0, k - n), min(n, k) + 1)}


def main() -> None:
    run, base, fix = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    wanted = set(sys.argv[4].split(",")) if len(sys.argv) > 4 else None
    observed, base_passes, fix_passes, cells, tasks, informative = 0, 0, 0, 0, 0, 0
    distribution = {0: Fraction(1)}
    for path in sorted((run / "tasks").glob("*.json")):
        task = json.loads(path.read_text())
        if task["status"]["state"] != "Validated" or (wanted and task["id"].rsplit("-", 1)[1] not in wanted):
            continue
        a, b = graded_cells(task, base), graded_cells(task, fix)
        matched = sorted(set(a) & set(b))
        if not matched:
            continue
        pa, pb = sum(a[n] for n in matched), sum(b[n] for n in matched)
        tasks, cells = tasks + 1, cells + len(matched)
        base_passes, fix_passes, observed = base_passes + pa, fix_passes + pb, observed + pb - pa
        per_task = task_distribution(len(matched), pa + pb)
        informative += len(per_task) > 1
        combined: dict[int, Fraction] = {}
        for d1, p1 in distribution.items():
            for d2, p2 in per_task.items():
                combined[d1 + d2] = combined.get(d1 + d2, Fraction(0)) + p1 * p2
        distribution = combined
    p = sum(prob for diff, prob in distribution.items() if abs(diff) >= abs(observed))
    print(f"{fix} against {base}: {tasks} tasks, {cells} matched cells per arm"
          + (f", subgroup of {len(wanted)} listed tasks" if wanted else ""))
    print(f"  passes: {base} {base_passes}, {fix} {fix_passes}; statistic (fix minus baseline) {observed:+d}")
    print(f"  tasks whose shuffles can change the statistic (some attempts passed, some failed, both arms pooled): {informative}")
    print(f"  stratified permutation test, exact, two-sided: p = {float(p):.4f}"
          f" ({'below' if p < Fraction(5, 100) else 'not below'} 0.05)")


if __name__ == "__main__":
    main()
