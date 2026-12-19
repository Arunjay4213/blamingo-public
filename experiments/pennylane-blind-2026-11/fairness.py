"""Per gate check, on the Validated tasks of the run's Validate sample: how many human changes and base commits pass,
and each task the check is dropped for, with the end of the human change's output. Reads the task files only.

usage: python3 -I fairness.py <run dir>
"""
import json
import sys
from collections import Counter
from pathlib import Path

run = Path(sys.argv[1])
sample = set(json.loads((run / "run.json").read_text())["validate_sample"]["tasks"])
tasks = [json.loads((run / "tasks" / f"{i}.json").read_text()) for i in sorted(sample)]
validated = [t for t in tasks if t["status"]["state"] == "Validated"]
print(f"{len(validated)} Validated of the {len(sample)} drawn")
human, base, dropped = Counter(), Counter(), {}
for t in validated:
    for c in t["gate"]["checks"]:
        human[c["name"]] += c["human"]["outcome"] == "Passed"
        base[c["name"]] += c["base"]["outcome"] == "Passed"
        if not c["applies"]:
            dropped.setdefault(c["name"], []).append((t["id"], c["dropped"], c["human"].get("output_tail", "")[-700:]))
for name in human:
    print(f"{name}: human passes {human[name]} of {len(validated)}, base passes {base[name]} of {len(validated)}, "
          f"dropped for {len(dropped.get(name, []))}")
for name, rows in dropped.items():
    for task_id, why, tail in rows:
        print(f"\n== {name} dropped for {task_id} ({why}):\n{tail}")
