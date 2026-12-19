"""Per stored run, the Validated pull request bodies whose cleaned text differs between main's template rule and this
branch's (issue #255, item H), with every line the new rule cuts that main's kept. Main's prompttext.py is loaded
from `git show origin/main:...`. Engine interpreter, read only. Usage: template_rule_change.py <clone> <run dir>..."""
import json
import subprocess
import sys
import types
from pathlib import Path

from blamingo_engine import git, prompttext as new

clone = Path(sys.argv[1])
source = subprocess.run(["git", "-C", str(clone), "show", "origin/main:engine/src/blamingo_engine/prompttext.py"],
                        capture_output=True, text=True, check=True).stdout
old = types.ModuleType("blamingo_engine.prompttext_main")
old.__package__ = "blamingo_engine"
exec(compile(source, "prompttext_main.py", "exec"), old.__dict__)

for run in map(Path, sys.argv[2:]):
    mirror = run.parent / "mirror.git"
    validated, changed = 0, []
    for file in sorted((run / "tasks").glob("*.json")):
        task = json.loads(file.read_text())
        if task["status"]["state"] != "Validated":
            continue
        validated += 1
        body = task["pr"].get("body") or ""
        templates = list(git.pull_request_templates(mirror, task["base_commit"]).values())
        before, after = old.strip_added_text(body, templates)[0], new.strip_added_text(body, templates)[0]
        if before != after:
            kept_now = set(after.splitlines())
            changed.append((task["pr"]["number"], [line for line in before.splitlines() if line not in kept_now]))
    print(f"== {run.parent.name}/{run.name}: {validated} Validated; {len(changed)} statements change")
    for number, lines in changed:
        for line in lines:
            print(f"   {number} | cut now: {line[:150]}")
