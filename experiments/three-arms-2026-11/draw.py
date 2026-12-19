"""The seeded task order of #267: a run's Validated working tasks with a gate record, less a leave-out file, sorted by
the sha256 of `<seed>:<task id>` (the rule of decision 184, never the lowest-numbered), the first N kept.
The pilot's tasks are the first 6 of that order.
Usage: python3 -I draw.py <run dir> <seed> <N> <leave-out file> > tasks.txt"""

import hashlib
import json
import sys
from pathlib import Path

run, seed, n, leave_out = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), Path(sys.argv[4])
left_out = {line.split()[0] for line in leave_out.read_text().splitlines() if line.strip() and not line.startswith("#")}


def usable(task_id: str) -> bool:
    task = json.loads((run / "tasks" / f"{task_id}.json").read_text())
    return task["status"]["state"] == "Validated" and bool(task.get("gate"))


working = [t for t in json.loads((run / "run.json").read_text())["split"]["working"] if t not in left_out and usable(t)]
if len(working) < n:
    sys.exit(f"only {len(working)} usable working tasks, {n} asked")
drawn = sorted(working, key=lambda t: hashlib.sha256(f"{seed}:{t}".encode()).hexdigest())[:n]
print(f"# {n} of the {len(working)} usable working tasks of {run} in seeded order, seed {seed}; "
      f"left out: {' '.join(sorted(left_out)) or 'none'}")
for task in drawn:
    print(task)
