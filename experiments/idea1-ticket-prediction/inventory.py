"""Counts graded attempts per repo, label, model and set. Prints no outcome."""

import collections
import json
import pathlib
import sys

RUNS = pathlib.Path.home() / "blamingo-runs"


def main() -> None:
    for run in sorted(RUNS.glob("*/v1")):
        split = json.loads((run / "run.json").read_text())["split"]
        working = set(split["working"])
        held_out = set(split["held_out"])
        counts: collections.Counter = collections.Counter()
        tasks: dict = collections.defaultdict(set)
        for path in sorted((run / "tasks").glob("*.json")):
            task = json.loads(path.read_text())
            task_id = path.stem
            where = "working" if task_id in working else "held_out" if task_id in held_out else "unsplit"
            state = task["status"]["state"]
            for attempt in task.get("attempts", []):
                if attempt["status"]["state"] != "Graded":
                    continue
                key = (attempt["label"], attempt["model"], where, state, attempt.get("statement_kind"))
                counts[key] += 1
                tasks[key].add(task_id)
        print(f"== {run.parent.name}")
        for key in sorted(counts, key=str):
            print(f"  {key}: attempts {counts[key]}, tasks {len(tasks[key])}")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
