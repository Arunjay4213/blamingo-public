"""The Validated statements that still name a rule the gate checks: the changelog fragment, its names, ruff or the
pre-commit hooks. Reads the task files only; reported, the stripping code is not changed.
Run: python3 -I statement_rules.py <run dir> [state, or `sample` for the Validate sample; default Validated]
"""

import json
import re
import sys
from pathlib import Path

# "Full Changelog" is the link line of dependabot's release notes, not the repo's rule.
RULES = re.compile(r"(?<!full )changelog|towncrier|doc/changes|names\.inc|newcontrib|\bruff\b|pre-commit|\bprek\b|"
                   r"\blint(er|ing)?\b", re.I)
tasks = [json.loads(p.read_text()) for p in sorted((Path(sys.argv[1]) / "tasks").glob("*.json"))]
state = sys.argv[2] if len(sys.argv) > 2 else "Validated"
if state == "sample":
    drawn = set(json.loads((Path(sys.argv[1]) / "run.json").read_text())["validate_sample"]["tasks"])
    validated = [t for t in tasks if t["id"] in drawn]
else:
    validated = [t for t in tasks if t["status"]["state"] == state]
hits = 0
for t in validated:
    lines = [line.strip() for line in t["statement"]["text"].splitlines() if RULES.search(line)]
    if lines:
        hits += 1
        print(f"{t['pr']['number']}:")
        for line in lines:
            print(f"    {line[:220]}")
print(f"{hits} of {len(validated)} {state} statements name a gated rule")
