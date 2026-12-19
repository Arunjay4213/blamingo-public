"""gated_rule_lines.py <run dir> <repo>: the Validated statements whose text still names a rule the repo's merge gate
checks, with each such line. Reads the task files only. Run it on a copy brought to the current rules by `recheck`.

A word list per repo names the gated rules: the release note and the lint or type tools. A line that names one is a
statement of the gated rule, whoever wrote it: the author's own request may say "add a changelog entry".
"""
import json
import pathlib
import re
import sys

RULES = {
    "zarr-developers/zarr-python": r"release.?note|changelog|news fragment|\bchanges/|towncrier|\bmypy\b|\bruff\b|pre-commit|\bprek\b|\blint",
    "tox-dev/tox": r"changelog|news fragment|\bnews\b|fragment|docs/changelog|\bruff\b|pre-commit|\blint|tox -e fix",
    "cloud-custodian/cloud-custodian": r"\bruff\b|\bblack\b|make lint|\blint",
}

run, repo = pathlib.Path(sys.argv[1]), sys.argv[2]
rule = re.compile(RULES[repo], re.IGNORECASE)
validated = named = 0
by_source: dict[str, int] = {}
for f in sorted((run / "tasks").glob("*.json")):
    t = json.loads(f.read_text())
    if t["status"]["state"] != "Validated":
        continue
    validated += 1
    hits = [(part["source"], line.strip()) for part in t["statement"]["parts"] for line in part["text"].splitlines()
            if rule.search(line)]
    if hits:
        named += 1
        for source, _ in hits:
            by_source[source] = by_source.get(source, 0) + 1
        print(f"{t['pr']['number']}:")
        for source, line in hits:
            print(f"  [{source}] {line[:200]}")
print(f"{repo}: {named} of {validated} Validated statements name a gated rule; lines by part: {by_source}")
