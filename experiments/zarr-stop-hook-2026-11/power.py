"""What each Gate comparison of issue #192 can show at 2 rounds, from #190's stored proof arms, with the engine's own
`prove.power` (2,000 runs, the engine's seed). A baseline's per-task Gate shares stand for the arm the comparison takes
as its baseline: `lint-none` for stop-none, `lint-rule` for stop-line. Reads only #190's already judged, audited labels.
Run from the engine folder: uv run python ../experiments/zarr-stop-hook-2026-11/power.py <run dir> <tasks file>"""

import sys
from pathlib import Path

from blamingo_engine import prove
from blamingo_engine.report import comparison
from blamingo_engine.states import JudgedOutcome
from blamingo_engine.store import RunPaths, load_tasks

ROUNDS = 2

run, tasks_file = Path(sys.argv[1]), Path(sys.argv[2])
ids = set(prove.subgroup_ids(tasks_file))
tasks = [t for t in load_tasks(RunPaths(run)) if t["id"] in ids]
c = comparison(tasks, ["lint-none", "lint-rule"], ROUNDS, outcome=JudgedOutcome.GATE)
per_task = c["against_first_arm"]["lint-rule"]["per_task"]
shares = {"lint-none": [t["passed"][0] / t["attempts"] for t in per_task],
          "lint-rule": [t["passed"][1] / t["attempts"] for t in per_task]}
for baseline, of in (("stop-none", "lint-none"), ("stop-line", "lint-rule")):
    s = shares[of]
    print(f"baseline {baseline}, shares of {of}: {sum(x * ROUNDS for x in s):.0f}/{ROUNDS * len(s)} passes, "
          f"{sum(x == 1 for x in s)} tasks always pass")
    for name, effect in prove.EFFECTS.items():
        design = [(ROUNDS, a, b) for a, b in zip(s, effect(s))]
        print(f"  {name}: power {prove.power(design):.2f}")
    all_pass = [(ROUNDS, a, 1.0) for a in s]
    print(f"  every attempt passes with the fix: power {prove.power(all_pass):.2f}")
