"""Two facts of a task that are not outcomes: whether its pull request says an AI wrote it, and the size of the
human change. Version 2 (issue #165) splits results by the first and uses the second as a baseline.

Usage: features.py   prints, per repo, Validated tasks that say an AI wrote them, and the added-lines range.
"""

import json
import pathlib
import re

RUNS = pathlib.Path.home() / "blamingo-runs"
# Read in the pull request's body as GitHub gave it, since the prompt cuts attribution lines out. The issue is left
# out: it was written before the change, by someone else.
AI_AUTHOR = re.compile(r"\bclaude\b|generated with \[|co-authored-by:.*(anthropic|claude)|\bAI (coding )?assistant\b",
                       re.IGNORECASE)


def says_ai_wrote_it(task: dict) -> bool:
    return bool(AI_AUTHOR.search(task["pr"].get("body") or ""))


def added_lines(task: dict) -> int:
    """Added lines of the human change (the gold patch, every path that is not a test), not counting blank lines.
    Not known when a ticket is written: it is the bar a useful predictor must beat, not a fair input."""
    return sum(1 for line in task["gold_patch"].splitlines()
               if line.startswith("+") and not line.startswith("+++") and line[1:].strip())


def main() -> None:
    for repo in ("cloud-custodian__cloud-custodian", "zarr-developers__zarr-python", "Arunjay4213__MadHacks"):
        tasks = [json.loads(p.read_text()) for p in sorted((RUNS / repo / "v1" / "tasks").glob("*.json"))]
        tasks = [t for t in tasks if t["status"]["state"] == "Validated"]
        sizes = sorted(added_lines(t) for t in tasks)
        print(f"{repo}: {sum(map(says_ai_wrote_it, tasks))} of {len(tasks)} Validated say an AI wrote them; "
              f"added lines median {sizes[len(sizes) // 2]}, range {sizes[0]} to {sizes[-1]}")


if __name__ == "__main__":
    main()
