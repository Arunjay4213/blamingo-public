"""Judge the pilot and the held-out proof of issue #190 on the Gate outcome, with the engine's own, unchanged functions.

This is not the `prove` command. It calls what `prove` calls: `report.comparison(..., outcome=Gate)` and
`prove.judge`, and marks a set with a planned cell that has no attempt as `prove` does (`prove.not_completed`).
Since issue #157 `prove --outcome Gate --leave-out heldout-left-out.txt` judges the proof's 21 tasks itself.

Run from the engine folder:
  uv run python ../experiments/zarr-lint-rule-2026-11/judge.py pilot <run dir> <none label> <rule label> <rounds> <tasks file>
  uv run python ../experiments/zarr-lint-rule-2026-11/judge.py proof <run dir> <none label> <rule label> <rounds> <tasks file> [--json FILE]
A tasks file holds one task id per line; `#` lines are skipped. `--variant NAME` names another fix variant than
zarr-lint-rule, for the known-answer check on stored labels.
"""

import json
import sys
from pathlib import Path

from blamingo_engine import authorship, prove, signals
from blamingo_engine.config import load_repo_config
from blamingo_engine.report import comparison, counted_attempts, label_of
from blamingo_engine.states import CandidateState, JudgedOutcome, RunState
from blamingo_engine.store import RunPaths, load_tasks, read_json

FIX_VARIANT = "zarr-lint-rule"
ZARR = load_repo_config("zarr-developers/zarr-python")


def listed(paths: RunPaths, tasks_file: Path, set_name: str) -> list[dict]:
    ids = prove.subgroup_ids(tasks_file)
    in_set = set(read_json(paths.run_file)["split"][set_name])
    tasks = [t for t in load_tasks(paths) if t["id"] in ids]
    bad = [t["id"] for t in tasks if t["id"] not in in_set or t["status"]["state"] != CandidateState.VALIDATED]
    missing = set(ids) - {t["id"] for t in tasks}
    if bad or missing:
        sys.exit(f"not Validated tasks of the {set_name} set: {sorted(bad) + sorted(missing)}")
    return tasks


def check_variants(tasks: list[dict], none: str, rule: str) -> None:
    def seen(label: str) -> set:
        return {json.dumps(a.get("variant", {}), sort_keys=True) for t in tasks for a in t.get("attempts", [])
                if label_of(a) == label}
    if seen(none) - {json.dumps({"name": "none"})} or {json.loads(v)["name"] for v in seen(rule)} - {FIX_VARIANT}:
        sys.exit(f"variants: {none} {seen(none)}, {rule} {seen(rule)}")
    print(f"variants: {none} {sorted(seen(none))}; {rule} {sorted(seen(rule))}")


def beside(tasks: list[dict], labels: list[str], rounds: int) -> None:
    """Reported, not judged: the fourth candidate, a new test function, which no gate check reads; and cost and turns."""
    for label in labels:
        graded = [a for t in tasks for a in counted_attempts(t, label)
                  if a["status"]["state"] == RunState.GRADED and a.get("number", 0) <= rounds]
        with_test = sum(1 for a in graded if signals._test_function(ZARR, signals.Change([a.get("diff", "")],
                                                                                         signals.variant_paths(a))))
        print(f"  {label}: a new test function in {with_test} of {len(graded)} Graded attempts")


def verdicts(tasks: list[dict], none: str, rule: str, rounds: int, min_tasks: int) -> dict:
    record = {}
    for outcome in (JudgedOutcome.GATE, JudgedOutcome.TESTS, JudgedOutcome.TESTS_AND_GATE):
        c = comparison(tasks, [none, rule], rounds, outcome=outcome)
        verdict = prove.judge(c, min_tasks)
        missing = c["cells_without_attempt"]
        if any(missing.values()):
            verdict = prove.not_completed(verdict, f"Of the {c['cells']} planned cells, {missing[none]} have no "
                                                   f"attempt under {none} and {missing[rule]} none under {rule}")
        record[outcome] = {**verdict, "comparison": c}
        judged = "JUDGED, the planned outcome" if outcome is JudgedOutcome.GATE else "reported, not judged"
        print(f"\n=== outcome {outcome} ({judged}); rule {prove.RULE}, at least {min_tasks} tasks")
        print("\n".join(prove._render_verdict({**verdict, "comparison": c})))
    for state in sorted({authorship.of(t) for t in tasks}):
        part = [t for t in tasks if authorship.of(t) == state]
        c = comparison(part, [none, rule], rounds, outcome=JudgedOutcome.GATE)
        against = c["against_first_arm"][rule]
        print(f"\nsplit, Gate, reported, not judged: authorship {state}: {len(part)} tasks; "
              f"{none} {c['per_arm'][none]['matched']['attempts_passed']}/{c['matched_cells']}, "
              f"{rule} {c['per_arm'][rule]['matched']['attempts_passed']}/{c['matched_cells']}, "
              f"gap {against['attempts_passed_gap']:+d}, permutation p {against['permutation_test_p']:.4f}")
        record[f"split_authorship_{state}"] = c
    print()
    beside(tasks, [none, rule], rounds)
    return record


def main() -> None:
    args = sys.argv[1:]
    out = None
    if "--json" in args:
        i = args.index("--json")
        out = Path(args[i + 1])
        del args[i:i + 2]
    global FIX_VARIANT
    if "--variant" in args:
        i = args.index("--variant")
        FIX_VARIANT = args[i + 1]
        del args[i:i + 2]
    mode, run, none, rule, rounds, tasks_file = args[0], Path(args[1]).expanduser(), args[2], args[3], int(args[4]), Path(args[5])
    paths = RunPaths(run)
    tasks = listed(paths, tasks_file, "working" if mode == "pilot" else "held_out")
    check_variants(tasks, none, rule)
    if mode == "pilot":
        # The pilot's pass condition, fixed in issue #190 before the pilot: more Gate passes under the line, at
        # permutation p <= 0.05. The task and round counts of the accept rule do not apply to a pilot.
        c = comparison(tasks, [none, rule], rounds, outcome=JudgedOutcome.GATE)
        against = c["against_first_arm"][rule]
        passed = against["attempts_passed_gap"] > 0 and against["permutation_test_p"] <= prove.PASS_TEST_LEVEL
        print(f"pilot, Gate: {none} {c['per_arm'][none]['matched']['attempts_passed']}/{c['matched_cells']}, "
              f"{rule} {c['per_arm'][rule]['matched']['attempts_passed']}/{c['matched_cells']}, "
              f"gap {against['attempts_passed_gap']:+d}, permutation p {against['permutation_test_p']:.4f}; "
              f"cells without an attempt {c['cells_without_attempt']}; PILOT {'PASSES' if passed else 'FAILS'}")
        record = verdicts(tasks, none, rule, rounds, prove.MIN_SUBGROUP_TASKS)
    else:
        record = verdicts(tasks, none, rule, rounds, prove.MIN_TASKS)
    if out:
        out.write_text(json.dumps({"mode": mode, "none": none, "rule": rule, "rounds": rounds,
                                   "tasks": [t["id"] for t in tasks], **record}, indent=2, default=str) + "\n")


if __name__ == "__main__":
    main()
