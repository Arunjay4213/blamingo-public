"""Whether Mine's rule of #237 (a closing reference inside an HTML comment closes nothing) would change the issue of any
task of the run, which was mined before that rule. Reads the task files only.

usage: uv run python ../experiments/pennylane-blind-2026-11/closing_check.py <run dir>   (from engine/)
"""
import json
import sys
from collections import Counter
from pathlib import Path

from blamingo_engine.mine import closing_reference

run = Path(sys.argv[1])
changed = Counter()
for f in sorted((run / "tasks").glob("*.json")):
    task = json.loads(f.read_text())
    issue = task.get("linked_issue") or {}
    had = issue.get("number") if isinstance(issue, dict) else None
    now = closing_reference(task["repo"], task["pr"].get("body") or "")
    if had != now:
        changed[task["status"]["state"]] += 1
        print(f"{task['id']} {task['status']['state']}: issue {had} by the stored run, {now} by the rule of #237")
print("changed by state:", dict(changed) or "none")
