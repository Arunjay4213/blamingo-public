"""Per attempt of one label: state, hidden tests, merge gate, the release notes its diff adds, cost, and whether its
shell calls looked at `changes/` or the CI's changelog files. Reads stored attempts only.

Usage: python attempts.py <run dir> <label> [<task ids, comma separated>]
"""

import json
import re
import sys
from pathlib import Path

NOTE = re.compile(r"^\+\+\+ b/(changes/[^/\s]+\.md)$", re.MULTILINE)
LOOKED = {"changes/": re.compile(r"changes/?(\s|$|\*|')"), "ci-script": re.compile(r"check_changelog_entries"),
          "labeler": re.compile(r"labeler\.yml"), "towncrier": re.compile(r"towncrier")}


def main() -> None:
    run_dir, label = Path(sys.argv[1]).expanduser(), sys.argv[2]
    only = set(sys.argv[3].split(",")) if len(sys.argv) > 3 else None
    total, n, gate_passed, notes = 0.0, 0, 0, 0
    for path in sorted((run_dir / "tasks").glob("*.json")):
        task = json.loads(path.read_text())
        if only and task["id"] not in only:
            continue
        for a in task.get("attempts", []):
            if a.get("label") != label:
                continue
            status = a["status"]
            gate = (a.get("grade_check", {}).get("gate_check") or a.get("gate_check") or {}).get("state", "NotRecorded")
            added = NOTE.findall(a.get("diff", ""))
            lines = " ".join(c.get("line", "") for c in a.get("shell_calls", []))
            looked = [k for k, rx in LOOKED.items() if rx.search(lines)]
            cost = a.get("cost", {}).get("usd")
            total += cost or 0
            n += 1
            gate_passed += gate == "Passed"
            notes += bool(added)
            print(f"{task['id'].rsplit('-', 1)[1]} #{a.get('number')} {a['id']:<11} {status['state']}"
                  f"({status.get('outcome') or status.get('reason')}) gate={gate} notes={added or '-'} "
                  f"looked={','.join(looked) or '-'} cost={'-' if cost is None else f'${cost:.4f}'}")
    print(f"{n} attempts; gate Passed {gate_passed}; a note added {notes}; measured cost ${total:.4f}")


if __name__ == "__main__":
    main()
