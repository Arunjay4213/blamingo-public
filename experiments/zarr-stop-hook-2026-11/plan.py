"""The task lists of issue #192: the proof's 21 held-out tasks are #190's proof list, unchanged; the pilot's 5 are drawn
from them at random with a recorded seed (AGENTS.md section 3, decision 159). Reads no outcome.
Usage: python3 -I plan.py <#190 heldout-tasks.txt> <pilot-tasks.txt to write>"""

import hashlib
import random
import sys
from pathlib import Path

SEED = "20261118-issue-192-pilot"
PILOT_TASKS = 5

source, out = Path(sys.argv[1]), Path(sys.argv[2])
ids = [line.strip() for line in source.read_text().splitlines() if line.strip() and not line.startswith("#")]
assert len(ids) == 21 and len(set(ids)) == 21, ids
pilot = random.Random(SEED).sample(ids, PILOT_TASKS)
out.write_text(f"# pilot of issue #192: random.Random({SEED!r}).sample(<the 21 of {source.name}>, {PILOT_TASKS})\n"
               + "\n".join(pilot) + "\n")
print(f"proof tasks: {source} sha256 {hashlib.sha256(source.read_bytes()).hexdigest()}, {len(ids)} tasks")
print(f"pilot tasks: {', '.join(t.rsplit('-', 1)[1] for t in pilot)} -> {out}")
