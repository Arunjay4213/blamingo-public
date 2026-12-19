"""Known-answer check of the gate's hook checks: per attempt of a label, the gate's ruff-check, ruff-format and mypy
outcomes against the lint values of a stored `signals --lint --json` file. Reads only.
Usage: python3 -I crosscheck.py <run dir> <label> <signals json>"""

import json
import sys
from collections import Counter
from pathlib import Path

run, label, signals_json = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
# An attempt id is unique within its task only.
lint = {(t["task"], a["id"]): a["lint"] for t in json.loads(signals_json.read_text())["tasks"] for a in t["attempts"]}
tally: Counter = Counter()
for path in sorted((run / "tasks").glob("*.json")):
    task = json.loads(path.read_text())
    for attempt in task.get("attempts", []):
        key = (task["id"], attempt["id"])
        if attempt.get("label") != label or "gate_check" not in attempt or key not in lint:
            continue
        gate = {c["name"]: c["outcome"] for c in attempt["gate_check"]["checks"]}
        for name in ("ruff-check", "ruff-format", "mypy"):
            said = lint[key].get(name, {}).get("outcome", "-")
            tally[(name, said, gate.get(name, "-"))] += 1
            if said != gate.get(name):
                print(f"differs: {task['id']} {attempt['id']} {name}: signals {said}, gate {gate.get(name)}")
print("hook, signals --lint, gate: attempts")
for key, n in sorted(tally.items()):
    print(" ", ", ".join(key), f": {n}")
