"""Numbers of the write-up that the engine's `compare` does not print. Reads only.

Usage, in engine/: uv run python -I outcomes.py <run dir> [label ...]
Without labels it reports every label found. A cell is one (task, attempt number); its result is the engine's counted
attempt with that number (`states.counted_attempts`), so a grade made before its task was validated again is not
Graded. Matched cells are Graded under every label given, which is how `compare` counts.
"""
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from blamingo_engine.states import counted_attempts


def mean(values: list[float], digits: int = 1) -> str:
    return f"{sum(values) / len(values):.{digits}f}" if values else "-"


def latest(task: dict, label: str) -> dict[int, dict]:
    return {attempt.get("number", 0): attempt for attempt in counted_attempts(task, label)}


def usage_of(attempt: dict, key: str) -> float | None:
    usage = (attempt.get("measures") or {}).get("usage") or {}
    return usage.get(key)


def breakdown(attempts: list[dict]) -> str:
    def col(key: str) -> str:
        return mean([v for v in (usage_of(a, key) for a in attempts) if v is not None], 0)

    costs = [a["cost"]["usd"] for a in attempts if a["cost"]["kind"] == "Measured"]
    turns = [a["measures"]["turns"] for a in attempts if (a.get("measures") or {}).get("turns") is not None]
    calls = [len(a.get("test_calls") or []) for a in attempts]
    seconds = [sum(c["seconds"] for c in a.get("test_calls") or []) for a in attempts]
    agent_seconds = [a["wall_seconds"] for a in attempts if a.get("wall_seconds") is not None]
    return (f"{len(attempts)} attempts: cost ${mean(costs, 4)}, turns {mean(turns)}, "
            f"tokens input {col('input_tokens')}, output {col('output_tokens')}, "
            f"cache write {col('cache_creation_input_tokens')}, cache read {col('cache_read_input_tokens')}, "
            f"test calls {mean(calls, 2)}, test seconds {mean(seconds)}, agent seconds {mean(agent_seconds)}, "
            f"ended at the turn limit {sum(1 for a in attempts if (a.get('measures') or {}).get('subtype') == 'error_max_turns')}, "
            f"ended AgentTimeout {sum(1 for a in attempts if a['status'].get('reason') == 'AgentTimeout')}, "
            f"no measured cost {len(attempts) - len(costs)}")


def habits(attempts: list[dict]) -> str:
    calls = [c for a in attempts for c in a.get("test_calls") or []]

    def named(word: str) -> int:
        return sum(1 for c in calls if any(word in arg for arg in c["args"]))

    with_helper = sum(1 for a in attempts if any("aws_operation" in arg for c in a.get("test_calls") or [] for arg in c["args"]))
    repeats = sum(len(a.get("test_calls") or []) - len({json.dumps(c["args"]) for c in a.get("test_calls") or []})
                  for a in attempts)
    return (f"{len(attempts)} attempts, {len(calls)} test calls: "
            f"attempts that called the helper {with_helper}, helper calls {named('aws_operation')}, "
            f"path not found (exit 4) {sum(1 for c in calls if c['end'].get('code') == 4)}, "
            f"calls over 60 s {sum(1 for c in calls if c['seconds'] > 60)} "
            f"({sum(c['seconds'] for c in calls if c['seconds'] > 60):.0f} s of {sum(c['seconds'] for c in calls):.0f} s), "
            f"killed at the time limit {sum(1 for c in calls if c['end']['kind'] == 'TimedOut')}, "
            f"killed for memory {sum(1 for c in calls if c['end']['kind'] == 'OutOfMemory')}, "
            f"with -n {sum(1 for c in calls if '-n' in c['args'])}, "
            f"same arguments again in one attempt {repeats}, "
            f"attempts with no test call {sum(1 for a in attempts if not a.get('test_calls'))}, "
            f"attempts with a denied tool call {sum(1 for a in attempts if (a.get('measures') or {}).get('permission_denials'))}")


def main() -> None:
    run = Path(sys.argv[1])
    tasks = [json.loads(p.read_text()) for p in sorted((run / "tasks").glob("*.json"))]
    tasks = [t for t in tasks if t["status"]["state"] == "Validated"]
    found = sorted({a["label"] for t in tasks for a in t.get("attempts", [])})
    labels = sys.argv[2:] or found

    print("## what each label ran with")
    seen = Counter((a["label"], a["variant"]["name"], a["variant"].get("sha256", "-")[:12], a["model"],
                    json.dumps(a["limits"]), ",".join(a.get("instruction_files") or []) or "-")
                   for t in tasks for a in t.get("attempts", []))
    for key, count in sorted(seen.items()):
        print(count, *key)
    for patch in sorted((Path(__file__).parents[2] / "engine" / "variants").glob("*.patch")):
        if patch.name.startswith(("moto-", "custodian-")):
            print("committed", patch.name, hashlib.sha256(patch.read_bytes()).hexdigest())
    firsts = {label: min(h["at"] for t in tasks for a in t.get("attempts", []) if a["label"] == label
                         for h in a["history"][:1]) for label in found}
    print("first attempt per label:", firsts)

    print("\n## every attempt that did not end Graded")
    for t in tasks:
        for a in t.get("attempts", []):
            if a["status"]["state"] != "Graded":
                counted = latest(t, a["label"]).get(a["number"])
                rerun = counted is not None and counted["id"] != a["id"] and counted["status"]["state"] == "Graded"
                print(t["id"].rsplit("-", 1)[1], a["label"], f"#{a['number']}", a["id"], a["status"]["state"],
                      a["status"].get("reason"), f"{a.get('wall_seconds') or 0:.0f}s", a["cost"],
                      "later rerun Graded" if rerun else "no Graded rerun")

    print("\n## spend per label, every attempt")
    total, unknown_total, count_total = 0.0, 0, 0
    for label in found:
        mine = [a for t in tasks for a in t.get("attempts", []) if a["label"] == label]
        measured = sum(a["cost"]["usd"] for a in mine if a["cost"]["kind"] == "Measured")
        unknown = sum(1 for a in mine if a["cost"]["kind"] == "Unknown")
        print(f"{label}: {len(mine)} attempts {dict(Counter(a['status']['state'] for a in mine))}, "
              f"measured ${measured:.4f}, unknown cost {unknown}")
        total, unknown_total, count_total = total + measured, unknown_total + unknown, count_total + len(mine)
    print(f"total: {count_total} attempts, measured ${total:.4f}, unknown cost {unknown_total}")

    cells = {label: {(t["id"], n): a for t in tasks for n, a in latest(t, label).items()
                     if a["status"]["state"] == "Graded"} for label in labels}
    matched = set.intersection(*(set(c) for c in cells.values())) if labels else set()
    print(f"\n## matched cells over {', '.join(labels)}: {len(matched)}")
    for label in labels:
        every = [a for t in tasks for a in t.get("attempts", []) if a["label"] == label]
        mine = [cells[label][c] for c in sorted(matched)]
        print(f"[breakdown, matched] {label}: {breakdown(mine)}")
        for outcome in ("Pass", "Fail"):
            print(f"[breakdown, matched, {outcome} only] {label}: "
                  f"{breakdown([a for a in mine if a['status']['outcome'] == outcome])}")
        print(f"[breakdown, every attempt] {label}: {breakdown(every)}")
        print(f"[test calls, every attempt] {label}: {habits(every)}")


if __name__ == "__main__":
    main()
