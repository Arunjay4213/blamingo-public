"""Known-answer check (d): the fix variant applies at the base commit of every used task, by the engine's apply check,
and its removal list is the removal list of `zarr-unwritten`, byte for byte.

Run from the engine folder: uv run python ../experiments/idea3-unwritten-rule/apply_check.py <run dir> <tasks.json>
"""

import json
import sys
import tempfile
from pathlib import Path

from blamingo_engine import git
from blamingo_engine.config import ENGINE_DIR
from blamingo_engine.store import RunPaths
from blamingo_engine.variants import load_variant


def main() -> None:
    paths = RunPaths(Path(sys.argv[1]).expanduser())
    used = [t for t in json.loads(Path(sys.argv[2]).read_text()) if t["used"]]
    folder = ENGINE_DIR / "variants"
    same = (folder / "zarr-unwritten.remove").read_bytes() == (folder / "zarr-unwritten-fix.remove").read_bytes()
    fix, removal = load_variant("zarr-unwritten-fix"), load_variant("zarr-unwritten")
    print(f"removal lists the same file: {same}; fix paths {fix.paths}; fix sha256 {fix.sha256}")
    print(f"removal sha256 {removal.sha256}; fix removes = removal removes: {fix.removes == removal.removes}")
    with tempfile.TemporaryDirectory() as tmp:
        index = Path(tmp) / "apply.index"
        failed = [t["id"] for t in used if not git.applies_at(paths.mirror, t["base_commit"], fix.patch, index)]
    print(f"the fix patch applies at {len(used) - len(failed)} of {len(used)} used tasks' base commits; "
          f"not at: {failed or 'none'}")
    if failed or not same or fix.removes != removal.removes:
        sys.exit(1)


if __name__ == "__main__":
    main()
