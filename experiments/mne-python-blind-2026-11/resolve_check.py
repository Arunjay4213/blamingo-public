"""Before any image build: whether the config's install resolves at the oldest and newest base commit of the sample,
by `uv pip compile` on the host for linux aarch64 and Python 3.12 with the same packages and `--exclude-newer` the
base's committer time. Network reads of the package index only; no container.
Run from engine/: uv run python ../experiments/mne-python-blind-2026-11/resolve_check.py <run dir> <scratch dir>
"""

import json
import shlex
import subprocess
import sys
from pathlib import Path

from blamingo_engine.config import load_repo_config

run, scratch = Path(sys.argv[1]), Path(sys.argv[2])
mirror = run.parent / "mirror.git"
cfg = load_repo_config("mne-tools/mne-python")
words = shlex.split(cfg.install_command[2].split(" && ")[0])
packages = words[words.index("test") + 1:]
bases = sorted({json.loads((run / "tasks" / f"{i}.json").read_text())["base_commit"]
                for i in json.loads((run / "run.json").read_text())["validate_sample"]["tasks"]},
               key=lambda b: subprocess.run(["git", "--git-dir", str(mirror), "show", "-s", "--format=%ct", b],
                                            capture_output=True, text=True, check=True).stdout)
for base in (bases[0], bases[-1]):
    date = subprocess.run(["git", "--git-dir", str(mirror), "show", "-s", "--format=%cd",
                           "--date=format-local:%Y-%m-%dT%H:%M:%SZ", base], capture_output=True, text=True, check=True,
                          env={"TZ": "UTC"}).stdout.strip()
    folder = scratch / base[:10]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "pyproject.toml").write_bytes(subprocess.run(["git", "--git-dir", str(mirror), "show",
                                                            f"{base}:pyproject.toml"], capture_output=True,
                                                           check=True).stdout)
    (folder / "extra.txt").write_text("\n".join(packages) + "\n")
    done = subprocess.run(["uv", "pip", "compile", "--quiet", "--python-version", "3.12", "--python-platform",
                           "aarch64-unknown-linux-gnu", "--exclude-newer", date, "pyproject.toml", "extra.txt",
                           "--extra", "hdf5", "--group", "test"], cwd=folder, capture_output=True, text=True)
    lines = done.stdout.splitlines()
    print(f"{base[:10]} {date}: exit {done.returncode}, {sum(1 for x in lines if '==' in x)} pins"
          + (f" | {done.stderr.strip()[-600:]}" if done.returncode else ""))
