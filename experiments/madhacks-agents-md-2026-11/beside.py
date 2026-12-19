"""The figures the plan of issue #180 sets beside the judged outcome, none of which judges anything.

Run from the repo root: uv run --project engine python experiments/madhacks-agents-md-2026-11/beside.py RUN_DIR REF_LABEL NEW_LABEL
On the cells Graded in both arms: mean cost and turns per attempt, with the exact sign test over tasks of the per-task
means; the share of attempts whose diff touches a README.md; attempts killed at the time limit; authorship split.
"""

import json
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from whole_suite import graded  # noqa: E402

from blamingo_engine.report import permutation_test_p, sign_test_p  # noqa: E402


def cost(a: dict) -> float | None:
    return a["cost"].get("usd") if a["cost"]["kind"] == "Measured" else None


def turns(a: dict) -> float | None:
    return a.get("measures", {}).get("turns")


def touches_readme(a: dict) -> bool:
    return any(p.split("/")[-1] == "README.md" for p in re.findall(r"^diff --git a/(\S+) b/", a.get("diff") or "", re.M))


def main(run_dir: Path, ref: str, new: str) -> None:
    arms = {label: graded(run_dir, label) for label in (ref, new)}
    matched = sorted(set(arms[ref]) & set(arms[new]))
    authorship = {}
    for path in (run_dir / "tasks").glob("*.json"):
        authorship[path.stem] = json.loads(path.read_text()).get("authorship", {}).get("state", "NotRecorded")
    tasks = sorted({t for t, _ in matched}, key=lambda t: int(t.rsplit("-", 1)[1]))
    print(f"matched cells {len(matched)} on {len(tasks)} tasks")
    for label in (ref, new):
        cells = [arms[label][c] for c in matched]
        killed = sum(1 for a in cells if a.get("finish") == "TimedOut")
        costs = [v for a in cells if (v := cost(a)) is not None]
        print(f"  {label}: cost mean ${statistics.mean(costs):.4f} (sum ${sum(costs):.4f}, {len(cells) - len(costs)} not measured); "
              f"turns mean {statistics.mean(t for a in cells if (t := turns(a)) is not None):.2f}; "
              f"README.md touched {sum(map(touches_readme, cells))}/{len(cells)}; killed at the time limit {killed}")
    for name, value in (("cost", cost), ("turns", turns)):
        more = fewer = 0
        for task in tasks:
            means = []
            for label in (ref, new):
                vals = [v for (t, _), a in ((c, arms[label][c]) for c in matched) if t == task and (v := value(a)) is not None]
                means.append(statistics.mean(vals) if vals else None)
            if None in means or means[0] == means[1]:
                continue
            more += means[1] > means[0]
            fewer += means[1] < means[0]
        print(f"  {name}: {new} higher on {more} tasks, lower on {fewer}; sign test p = {sign_test_p(more, fewer):.4f}")
    per_task = []
    for task in tasks:
        cells = [c for c in matched if c[0] == task]
        per_task.append((len(cells), sum(touches_readme(arms[ref][c]) for c in cells), sum(touches_readme(arms[new][c]) for c in cells)))
    print(f"  README.md touched: {new} minus {ref} {sum(s - f for _, f, s in per_task):+d} attempts, "
          f"stratified permutation test p = {permutation_test_p(per_task):.6g}")
    for state in sorted(set(authorship[t] for t in tasks)):
        group = [c for c in matched if authorship[c[0]] == state]
        print(f"  authorship {state}: {len(group)} matched cells; cost mean {ref} "
              f"${statistics.mean(cost(arms[ref][c]) or 0 for c in group):.4f}, {new} ${statistics.mean(cost(arms[new][c]) or 0 for c in group):.4f}")


if __name__ == "__main__":
    main(Path(sys.argv[1]).expanduser(), sys.argv[2], sys.argv[3])
