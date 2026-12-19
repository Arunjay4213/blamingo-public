"""The task rule of issue #105 on the held-out tasks as the run folder holds them now. Reads only.

usage: python3 eligible.py <zarr run dir>

Eligible: a held-out Validated task whose human change passes the release-note check, and whose statement does not
contain 'changes/', 'release note', 'changelog' or 'news fragment' in any case. The 10 lowest numbers are the pilot tasks.
"""
import json
import sys
from pathlib import Path

RUN = Path(sys.argv[1])
WORDS = ("changes/", "release note", "changelog", "news fragment")

held_out = set(json.loads((RUN / "run.json").read_text())["split"]["held_out"])
eligible, excluded = [], []
for path in sorted((RUN / "tasks").glob("*.json")):
    task = json.loads(path.read_text())
    if task["id"] not in held_out or task["status"]["state"] != "Validated":
        continue
    number = int(task["id"].rsplit("-", 1)[1])
    checks = {c["name"]: c for c in (task.get("gate") or {}).get("checks", [])}
    note = checks.get("release-note", {}).get("human", {}).get("outcome")
    statement = task["statement"]["text"] if isinstance(task.get("statement"), dict) else str(task.get("statement"))
    words = [w for w in WORDS if w in statement.lower()]
    if note != "Passed":
        excluded.append(f"{number} (human change: release-note {note})")
    elif words:
        excluded.append(f"{number} (statement holds {', '.join(words)})")
    else:
        eligible.append(number)
eligible.sort()
print(f"held-out Validated: {len(eligible) + len(excluded)}; eligible {len(eligible)}: {' '.join(map(str, eligible))}")
print(f"the 10 lowest: {' '.join(map(str, eligible[:10]))}")
print("excluded:", "; ".join(sorted(excluded)))
