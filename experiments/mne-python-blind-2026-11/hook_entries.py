"""Per stored run, the ruff hook entries of every Validated task's base pre-commit config, as the engine now reads them.

A run whose bases all have one entry per ruff hook with no `files` or `exclude` runs exactly the commands it ran
before the engine read entries and patterns, so none of its stored gate or lint results can change.
Run from engine/: uv run python ../experiments/mne-python-blind-2026-11/hook_entries.py <run dir> [<run dir> ...]
"""

import json
import sys
from collections import Counter
from pathlib import Path

from blamingo_engine import hooks

for run in map(Path, sys.argv[1:]):
    mirror = run.parent / "mirror.git"
    bases = sorted({json.loads(p.read_text())["base_commit"] for p in (run / "tasks").glob("*.json")
                    if json.loads(p.read_text())["status"]["state"] == "Validated"})
    shapes: Counter = Counter()
    for base in bases:
        text = hooks.pre_commit_config(mirror, base)
        shape = []
        for name in hooks.RUFF_HOOKS:
            runs = hooks._ruff_runs(text, name)
            shape.append(f"{name}: {runs}" if isinstance(runs, str) else
                         f"{name}: {len(runs)} entries, patterns {[filters for _, _, filters in runs]}")
        shapes["; ".join(shape)] += 1
    print(f"{run}: {len(bases)} Validated base commits")
    for shape, count in shapes.most_common():
        print(f"  {count}: {shape}")
