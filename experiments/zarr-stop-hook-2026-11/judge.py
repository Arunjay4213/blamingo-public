"""Judge the held-out proof of issue #192 once, on the Gate outcome, with the engine's own, unchanged functions.

Three comparisons, each a baseline and a fix: stop-hook against stop-none, stop-line against stop-none, and stop-hook
against stop-line. Each is `report.comparison(..., outcome=Gate)` and `prove.judge` with at least 20 tasks, and a set
with a planned cell that has no attempt is marked as `prove` marks it (`prove.not_completed`). It is not the `prove`
command, which since #157 judges the Gate and a held-out set with tasks left out itself.

Two things are added, both fixed in the plan on #192 before any attempt:
- `prove.judge` required the two arms to share every setting, `stop_check` included, so it called a hook arm against
  any other `SettingsDiffer`; since #157 it judges a stop check that is the fix arm's one change, so the copy below
  changes nothing for stop-hook against stop-none. Here `stop_check` is the thing under test, as the variant is for the line. So this script
  first checks that the arms differ in no setting but `stop_check`, then gives `prove.judge` a copy of the comparison
  with the fix arm's `stop_check` set to the baseline's, and prints that it did.
- Holm's correction over the three Gate comparisons. A verdict whose claim rests on the pass-rate test at p <= 0.05
  (`PassRateHigherCostNotHigher`, `PassRateHigherCostHigher`, `PassRateLower`) stands only if its Holm-adjusted p is
  <= 0.05; otherwise it is reported as `Inconclusive (NotSignificantAfterHolm)`. Other verdicts are unchanged.

Run from the engine folder:
  uv run python ../experiments/zarr-stop-hook-2026-11/judge.py <run dir> <tasks file> <rounds> <none> <line> <hook> [--json FILE]
  uv run python ../experiments/zarr-stop-hook-2026-11/judge.py --known-answer <run dir> <tasks file> <rounds> <none> <fix>
"""

import copy
import json
import sys
from pathlib import Path

from blamingo_engine import authorship, prove
from blamingo_engine.report import comparison, label_of
from blamingo_engine.states import CandidateState, JudgedOutcome, StopCheck
from blamingo_engine.store import RunPaths, load_tasks, read_json

LINE_VARIANT = "zarr-lint-rule"
LEVEL = prove.PASS_TEST_LEVEL
RESTS_ON_THE_TEST = {"PassRateHigherCostNotHigher", "PassRateHigherCostHigher", "PassRateLower"}


def listed(paths: RunPaths, tasks_file: Path) -> list[dict]:
    ids = prove.subgroup_ids(tasks_file)
    in_set = set(read_json(paths.run_file)["split"]["held_out"])
    tasks = [t for t in load_tasks(paths) if t["id"] in ids]
    bad = [t["id"] for t in tasks if t["id"] not in in_set or t["status"]["state"] != CandidateState.VALIDATED]
    missing = set(ids) - {t["id"] for t in tasks}
    if bad or missing:
        sys.exit(f"not Validated held-out tasks: {sorted(bad) + sorted(missing)}")
    return tasks


def check_arms(tasks: list[dict], expected: dict[str, tuple[str, str]]) -> None:
    """Each label ran with the one variant and the one stop check the plan gives it."""
    for label, (variant, stop) in expected.items():
        seen = {(a.get("variant", {}).get("name", "none"), a.get("stop_check", StopCheck.NONE))
                for t in tasks for a in t.get("attempts", []) if label_of(a) == label}
        if seen != {(variant, stop)}:
            sys.exit(f"{label}: ran with {sorted(seen)}, planned {(variant, stop)}")
        print(f"{label}: variant {variant}, stop check {stop}")


def judged(c: dict) -> dict:
    """prove.judge on one comparison of two arms, with `stop_check` taken as the thing under test."""
    base, fix = c["arms"]
    differing = [k for k in prove.SETTINGS if c["per_arm"][base][k] != c["per_arm"][fix][k]]
    if differing not in ([], ["stop_check"]):
        sys.exit(f"{base} and {fix} differ in {differing}; only stop_check may differ")
    given = c
    if differing:
        given = copy.deepcopy(c)
        given["per_arm"][fix]["stop_check"] = c["per_arm"][base]["stop_check"]
        print(f"  stop_check differs ({base} {c['per_arm'][base]['stop_check']}, {fix} {c['per_arm'][fix]['stop_check']}): "
              "it is the thing under test, so prove.judge is given the comparison with it set equal")
    verdict = prove.judge(given, prove.MIN_TASKS)
    missing = c["cells_without_attempt"]
    if any(missing.values()):
        verdict = prove.not_completed(verdict, f"Of the {c['cells']} planned cells, {missing[base]} have no attempt "
                                               f"under {base} and {missing[fix]} none under {fix}")
    return verdict


def holm(ps: list[float]) -> list[float]:
    """Holm's step-down adjusted p values, in the order given."""
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    adjusted, running = [0.0] * len(ps), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(ps) - rank) * ps[i]))
        adjusted[i] = running
    return adjusted


def show(verdict: dict, c: dict) -> None:
    print("\n".join(prove._render_verdict({**verdict, "comparison": c})))


def known_answer(tasks: list[dict], rounds: int, none: str, fix: str) -> None:
    c = comparison(tasks, [none, fix], rounds, outcome=JudgedOutcome.GATE)
    verdict = judged(c)
    show(verdict, c)


def proof(tasks: list[dict], rounds: int, none: str, line: str, hook: str) -> dict:
    pairs = [(none, hook), (none, line), (line, hook)]
    record: dict = {"pairs": [list(p) for p in pairs]}
    for outcome in (JudgedOutcome.GATE, JudgedOutcome.TESTS, JudgedOutcome.TESTS_AND_GATE):
        rows = []
        for base, fix in pairs:
            c = comparison(tasks, [base, fix], rounds, outcome=outcome)
            print(f"\n=== outcome {outcome} "
                  f"({'JUDGED, the planned outcome' if outcome is JudgedOutcome.GATE else 'reported, not judged'}): "
                  f"{fix} against {base}; rule {prove.RULE}, at least {prove.MIN_TASKS} tasks")
            verdict = judged(c)
            show(verdict, c)
            rows.append({"baseline": base, "fix": fix, **verdict, "comparison": c})
        adjusted = holm([r["figures"]["permutation_test_p"] for r in rows])
        print(f"\n=== {outcome}: Holm over the three comparisons "
              f"({'judged' if outcome is JudgedOutcome.GATE else 'reported, not judged'})")
        for r, p_holm in zip(rows, adjusted):
            final, reason = r["verdict"], r["reason"]
            if reason in RESTS_ON_THE_TEST and p_holm > LEVEL:
                final, reason = "Inconclusive", "NotSignificantAfterHolm"
            r.update(holm_p=p_holm, final_verdict=final, final_reason=reason)
            f = r["figures"]
            print(f"  {r['fix']} against {r['baseline']}: {f['attempts_passed'][r['baseline']]}/{f['matched_cells']} "
                  f"against {f['attempts_passed'][r['fix']]}/{f['matched_cells']}, gap {f['gap']:+d}, "
                  f"p {f['permutation_test_p']:.4f}, Holm p {p_holm:.4f}; engine verdict {r['verdict']} ({r['reason']}); "
                  f"after Holm {final} ({reason})")
        record[str(outcome)] = rows
    for state in sorted({authorship.of(t) for t in tasks}):
        part = [t for t in tasks if authorship.of(t) == state]
        c = comparison(part, [none, line, hook], rounds, outcome=JudgedOutcome.GATE)
        print(f"\nsplit, Gate, reported, not judged: authorship {state}, {len(part)} tasks, {c['matched_cells']} matched "
              "cells: " + ", ".join(f"{a} {c['per_arm'][a]['matched']['attempts_passed']}" for a in (none, line, hook)))
        record[f"split_authorship_{state}"] = c
    return record


def main() -> None:
    args = sys.argv[1:]
    if args[0] == "--known-answer":
        run, tasks_file, rounds, none, fix = Path(args[1]).expanduser(), Path(args[2]), int(args[3]), args[4], args[5]
        known_answer(listed(RunPaths(run), tasks_file), rounds, none, fix)
        return
    out = None
    if "--json" in args:
        i = args.index("--json")
        out = Path(args[i + 1])
        del args[i:i + 2]
    run, tasks_file, rounds, none, line, hook = Path(args[0]).expanduser(), Path(args[1]), int(args[2]), *args[3:6]
    tasks = listed(RunPaths(run), tasks_file)
    check_arms(tasks, {none: ("none", StopCheck.NONE), line: (LINE_VARIANT, StopCheck.NONE),
                       hook: ("none", StopCheck.REPO_CHECKS)})
    record = proof(tasks, rounds, none, line, hook)
    if out:
        out.write_text(json.dumps({"none": none, "line": line, "hook": hook, "rounds": rounds,
                                   "tasks": [t["id"] for t in tasks], **record}, indent=2, default=str) + "\n")


if __name__ == "__main__":
    main()
