"""Addendum check 2: the statements (what the agent is told) that still name a gated rule, with the lines that do.

python3 -I gated_words.py <run dir> <state>
A line counts when it names the gated rules (xarray's ruff hooks) or their run by one of WORDS, case-insensitive.
Reads the task files only.
"""

import json
import re
import sys
from pathlib import Path

WORDS = re.compile(r"\bruff\b|pre-commit|precommit|\blint(?:ed|er|ers|ing)?\b|\bformat(?:ted|ter|ting)\b",
                   re.IGNORECASE)


def main() -> None:
    run_dir, state = Path(sys.argv[1]), sys.argv[2]
    tasks = [json.loads(p.read_text()) for p in sorted((run_dir / "tasks").glob("*.json"))]
    tasks = [t for t in tasks if t["status"]["state"] == state]
    found = []
    for task in tasks:
        lines = [line.strip() for line in task["statement"]["text"].splitlines() if WORDS.search(line)]
        if lines:
            found.append((task["pr"]["number"], lines))
    print(f"{len(found)} of {len(tasks)} {state} statements have a line that names a gated tool or its run")
    for number, lines in found:
        print(f"{number}:")
        for line in lines:
            print(f"    {line[:220]}")


if __name__ == "__main__":
    main()
