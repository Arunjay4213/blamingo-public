"""How many Validated tasks have a pull request body that says Claude wrote it, per split. Reads only.

usage: python3 authorship.py <run dir> [<run dir> ...]

A marker is a phrase in which the body says Claude wrote or helped write the change, such as "Generated with [Claude Code]",
"Assisted-by: ClaudeCode", "claude-authored" or "claude wrote this". A body without one may still be Claude's, so the count is a lower bound.
"""
import json
import re
import sys
from pathlib import Path

MARKERS = re.compile(
    r"generated with \[?claude|written by claude|assisted-by: ?claude|co-authored-by: ?claude|"
    r"claude-authored|by claude\b|from claude\b|claude (wrote|did|write)|claude's summary",
    re.IGNORECASE,
)

for run in map(Path, sys.argv[1:]):
    split = json.loads((run / "run.json").read_text())["split"]
    working, held_out = set(split["working"]), set(split["held_out"])
    counts = {"all": [0, 0], "working": [0, 0], "held_out": [0, 0]}
    unmarked = []
    for path in (run / "tasks").glob("*.json"):
        task = json.loads(path.read_text())
        if task["status"]["state"] != "Validated":
            continue
        marked = bool(MARKERS.search(task["pr"].get("body") or ""))
        if not marked:
            unmarked.append(int(task["id"].rsplit("-", 1)[1]))
        for name, members in (("all", None), ("working", working), ("held_out", held_out)):
            if members is None or task["id"] in members:
                counts[name][0] += marked
                counts[name][1] += 1
    print(run.parent.name, " ".join(f"{k} {m}/{n}" for k, (m, n) in counts.items()))
    print("  Validated tasks with no marker:", " ".join(map(str, sorted(unmarked))))
