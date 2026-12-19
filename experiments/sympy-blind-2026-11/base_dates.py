"""Each Validated task with its base commit's date, oldest first, and its set. Reads git and the task files only.

usage: python3 -I base_dates.py <repo dir with mirror.git> <run id>
"""
import json
import subprocess
import sys
from pathlib import Path

repo_dir, run_id = Path(sys.argv[1]), sys.argv[2]
split = json.loads((repo_dir / run_id / "run.json").read_text()).get("split", {}).get("assigned", {})
rows = []
for f in sorted((repo_dir / run_id / "tasks").glob("*.json")):
    task = json.loads(f.read_text())
    if task["status"]["state"] != "Validated":
        continue
    date = subprocess.run(["git", "--git-dir", str(repo_dir / "mirror.git"), "log", "-1", "--format=%cI",
                           task["base_commit"]], capture_output=True, text=True, check=True).stdout.strip()
    rows.append((date, task["id"], split.get(task["id"], "-")))
for row in sorted(rows):
    print(*row)
