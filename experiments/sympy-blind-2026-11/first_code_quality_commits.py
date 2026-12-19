"""The commit of each pull request's first failed `test / Code Quality` run, for the pull requests whose job's steps
GitHub no longer keeps (code_quality_steps.py prints them with no step).

usage: python3 -I first_code_quality_commits.py <pull request number> ...

Prints `<number> <commit>`. Reads GitHub only.
"""
import json
import subprocess
import sys

QUERY = """query($n: Int!) { repository(owner: "sympy", name: "sympy") { pullRequest(number: $n) {
  commits(first: 100) { nodes { commit { oid statusCheckRollup { contexts(first: 100) { nodes {
    ... on CheckRun { name conclusion startedAt }
  } } } } } } } } }"""

for number in sys.argv[1:]:
    out = subprocess.run(["gh", "api", "graphql", "-f", f"query={QUERY}", "-F", f"n={number}"],
                         capture_output=True, text=True, check=True)
    found = []
    for node in json.loads(out.stdout)["data"]["repository"]["pullRequest"]["commits"]["nodes"]:
        for c in ((node["commit"]["statusCheckRollup"] or {}).get("contexts") or {}).get("nodes", []):
            if c.get("name") == "Code Quality" and c.get("conclusion") == "FAILURE":
                found.append((c["startedAt"], node["commit"]["oid"]))
    print(number, min(found)[1])
