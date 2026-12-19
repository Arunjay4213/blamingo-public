"""Plan the rounds and judge the held-out arms on the Gate outcome with the engine's own, unchanged functions.

This is not the `prove` command, which since issue #157 does the same with `--baseline-variant zarr-unwritten` and
`--outcome Gate`. Here every arm runs with the stand-in `zarr-unwritten`, and the planned outcome is the merge gate.
This script does what `prove.plan_rounds` and `prove.prove` do, with `outcome=Gate`:
`report.comparison`, `prove.power`, `prove.never_to_always`, `prove.judge`.

Run from the engine folder, so the engine is importable:
  uv run python ../experiments/idea3-unwritten-rule/judge.py plan  <run dir> <label> <tasks file>
  uv run python ../experiments/idea3-unwritten-rule/judge.py judge <run dir> <baseline> <fix> <rounds> <tasks file> <tasks.json> [--json FILE]
  --variants BASE,FIX names other variants than zarr-unwritten,zarr-unwritten-fix, for the known-answer check

A tasks file holds one task id per line; `#` lines are skipped.
"""

import json
import sys
from pathlib import Path

from blamingo_engine import prove
from blamingo_engine.report import comparison, label_of
from blamingo_engine.states import CandidateState, JudgedOutcome
from blamingo_engine.store import RunPaths, load_tasks, read_json

BASELINE_VARIANT = "zarr-unwritten"
FIX_VARIANT = "zarr-unwritten-fix"


def listed(paths: RunPaths, tasks_file: Path, set_name: str) -> list[dict]:
    ids = prove.subgroup_ids(tasks_file)
    in_set = set(read_json(paths.run_file)["split"][set_name])
    tasks = [t for t in load_tasks(paths) if t["id"] in ids]
    bad = [t["id"] for t in tasks if t["id"] not in in_set or t["status"]["state"] != CandidateState.VALIDATED]
    missing = set(ids) - {t["id"] for t in tasks}
    if bad or missing:
        sys.exit(f"not Validated tasks of the {set_name} set: {sorted(bad) + sorted(missing)}")
    return tasks


def variants_of(tasks: list[dict], label: str) -> set[str]:
    return {a.get("variant", {}).get("name", "none") for t in tasks for a in t.get("attempts", []) if label_of(a) == label}


def plan(paths: RunPaths, label: str, tasks_file: Path) -> None:
    tasks = listed(paths, tasks_file, "working")
    if variants_of(tasks, label) != {BASELINE_VARIANT}:
        sys.exit(f"{label} ran with {variants_of(tasks, label)}, not only {BASELINE_VARIANT}")
    c = comparison(tasks, [label], outcome=JudgedOutcome.GATE)
    per_task = [(p[label].count("P"), p[label].count("P") + p[label].count("F")) for p in c["patterns"].values()]
    per_task = [(passes, graded) for passes, graded in per_task if graded]
    shares = [passes / graded for passes, graded in per_task]
    with_fix = {name: effect(shares) for name, effect in prove.EFFECTS.items()}
    cost = c["per_arm"][label]["all_graded"]["effort"]["cost_usd_mean"]
    rows = []
    for rounds in range(prove.MIN_ROUNDS, prove.PLAN_UP_TO + 1):
        attempts = len(shares) * rounds * 2
        rows.append({"rounds": rounds, "attempts": attempts,
                     "expected_cost_usd": None if cost is None else round(attempts * cost, 2),
                     "power": {name: prove.power([(rounds, s, n) for s, n in zip(shares, fixed)])
                               for name, fixed in with_fix.items()}})
    p = {"label": label, "tasks": len(shares),
         "graded_attempts_per_task": [min(g for _, g in per_task), max(g for _, g in per_task)],
         "tasks_never_passed": sum(s == 0 for s in shares), "tasks_always_passed": sum(s == 1 for s in shares),
         "tasks_varying": sum(0 < s < 1 for s in shares), "cost_usd_mean": cost, "rows": rows,
         "rounds_needed": next((r["rounds"] for r in rows if r["power"][prove.RULE_EFFECT] >= prove.MIN_POWER), None)}
    print("outcome: Gate (prove.plan_rounds counts the hidden tests; this counts the merge gate)")
    print(f"Gate pass shares of {label} per task: " + " ".join(f"{s:.2f}" for s in shares))
    print(prove.render_plan(p))


def judge(paths: RunPaths, baseline: str, fix: str, rounds: int, tasks_file: Path, tasks_json: Path,
          out: Path | None) -> None:
    tasks = listed(paths, tasks_file, "held_out")
    if variants_of(tasks, baseline) != {BASELINE_VARIANT} or variants_of(tasks, fix) != {FIX_VARIANT}:
        sys.exit(f"variants: {baseline} {variants_of(tasks, baseline)}, {fix} {variants_of(tasks, fix)}")
    # Decided before any held-out attempt: the whole-set rule when at least 20 listed tasks are Validated held-out
    # tasks, the engine's subgroup rule on what remains otherwise.
    min_tasks = prove.MIN_TASKS if len(tasks) >= prove.MIN_TASKS else prove.MIN_SUBGROUP_TASKS
    record = {"baseline": baseline, "fix": fix, "rounds": rounds, "tasks": [t["id"] for t in tasks],
              "min_tasks": min_tasks, "outcomes": {}}
    for outcome in (JudgedOutcome.GATE, JudgedOutcome.TESTS, JudgedOutcome.TESTS_AND_GATE):
        c = comparison(tasks, [baseline, fix], rounds, outcome=outcome)
        verdict = prove.judge(c, min_tasks)
        missing = c["cells_without_attempt"]
        if any(missing.values()):
            verdict = prove.not_completed(verdict, f"Of the {c['cells']} planned cells, {missing[baseline]} have no "
                                                   f"attempt under {baseline} and {missing[fix]} none under {fix}")
        record["outcomes"][outcome] = {**verdict, "comparison": c}
        judged = "JUDGED, the planned outcome" if outcome is JudgedOutcome.GATE else "reported, not judged"
        print(f"\n=== outcome {outcome} ({judged}); rule {prove.RULE}, at least {min_tasks} tasks")
        print("\n".join(prove._render_verdict({**verdict, "comparison": c})))
    named = {t["id"]: t["claude_named"] for t in json.loads(tasks_json.read_text())}
    for value, title in ((False, "pull request body does not name Claude"), (True, "pull request body names Claude")):
        part = [t for t in tasks if named[t["id"]] is value]
        c = comparison(part, [baseline, fix], rounds, outcome=JudgedOutcome.GATE)
        against = c["against_first_arm"][fix]
        print(f"\nsplit, Gate, reported, not judged: {title}: {len(part)} tasks; "
              f"{baseline} {c['per_arm'][baseline]['matched']['attempts_passed']}/{c['matched_cells']}, "
              f"{fix} {c['per_arm'][fix]['matched']['attempts_passed']}/{c['matched_cells']}, "
              f"gap {against['attempts_passed_gap']:+d}, permutation p {against['permutation_test_p']:.4f}")
        record[f"split_claude_named_{str(value).lower()}"] = c
    if out:
        out.write_text(json.dumps(record, indent=2, default=str) + "\n")


def main() -> None:
    args = sys.argv[1:]
    out = None
    if "--json" in args:
        i = args.index("--json")
        out = Path(args[i + 1])
        del args[i:i + 2]
    global BASELINE_VARIANT, FIX_VARIANT
    if "--variants" in args:
        i = args.index("--variants")
        BASELINE_VARIANT, FIX_VARIANT = args[i + 1].split(",")
        del args[i:i + 2]
    paths = RunPaths(Path(args[1]).expanduser())
    if args[0] == "plan":
        plan(paths, args[2], Path(args[3]))
    else:
        judge(paths, args[2], args[3], int(args[4]), Path(args[5]), Path(args[6]), out)


if __name__ == "__main__":
    main()
