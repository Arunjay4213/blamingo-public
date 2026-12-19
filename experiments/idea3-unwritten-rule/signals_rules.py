"""The signals comparison under two rules, from the JSON that `signals --json` writes. No model, no container.

Usage: python signals_rules.py <signals.json> <tasks.json from tasks.py>

Per signal, the tasks where the human change has it and:
- rule A, the engine's `human only`: no attempt has it;
- rule B (issue #160, item 6): at least one attempt lacks it, so inconsistency counts too.
An attempt with no value for the signal neither has it nor lacks it, and a task where no attempt has a value is in
neither count, as in the engine.
Ranked by rule B, then by the engine's gap in points. Printed for all tasks, then split by whether the pull request
body names Claude.
"""

import json
import sys
from pathlib import Path


def table(data: dict, ids: set[str]) -> list[dict]:
    gaps = {s["signal"]: s["gap_points"] for s in data["signals"]}
    out = []
    for name in gaps:
        a = b = human = 0
        for t in data["tasks"]:
            if t["task"] not in ids or t["human"]["signals"].get(name) is not True:
                continue
            human += 1
            values = [x["signals"].get(name) for x in t["attempts"]]
            a += any(v is not None for v in values) and not any(v is True for v in values)
            b += any(v is False for v in values)
        out.append({"signal": name, "human_tasks": human, "rule_a_no_attempt_has": a, "rule_b_some_attempt_lacks": b,
                    "gap_points": gaps[name]})
    return sorted(out, key=lambda r: (-r["rule_b_some_attempt_lacks"], -(r["gap_points"] or 0)))


def show(title: str, rows: list[dict], n_tasks: int) -> None:
    print(f"\n{title}: {n_tasks} tasks")
    print(f"{'signal':<16}{'human has':>10}{'A: no attempt has':>19}{'B: some attempt lacks':>23}{'gap points':>12}")
    for r in rows:
        gap = "-" if r["gap_points"] is None else f"{r['gap_points']:+d}"
        print(f"{r['signal']:<16}{r['human_tasks']:>10}{r['rule_a_no_attempt_has']:>19}"
              f"{r['rule_b_some_attempt_lacks']:>23}{gap:>12}")


def main() -> None:
    data = json.loads(Path(sys.argv[1]).read_text())
    named = {t["id"]: t["claude_named"] for t in json.loads(Path(sys.argv[2]).read_text())}
    ids = {t["task"] for t in data["tasks"]}
    every = table(data, ids)
    engine_a = {s["signal"]: s["human_has_no_attempt_has"] for s in data["signals"]}
    differ = {r["signal"]: (r["rule_a_no_attempt_has"], engine_a[r["signal"]]) for r in every
              if r["rule_a_no_attempt_has"] != engine_a[r["signal"]]}
    if differ:
        sys.exit(f"rule A here differs from the engine's human only: {differ}")
    show("all tasks (rule A equals the engine's human only)", every, len(ids))
    for value, title in ((False, "pull request body does not name Claude"), (True, "pull request body names Claude")):
        part = {i for i in ids if named[i] is value}
        show(title, table(data, part), len(part))


if __name__ == "__main__":
    main()
