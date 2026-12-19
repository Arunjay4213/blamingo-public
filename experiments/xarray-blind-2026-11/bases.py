"""Per file a CI definition reads, the distinct texts over the base commits of a run's tasks, and which tasks have each.

python3 -I bases.py <run dir> <state> <path> [<path> ...]
<state> is a task state such as Candidate or Validated, or `all`. Reads the run's tasks and its git mirror, writes nothing.
"""

import hashlib
import json
import subprocess
import sys
from pathlib import Path


def show(mirror: Path, commit: str, path: str) -> bytes:
    run = subprocess.run(["git", "--git-dir", str(mirror), "show", f"{commit}:{path}"], capture_output=True)
    return run.stdout if run.returncode == 0 else b""


def main() -> None:
    run_dir, state, *paths = sys.argv[1:]
    run_dir = Path(run_dir)
    mirror = run_dir.parent / "mirror.git"
    tasks = [json.loads(p.read_text()) for p in sorted((run_dir / "tasks").glob("*.json"))]
    tasks = [t for t in tasks if state == "all" or t["status"]["state"] == state]
    print(f"{len(tasks)} tasks in state {state}, {len({t['base_commit'] for t in tasks})} distinct base commits")
    for path in paths:
        by_text: dict[str, list[dict]] = {}
        for task in tasks:
            text = show(mirror, task["base_commit"], path)
            by_text.setdefault(hashlib.sha256(text).hexdigest()[:12] if text else "absent", []).append(task)
        print(f"{path}: {len(by_text)} distinct texts")
        for key, group in sorted(by_text.items(), key=lambda kv: min(t["pr"]["merged_at"] for t in kv[1])):
            numbers = sorted(t["pr"]["number"] for t in group)
            first = min(t["pr"]["merged_at"] for t in group)[:10]
            print(f"  {key}: {len(group)} tasks, first merged {first}, pull requests {numbers[0]} to {numbers[-1]}")


if __name__ == "__main__":
    main()
