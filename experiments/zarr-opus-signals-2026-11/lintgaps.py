"""Per task, the attempts whose lint or type signal is false where the human change's is true, from the JSON of `signals --lint`. Reads only.

usage: python3 lintgaps.py <signals json>
"""
import json
import sys

data = json.loads(open(sys.argv[1]).read())
for signal in ("mypy", "ruff-format", "ruff-check", "test-function", "test-file", "docs", "release-note"):
    failing = []
    for t in data["tasks"]:
        human = t["human"]["signals"].get(signal)
        if human is not True:
            continue
        values = [a["signals"].get(signal) for a in t["attempts"]]
        missing = sum(1 for v in values if v is False)
        if missing:
            clean = sum(1 for v in values if v is True)
            failing.append(f"{t['task'].rsplit('-', 1)[1]} ({missing} of {len(values)} attempts lack it, {clean} have it)")
    attempts = sum(int(f.split("(")[1].split(" ")[0]) for f in failing)
    print(f"{signal}: {attempts} attempts on {len(failing)} tasks lack what the human change has")
    for f in failing:
        print("   ", f)
