"""Per-task outcomes per label, the noise check, and fair-task counts, from the task files and fairness.jsonl.

Usage: python3 -I outcomes.py <run dir> <fairness.jsonl> <set: working|heldout> <label> [<label> ...]
Prints one line per task (P = Pass, F = Fail, latest graded attempt per attempt number), then per label:
attempts passed, tasks passed at least once, tasks with disagreeing attempts, and the same for fair tasks only.
"""
import json
import sys
from pathlib import Path


def outcomes(task: dict, label: str) -> str:
    latest = {}
    for a in task["attempts"]:
        if a["label"] == label and a["status"]["state"] == "Graded":
            latest[a["number"]] = a["status"]["outcome"][0]
    return "".join(latest[n] for n in sorted(latest))


def summary(rows: list[tuple[str, bool, dict]], label: str, only_fair: bool) -> str:
    picked = [o[label] for _, fair, o in rows if o[label] and (fair or not only_fair)]
    attempts = sum(len(s) for s in picked)
    passed = sum(s.count("P") for s in picked)
    any_pass = sum(1 for s in picked if "P" in s)
    mixed = sum(1 for s in picked if "P" in s and "F" in s)
    return (f"{label}{' (fair only)' if only_fair else ''}: {passed} of {attempts} attempts, "
            f"{any_pass} of {len(picked)} tasks passed at least once, {mixed} of {len(picked)} tasks had attempts that disagree")


def main() -> None:
    run, fairness, set_name, labels = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4:]
    split = json.loads((run / "run.json").read_text())["split"]
    ids = split["working"] if set_name == "working" else split["held_out"]
    fair = {r["id"]: r["fair"] for r in map(json.loads, Path(fairness).read_text().splitlines())}
    rows = []
    for task_id in ids:
        task = json.loads((run / "tasks" / f"{task_id}.json").read_text())
        rows.append((task_id, fair[task_id], {label: outcomes(task, label) for label in labels}))
    for task_id, is_fair, o in rows:
        print(task_id.split("-")[-1], "fair" if is_fair else "unfair", " ".join(f"{l}={o[l] or '-'}" for l in labels))
    for label in labels:
        print(summary(rows, label, False))
        print(summary(rows, label, True))


if __name__ == "__main__":
    main()
