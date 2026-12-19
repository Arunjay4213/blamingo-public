"""The gap per gate check on the working set: human changes against one label's attempts, on the same tasks.

Reads the stored task files only: `uv run python -I gap.py <run dir> <label>` in `engine/`.
The attempts are the engine's counted Graded ones (`states.counted_graded`), as `compare` counts, so a grade made
before its task was validated again is left out. A ruff failure is split by the rule codes in the end of its output
that the record keeps.
"""
import glob
import hashlib
import json
import re
import sys
from collections import Counter

from blamingo_engine.states import counted_graded


def main(run: str, label: str) -> None:
    files = sorted(glob.glob(f"{run}/tasks/*.json"))
    digest = hashlib.sha256(b"".join(open(f, "rb").read() for f in files)).hexdigest()
    rows = []
    for f in files:
        task = json.load(open(f))
        if task["status"]["state"] != "Validated":
            continue
        graded = counted_graded(task, label)
        if graded:
            rows.append((task, graded))
    attempts = [a for _, atts in rows for a in atts]
    print(f"{run}: {len(files)} task files, sha256 of their bytes {digest[:16]}")
    definitions = Counter(t["gate"]["definition_sha256"] for t, _ in rows if "gate" in t)
    print(f"label {label}: {len(rows)} working tasks, {len(attempts)} Graded attempts; gate records {dict(definitions)}")
    names = [c["name"] for c in rows[0][0]["gate"]["checks"]]
    for name in names:
        entries = [(t, next(c for c in t["gate"]["checks"] if c["name"] == name), atts) for t, atts in rows]
        human = sum(c["human"]["outcome"] == "Passed" for _, c, _ in entries)
        base = sum(c["base"]["outcome"] == "Passed" for _, c, _ in entries)
        dropped = [f"{t['pr']['number']} {c['dropped']}" for t, c, _ in entries if not c["applies"]]
        ran = [(t, a, next(x for x in a["gate_check"]["checks"] if x["name"] == name))
               for t, c, atts in entries if c["applies"] for a in atts]
        passed = sum(x["outcome"] == "Passed" for _, _, x in ran)
        failed_tasks = Counter(t["pr"]["number"] for t, _, x in ran if x["outcome"] != "Passed")
        all_failed = [n for n, k in failed_tasks.items()
                      if k == sum(1 for t, _, _ in ran if t["pr"]["number"] == n)]
        print(f"{name}: human change passes {human}/{len(entries)}, base commit {base}/{len(entries)}, "
              f"dropped {dropped or 'none'}")
        print(f"  attempts pass {passed}/{len(ran)}; tasks where an attempt fails {len(failed_tasks)} "
              f"({' '.join(map(str, sorted(failed_tasks)))}); where no attempt passes {len(all_failed)}")
        codes = Counter()
        for _, _, x in ran:
            if x["outcome"] != "Passed":
                # ruff prints a finding's code (`error[E501]: ...`) or, in newer versions, its name (`too-many-blank-lines: ...`).
                codes.update(set(re.findall(r"^(?:error\[([A-Z]+\d+)\]|([a-z]+(?:-[a-z]+)+)):", x["output_tail"], re.M)))
        if codes:
            named = Counter({code or name: k for (code, name), k in codes.items()})
            print(f"  findings in failed outputs (attempts with each): {dict(named.most_common())}")
        tests = Counter((a["status"]["outcome"], x["outcome"]) for _, a, x in ran)
        print(f"  by hidden tests: {dict(sorted(tests.items()))}")
        # The image of this label had no lint tool, so an agent that tried one got `No module named`.
        tried = Counter((x["outcome"], any(re.search(r"\b(ruff|flake8|pycodestyle)\b", s["line"])
                                           for s in a.get("shell_calls", []))) for _, a, x in ran)
        print(f"  (outcome, the agent called a lint tool): {dict(sorted(tried.items()))}")
    gate_states = Counter(a["gate_check"]["state"] for a in attempts if "gate_check" in a)
    print(f"gate, every check that applies: {dict(gate_states)} of {len(attempts)}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
