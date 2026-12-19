"""Per commit that changed one of the named files since a date, the lines of each file that match a pattern.

Usage: python3 -I history.py <clone> <since> <regex> <path> [<path> ...]
Reads a local clone with git; prints one block per commit, oldest first.
"""

import re
import subprocess
import sys


def git(clone: str, *args: str) -> str:
    return subprocess.run(["git", "-C", clone, *args], capture_output=True, text=True, check=False).stdout


def main() -> None:
    clone, since, pattern, *paths = sys.argv[1:]
    rx = re.compile(pattern)
    commits = git(clone, "rev-list", "--reverse", f"--since={since}", "HEAD", "--", *paths).split()
    previous: dict[str, list[str]] = {}
    for commit in commits:
        date = git(clone, "show", "-s", "--format=%cd", "--date=short", commit).strip()
        lines: dict[str, list[str]] = {}
        for path in paths:
            text = git(clone, "show", f"{commit}:{path}")
            lines[path] = [line.strip() for line in text.splitlines() if rx.search(line)]
        if lines != previous:
            print(f"{commit[:10]} {date}")
            for path, found in lines.items():
                if found != previous.get(path):
                    print(f"  {path}: {' | '.join(found) if found else '(none)'}")
        previous = lines


if __name__ == "__main__":
    main()
