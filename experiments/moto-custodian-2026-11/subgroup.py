"""Which tasks a counted cause applies to, decided from the gold patch only. Reads task files, never an attempt.

Usage: python3 -I subgroup.py <moto run dir>
Cause OperationMembers (moto): the agent implements only the request and response members the task text lists.
- narrow: the gold patch adds a handler method (`def name(self)`) to a `moto/<service>/responses.py`, so the task adds
  a new operation. A method the same patch also removes (a move or a rename) does not count.
- wide: the gold patch changes any `moto/<service>/responses.py`, so the task changes how some operation reads its
  request or builds its response.
"""
import json
import re
import sys
from pathlib import Path


def main() -> None:
    run = Path(sys.argv[1])
    split = json.loads((run / "run.json").read_text())["split"]
    out = {}
    for name in ("working", "held_out"):
        narrow, wide = [], []
        for task_id in split[name]:
            task = json.loads((run / "tasks" / f"{task_id}.json").read_text())
            number = task_id.rsplit("-", 1)[1]
            new_handlers, touches = [], False
            for part in re.split(r"(?m)^(?=diff --git )", task["gold_patch"]):
                if not re.match(r"diff --git a/moto/[^/\s]+/responses\.py ", part):
                    continue
                touches = True
                removed = set(re.findall(r"(?m)^-    def ([a-z][a-z0-9_]*)\(self\)", part))
                new_handlers += [m for m in re.findall(r"(?m)^\+    def ([a-z][a-z0-9_]*)\(self\)", part) if m not in removed]
            if touches:
                wide.append(number)
            if new_handlers:
                narrow.append(number)
        out[name] = {"narrow": sorted(narrow), "wide": sorted(wide)}
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
