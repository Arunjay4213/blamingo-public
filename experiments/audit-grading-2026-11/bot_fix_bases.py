"""bot_fix_bases.py <run dir>: at how many Validated base commits the pre-commit config says pre-commit.ci pushes the
hooks' fixes (`hooks.bot_fixes`), so the gate judges a change after them. Reads the mirror only."""
import json
import pathlib
import sys

from blamingo_engine import hooks

run = pathlib.Path(sys.argv[1])
mirror = run.parent / "mirror.git"
bases = {json.loads(f.read_text())["base_commit"] for f in (run / "tasks").glob("*.json")
         if json.loads(f.read_text())["status"]["state"] == "Validated"}
fixing = 0
for b in bases:
    text = hooks.pre_commit_config(mirror, b)
    fixing += hooks.bot_fixes(text, hooks.pre_commit_ci_runs(mirror, b, text))
print(f"{run.parent.name}: pre-commit.ci pushes fixes at {fixing} of {len(bases)} Validated base commits")
