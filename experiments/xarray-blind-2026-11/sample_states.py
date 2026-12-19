"""The Validate sample's tasks by state and reason, the load and time each was judged at where its log line says so, and
the detail of every rejection a time limit or load can cause (heavy-rule.md, item 2).

python3 -I sample_states.py <run dir> [<validate log> <load log>]
"""

import json
import sys
from collections import Counter
from pathlib import Path

LOAD_REASONS = {"Flaky", "EnvFailed", "NotGold", "TestsSkipped"}


def main() -> None:
    run_dir = Path(sys.argv[1])
    run = json.loads((run_dir / "run.json").read_text())
    sample = run["validate_sample"]
    tasks = {t: json.loads((run_dir / "tasks" / f"{t}.json").read_text()) for t in sample["tasks"]}
    print(f"sample: {sample['size']} drawn with seed {sample['seed']} from {sample['drawn_from']} Candidates")
    counts = Counter(t["status"]["state"] + (f"({t['status']['reason']})" if "reason" in t["status"] else "")
                     for t in tasks.values())
    for key, n in counts.most_common():
        print(f"  {n:4d} {key}")
    print("rejections a time limit or load can cause:")
    for tid, t in sorted(tasks.items()):
        reason = t["status"].get("reason", "")
        if reason in LOAD_REASONS or (reason == "NotRed" and "TimedOut" in json.dumps(t.get("validation", {}))):
            last = (t["history"][-1] if t.get("history") else {}).get("at", "")
            print(f"  {tid} {reason} at {last}: {t['status'].get('detail', '')[:160]}")


if __name__ == "__main__":
    main()
