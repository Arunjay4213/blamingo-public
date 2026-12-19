"""The Validated statements whose text still names a rule sympy's merge gate checks, or a lint step of the same CI job,
with each such line and the statement part it is in, and the count.

usage: python3 -I statement_rules.py <run dir> [task ids file]

Reads the task files only, as experiments/audit-grading-2026-11/gated_rule_lines.py does for the other repos. The words
are those of CI's Code Quality job, which the gate is taken from (code quality, trailing whitespace, invalid escapes,
setup.py's lists), and of its unpinned steps, which are not gate checks (ruff, flake8, mypy, slotscheck). With a task ids
file, only those tasks are read. Reported for the addendum of #226 step 2; the stripping code is not changed.
"""
import json
import re
import sys
from pathlib import Path

RULE = re.compile(r"code.quality|bin/test|whitespace|compileall|invalid escape|test_setup|setup\.py|"
                  r"\bruff\b|flake8|\bmypy\b|slotscheck|\blint|pre-commit", re.IGNORECASE)

run = Path(sys.argv[1])
only = set(Path(sys.argv[2]).read_text().split()) if len(sys.argv) > 2 else None
validated = named = 0
by_source: dict[str, int] = {}
for f in sorted((run / "tasks").glob("*.json")):
    t = json.loads(f.read_text())
    if t["status"]["state"] != "Validated" or (only is not None and t["id"] not in only):
        continue
    validated += 1
    hits = [(part["source"], line.strip()) for part in t["statement"]["parts"] for line in part["text"].splitlines()
            if RULE.search(line)]
    if hits:
        named += 1
        for source, _ in hits:
            by_source[source] = by_source.get(source, 0) + 1
        print(f"{t['pr']['number']}:")
        for source, line in hits:
            print(f"  [{source}] {line[:200]}")
print(f"sympy/sympy: {named} of {validated} Validated statements name a gated rule or a Code Quality step; "
      f"lines by part: {by_source}")
