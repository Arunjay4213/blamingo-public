"""The task draws of #216, step 2, by fixed seeds, written before any attempt. Reads only the split of run.json and,
for the pilot, the tasks `gap` names; never an attempt.

  python3 -I draw.py proof <run dir> <out folder>             heldout-tasks.txt and heldout-left-out.txt
  python3 -I draw.py pilot <run dir> <gap.json> <out folder>  pilot-tasks.txt

Proof: 30 of the held-out tasks, random.Random(SEED).sample over the sorted ids; the rest go to the leave-out file with
their reason, for `prove --leave-out`.
Pilot: the working tasks where an attempt of the baseline failed a gate check whose gap counts (`gap`'s rows, the
"tasks an attempt misses"), in the order random.Random(SEED).shuffle gives the sorted ids, up to PILOT_TASKS; if there
are fewer, the other working tasks fill up to PILOT_TASKS in the order random.Random(f"{SEED}-fill") gives them.
"""

import json
import random
import sys
from pathlib import Path

SEED = 20261118
PROOF_TASKS = 30
PILOT_TASKS = 10


def split(run: Path) -> dict:
    return json.loads((run / "run.json").read_text())["split"]


def proof(run: Path, out: Path) -> None:
    held_out = sorted(split(run)["held_out"])
    drawn = sorted(random.Random(SEED).sample(held_out, PROOF_TASKS))
    left = [t for t in held_out if t not in drawn]
    (out / "heldout-tasks.txt").write_text(
        f"# #216 proof: {PROOF_TASKS} of the {len(held_out)} held-out tasks, random.Random({SEED}).sample over the "
        "sorted ids\n" + "".join(f"{t}\n" for t in drawn))
    (out / "heldout-left-out.txt").write_text(
        f"# #216 proof: the {len(left)} held-out tasks not drawn; each line is `<task id> <reason>` for prove --leave-out\n"
        + "".join(f"{t} not drawn: the proof is {PROOF_TASKS} of {len(held_out)} held-out tasks by "
                  f"random.Random({SEED}).sample, the size step 2's cap allows\n" for t in left))
    print(f"proof: {len(drawn)} drawn, {len(left)} left out")


def pilot(run: Path, gap_file: Path, out: Path) -> None:
    working = sorted(split(run)["working"])
    record = json.loads(gap_file.read_text())
    gap_tasks = sorted({t for r in record["rows"] if r["kind"] == "GateCheck" and r["verdict"] == "Counts"
                        for t in r["tasks"]})
    first = list(gap_tasks)
    random.Random(SEED).shuffle(first)
    drawn = first[:PILOT_TASKS]
    rest = [t for t in working if t not in gap_tasks]
    random.Random(f"{SEED}-fill").shuffle(rest)
    filled = rest[:PILOT_TASKS - len(drawn)]
    (out / "pilot-tasks.txt").write_text(
        f"# #216 pilot: {len(drawn)} of the {len(gap_tasks)} working tasks where the baseline missed a counted gate "
        f"check (random.Random({SEED}).shuffle), then {len(filled)} other working tasks "
        f"(random.Random('{SEED}-fill').shuffle)\n# gap tasks drawn: {len(drawn)}\n"
        + "".join(f"{t}\n" for t in drawn + filled))
    print(f"pilot: {len(drawn)} of {len(gap_tasks)} gap tasks, {len(filled)} filled; G = {len(drawn)}")


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "proof":
        proof(Path(sys.argv[2]).expanduser(), Path(sys.argv[3]))
    elif mode == "pilot":
        pilot(Path(sys.argv[2]).expanduser(), Path(sys.argv[3]), Path(sys.argv[4]))
    else:
        sys.exit(__doc__)
