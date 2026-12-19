"""Per CI check name, on how many of the run's pull requests it failed on the first CI run and passed on a later one.

usage: python3 -I first_push.py <run dir> <out jsonl> [state ...]

The screen of #226 (experiments/repo-screen-2026-11/) counted only checks whose name holds a rule word, and sympy's
`test / Code Quality`, the job the gate is taken from, holds none. This reads every check of each pull request's
commits from GitHub (`gh api graphql`, read only), as the screen did, but for every name, and without the commits a
force-push replaced. A CI run is a commit with checks, ordered by the earliest start of its checks.
"""
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

run_dir, out_path = Path(sys.argv[1]), Path(sys.argv[2])
states = set(sys.argv[3:]) or {"Validated"}

QUERY = """query($n: Int!) { repository(owner: "sympy", name: "sympy") { pullRequest(number: $n) {
  commits(first: 100) { nodes { commit { oid statusCheckRollup { contexts(first: 100) { nodes {
    __typename
    ... on CheckRun { name conclusion startedAt checkSuite { workflowRun { workflow { name } } } }
    ... on StatusContext { context state createdAt }
  } } } } } } } } }"""


def runs_of(number: int) -> list[dict[str, str]]:
    for attempt in range(5):
        out = subprocess.run(["gh", "api", "graphql", "-f", f"query={QUERY}", "-F", f"n={number}"],
                             capture_output=True, text=True)
        if out.returncode == 0:
            break
    else:
        raise SystemExit(f"{number}: {out.stderr}")
    runs = []
    for node in json.loads(out.stdout)["data"]["repository"]["pullRequest"]["commits"]["nodes"]:
        rollup = node["commit"]["statusCheckRollup"]
        if not rollup:
            continue
        checks, starts = {}, []
        for c in rollup["contexts"]["nodes"]:
            if c["__typename"] == "CheckRun":
                wf = ((c.get("checkSuite") or {}).get("workflowRun") or {}).get("workflow") or {}
                name = f"{wf.get('name', '?')} / {c['name']}"
                checks[name] = c["conclusion"] or "PENDING"
                starts.append(c["startedAt"] or "")
            else:
                checks[c["context"]] = c["state"]
                starts.append(c["createdAt"] or "")
        runs.append({"start": min(starts), "checks": checks})
    return sorted(runs, key=lambda r: r["start"])


rows = []
for f in sorted(run_dir.glob("tasks/*.json")):
    task = json.loads(f.read_text())
    if task["status"]["state"] not in states:
        continue
    number = task["pr"]["number"]
    runs = runs_of(number)
    fixed = []
    if runs:
        first = runs[0]["checks"]
        later = [r["checks"] for r in runs[1:]]
        fixed = sorted(name for name, result in first.items() if result in ("FAILURE", "ERROR")
                       and any(r.get(name) == "SUCCESS" for r in later))
    rows.append({"number": number, "ci_runs": len(runs), "first_push_fixes": fixed})
out_path.write_text("".join(json.dumps(r) + "\n" for r in rows))
with_ci = [r for r in rows if r["ci_runs"]]
counts = Counter(name for r in rows for name in r["first_push_fixes"])
print(f"{len(rows)} pull requests, {len(with_ci)} with a CI run")
for name, n in counts.most_common():
    print(f"{n:4d}  {name}")
