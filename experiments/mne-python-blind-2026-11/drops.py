"""Every gate check dropped for a Validated task, with its cause, and for `changelog` the pull request's labels and
author type, read with `gh api`, so a drop can be matched to CI's own waiver (the label `no-changelog-entry-needed`,
or a bot author). Reads the task files and GitHub; writes nothing.
Run: python3 -I drops.py <run dir>
"""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

WAIVER = "no-changelog-entry-needed"
tasks = [json.loads(p.read_text()) for p in sorted((Path(sys.argv[1]) / "tasks").glob("*.json"))]
validated = [t for t in tasks if t["status"]["state"] == "Validated" and "gate" in t]
by_check: Counter = Counter()
waived = unwaived = 0
for t in validated:
    for check in t["gate"]["checks"]:
        if check["applies"]:
            continue
        by_check[(check["name"], check["dropped"])] += 1
        line = f"{t['pr']['number']} {check['name']} {check['dropped']}: {check.get('detail', '')[:100]}"
        if check["name"] == "changelog":
            pr = json.loads(subprocess.run(["gh", "api", f"repos/mne-tools/mne-python/pulls/{t['pr']['number']}"],
                                           capture_output=True, text=True, check=True).stdout)
            labels = [label["name"] for label in pr["labels"]]
            is_waived = WAIVER in labels or pr["user"]["type"] == "Bot"
            waived += is_waived
            unwaived += not is_waived
            line += f" | labels {labels}, author {pr['user']['login']} ({pr['user']['type']})"
            line += " | CI waives the rule" if is_waived else " | NOT waived by CI"
        print(line)
print(f"{len(validated)} Validated tasks with a gate record")
for (name, dropped), n in sorted(by_check.items()):
    print(f"  {name} dropped as {dropped}: {n}")
print(f"changelog drops CI waives: {waived}; not waived: {unwaived}")
