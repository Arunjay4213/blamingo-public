"""The fix variant loads, and makes AGENTS.md the file it states, at the base commit of every Validated task.
Uses the engine's own checkout and variant code. Usage, from engine/: uv run python ../experiments/zarr-lint-rule-2026-11/apply_check.py <run dir> <variant>"""

import json
import sys
import tempfile
from pathlib import Path

from blamingo_engine import git
from blamingo_engine.config import load_repo_config
from blamingo_engine.variants import load_variant

run, name = Path(sys.argv[1]), sys.argv[2]
cfg = load_repo_config("zarr-developers/zarr-python")
variant = load_variant(name)
print(f"variant {name}: sha256 {variant.sha256}, paths {variant.paths}")
expected = None
ok = 0
tasks = [json.loads(p.read_text()) for p in sorted((run / "tasks").glob("*.json"))]
tasks = [t for t in tasks if t["status"]["state"] == "Validated"]
for task in tasks:
    with tempfile.TemporaryDirectory(prefix="lint190-apply-") as tmp:
        checkout = Path(tmp) / "c"
        git.materialize(run.parent / "mirror.git", task["base_commit"], checkout, cfg.checkout_files)
        applied, message = git.apply_patch(checkout, variant.patch)
        text = (checkout / "AGENTS.md").read_text() if applied else None
        expected = expected or text
        if applied and text == expected:
            ok += 1
        else:
            print(f"{task['id']}: applied {applied} {message} same text {text == expected}")
print(f"applies with one text at {ok} of {len(tasks)} Validated bases")
