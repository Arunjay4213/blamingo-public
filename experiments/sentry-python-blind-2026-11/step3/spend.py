"""What the attempts of the given labels spent, per label and per provider, from their records: measured cost, the
lower bound of an attempt of unknown cost, and what run-set's cap counts it at (its dollar limit), with the turns, the
seconds and how each ended. Usage: python3 -I spend.py <run dir> <label>..."""

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

run, labels = Path(sys.argv[1]), sys.argv[2:]
rows = defaultdict(lambda: {"n": 0, "measured": 0.0, "measured_n": 0, "at_least": 0.0, "counted": 0.0,
                            "turns": [], "seconds": [], "ends": defaultdict(int)})
for path in sorted((run / "tasks").glob("*.json")):
    task = json.loads(path.read_text())
    for a in task.get("attempts", []):
        if a.get("label") not in labels:
            continue
        row = rows[(a["label"], a.get("provider", "AnthropicApi"))]
        cost, status = a.get("cost", {}), a["status"]
        row["n"] += 1
        if cost.get("kind") == "Measured":
            row["measured"] += cost["usd"]
            row["measured_n"] += 1
            row["counted"] += cost["usd"]
        else:
            row["at_least"] += cost.get("at_least_usd") or 0.0
            row["counted"] += a["limits"]["max_budget_usd"]
        measures = a.get("measures") or {}
        if measures.get("turns") is not None:
            row["turns"].append(measures["turns"])
        if a.get("wall_seconds") is not None:
            row["seconds"].append(a["wall_seconds"])
        end = status.get("reason") or status.get("outcome") or ""
        row["ends"][f"{status['state']}({end}, {measures.get('subtype', '-')})"] += 1
total = defaultdict(float)
for (label, provider), row in sorted(rows.items()):
    mean = row["measured"] / row["measured_n"] if row["measured_n"] else float("nan")
    turns = f"{statistics.mean(row['turns']):.1f}" if row["turns"] else "-"
    secs = f"{statistics.mean(row['seconds']):.0f} s mean, {statistics.median(row['seconds']):.0f} s median" if row["seconds"] else "-"
    print(f"{label} {provider}: {row['n']} attempts, measured ${row['measured']:.4f} on {row['measured_n']} "
          f"(mean ${mean:.4f}), unknown cost at least ${row['at_least']:.4f}, counted against a cap ${row['counted']:.4f}; "
          f"turns {turns}; agent time {secs}; ends {dict(row['ends'])}")
    total[provider] += row["counted"]
for provider in ("Foundry", "AnthropicApi"):
    print(f"total {provider}: counted ${total[provider]:.4f}")
