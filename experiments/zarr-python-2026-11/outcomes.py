"""Every number of the write-up, from the task files and fairness.json. Reads only; writes nothing.

Usage, in engine/: uv run python -I outcomes.py <run dir> <fairness.json>
A cell is one (task, attempt number) of a label. Its result is the engine's counted attempt with that number when its
grade is current (`states.counted_graded`), so a grade made before its task was validated again is left out.
"Matched" keeps only the cells that are Graded in every label of the set, so the labels are compared on equal ground.
Only the attempts of this write-up's labels are read; later labels in the same task files have other fields.
"""
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from blamingo_engine.states import counted_graded

SETS = {
    "held_out": (3, ["heldout-none", "heldout-generic", "heldout-diagnosed"]),
    "working": (2, ["baseline", "working-diagnosed"]),
}
LABELS = {label for _, labels in SETS.values() for label in labels}


def short(task_id: str) -> str:
    return task_id.rsplit("-", 1)[1]


def own(task: dict) -> list[dict]:
    return [a for a in task["attempts"] if a.get("label") in LABELS]


def cells(task: dict, label: str) -> dict[int, dict]:
    return {a["number"]: a for a in counted_graded(task, label)}


def mean(values: list[float]) -> str:
    return f"{sum(values) / len(values):.2f}" if values else "-"


def rates(label: str, grid: dict, ids: list[str], keep) -> str:
    rows = []
    for task_id in ids:
        got = [grid[task_id][label][n]["status"]["outcome"] == "Pass" for n in sorted(grid[task_id][label]) if keep(task_id, n)]
        if got:
            rows.append(got)
    attempts, passed = sum(map(len, rows)), sum(map(sum, rows))
    return (f"{passed} of {attempts} attempts ({100 * passed / attempts:.0f}%), "
            f"{sum(1 for r in rows if any(r))} of {len(rows)} tasks passed at least once, "
            f"{sum(1 for r in rows if all(r))} passed every attempt, "
            f"{sum(1 for r in rows if any(r) and not all(r))} disagree")


def effort(label: str, grid: dict, ids: list[str], keep) -> str:
    picked = [grid[t][label][n] for t in ids for n in grid[t][label] if keep(t, n)]
    return (f"{len(picked)} attempts: mean turns {mean([a['measures']['turns'] for a in picked])}, "
            f"mean test calls {mean([len(a['test_calls']) for a in picked])}, "
            f"mean cost ${sum(a['cost']['usd'] for a in picked) / len(picked):.4f}, "
            f"mean agent seconds {mean([a['wall_seconds'] for a in picked])}, "
            f"ended at the turn limit {sum(1 for a in picked if a['measures']['subtype'] == 'error_max_turns')}")


def main() -> None:
    run, fairness_path = Path(sys.argv[1]), Path(sys.argv[2])
    split = json.loads((run / "run.json").read_text())["split"]
    fair = {k for k, v in json.loads(fairness_path.read_text()).items() if not v["flags"]}
    tasks = {t: json.loads((run / "tasks" / f"{t}.json").read_text()) for s in SETS for t in split[s]}

    print("## variant patches recorded in attempts")
    seen = Counter((a["label"], a["variant"]["name"], a["variant"].get("sha256", "-"), a["model"], json.dumps(a["limits"]),
                    ",".join(a["instruction_files"])) for t in tasks.values() for a in own(t))
    for key, count in sorted(seen.items()):
        print(count, *key)
    for patch in sorted((Path(__file__).parents[2] / "engine" / "variants").glob("zarr-*.patch")):
        print("committed", patch.name, hashlib.sha256(patch.read_bytes()).hexdigest())

    print("\n## every attempt that did not end Graded")
    for task_id, t in sorted(tasks.items()):
        for a in own(t):
            if a["status"]["state"] != "Graded":
                cost = f"${a['cost']['usd']:.4f}" if a["cost"]["kind"] == "Measured" else "cost unknown"
                rerun = a["number"] in cells(t, a["label"])
                print(short(task_id), a["label"], f"#{a['number']}", a["id"], a["status"]["state"], a["status"]["reason"],
                      f"{a['wall_seconds']:.0f}s", cost, "later rerun Graded" if rerun else "no Graded rerun")

    print("\n## spend per label, every attempt (reruns and Errored included)")
    total, total_unknown, total_attempts = 0.0, 0, 0
    for label in sorted({a["label"] for t in tasks.values() for a in own(t)}):
        mine = [a for t in tasks.values() for a in own(t) if a["label"] == label]
        measured = sum(a["cost"]["usd"] for a in mine if a["cost"]["kind"] == "Measured")
        unknown = sum(1 for a in mine if a["cost"]["kind"] != "Measured")
        states = Counter(a["status"]["state"] for a in mine)
        print(f"{label}: {len(mine)} attempts {dict(states)}, measured ${measured:.4f}, unknown cost {unknown}")
        total, total_unknown, total_attempts = total + measured, total_unknown + unknown, total_attempts + len(mine)
    print(f"total: {total_attempts} attempts, measured ${total:.4f}, unknown cost {total_unknown}, "
          f"upper bound ${total + total_unknown:.4f} with each unknown at its $1.00 limit")

    print("\n## test-call habits per label, every attempt (reruns and Errored included)")
    for _, labels in SETS.values():
        for label in labels:
            mine = [a for t in tasks.values() for a in own(t) if a["label"] == label]
            calls = [c for a in mine for c in a["test_calls"]]
            repeats = sum(len(a["test_calls"]) - len({json.dumps(c["args"]) for c in a["test_calls"]}) for a in mine)
            print(f"{label}: {len(mine)} attempts, {len(calls)} test calls, {sum(c['seconds'] for c in calls) / len(mine):.1f} test seconds per attempt, "
                  f"with `-p no:warnings` {sum(1 for c in calls if 'no:warnings' in c['args'])}, "
                  f"naming tests/test_regression {sum(1 for c in calls if any('test_regression' in x for x in c['args']))}, "
                  f"naming test_properties or test_array_stateful {sum(1 for c in calls if any('test_properties' in x or 'stateful' in x for x in c['args']))}, "
                  f"path not found (exit 4) {sum(1 for c in calls if c['end'].get('code') == 4)}, "
                  f"killed at 600 s {sum(1 for c in calls if c['end']['kind'] == 'TimedOut')}, "
                  f"out of memory {sum(1 for c in calls if c['end']['kind'] == 'OutOfMemory')}, "
                  f"same arguments again in one attempt {repeats}, "
                  f"attempts with no test call {sum(1 for a in mine if not a['test_calls'])}, "
                  f"final message names AGENTS.md {sum(1 for a in mine if 'AGENTS.md' in json.dumps(a.get('agent_output')))}, "
                  f"AgentTimeout {sum(1 for a in mine if a['status'].get('reason') == 'AgentTimeout')}")

    for set_name, (target, labels) in SETS.items():
        ids = split[set_name]
        grid = {t: {label: cells(tasks[t], label) for label in labels} for t in ids}
        matched = {(t, n) for t in ids for n in range(1, target + 1) if all(n in grid[t][label] for label in labels)}
        subsets = {
            "all graded": lambda t, n: True,
            "matched": lambda t, n: (t, n) in matched,
            "matched, fair": lambda t, n: (t, n) in matched and t in fair,
            "matched, unfair": lambda t, n: (t, n) in matched and t not in fair,
            "all graded, fair": lambda t, n: t in fair,
            "all graded, unfair": lambda t, n: t not in fair,
        }
        print(f"\n## {set_name}: {len(ids)} tasks ({sum(1 for t in ids if t in fair)} fair), target {target} attempts, "
              f"{len(matched)} of {len(ids) * target} cells Graded in every label")
        for t in ids:
            if any(len(grid[t][label]) != target for label in labels):
                print("incomplete", short(t), {label: sorted(grid[t][label]) for label in labels})
        for name, keep in subsets.items():
            for label in labels:
                print(f"[{name}] {label}: {rates(label, grid, ids, keep)}")
        for label in labels:
            rounds = [sum(1 for t in ids if (t, n) in matched and grid[t][label][n]["status"]["outcome"] == "Pass")
                      for n in range(1, target + 1)]
            sizes = [sum(1 for t in ids if (t, n) in matched) for n in range(1, target + 1)]
            print(f"[matched rounds] {label}: passed {rounds} of {sizes}")
        for name in ("all graded", "matched"):
            for label in labels:
                print(f"[effort, {name}] {label}: {effort(label, grid, ids, subsets[name])}")
        for label in labels[1:]:
            def task_cost(t: str, which: str) -> float:
                picked = [grid[t][which][n]["cost"]["usd"] for n in grid[t][which] if (t, n) in matched]
                return sum(picked) / len(picked)
            pairs = [(task_cost(t, labels[0]), task_cost(t, label)) for t in ids if any((t, n) in matched for n in range(1, target + 1))]
            print(f"[cost per task, matched] {label} against {labels[0]}: higher in {sum(1 for a, b in pairs if b > a)} "
                  f"of {len(pairs)} tasks, lower in {sum(1 for a, b in pairs if b < a)}")
        for outcome in ("Pass", "Fail"):
            for label in labels:
                keep = lambda t, n, o=outcome, l=label: (t, n) in matched and grid[t][l][n]["status"]["outcome"] == o
                print(f"[effort, matched, {outcome} only] {label}: {effort(label, grid, ids, keep)}")
        print("per task (P = Pass, F = Fail, - = no Graded attempt for that number):")
        same = Counter()
        for t in ids:
            text = {label: "".join(grid[t][label][n]["status"]["outcome"][0] if n in grid[t][label] else "-"
                                   for n in range(1, target + 1)) for label in labels}
            letters = set("".join(text.values())) - {"-"}
            same["always passed" if letters == {"P"} else "always failed" if letters == {"F"} else "varies"] += 1
            print(short(t), "fair  " if t in fair else "unfair", " ".join(f"{label}={text[label]}" for label in labels),
                  "" if len(letters) == 1 else "<- varies")
        print(dict(same))


if __name__ == "__main__":
    main()
