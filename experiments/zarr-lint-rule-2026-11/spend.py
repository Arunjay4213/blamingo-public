"""What the attempts of the given labels spent, from their records: measured cost, and for an attempt of unknown cost
the last figure its session printed and the limit the cap counts it at. Usage: python3 -I spend.py <run dir> <label>..."""

import json
import sys
from pathlib import Path

run, labels = Path(sys.argv[1]), set(sys.argv[2:])
measured = at_least = counted = 0.0
for path in sorted((run / "tasks").glob("*.json")):
    task = json.loads(path.read_text())
    for a in task.get("attempts", []):
        if a.get("label") not in labels:
            continue
        cost, status = a.get("cost", {}), a["status"]
        kind = cost.get("kind", "-")
        if kind == "Measured":
            measured += cost["usd"]
            counted += cost["usd"]
        elif kind == "Unknown":
            at_least += cost.get("at_least_usd") or 0.0
            counted += a["limits"]["max_budget_usd"]
        print(f"{task['id'][-4:]} {a['label']} {a['id']} {status['state']}({status.get('reason', status.get('outcome', ''))})"
              f" cost {kind} {cost.get('usd', cost.get('at_least_usd', '-'))}")
print(f"measured ${measured:.4f}; unknown-cost attempts at least ${at_least:.4f}; counted against the cap ${counted:.4f}")
