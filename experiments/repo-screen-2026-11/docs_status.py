"""For pull requests whose first-push fix is a docs build status, the state and description of that status on the
first CI run, to read whether the build failed or was cancelled. Reads the GitHub API only.

Usage: docs_status.py <owner/repo> <status context> <how many> (pull requests taken in number order from the
measured rows whose first-push fixes include the context)."""
import json
import sys
from pathlib import Path

import screen

repo, context, count = sys.argv[1], sys.argv[2], int(sys.argv[3])
rows = [json.loads(ln) for ln in (screen.RUNS / "measure" / f"{screen.slug(repo)}.jsonl").read_text().splitlines()]
numbers = [r["number"] for r in rows if any(f["check"] == context for f in r["first_push_fixes"])][:count]
owner, name = repo.split("/")
STATUS = "status { contexts { context state description createdAt } }"
for n in numbers:
    q = (f'query {{ rateLimit {{ cost remaining resetAt }} repository(owner: "{owner}", name: "{name}") {{ '
         f'pullRequest(number: {n}) {{ commits(first: 25) {{ nodes {{ commit {{ oid {STATUS} }} }} }} '
         f'timelineItems(itemTypes: [HEAD_REF_FORCE_PUSHED_EVENT], first: 10) {{ nodes {{ '
         f'... on HeadRefForcePushedEvent {{ beforeCommit {{ oid {STATUS} }} }} }} }} }} }} }}')
    pr = screen.graphql(q)["repository"]["pullRequest"]
    commits = [c["commit"] for c in pr["commits"]["nodes"]]
    commits += [e["beforeCommit"] for e in pr["timelineItems"]["nodes"] if e and e.get("beforeCommit")]
    seen = []
    for c in commits:
        for s in ((c.get("status") or {}).get("contexts") or []):
            if s["context"] == context:
                seen.append((s["createdAt"], s["state"], s["description"]))
    seen.sort()
    print(f"{repo}#{n}: " + " | ".join(f"{state} {desc!r}" for _, state, desc in seen))
