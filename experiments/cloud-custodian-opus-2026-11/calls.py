"""Shell calls that ended oddly under a label, and the failing lines of each failed attempt. Reads only.

usage: python3 calls.py <run dir> [label]
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

RUN = Path(sys.argv[1])
LABEL = sys.argv[2] if len(sys.argv) > 2 else "opus-working"

missing = Counter()
missing_attempts = Counter()
print("shell calls that did not end Exited:")
for path in sorted((RUN / "tasks").glob("*.json")):
    task = json.loads(path.read_text())
    number = task["id"].rsplit("-", 1)[1]
    for a in task.get("attempts", []):
        if a.get("label") != LABEL:
            continue
        s = a["status"]
        seen = set()
        for c in a.get("shell_calls", []):
            if c["end"]["kind"] != "Exited":
                print(f"  {number} {a['id']} {s['state']}({s.get('outcome') or s.get('reason')}) {c['end']['kind']} "
                      f"{c['seconds']}s: {c['line'][:140]!r}")
            for m in re.findall(r"No module named '?([\w.]+)", c.get("output_tail") or ""):
                missing[m] += 1
                seen.add(m)
        for m in seen:
            missing_attempts[m] += 1

print("\n'No module named' in a call's output: module, calls, attempts")
for m, n in missing.most_common(10):
    print(f"  {m}: {n} calls, {missing_attempts[m]} attempts")

print("\nfailing lines of each failed attempt:")
for path in sorted((RUN / "tasks").glob("*.json")):
    task = json.loads(path.read_text())
    number = task["id"].rsplit("-", 1)[1]
    for a in task.get("attempts", []):
        if a.get("label") != LABEL or a["status"].get("outcome") != "Fail":
            continue
        g = a["grade_check"]
        print(f"  {number} {a['id']} #{a['number']} counts {g.get('counts')} gold passed {g.get('gold_passed')}")
        lines = [ln for ln in (g.get("log_tail") or "").splitlines()
                 if re.match(r"(FAILED|ERROR) ", ln) or re.search(r"^E  |Error: |Error$|not raised|not found in", ln)]
        for ln in lines[:8]:
            print("      " + ln[:230])
