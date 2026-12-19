"""Draws N tasks of a run's working set by seed: the N with the lowest sha256 of `<seed>:<task id>`, the rule of decision
184, never the lowest-numbered. Tasks named in the leave-out file (one `<task id> <reason>` per line) are not drawn.
Usage: python3 -I draw.py <run dir> <seed> <N> <leave-out file> > tasks.txt"""

import hashlib
import json
import sys
from pathlib import Path

run, seed, n, leave_out = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), Path(sys.argv[4])
left_out = {line.split()[0] for line in leave_out.read_text().splitlines() if line.strip() and not line.startswith("#")}
working = [t for t in json.loads((run / "run.json").read_text())["split"]["working"] if t not in left_out]
drawn = sorted(working, key=lambda t: hashlib.sha256(f"{seed}:{t}".encode()).hexdigest())[:n]
print(f"# {n} of the {len(working)} working tasks of {run} (left out: {' '.join(sorted(left_out))}), seed {seed}")
for task in drawn:
    print(task)
