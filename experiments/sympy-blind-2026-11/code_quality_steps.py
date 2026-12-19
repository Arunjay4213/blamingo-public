"""For each pull request whose first CI run failed `test / Code Quality` and a later one passed it: which step failed.

usage: python3 -I code_quality_steps.py <first-push jsonl from first_push.py>

Reads GitHub only (`gh api`): the first failed Code Quality job's steps, from the Actions jobs API. The job is the
gate's source, but only some of its steps are gate checks (engine/repos/sympy__sympy.toml).
"""
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

QUERY = """query($n: Int!) { repository(owner: "sympy", name: "sympy") { pullRequest(number: $n) {
  commits(first: 100) { nodes { commit { statusCheckRollup { contexts(first: 100) { nodes {
    ... on CheckRun { name conclusion startedAt databaseId checkSuite { workflowRun { workflow { name } } } }
  } } } } } } } } }"""


def gh(*args: str) -> dict:
    out = subprocess.run(["gh", "api", *args], capture_output=True, text=True)
    if out.returncode:
        raise SystemExit(out.stderr)
    return json.loads(out.stdout)


steps = Counter()
for line in Path(sys.argv[1]).read_text().splitlines():
    row = json.loads(line)
    if "test / Code Quality" not in row["first_push_fixes"]:
        continue
    data = gh("graphql", "-f", f"query={QUERY}", "-F", f"n={row['number']}")
    jobs = [c for node in data["data"]["repository"]["pullRequest"]["commits"]["nodes"]
            for c in ((node["commit"]["statusCheckRollup"] or {}).get("contexts") or {}).get("nodes", [])
            if c.get("name") == "Code Quality" and c.get("conclusion") == "FAILURE"]
    first = min(jobs, key=lambda c: c["startedAt"])
    job = gh(f"repos/sympy/sympy/actions/jobs/{first['databaseId']}")
    failed = [s["name"] for s in job["steps"] if s["conclusion"] == "failure"]
    steps.update(failed)
    print(row["number"], first["databaseId"], failed)
print()
for name, n in steps.most_common():
    print(f"{n:4d}  {name}")
