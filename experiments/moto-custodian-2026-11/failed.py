"""List the attempts of one label with their end state and effort, failed ones first. Reads only.

Usage: python3 -I failed.py <run dir> <label> [unblind]
A label that starts with `heldout` is refused without `unblind`, so held-out outcomes stay unread until the diagnosed
patch is frozen.
"""
import json
import sys
from pathlib import Path


def main() -> None:
    run, label = Path(sys.argv[1]), sys.argv[2]
    if label.startswith("heldout") and "unblind" not in sys.argv[3:]:
        sys.exit("held-out label: pass `unblind` once the diagnosed patch is frozen")
    rows = []
    for path in sorted((run / "tasks").glob("*.json")):
        task = json.loads(path.read_text())
        for a in task.get("attempts", []):
            if a["label"] != label:
                continue
            status = a["status"]
            end = status.get("outcome") or f"{status['state']}({status.get('reason', '')})"
            measures = a.get("measures") or {}
            calls = a.get("test_calls") or []
            rows.append((end != "Fail", task["id"].rsplit("-", 1)[1], a["number"], a["id"], end, measures.get("turns"),
                         measures.get("subtype"), (a.get("cost") or {}).get("usd"), len(calls),
                         round(sum(c["seconds"] for c in calls)), round(a.get("wall_seconds") or 0),
                         (a.get("diff") or "").count("\ndiff --git ") + (1 if (a.get("diff") or "").startswith("diff --git") else 0)))
    print("task #n attempt end turns subtype cost test_calls test_seconds agent_seconds files_changed")
    for row in sorted(rows):
        print(*row[1:])
    ends = [r[4] for r in rows]
    print({e: ends.count(e) for e in sorted(set(ends))}, "cost", round(sum(r[7] or 0 for r in rows), 4),
          "unknown cost", sum(1 for r in rows if r[7] is None))


if __name__ == "__main__":
    main()
