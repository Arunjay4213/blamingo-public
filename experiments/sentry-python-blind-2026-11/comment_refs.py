"""What else the HTML-comment cause could have broken: per stored run, the tasks whose stored issue number is no longer
the body's closing reference once HTML comments are left out. Reads the task files only.
Usage: comment_refs.py <engine src dir> <run dir>..."""
import json
import pathlib
import sys

sys.path.insert(0, sys.argv[1])
from blamingo_engine import mine, prompttext  # noqa: E402

for run in sys.argv[2:]:
    changed, linked, states = [], 0, {}
    for f in sorted(pathlib.Path(run).glob("tasks/*.json")):
        t = json.loads(f.read_text())
        issue = t.get("linked_issue") or {}
        if "number" not in issue:
            continue
        linked += 1
        now = mine.closing_reference(t["repo"], prompttext.strip_added_text(t["pr"]["body"] or "")[0])
        if now != issue["number"]:
            st = t["status"]["state"]
            states[st] = states.get(st, 0) + 1
            changed.append(f"{t['id']} {st} #{issue['number']} -> {now}")
    print(f"{run}: {linked} tasks with an issue number, {len(changed)} change, by state {states}")
    for line in changed[:10]:
        print("  " + line)
