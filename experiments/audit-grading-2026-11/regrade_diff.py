"""regrade_diff.py <stored run dir> <regraded copy>: per label, the gate as stored against the gate as regraded, and
every attempt whose gate state or failing checks changed. Also the checks dropped per task, before and after.
Reads task files only."""
import collections
import json
import pathlib
import sys


def load(run: pathlib.Path) -> dict:
    return {f.name: json.loads(f.read_text()) for f in sorted((run / "tasks").glob("*.json"))}


before, after = load(pathlib.Path(sys.argv[1])), load(pathlib.Path(sys.argv[2]))
counts = collections.defaultdict(lambda: collections.Counter())
changed = []
drops = collections.Counter()
for name, task in before.items():
    if task["status"]["state"] != "Validated":
        continue
    new_task = after[name]
    for side, t in (("before", task), ("after", new_task)):
        for c in t.get("gate", {}).get("checks", []):
            if not c["applies"]:
                drops[(side, c["name"], c["dropped"])] += 1
    new_attempts = {a["id"]: a for a in new_task.get("attempts", [])}
    for a in task.get("attempts", []):
        if a["status"]["state"] != "Graded" or "gate_check" not in a:
            continue
        b, n = a["gate_check"], new_attempts[a["id"]].get("gate_check", {})
        failed = lambda g: sorted(c["name"] for c in g.get("checks", []) if c["outcome"] != "Passed")
        counts[a["label"]][("before", b["state"])] += 1
        counts[a["label"]][("after", n.get("state", "NotRecorded"))] += 1
        if (b["state"], failed(b)) != (n.get("state"), failed(n)):
            changed.append((task["pr"]["number"], a["label"], a["id"], b["state"], failed(b), n.get("state"), failed(n)))
for label, c in sorted(counts.items()):
    total = sum(v for (side, _), v in c.items() if side == "before")
    print(f"{label}: gate Passed {c[('before', 'Passed')]}/{total} as stored, {c[('after', 'Passed')]}/{total} regraded"
          f" ({', '.join(f'{s} {v}' for (side, s), v in sorted(c.items()) if side == 'after' and s != 'Passed') or 'no other state'})")
print(f"attempts whose gate changed: {len(changed)}")
for row in changed:
    print("  ", *row)
print("checks dropped, by side, check and reason:")
for key, v in sorted(drops.items()):
    print("  ", v, *key)
