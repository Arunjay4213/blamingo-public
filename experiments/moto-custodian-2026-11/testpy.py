"""Print the Python part of a task's hidden test patch (recordings left out), or only the lines matching a pattern.

Usage: python3 -I testpy.py <run dir> <task number> [regex] [nNNNN]
"""
import json
import re
import sys
from pathlib import Path

run, number, rest = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
cap = int(next((r[1:] for r in rest if re.fullmatch(r"n\d+", r)), "4000"))
pattern = next((r for r in rest if not re.fullmatch(r"n\d+", r)), None)
task = json.loads(next((run / "tasks").glob(f"*-{number}.json")).read_text())
parts = re.split(r"(?m)^(?=diff --git )", task["test_patch"])
text = "".join(p for p in parts if re.match(r"diff --git a/\S+\.py ", p))
if pattern:
    text = "\n".join(line[:300] for line in text.splitlines() if re.search(pattern, line))
print(text[:cap])
