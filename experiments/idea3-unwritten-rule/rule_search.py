"""Where the release-note rule is stated: every file of a tree that matches the rule's words, with the lines.

Usage:
  python rule_search.py commits <mirror.git> <tasks.json>   every file at every base commit, counted over commits
  python rule_search.py tree <folder>                       every file of a checked-out tree, such as a workspace

The existing fragments (`changes/<number>.<type>.md`) are left out: they are notes, not a statement of the rule.
"""

import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

WORDS = r"changes/|towncrier|release.note|news.fragment|changelog"
FRAGMENT = re.compile(r"^changes/\d+\.[a-z]+\.md$")


def at_commits(mirror: Path, tasks_file: Path) -> None:
    commits = sorted({t["base_commit"] for t in json.loads(tasks_file.read_text())})
    files = defaultdict(set)
    lines = defaultdict(set)
    for c in commits:
        out = subprocess.run(["git", "--git-dir", str(mirror), "grep", "-n", "-i", "-I", "-E", WORDS, c],
                             capture_output=True, text=True).stdout
        for line in out.splitlines():
            _, path, _, text = line.split(":", 3)
            if FRAGMENT.match(path):
                continue
            files[path].add(c)
            lines[path].add(text.strip()[:160])
    print(f"{len(commits)} base commits")
    for path in sorted(files, key=lambda p: (-len(files[p]), p)):
        print(f"\n{path}: at {len(files[path])} of {len(commits)} commits; distinct matching lines:")
        for text in sorted(lines[path])[:12]:
            print(f"    {text}")
        if len(lines[path]) > 12:
            print(f"    ... {len(lines[path]) - 12} more")


def in_tree(folder: Path) -> None:
    out = subprocess.run(["grep", "-r", "-n", "-i", "-I", "-E", WORDS, "--exclude-dir=.git", "."],
                         cwd=folder, capture_output=True, text=True).stdout
    hits = defaultdict(list)
    for line in out.splitlines():
        path, _, text = line.removeprefix("./").split(":", 2)
        if not FRAGMENT.match(path):
            hits[path].append(text.strip()[:160])
    for path in sorted(hits):
        print(f"{path}:")
        for text in hits[path]:
            print(f"    {text}")
    fragments = sorted(p.name for p in (folder / "changes").glob("*.md")) if (folder / "changes").is_dir() else []
    print(f"\nfiles matching: {len(hits)}; fragments left in changes/: {len(fragments)}")


if __name__ == "__main__":
    if sys.argv[1] == "commits":
        at_commits(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        in_tree(Path(sys.argv[2]))
