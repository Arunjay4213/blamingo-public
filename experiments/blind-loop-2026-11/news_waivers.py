"""The Validated tasks of tox's run whose pull request CI exempts from the news rule: a label `skip news` (news.yaml) or
`bot:chronographer:skip` (the Chronographer app before it), or an author of type Bot. Reads labels with `gh api`.

usage: python3 -I news_waivers.py <run dir>
Prints one line per Validated task with a waiver, then the count.
"""
import json
import subprocess
import sys
from pathlib import Path

WAIVING_LABELS = {"skip news", "bot:chronographer:skip"}

run = Path(sys.argv[1])
waived = []
validated = 0
for f in sorted((run / "tasks").glob("*.json")):
    task = json.loads(f.read_text())
    if task["status"]["state"] != "Validated":
        continue
    validated += 1
    number = task["pr"]["number"]
    issue = json.loads(subprocess.run(["gh", "api", f"repos/tox-dev/tox/issues/{number}"], capture_output=True,
                                      text=True, check=True).stdout)
    labels = sorted(label["name"] for label in issue["labels"])
    why = [l for l in labels if l in WAIVING_LABELS] + (["Bot author"] if issue["user"]["type"] == "Bot" else [])
    if why:
        waived.append(number)
        print(number, ", ".join(why), "|", issue["title"])
print(f"{len(waived)} of {validated} Validated tasks are waived:", " ".join(map(str, waived)))
