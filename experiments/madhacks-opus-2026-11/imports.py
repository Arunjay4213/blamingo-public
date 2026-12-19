"""Per task of the MadHacks pilot: the requirement lines of the statement each label was told, and how the hidden tests ended. Reads only.

usage: python3 imports.py <run dir> <label before> <label after>
"""
import json
import re
import sys
from pathlib import Path

RUN = Path(sys.argv[1])
BEFORE, AFTER = sys.argv[2], sys.argv[3]
COLLECTION = re.compile(r"(ImportError: cannot import name '[^']+' from '[^']+'|AttributeError: module '[^']+' has no attribute '[^']+')")


def requirement_lines(prompt):
    return [line for line in prompt.splitlines() if line.startswith("- ")]


def first(task, label):
    mine = [a for a in task.get("attempts", []) if a["label"] == label]
    return mine[0] if mine else None


totals = {BEFORE: 0, AFTER: 0}
for path in sorted((RUN / "tasks").glob("*.json"), key=lambda p: int(p.stem.rsplit("-", 1)[1])):
    task = json.loads(path.read_text())
    before, after = first(task, BEFORE), first(task, AFTER)
    if not after:
        continue
    lines_before = requirement_lines(before["prompt"]) if before else None
    lines_after = requirement_lines(after["prompt"])
    added = [line for line in lines_after if lines_before is not None and line not in lines_before]
    print(f"{path.stem.rsplit('-', 1)[1]}: lines {'-' if lines_before is None else len(lines_before)} -> {len(lines_after)}, new {len(added)}")
    for line in added:
        print("    +", line[:160])
    for label, attempt in ((BEFORE, before), (AFTER, after)):
        if not attempt:
            continue
        tail = (attempt.get("grade_check") or {}).get("log_tail") or ""
        found = sorted(set(COLLECTION.findall(tail)))
        counts = (attempt.get("grade_check") or {}).get("counts")
        print(f"    {label}: {attempt['status'].get('outcome')} {json.dumps(counts)} {' | '.join(found)[:300]}")
        if found:
            totals[label] += 1
print("attempts with a collection import error in the stored output:", totals)
