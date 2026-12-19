"""Per stored run: the checklist lines of Validated pull request bodies that today's template rule keeps, and which of
them name a repo rule a gate or `gap` checks (a changelog or news fragment, lint, format, types, pre-commit hooks).
Issue #255, item H. Engine interpreter, read only. Usage: template_left_all.py <run dir>..."""
import json
import re
import sys
from pathlib import Path

from blamingo_engine import git, prompttext

GATED = re.compile(r"changelog|change ?log|news|fragment|release[- ]note|changes/|lint|ruff|mypy|format|pre-commit|hook|type[- ]?check|typing", re.I)
for run in map(Path, sys.argv[1:]):
    mirror = run.parent / "mirror.git"
    validated, kept_rows = 0, []
    for file in sorted((run / "tasks").glob("*.json")):
        task = json.loads(file.read_text())
        if task["status"]["state"] != "Validated":
            continue
        validated += 1
        templates = list(git.pull_request_templates(mirror, task["base_commit"]).values())
        kept, _ = prompttext.strip_added_text(task["pr"].get("body") or "", templates)
        for line in kept.splitlines():
            if box := prompttext.CHECKBOX.match(prompttext._flat(line)):
                kept_rows.append((task["pr"]["number"], box[1], bool(templates)))
    gated = [r for r in kept_rows if GATED.search(r[1])]
    print(f"== {run.parent.name}/{run.name}: {validated} Validated; checklist lines kept {len(kept_rows)} in "
          f"{len({n for n, _, _ in kept_rows})} statements; naming such a rule {len(gated)} in {len({n for n, _, _ in gated})}")
    for number, line, has_template in gated:
        print(f"   {number} | {line[:160]}" + ("" if has_template else " | (no template at the base)"))
