"""Per distinct text, how many tasks' base commits hold each CI definition the PennyLane gate is taken from. Reads git
only.

usage: python3 -I bases.py <repo dir with mirror.git> <run id> [state]

A gate check is the base commit's own rule, so each definition must be one the gate's command can run at every base.
"""
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

repo_dir, run_id = Path(sys.argv[1]), sys.argv[2]
state = sys.argv[3] if len(sys.argv) > 3 else None
mirror = repo_dir / "mirror.git"


def show(commit: str, path: str) -> str:
    out = subprocess.run(["git", "--git-dir", str(mirror), "show", f"{commit}:{path}"], capture_output=True, text=True)
    return out.stdout if out.returncode == 0 else "<missing>"


def lines(text: str, pattern: str) -> str:
    return "\n".join(line.strip() for line in text.splitlines() if re.search(pattern, line)) or "<none>"


def group(text: str, name: str, keys: tuple[str, ...]) -> str:
    body = re.search(rf"^{name} = \[\n(.*?)^\]", text, re.MULTILINE | re.DOTALL)
    if not body:
        return "<missing>"
    return " ".join(x for x in re.findall(r'"([^"]+)"', body[1]) if x.split("=")[0].split("~")[0].split(">")[0] in keys)


def lock_pins(text: str, names: tuple[str, ...]) -> str:
    pins = dict(re.findall(r'^\[\[package\]\]\nname = "([^"]+)"\nversion = "([^"]+)"', text, re.MULTILINE))
    return " ".join(f"{n}=={pins.get(n, '-')}" for n in names)


bases = []
for f in sorted((repo_dir / run_id / "tasks").glob("*.json")):
    task = json.loads(f.read_text())
    if state is None and task["status"]["state"] in ("Candidate", "Validated") or task["status"]["state"] == state:
        bases.append(task["base_commit"])
print(f"{len(bases)} tasks, {len(set(bases))} distinct base commits")

lint_tools = ("black", "isort", "pylint", "astroid", "tach")
readers = {
    "image key files (pyproject.toml, uv.lock, module-validation.yml)": lambda c: hashlib.sha256(
        "".join(show(c, p) for p in ("pyproject.toml", "uv.lock", ".github/workflows/module-validation.yml")).encode()
    ).hexdigest()[:12],
    "format.yml, the run lines of job black-pylint": lambda c: lines(show(c, ".github/workflows/format.yml"),
                                                                      r"^\s+(black|isort|run: (uv|python))"),
    "format.yml, step names": lambda c: lines(show(c, ".github/workflows/format.yml"), r"- name:"),
    "pyproject.toml group dev, lint tools": lambda c: group(show(c, "pyproject.toml"), "dev", lint_tools),
    "uv.lock pins of the lint tools": lambda c: lock_pins(show(c, "uv.lock"), lint_tools),
    "module-validation.yml tach lines": lambda c: lines(show(c, ".github/workflows/module-validation.yml"), "tach"),
    "changelog_reminder.yml changelog_regex": lambda c: lines(show(c, ".github/workflows/changelog_reminder.yml"),
                                                                "changelog_regex"),
    ".pylintrc fail-on and disable": lambda c: lines(show(c, ".pylintrc"), r"^(fail-on|disable|jobs)"),
    "tests/.pylintrc fail-on": lambda c: lines(show(c, "tests/.pylintrc"), r"^(fail-on|jobs)"),
    "AGENTS.md section Linting and formatting": lambda c: "present" if "# Linting and formatting" in show(c, "AGENTS.md")
    else "absent",
    "AGENTS.md section Changelog": lambda c: lines(show(c, "AGENTS.md"), "changelog-dev"),
    "pullrequests.rst changelog rule": lambda c: lines(show(c, "doc/development/guide/pullrequests.rst"),
                                                       "changelog entry for all"),
}
for name, read in readers.items():
    texts = Counter(read(c) for c in bases)
    print(f"\n== {name}: {len(texts)} distinct text(s)")
    for text, n in texts.most_common():
        print(f"-- {n} tasks:\n{text[:1500]}")
