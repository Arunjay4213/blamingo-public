"""A variant of `engine/variants/` as the engine makes it at each base of a task list: `load_variant`, then
`git.materialize` with it, then the change to `AGENTS.md` against the base's. It holds when the only line with text the
variant adds is B's sentence and it removes none. Reads the mirror only; its checkouts are in a scratch folder that is
removed. Run from engine/:
  uv run python ../experiments/three-arms-2026-11/variant_engine_check.py <run dir> <tasks file> <variant name>"""

import difflib
import json
import sys
import tempfile
from pathlib import Path

from blamingo_engine import git
from blamingo_engine.variants import load_variant

SENTENCE = "Write tests for your change and make them pass."
run, tasks_file, name = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
mirror = run.parent / "mirror.git"
variant = load_variant(name)
print(f"{name}: sha256 {variant.sha256}, paths {variant.paths}")
ids = [line.strip() for line in tasks_file.read_text().splitlines() if line.strip() and not line.startswith("#")]
texts, good = set(), 0
with tempfile.TemporaryDirectory(prefix="variant-check-") as tmp:
    for task_id in ids:
        base = json.loads((run / "tasks" / f"{task_id}.json").read_text())["base_commit"]
        dest = Path(tmp) / task_id
        git.materialize(mirror, base, dest, {}, variant.patch, variant.removes)
        before = (git.git("--git-dir", mirror, "show", f"{base}:AGENTS.md").splitlines()
                  if git.file_exists(mirror, base, "AGENTS.md") else [])
        after = (dest / "AGENTS.md").read_text().splitlines()
        delta = [d for d in difflib.ndiff(before, after) if d[:2] in ("+ ", "- ")]
        ok = [d for d in delta if d.strip() not in ("+", "-")] == [f"+ {SENTENCE}"]
        good += ok
        texts.add("\n".join(before))
        print(f"{task_id} {base[:10]} {'one line' if ok else 'DIFFERS'}: {delta}")
        git.remove_checkout(dest)
print(f"{name}: applies through the engine at {good} of {len(ids)} bases with exactly the one sentence added; "
      f"{len(texts)} distinct base texts of AGENTS.md")
sys.exit(0 if good == len(ids) else 1)
