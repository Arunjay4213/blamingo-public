"""Per distinct text, how many tasks' base commits hold each CI definition the tox gate is taken from. Reads git only.

usage: python3 -I bases.py <repo dir with mirror.git> <run id> [state]

A gate check is the base commit's own rule, so each definition should be one text over the tasks, or the config must
say how it differs (#190 `bases.py`, #206 `bases.py`).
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


def section(text: str, start: str) -> str:
    """The lines of a TOML table from its header to the next header."""
    m = re.search(rf"^{re.escape(start)}\n(.*?)(?=^\[|\Z)", text, re.MULTILINE | re.DOTALL)
    return m[1].strip() if m else "<missing>"


def ruff_hooks(text: str) -> str:
    blocks = re.findall(r"- repo: https://github.com/astral-sh/ruff-pre-commit\n(.*?)(?=\n  - repo:|\Z)", text, re.DOTALL)
    return "\n".join(b.strip() for b in blocks) or "<missing>"


bases = []
for f in sorted((repo_dir / run_id / "tasks").glob("*.json")):
    task = json.loads(f.read_text())
    if state is None and task["status"]["state"] in ("Candidate", "Validated") or task["status"]["state"] == state:
        bases.append(task["base_commit"])
print(f"{len(bases)} tasks, {len(set(bases))} distinct base commits")

def locked(text: str, names: tuple[str, ...]) -> str:
    """The versions pylock.toml pins for `names`, from its [[packages]] tables."""
    pins = dict(re.findall(r'^\[\[packages\]\]\nname = "([^"]+)"\nversion = "([^"]+)"', text, re.MULTILINE))
    return " ".join(f"{n}=={pins.get(n, '-')}" for n in names) if text != "<missing>" else "<missing>"


readers = {
    "ruff rev form": lambda c: "frozen" if "# frozen:" in ruff_hooks(show(c, ".pre-commit-config.yaml")) else "tag",
    "pylock.toml pins of the type tools": lambda c: locked(show(c, "pylock.toml"), ("ty", "mypy", "pyrefly")),
    "pyproject.toml, whole (the prepared image's key)": lambda c: hashlib.sha256(show(c, "pyproject.toml").encode()).hexdigest()[:12],
    "tox.toml [env.type]": lambda c: section(show(c, "tox.toml"), "[env.type]"),
    "pyproject.toml [tool.towncrier]": lambda c: section(show(c, "pyproject.toml"), "[tool.towncrier]"),
    "pyproject.toml [dependency-groups] type": lambda c: (re.search(r"^type = \[\n(.*?)^\]", show(c, "pyproject.toml"),
                                                                     re.MULTILINE | re.DOTALL) or [None, "<missing>"])[1],
    ".pre-commit-config.yaml ruff hooks": lambda c: ruff_hooks(show(c, ".pre-commit-config.yaml")),
    ".github/workflows/news.yaml": lambda c: show(c, ".github/workflows/news.yaml"),
    "news check in check.yaml": lambda c: "\n".join(l for l in show(c, ".github/workflows/check.yaml").splitlines()
                                                    if "news" in l.lower()) or "<none>",
}
for name, read in readers.items():
    texts = Counter(read(c) for c in bases)
    print(f"\n== {name}: {len(texts)} distinct text(s)")
    for text, n in texts.most_common():
        print(f"-- {n} tasks:\n{text[:1200]}")
