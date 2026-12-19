"""Summary of policy_meta.py's output: `python3 -I policy_summary.py <policy-meta.json>`.

A task counts where the base commit and the human change both pass `tests/test_policy.py`, as a gate check would.
"""
import json
import re
import sys
from collections import defaultdict


def main(path: str) -> None:
    by_task: dict[int, dict[str, dict]] = defaultdict(dict)
    for r in json.load(open(path)):
        by_task[r["task"]][r["who"]] = r
    kept, attempts, passed, failing, left_out = 0, 0, 0, [], []
    for number, rs in sorted(by_task.items()):
        if rs["base"]["outcome"] != "Passed" or rs["human"]["outcome"] != "Passed":
            left_out.append(f"{number} (base {rs['base']['outcome']}, human {rs['human']['outcome']})")
            continue
        kept += 1
        for who, r in rs.items():
            if who in ("base", "human"):
                continue
            attempts += 1
            if r["outcome"] == "Passed":
                passed += 1
            else:
                tests = sorted(set(re.findall(r"FAILED (\S+)", r.get("output_tail", ""))))
                failing.append(f"{number} {who}: {r['outcome']} {' '.join(tests)}")
    print(f"tests/test_policy.py: {len(by_task)} working tasks; base and human change pass in {kept}; "
          f"left out: {', '.join(left_out) or 'none'}")
    print(f"attempts pass {passed}/{attempts}")
    for line in failing:
        print(f"  {line}")


if __name__ == "__main__":
    main(sys.argv[1])
