"""What mne-python's Candidates need, read from the task files and the mirror only: no container.

Per Candidate: the image it needs (base pyproject.toml and mne/datasets/config.py), whether a hidden test file uses
the testing dataset, whether the change bumps the dataset version, and whether it touches Python files that the ruff
hook's first entry does not name (doc/, tutorials/, examples/).
Run from engine/: uv run python ../experiments/mne-python-blind-2026-11/candidates.py <run dir>
"""

import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

from blamingo_engine.config import load_repo_config
from blamingo_engine.images import image_key_at

run = Path(sys.argv[1])
mirror = run.parent / "mirror.git"
cfg = load_repo_config("mne-tools/mne-python")
tasks = [json.loads(p.read_text()) for p in sorted((run / "tasks").glob("*.json"))]
candidates = [t for t in tasks if t["status"]["state"] == "Candidate"]


def show(commit: str, path: str) -> str:
    done = subprocess.run(["git", "--git-dir", str(mirror), "show", f"{commit}:{path}"], capture_output=True,
                          text=True, check=False)
    return done.stdout if done.returncode == 0 else ""


DATA = re.compile(r"requires_testing_data|testing\.data_path|testing\._pytest_param|_pytest_mark\(\)")
images = Counter()
data_files = data_tasks = bumps = outside = 0
for t in candidates:
    images[image_key_at(cfg, mirror, t["base_commit"])] += 1
    uses = [f for f in t["tests_to_run"] if DATA.search(show(t["pr"]["head_sha"], f))]
    data_files += len(uses)
    data_tasks += bool(uses)
    bumps += "mne/datasets/config.py" in [c["path"] for c in t["changes"]] and bool(
        re.search(r'^[-+]\s+(testing|misc)="', t["gold_patch"], re.MULTILINE))
    outside += any(c["path"].endswith(".py") and re.match(r"^(doc|tutorials|examples)/", c["path"])
                   for c in t["changes"])
print(f"Candidates: {len(candidates)}")
print(f"distinct images (pyproject.toml, mne/datasets/config.py at the base): {len(images)}; "
      f"largest groups {images.most_common(5)}")
print(f"Candidates with a hidden test file that uses the testing dataset: {data_tasks} "
      f"({data_files} of {sum(len(t['tests_to_run']) for t in candidates)} files)")
print(f"Candidates whose change bumps the testing or misc dataset version: {bumps}")
print(f"Candidates that change a .py file under doc/, tutorials/ or examples/: {outside}")
