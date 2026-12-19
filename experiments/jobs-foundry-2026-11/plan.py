"""The 4 tasks of the --jobs measurement: drawn at random with a recorded seed from the zarr-python working set, among
the tasks whose status is Validated. Reads no outcome: only `split.working` of run.json and each task's `status`.
Usage: python3 -I plan.py <run dir> <tasks.txt to write>"""

import json
import random
import sys
from pathlib import Path

SEED = "20261118-jobs-foundry"
TASKS = 4

run_dir, out = Path(sys.argv[1]), Path(sys.argv[2])
working = json.loads((run_dir / "run.json").read_text())["split"]["working"]
validated = sorted(t for t in working
                   if json.loads((run_dir / "tasks" / f"{t}.json").read_text())["status"]["state"] == "Validated")
drawn = random.Random(SEED).sample(validated, TASKS)
out.write_text(f"# random.Random({SEED!r}).sample(<the {len(validated)} Validated of {len(working)} working tasks, "
               f"sorted>, {TASKS})\n" + "\n".join(drawn) + "\n")
print(f"{len(validated)} of {len(working)} working tasks Validated; drawn: {', '.join(t.rsplit('-', 1)[1] for t in drawn)}")
