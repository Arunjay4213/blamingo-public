"""How long one run of each Validated sample task's hidden tests takes alone, from Validate's second GOLD run (the
hidden test files with the human change, one process, 2 CPUs), and the share under each of a few limits. Reads the
task files only.

usage: python3 -I hidden_times.py <run dir>
"""
import json
import sys
from pathlib import Path

run = Path(sys.argv[1])
sample = json.loads((run / "run.json").read_text())["validate_sample"]["tasks"]
times = []
for task_id in sample:
    task = json.loads((run / "tasks" / f"{task_id}.json").read_text())
    if task["status"]["state"] != "Validated":
        continue
    gold = [c for c in task["validation"]["checks"] if c["name"] == "GOLD2"]
    times.append((gold[0]["seconds"], task_id))
times.sort()
n = len(times)
print(f"{n} Validated sample tasks; GOLD2 seconds: min {times[0][0]:.0f}, median {times[n // 2][0]:.0f}, "
      f"max {times[-1][0]:.0f} ({times[-1][1]})")
for limit in (60, 120, 300, 600, 900):
    k = sum(1 for s, _ in times if s <= limit)
    print(f"under {limit} s: {k} of {n} ({k / n:.0%})")
