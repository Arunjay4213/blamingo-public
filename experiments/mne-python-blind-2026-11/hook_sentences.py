"""`gap`'s sentence for each ruff hook check at the newest Validated base of stored runs, against the sentence the
engine wrote before hook entries existed: "Run `<command>` on the `.py`, `.pyi` and `.ipynb` files you changed, as the
`<hook>` hook of `.pre-commit-config.yaml` does, and fix what it reports until it passes." with the one command.
Run from engine/: uv run python ../experiments/mne-python-blind-2026-11/hook_sentences.py <run dir> ...
"""

import json
import subprocess
import sys
from pathlib import Path

from blamingo_engine import gap, hooks
from blamingo_engine.config import load_repo_config

for run in map(Path, sys.argv[1:]):
    mirror = run.parent / "mirror.git"
    cfg = load_repo_config(json.loads((run / "run.json").read_text())["repo"])
    bases = {json.loads(p.read_text())["base_commit"] for p in (run / "tasks").glob("*.json")
             if json.loads(p.read_text())["status"]["state"] == "Validated"}
    newest = max(bases, key=lambda b: int(subprocess.run(["git", "--git-dir", str(mirror), "show", "-s", "--format=%ct",
                                                          b], capture_output=True, text=True, check=True).stdout))
    text = hooks.pre_commit_config(mirror, newest)
    for check in (c for c in cfg.gate if c.hook in hooks.RUFF_HOOKS):
        sentence, _ = gap.gate_sentence(cfg, check, text, lambda p: None)
        (command, _, _), = hooks.stated_entries(text, check.hook)
        before = (f"Run `{command}` on the `.py`, `.pyi` and `.ipynb` files you changed, as the `{check.hook}` hook of "
                  f"`{hooks.PRE_COMMIT_CONFIG}` does, and fix what it reports until it passes.")
        print(f"{cfg.repo} {check.name} at {newest[:10]}: {'the same as before' if sentence == before else 'CHANGED'}"
              f" | {sentence}")
