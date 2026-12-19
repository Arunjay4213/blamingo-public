"""Per stored run of a repo whose config resolved its dependencies at one fixed date: the Validate verdicts and the
graded attempts made in such images, which the rule of issue #245 would build again with each base's own date.

Reads only. Run: python3 -I stored_runs.py ~/blamingo-runs <repo slug>...
"""

import json
import sys
from collections import Counter
from pathlib import Path


def main() -> None:
    runs, slugs = Path(sys.argv[1]), sys.argv[2:]
    for slug in slugs:
        for run in sorted((runs / slug).glob("*/tasks")):
            tasks = [json.loads(p.read_text()) for p in sorted(run.glob("*.json"))]
            states = Counter(t["status"]["state"] for t in tasks)
            env_failed = sum(1 for t in tasks if t["status"].get("reason") == "EnvFailed")
            graded = Counter()
            failed = Counter()
            for task in tasks:
                for attempt in task.get("attempts", []):
                    if attempt["status"]["state"] == "Graded":
                        graded[attempt.get("label", "-")] += 1
                        failed[attempt.get("label", "-")] += attempt["status"].get("outcome") != "Pass"
            labels = ", ".join(f"{label} {graded[label]} ({failed[label]} not Pass)" for label in sorted(graded))
            print(f"{slug}/{run.parent.name}: {len(tasks)} tasks, {states.get('Validated', 0)} Validated, "
                  f"{env_failed} Rejected(EnvFailed); graded attempts: {labels or 'none'}")


if __name__ == "__main__":
    main()
