"""Judges the known-answer check from its predictions, by the rule fixed in issue #153 before any call.

Pass: failure probability at least 0.5 on at least 5 of the 7 edited prompts, and on at most 2 of the 7 unedited ones.
Usage: ka_result.py [predictions-ka-v1.jsonl]
"""

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
FLAG = 0.5


def main() -> None:
    path = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "predictions-ka-v1.jsonl"
    p: dict = {}
    cost = 0.0
    for line in path.read_text().splitlines():
        r = json.loads(line)
        assert r["end"] == "Answered", r["unit_id"]
        task, kind = r["unit_id"].split("@")[0], r["unit_id"].split("#")[1]
        p.setdefault(task, {})[kind] = r["output"]["failure_probability"]
        cost += r["cost"]["usd"]
    print("| Task | Unedited | Edited | Change |")
    print("|---|---|---|---|")
    for task, v in sorted(p.items()):
        print(f"| {task.rsplit('-', 1)[1]} | {v['unedited']:.2f} | {v['edited']:.2f} | {v['edited'] - v['unedited']:+.2f} |")
    edited = sum(v["edited"] >= FLAG for v in p.values())
    unedited = sum(v["unedited"] >= FLAG for v in p.values())
    up = sum(v["edited"] > v["unedited"] for v in p.values())
    same = sum(v["edited"] == v["unedited"] for v in p.values())
    n = len(p)
    print(f"flagged edited {edited} of {n}, unedited {unedited} of {n}; edited higher {up}, equal {same}, lower {n - up - same}")
    print(f"mean failure probability: unedited {sum(v['unedited'] for v in p.values()) / n:.3f}, "
          f"edited {sum(v['edited'] for v in p.values()) / n:.3f}; cost ${cost:.4f}")
    if "v2" in path.name:
        # Version 2 (issue #165): edited above unedited in at least 6 of 7 pairs, ties failing.
        print("known-answer check (v2, ranking):", "PASS" if up >= 6 else "FAIL")
    else:
        print("known-answer check (v1, threshold):", "PASS" if edited >= 5 and unedited <= 2 else "FAIL")


if __name__ == "__main__":
    main()
