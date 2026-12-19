"""Per label, how the release notes an attempt adds are numbered: with the task's own pull request number (what
`changes/README.md` and the fix line ask), with another number, or no note. Neither gate check reads the number
(engine/README.md, Merge gate), so this is reported beside the judged outcome and decides nothing.
Usage: python3 -I note_numbers.py <run dir> <label> [<label> ...]"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

# Only a note the diff adds: an attempt may also edit or delete notes that were there at the base.
NOTE = re.compile(r"^diff --git a/changes/(\S+?)\.md b/changes/\S+\nnew file mode", re.MULTILINE)

run, labels = Path(sys.argv[1]), sys.argv[2:]
for label in labels:
    tally: Counter = Counter()
    other = []
    for path in sorted((run / "tasks").glob("*.json")):
        task = json.loads(path.read_text())
        number = task["id"].rsplit("-", 1)[1]
        for a in task.get("attempts", []):
            if a.get("label") != label or a["status"]["state"] != "Graded":
                continue
            names = [n for n in NOTE.findall(a.get("diff", "")) if n.lower() != "readme"]
            if not names:
                tally["no note"] += 1
            elif all(n.split(".")[0] == number for n in names):
                tally["the pull request's number"] += 1
            else:
                tally["another number"] += 1
                other.append(f"{number}: {', '.join(names)}")
    print(f"{label}: {dict(tally)}" + (f"; other: {'; '.join(other)}" if other else ""))
