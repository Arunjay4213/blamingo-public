"""What the fix line quotes, at every Validated task's base commit: the three hooks of `.pre-commit-config.yaml`, the
ruff they pin against the ruff of `uv.lock`, the text of `changes/README.md`, and whether an instruction file exists.
Reads the mirror only. Usage: python3 -I bases.py <run dir>"""

import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

run = Path(sys.argv[1])
mirror = run.parent / "mirror.git"


def show(commit: str, path: str) -> str | None:
    out = subprocess.run(["git", "--git-dir", str(mirror), "show", f"{commit}:{path}"], capture_output=True, text=True)
    return out.stdout if out.returncode == 0 else None


def hook_lines(text: str, hook: str) -> str:
    m = re.search(rf"^\s*-\s+id:\s*{hook}\b.*?(?=^\s*-\s+(?:id|repo):|\Z)", text, re.MULTILINE | re.DOTALL)
    return " ".join(line.strip() for line in m[0].splitlines() if re.match(r"\s*(-\s+id|args|entry):", line)) if m else "-"


def lock_ruff(lock: str) -> str:
    m = re.search(r'^name = "ruff"\nversion = "([^"]+)"', lock, re.MULTILINE)
    return m[1] if m else "-"


rows = Counter()
readme = Counter()
instruction = Counter()
for path in sorted((run / "tasks").glob("*.json")):
    task = json.loads(path.read_text())
    if task["status"]["state"] != "Validated":
        continue
    commit = task["base_commit"]
    config = show(commit, ".pre-commit-config.yaml") or ""
    rev = re.search(r"ruff-pre-commit\s*\n\s*rev:\s*v?(\S+)", config)
    rows[(rev[1] if rev else "-", lock_ruff(show(commit, "uv.lock") or ""), hook_lines(config, "ruff-check"),
          hook_lines(config, "ruff-format"), hook_lines(config, "mypy"))] += 1
    note = show(commit, "changes/README.md")
    readme[hashlib.sha256(note.encode()).hexdigest()[:12] if note else "-"] += 1
    instruction[tuple(name for name in ("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md") if show(commit, name) is not None)] += 1

print("pre-commit ruff rev | uv.lock ruff | ruff-check hook | ruff-format hook | mypy hook: tasks")
for row, n in sorted(rows.items()):
    print(" | ".join(row), f": {n}")
print("changes/README.md sha256 prefix:", dict(readme))
print("instruction files at the base:", dict(instruction))
