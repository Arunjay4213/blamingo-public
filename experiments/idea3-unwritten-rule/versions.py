"""How many versions of each file there are at a set of base commits, and the newest commit of each version.

Usage: python versions.py [--dump DIR] <mirror.git> <tasks.json> <path> [<path> ...]
With --dump, each version is written to DIR/<path with / as __>/<newest commit>.
"""

import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path


def blob(mirror: Path, commit: str, path: str) -> str | None:
    out = subprocess.run(["git", "--git-dir", str(mirror), "rev-parse", "--quiet", "--verify", f"{commit}:{path}"],
                         capture_output=True, text=True)
    return out.stdout.strip() or None


def main() -> None:
    args = sys.argv[1:]
    dump = None
    if "--dump" in args:
        i = args.index("--dump")
        dump = Path(args[i + 1])
        del args[i:i + 2]
    mirror, tasks = Path(args[0]), json.loads(Path(args[1]).read_text())
    commits = list(dict.fromkeys(t["base_commit"] for t in sorted(tasks, key=lambda t: t["number"])))
    for path in args[2:]:
        by_blob = defaultdict(list)
        for c in commits:
            by_blob[blob(mirror, c, path)].append(c)
        print(f"{path}: {len(by_blob)} versions over {len(commits)} commits")
        for b, cs in by_blob.items():
            numbers = [str(t["number"]) for t in tasks if t["base_commit"] in cs]
            print(f"    {b or 'absent':<40} at {len(cs):>2} commits, newest {cs[-1][:10]}; tasks {' '.join(numbers)}")
            if dump and b:
                out = dump / path.replace("/", "__") / f"{cs[-1][:10]}"
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(subprocess.run(["git", "--git-dir", str(mirror), "cat-file", "blob", b],
                                               capture_output=True, check=True).stdout)


if __name__ == "__main__":
    main()
