"""Known answer for reading `.pre-commit-config.yaml` with a YAML parser (issue #255, decision 192): on every distinct
config of every Validated base of each stored run, what main's line reading and this branch's YAML reading give for
each hook the engine runs. Main's hooks.py is loaded from `git show origin/main:...`. Engine interpreter, read only.
Usage: hooks_old_vs_new.py <clone> <run dir>..."""
import json
import subprocess
import sys
import types
from pathlib import Path

from blamingo_engine import git, hooks as new

clone = Path(sys.argv[1])
source = subprocess.run(["git", "-C", str(clone), "show", "origin/main:engine/src/blamingo_engine/hooks.py"],
                        capture_output=True, text=True, check=True).stdout
old = types.ModuleType("blamingo_engine.hooks_main")
old.__package__ = "blamingo_engine"
exec(compile(source, "hooks_main.py", "exec"), old.__dict__)


def reading(module, text: str, files: list[str]) -> dict:
    def safe(f, *args):
        try:
            return f(*args)
        except Exception as e:
            return f"raised {type(e).__name__}: {e}"
    return {"ruff_version": safe(module.ruff_version, text),
            "always_run mypy": safe(module.always_run, text, "mypy"),
            "lint_runs": safe(module.lint_runs, text, files, True),
            "fix_runs": safe(module.fix_runs, text, files, True),
            "bot_fixes": safe(module.bot_fixes, text, True),
            "stated": {h: safe(module.stated_entries, text, h) for h in ("ruff-check", "ruff-format", "mypy")}}


total = same = 0
for run in map(Path, sys.argv[2:]):
    mirror = run.parent / "mirror.git"
    configs: dict[str, str] = {}
    for file in sorted((run / "tasks").glob("*.json")):
        task = json.loads(file.read_text())
        if task["status"]["state"] != "Validated":
            continue
        text = new.pre_commit_config(mirror, task["base_commit"])
        if text:
            configs.setdefault(text, task["base_commit"])
    differ = []
    for text, commit in configs.items():
        tree = git.git("--git-dir", mirror, "ls-tree", "-r", "-z", "--name-only", commit).split("\0")[:-1]
        files = sorted(p for p in tree if p.endswith(new.LINT_SUFFIXES))
        a, b = reading(old, text, files), reading(new, text, files)
        total += 1
        if a == b:
            same += 1
        else:
            differ.append((commit, {k: (a[k], b[k]) for k in a if a[k] != b[k]}))
    print(f"== {run.parent.name}/{run.name}: {len(configs)} distinct configs at Validated bases, {len(configs) - len(differ)} read the same")
    for commit, changes in differ:
        print(f"   base {commit[:10]}:")
        for key, (a, b) in changes.items():
            print(f"     {key}:\n       main:   {str(a)[:400]}\n       branch: {str(b)[:400]}")
print(f"all: {same} of {total} distinct configs read the same")
