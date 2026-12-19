"""Per Candidate of a mined run: the test folders its hidden tests are in, and how many distinct base commits it has."""
import collections
import json
import pathlib
import sys

run = pathlib.Path(sys.argv[1])
folders = collections.Counter()
only_core = 0
cands = 0
bases = set()
per_task = {}
for f in sorted((run / "tasks").glob("*.json")):
    t = json.loads(f.read_text())
    if t["status"]["state"] != "Candidate" if isinstance(t["status"], dict) else t["status"] != "Candidate":
        continue
    cands += 1
    bases.add(t["base_commit"])
    fs = set()
    for p in t["tests_to_run"]:
        parts = p.split("/")
        fs.add("/".join(parts[:3]) if parts[1] == "integrations" else "core")
    per_task[t["id"]] = sorted(fs)
    for x in fs:
        folders[x] += 1
    if fs == {"core"}:
        only_core += 1
print("candidates", cands, "distinct bases", len(bases), "only core tests", only_core)
for k, v in folders.most_common():
    print(v, k)
json.dump(per_task, open(sys.argv[2], "w"), indent=1)
