"""The sample's Validate outcomes by state and reason, and for each rejection what its checks show: whether the hidden
tests skipped (no 3D or Qt in the image), needed the network (`NeedsNetwork`), hit a time limit or memory, or failed
at the base. Reads the task files only.
Run: python3 -I outcomes.py <run dir>
"""

import json
import sys
from collections import Counter
from pathlib import Path

run = Path(sys.argv[1])
sample = json.loads((run / "run.json").read_text())["validate_sample"]["tasks"]
tasks = [json.loads((run / "tasks" / f"{i}.json").read_text()) for i in sample]
states = Counter(f"{t['status']['state']}" + (f"({t['status']['reason']})" if t["status"].get("reason") else "")
                 for t in tasks)
print(f"sample: {len(tasks)} tasks")
for state, n in states.most_common():
    print(f"  {state}: {n}")
print()
causes = Counter()
for t in tasks:
    if t["status"]["state"] != "Rejected":
        continue
    checks = t.get("validation", {}).get("checks", [])
    last = checks[-1] if checks else {}
    counts = last.get("counts", {})
    detail = t["status"].get("detail", "")
    if detail.startswith("NeedsNetwork"):
        cause = "needs the network"
    elif any(c.get("outcome") in ("TimedOut", "OutOfMemory", "DockerError") for c in checks):
        cause = "a time or memory limit: " + ",".join(c["outcome"] for c in checks if c.get("outcome") in
                                                       ("TimedOut", "OutOfMemory", "DockerError"))
    elif t["status"]["reason"] == "NotRed" and counts.get("skipped", 0) > 0:
        cause = f"NotRed with skips ({counts.get('passed', 0)} passed, {counts.get('skipped', 0)} skipped)"
    else:
        cause = t["status"]["reason"]
    causes[cause.split(" (")[0]] += 1
    print(f"{t['pr']['number']} {t['status']['reason']}: {cause} | {detail[:160]}")
print()
for cause, n in causes.most_common():
    print(f"  {cause}: {n}")
