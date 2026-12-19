"""How many tasks' prompts differ between two mines of the same window, and the template text each newer mine removes.

python3 -I prompt_diff.py <older run dir> <newer run dir>
"""

import json
import sys
from pathlib import Path


def tasks(run_dir: Path) -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text()) for p in (run_dir / "tasks").glob("*.json")}


def main() -> None:
    old, new = (tasks(Path(a)) for a in sys.argv[1:3])
    changed = [k for k in new if k in old and new[k]["prompt"]["body"] != old[k]["prompt"]["body"]]
    states_changed = [k for k in new if k in old and new[k]["status"]["state"] != old[k]["status"]["state"]]
    print(f"{len(new)} tasks; prompt body differs in {len(changed)}; state differs in {len(states_changed)}")
    for k in sorted(changed):
        removed_old = sum(r["chars"] for r in old[k]["prompt"].get("removed", []))
        removed_new = sum(r["chars"] for r in new[k]["prompt"].get("removed", []))
        print(f"  {k}: removed {removed_old} -> {removed_new} characters")


if __name__ == "__main__":
    main()
