"""Per attempt of a label, the merge gate's result (with the checks that failed) beside the hidden tests' result, and
the counts of each pair; the latest attempt per (task, attempt number), as `compare` counts. Reads only.
Usage: python3 -I side_by_side.py <run dir> <label>"""

import json
import sys
from collections import Counter
from pathlib import Path

run, label = Path(sys.argv[1]), sys.argv[2]
pairs = Counter()
rows = []
for path in sorted((run / "tasks").glob("*.json")):
    task = json.loads(path.read_text())
    latest = {}
    for a in task.get("attempts", []):
        if a.get("label") == label:
            latest[a["number"]] = a
    for number, a in sorted(latest.items()):
        status = a["status"]
        tests = status.get("outcome", status["state"]) if status["state"] == "Graded" else f"{status['state']}({status.get('reason', '')})"
        gate = a.get("gate_check") or {}
        state = gate.get("state", "NotRecorded")
        failed = [c["name"] for c in gate.get("checks", []) if c.get("outcome") not in ("Passed", None)]
        rows.append((task["id"].rsplit("-", 1)[1], number, state, ",".join(failed) or "-", tests))
        pairs[(state, tests)] += 1
print("| Task | Attempt | Gate | Gate checks failed | Hidden tests |")
print("|---|---|---|---|---|")
for row in rows:
    print("| " + " | ".join(str(x) for x in row) + " |")
print()
print("| Gate | Hidden tests | Attempts |")
print("|---|---|---|")
for (state, tests), n in sorted(pairs.items()):
    print(f"| {state} | {tests} | {n} |")
print()
print(f"{len(rows)} attempts; gate Passed and hidden tests Fail: {pairs[('Passed', 'Fail')]}")
