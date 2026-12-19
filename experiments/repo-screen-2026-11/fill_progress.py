"""While `screen.py fill` runs: per repo, how many pull requests it has read again and how many of them became a
first-push fix, from runs/complete-partial.jsonl. Changes no file."""
import json
from collections import Counter
from pathlib import Path

RUNS = Path(__file__).resolve().parent / "runs"
done, became = Counter(), Counter()
for ln in (RUNS / "complete-partial.jsonl").read_text().splitlines():
    row = json.loads(ln)
    done[row["repo"]] += 1
    became[row["repo"]] += bool(row["row"]["first_push_fixes"])
for repo in sorted(done):
    print(f"{repo}: read again {done[repo]}, now a first-push fix {became[repo]}")
