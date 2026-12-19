"""Per distinct text, how many tasks' base commits hold each CI definition the sympy config and gate are taken from.

usage: python3 -I bases.py <repo dir with mirror.git> <run id> [state]

Reads git only. A gate check is the base commit's own rule, so each definition should be one text over the tasks, or
the config must say how it differs (as tox's bases.py, experiments/blind-loop-2026-11/).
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


def job(text: str, name: str) -> str:
    """The lines of one job of a GitHub workflow, from `  <name>:` to the next job."""
    m = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  [\w-]+:\n|\Z)", text, re.MULTILINE | re.DOTALL)
    return m[1].rstrip() if m else "<missing>"


def runs(text: str) -> str:
    """Only the `run:` lines and python-version of a job, so action pins bumped by dependabot do not split texts."""
    return "\n".join(l.strip() for l in text.splitlines() if re.search(r"run:|python-version", l)) or "<none>"


def md_section(text: str, heading: str) -> str:
    m = re.search(rf"^#+ {re.escape(heading)}\n(.*?)(?=^#+ |\Z)", text, re.MULTILINE | re.DOTALL)
    return hashlib.sha256(m[1].encode()).hexdigest()[:12] if m else "<missing>"


def digest(text: str) -> str:
    return "<missing>" if text == "<missing>" else hashlib.sha256(text.encode()).hexdigest()[:12]


bases = []
for f in sorted((repo_dir / run_id / "tasks").glob("*.json")):
    task = json.loads(f.read_text())
    if state is None and task["status"]["state"] in ("Candidate", "Validated") or task["status"]["state"] == state:
        bases.append(task["base_commit"])
print(f"{len(bases)} tasks, {len(set(bases))} distinct base commits")

workflow = ".github/workflows/runtests.yml"
readers = {
    "runtests.yml job code-quality, run lines": lambda c: runs(job(show(c, workflow), "code-quality")),
    "runtests.yml job tests-latest, run lines": lambda c: runs(job(show(c, workflow), "tests-latest")),
    "runtests.yml job mypy, run lines": lambda c: runs(job(show(c, workflow), "mypy")),
    "requirements-dev.txt": lambda c: show(c, "requirements-dev.txt"),
    "pyproject.toml [tool.pytest.ini_options] addopts": lambda c: "\n".join(
        l for l in show(c, "pyproject.toml").splitlines() if l.startswith("addopts")) or "<none>",
    "bin/test_setup.py": lambda c: digest(show(c, "bin/test_setup.py")),
    "sympy/testing/tests/test_code_quality.py": lambda c: digest(show(c, "sympy/testing/tests/test_code_quality.py")),
    "test_code_quality.py test_files is @slow, so `bin/test quality` deselects it": lambda c: str(
        "@slow\ndef test_files" in show(c, "sympy/testing/tests/test_code_quality.py")),
    "writing-tests.md section Code Quality Checks": lambda c: md_section(
        show(c, "doc/src/contributing/new-contributors-guide/writing-tests.md"), "Code Quality Checks"),
    "sympy/release.py reads sympy/_version.py": lambda c: str("sympy._version" in show(c, "sympy/release.py")),
    "AGENTS.md": lambda c: digest(show(c, "AGENTS.md")),
    "CLAUDE.md": lambda c: digest(show(c, "CLAUDE.md")),
    "AGENTS.md or CLAUDE.md names `bin/test quality` / `ruff check sympy`": lambda c: " / ".join(
        str(any(w in show(c, f) for f in ("AGENTS.md", "CLAUDE.md"))) for w in ("bin/test quality", "ruff check sympy")),
    ".pre-commit-config.yaml": lambda c: digest(show(c, ".pre-commit-config.yaml")),
}
for name, read in readers.items():
    texts = Counter(read(c) for c in bases)
    print(f"\n== {name}: {len(texts)} distinct text(s)")
    for text, n in texts.most_common():
        print(f"-- {n} tasks:\n{text[:1500]}")
