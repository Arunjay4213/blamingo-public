"""The `changelog` check's program at a base from before 2026-09-27, when autofix.yml renamed only `<type>.rst` stubs
(its own rename_towncrier.py), run on the host in a folder holding that base's two files the program reads.
Expected, fixed before the run: `bugfix.rst` passes, `bugfix.2.rst` fails, `N.bugfix.rst` passes.
Run from engine/: uv run python ../experiments/mne-python-blind-2026-11/changelog_old_base.py <mirror> <commit> <dir>
"""

import subprocess
import sys
from pathlib import Path

from blamingo_engine.config import load_repo_config

mirror, commit, folder = sys.argv[1], sys.argv[2], Path(sys.argv[3])
program = next(c for c in load_repo_config("mne-tools/mne-python").gate if c.name == "changelog").command[2]
for path in ("pyproject.toml", ".github/workflows/autofix.yml"):
    (folder / path).parent.mkdir(parents=True, exist_ok=True)
    (folder / path).write_bytes(subprocess.run(["git", "--git-dir", mirror, "show", f"{commit}:{path}"],
                                               capture_output=True, check=True).stdout)
(folder / "doc/changes/dev").mkdir(parents=True, exist_ok=True)
ok = True
for name, want in (("bugfix.rst", 0), ("bugfix.2.rst", 1), ("12345.bugfix.rst", 0)):
    (folder / "doc/changes/dev" / name).write_text("Planted, by `Eric Larson`_.\n")
    done = subprocess.run([sys.executable, "-c", program, "12345", f"doc/changes/dev/{name}"], cwd=folder,
                          capture_output=True, text=True)
    ok &= (done.returncode != 0) == bool(want)
    print(f"{name}: exit {done.returncode}, expected {'non-zero' if want else 0} | {(done.stdout + done.stderr).strip()}")
print("KNOWN ANSWER HOLDS" if ok else "KNOWN ANSWER FAILS")
