"""The tasks whose statement, as the agent is given it, still names a rule the gate checks (audit part 4, item 2).

usage: python3 -I statements.py <run dir> [state]   (default state Validated)

Reads each task's prompt parts, the text the statement is composed from, and prints every line that names the
changelog, black, isort, pylint, tach or a lint or format run, with the count of tasks. Changes nothing.
"""
import json
import re
import sys
from pathlib import Path

run, state = Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "Validated"
RULES = {
    "changelog": r"changelog|change log",
    "black": r"\bblack\b",
    "isort": r"\bisort\b",
    "pylint": r"\bpylint\b",
    "tach": r"\btach\b",
    "lint or format run": r"\blint(ed|er|ing)?\b|\bformat(ted|ting)?\b|pre-commit",
}
per_rule = {name: 0 for name in RULES}
tasks = 0
named = 0
for f in sorted((run / "tasks").glob("*.json")):
    task = json.loads(f.read_text())
    if task["status"]["state"] != state:
        continue
    tasks += 1
    text = "\n".join(part["text"] for part in task["prompt"]["parts"])
    hits = []
    for line in text.splitlines():
        found = [name for name, rx in RULES.items() if re.search(rx, line, re.IGNORECASE)]
        if found:
            hits.append((found, line.strip()[:200]))
    if hits:
        named += 1
        for name in {n for found, _ in hits for n in found}:
            per_rule[name] += 1
        print(f"{task['id']}:")
        for found, line in hits:
            print(f"  [{', '.join(found)}] {line}")
print(f"\n{named} of {tasks} {state} statements name a gated rule; per rule (tasks): "
      + ", ".join(f"{k} {v}" for k, v in per_rule.items()))
