"""Known-answer check (e) of version 2: at every used task, no file of the human change is among the paths Grade
leaves out of a diff (`Variant.paths_at` at the task's base), so a note named as the human named it is graded.

Run from the engine folder: uv run python ../experiments/idea3-unwritten-rule/left_out_check.py <run dir> <tasks.json> <variant>
"""

import json
import sys
from pathlib import Path

from blamingo_engine.store import RunPaths, read_json
from blamingo_engine.variants import load_variant


def main() -> None:
    paths = RunPaths(Path(sys.argv[1]).expanduser())
    used = [t for t in json.loads(Path(sys.argv[2]).read_text()) if t["used"]]
    variant = load_variant(sys.argv[3])
    clashes = {}
    for t in used:
        task = read_json(paths.task_file(t["id"]))
        human = {c["path"] for c in task["changes"]}
        left_out = set(variant.paths_at(paths.mirror, t["base_commit"]))
        if human & left_out:
            clashes[t["id"]] = sorted(human & left_out)
    notes = {i: p for i, ps in clashes.items() for p in ps if p.startswith("changes/") or "/changes/" in p}
    print(f"{variant.name}: {len(variant.removes)} listed files; {len(used)} used tasks; tasks where a file of the "
          f"human change would be left out of a diff: {len(clashes)} {clashes or ''}; of them release notes: "
          f"{len(notes)} {notes or ''}")
    if notes:
        sys.exit(1)


if __name__ == "__main__":
    main()
