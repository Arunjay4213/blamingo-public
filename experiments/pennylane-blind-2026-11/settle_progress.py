"""Which Candidate Validate's statement step is on, from the base commit in the command line of a running `git grep` on
PennyLane's mirror, and its place in the order Validate takes them. Reads /proc and the task files only.

usage: python3 -I settle_progress.py <run dir>
"""
import json
import sys
from pathlib import Path

run = Path(sys.argv[1])
order = [json.loads(f.read_text()) for f in sorted((run / "tasks").glob("*.json"))]
order = [t for t in order if t["status"]["state"] == "Candidate" or t["history"][-1]["step"] == "reject"
         and t["history"][-1]["at"] >= "2026-11-19T03:18"]
seen = set()
for proc in Path("/proc").iterdir():
    try:
        cmd = (proc / "cmdline").read_bytes().split(b"\0")
    except OSError:
        continue
    words = [w.decode(errors="replace") for w in cmd]
    if len(words) > 3 and words[0] == "git" and "PennyLaneAI__pennylane" in " ".join(words) and "grep" in words:
        seen.update(w for w in words if len(w) == 40 and all(c in "0123456789abcdef" for c in w))
for i, t in enumerate(order):
    if t["base_commit"] in seen:
        print(f"on {t['id']}, number {i + 1} of {len(order)} in Validate's order")
print("commits seen:", len(seen))
