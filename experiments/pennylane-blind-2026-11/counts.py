"""Tasks per state and reason of a run, with the time of each task's last step for the reasons load can cause.

usage: python3 -I counts.py <run dir> [--load-reasons]
"""
import json
import sys
from collections import Counter
from pathlib import Path

LOAD_REASONS = {"Flaky", "EnvFailed", "NotGold", "NotRed", "TestsSkipped"}
run = Path(sys.argv[1])
tasks = [json.loads(f.read_text()) for f in sorted((run / "tasks").glob("*.json"))]
by_state = Counter(t["status"]["state"] + (f"({t['status']['reason']})" if "reason" in t["status"] else "") for t in tasks)
for state, n in by_state.most_common():
    print(f"{state}: {n}")
print(f"total: {len(tasks)}")
if "--load-reasons" in sys.argv:
    for t in tasks:
        if t["status"].get("reason") in LOAD_REASONS:
            print(f"{t['id']} {t['status']['reason']} at {t['history'][-1]['at']}: {t['status'].get('detail', '')[:160]}")
