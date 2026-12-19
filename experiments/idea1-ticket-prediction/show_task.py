"""Shows one development task's prompt (without the fixed tool lines) and the added lines of its hidden tests.

Used by hand to choose the sentence the known-answer check deletes; never given to the predictor.
Usage: CHARS=<prompt characters shown, default 4000> show_task.py <repo slug> <pr number> [max test lines]
"""

import json
import os
import pathlib
import sys

RUNS = pathlib.Path.home() / "blamingo-runs"
TOOL_LINES = "Make the change described above in this repository, then stop."


def main() -> None:
    slug, number = sys.argv[1], sys.argv[2]
    limit = int(sys.argv[3]) if len(sys.argv) > 3 else 80
    task = json.loads((RUNS / slug / "v1" / "tasks" / f"{slug}-{number}.json").read_text())
    prompt = next(a["prompt"] for a in task["attempts"] if a["model"] == "claude-opus-5-5")
    print(prompt.split(TOOL_LINES)[0].rstrip()[:int(os.environ.get("CHARS", "4000"))])
    print("\n======== hidden test patch, added lines of test modules that define or assert")
    keep = ("def test", "assert", "raises", "Equal", "+++ b/")
    added = [line for line in task["test_patch"].splitlines()
             if (line.startswith("+") and any(k in line for k in keep) and ".py" in line) or
             (line.startswith("+") and not line.startswith("+++") and any(k in line for k in keep[:-1]))]
    print("\n".join(added[:limit]))
    if len(added) > limit:
        print(f"... {len(added) - limit} more")


if __name__ == "__main__":
    main()
