"""The pre-commit hooks and the lint tools the CI workflows name, for the five repos of #226, at their mirrors' HEAD
(issue #255, item G). Read only. Usage: python3 -I hooks_226.py"""
import re
import subprocess
from pathlib import Path

RUNS = Path.home() / "blamingo-runs"
for slug in ("pydata__xarray", "PennyLaneAI__pennylane", "mne-tools__mne-python", "sympy__sympy", "getsentry__sentry-python"):
    mirror = RUNS / slug / "mirror.git"

    def show(path, mirror=mirror):
        r = subprocess.run(["git", "--git-dir", str(mirror), "show", f"HEAD:{path}"], capture_output=True, text=True)
        return r.stdout if r.returncode == 0 else ""
    config = show(".pre-commit-config.yaml")
    ids = re.findall(r"^\s*-\s*id:\s*(\S+)", config, re.M)
    print(f"== {slug}: hooks {ids}")
    listing = subprocess.run(["git", "--git-dir", str(mirror), "ls-tree", "--name-only", "HEAD", ".github/workflows/"],
                             capture_output=True, text=True).stdout.split()
    for wf in listing:
        tools = sorted({t for t in re.findall(r"\b(flake8|pyright|pylint|black|isort|mypy|ruff|pre-commit|prek|codespell|ty|pyrefly|blackdoc|numpydoc)\b", show(wf))})
        if tools:
            print(f"   {wf}: {tools}")
