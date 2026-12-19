"""Addendum check 2: the statements of a run's tasks in one state that name a gated rule (ruff check, ruff format,
mypy, raise from None) or the lint step, with the line that does; and the tasks whose fetched issue is #1234, the
number of the pull request template's own example (`resolves: #1234`).
Usage: statement_rules.py <run dir> [state, default Validated]"""
import json
import pathlib
import re
import sys

run = pathlib.Path(sys.argv[1])
state = sys.argv[2] if len(sys.argv) > 2 else "Validated"
RULE = re.compile(r"\bruff\b|\bmypy\b|\blint(?:er|ing|ed)?\b|\bformat(?:ter|ted|ting)?\b|from None|pre-commit|type[- ]check",
                  re.I)


def text_of(statement) -> str:
    if isinstance(statement, str):
        return statement
    if isinstance(statement, dict):
        for key in ("text", "statement"):
            if isinstance(statement.get(key), str):
                return statement[key]
    return json.dumps(statement)


hits, example_issue, n = [], [], 0
for f in sorted(run.glob("tasks/*.json")):
    t = json.loads(f.read_text())
    if t["status"]["state"] != state:
        continue
    n += 1
    text = text_of(t.get("statement"))
    lines = [ln.strip() for ln in text.splitlines() if RULE.search(ln)]
    if lines:
        hits.append((t["id"], lines))
    issue = t.get("linked_issue") or {}
    if isinstance(issue, dict) and str(issue.get("number")) == "1234":
        example_issue.append(t["id"])
print(f"{len(hits)} of {n} {state} statements have a line naming a gated rule or the lint step")
for tid, lines in hits:
    for ln in lines[:3]:
        print(f"  {tid}: {ln[:200]}")
print(f"{len(example_issue)} of {n} have the template's example issue #1234 as their issue: {' '.join(example_issue)}")
