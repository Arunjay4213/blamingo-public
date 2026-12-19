"""tox's `language: fail` hooks at each Validated base of the stored run, and whether the news check's line reading of
their `files` and `exclude` gives what YAML gives (issue #255). Engine interpreter, read only.
Usage: tox_fail_hooks.py <run dir>"""
import collections
import json
import re
import sys
from pathlib import Path

import yaml

from blamingo_engine import hooks

run = Path(sys.argv[1])
mirror = run.parent / "mirror.git"
counts = collections.Counter()
for file in sorted((run / "tasks").glob("*.json")):
    task = json.loads(file.read_text())
    if task["status"]["state"] != "Validated":
        continue
    text = hooks.pre_commit_config(mirror, task["base_commit"])
    fail = [h for r in (yaml.safe_load(text) or {}).get("repos", []) for h in r.get("hooks", []) if h.get("language") == "fail"]
    if not fail:
        counts["no language: fail hook"] += 1
        continue
    # The news check's own reading (repos/tox-dev__tox.toml): the value after `key:` on one line, quotes stripped.
    for repo in re.split(r"^\s*-\s+repo:\s*", text, flags=re.M)[1:]:
        for hook in re.split(r"^\s*-\s+id:\s*", repo, flags=re.M)[1:]:
            if re.search(r"^\s*language:\s*fail\s*$", hook, re.M):
                line = {k: (m := re.search(rf"^\s*{k}:\s*(.+?)\s*$", hook, re.M)) and m[1].strip("'\"") for k in ("files", "exclude")}
                parsed = next(h for h in fail if h["id"] == hook.split(None, 1)[0])
                same = all((line[k] or "") == (parsed.get(k) or "") for k in ("files", "exclude"))
                counts["fail hook read the same as YAML" if same else "fail hook read otherwise than YAML"] += 1
print(dict(counts))
