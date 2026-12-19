"""What the labels of this measurement counted against the $8.00 cap: measured cost, and $1.00 (the attempt limit) for
an attempt of unknown cost. Prints the total and what is left.
Usage: python3 -I spend.py <run dir> <label>..."""

import json
import sys
from pathlib import Path

CAP_USD = 8.00
UNKNOWN_COST_USD = 1.00

run_dir, labels = Path(sys.argv[1]), set(sys.argv[2:])
counted = 0.0
for task_file in sorted((run_dir / "tasks").glob("*.json")):
    for attempt in json.loads(task_file.read_text()).get("attempts", []):
        if attempt.get("label") in labels:
            cost = attempt.get("cost") or {}
            counted += cost["usd"] if cost.get("kind") == "Measured" else UNKNOWN_COST_USD
print(f"counted ${counted:.4f}; left ${CAP_USD - counted:.4f}")
