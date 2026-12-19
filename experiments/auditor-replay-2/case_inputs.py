"""Print, for each task given, the sha256 of what its case alone reads, so `run.sh` can read back a case whose own
inputs did not change and run again only the cases whose inputs did.

For each task: `case`, the sha256 of its case object in a cases file `make_cases.py` wrote (its attempts, the planted
change's diff and team grade among them, and its image's tag), as JSON with sorted keys; and `trees`, the sha256 of
every file and link under `<trees>/<task>/` (the base, gold and attempt trees), by relative path, content or link
target. What every case reads alike (the auditor, the runner settings, the engine's cases files by hash, the replay's
arguments) is checked by `run.sh` itself. No model is called.

`python3 -I case_inputs.py --cases FILE --trees DIR --tasks ID [ID ...]` prints one JSON object, task to
`{"case": sha256, "trees": sha256}`. With `--case-only` it leaves `trees` out, for an earlier start's cases file whose
trees were not recorded then.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path


def case_sha256(case: dict) -> str:
    return hashlib.sha256(json.dumps(case, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def trees_sha256(folder: Path) -> str:
    digest = hashlib.sha256()
    for top, folders, files in os.walk(folder):
        folders.sort()
        for name in sorted(files + [name for name in folders if (Path(top) / name).is_symlink()]):
            path = Path(top) / name
            digest.update(str(path.relative_to(folder)).encode() + b"\0")
            if path.is_symlink():
                digest.update(b"link\0" + os.readlink(path).encode())
            else:
                digest.update(b"file\0" + hashlib.sha256(path.read_bytes()).digest())
            digest.update(b"\0")
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--trees", type=Path)
    parser.add_argument("--tasks", nargs="+", required=True)
    parser.add_argument("--case-only", action="store_true")
    arguments = parser.parse_args()
    if not arguments.case_only and arguments.trees is None:
        parser.error("--trees is needed without --case-only")

    by_id = {case["task_id"]: case for case in json.loads(arguments.cases.read_text(encoding="utf-8"))}
    inputs = {}
    for task in arguments.tasks:
        if task not in by_id:
            continue
        inputs[task] = {"case": case_sha256(by_id[task])}
        if not arguments.case_only:
            inputs[task]["trees"] = trees_sha256(arguments.trees / task)
    print(json.dumps(inputs, sort_keys=True))


if __name__ == "__main__":
    main()
