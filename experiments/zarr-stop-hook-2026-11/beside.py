"""Figures reported beside the judged outcome of issue #192, per label; none decides anything. Reads only.

Per label, over the counted attempts (the latest per attempt number, as `compare` counts) of the listed tasks that are
Graded: gate fails by check, mean cost and turns, how each session ended, the hook's firings from
`stop_check_summary` and `stop_checks`, attempts sent back the cap's number of times, added `type: ignore` and `noqa`
lines in `src/` and in `tests/` from the diffs, and attempts that ran pytest through `uv run` (#190's trap).
Usage: python3 -I beside.py <run dir> <tasks file> <rounds> <label> [<label> ...]
"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

UV_PYTEST = re.compile(r"\buv run\b[^\n;|&]*\bpytest\b")
MARKS = {"type: ignore": re.compile(r"#\s*type:\s*ignore"), "noqa": re.compile(r"#\s*noqa\b", re.IGNORECASE)}


def counted(task: dict, label: str, rounds: int) -> list[dict]:
    latest: dict[int, dict] = {}
    for a in task.get("attempts", []):
        if a.get("label") == label and a.get("number", 0) <= rounds:
            latest[a.get("number", 0)] = a
    return [latest[n] for n in sorted(latest)]


def added_marks(diff: str) -> Counter:
    """Added lines that carry a mark, by (mark, top folder)."""
    found, path = Counter(), ""
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else ""
        elif line.startswith("+") and not line.startswith("+++"):
            for mark, pattern in MARKS.items():
                if pattern.search(line):
                    found[(mark, path.split("/", 1)[0])] += 1
    return found


def mean(values: list[float]) -> str:
    return f"{sum(values) / len(values):.4f}" if values else "-"


def main() -> None:
    run, tasks_file, rounds, labels = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]
    ids = {line.strip() for line in tasks_file.read_text().splitlines() if line.strip() and not line.startswith("#")}
    tasks = [json.loads((run / "tasks" / f"{i}.json").read_text()) for i in sorted(ids)]
    for label in labels:
        graded = [a for t in tasks for a in counted(t, label, rounds) if a["status"]["state"] == "Graded"]
        gate_fails = Counter(c["name"] for a in graded for c in a.get("gate_check", {}).get("checks", [])
                             if c["outcome"] != "Passed")
        gate_states = Counter(a.get("gate_check", {}).get("state", "NotRecorded") for a in graded)
        costs = [a["cost"]["usd"] for a in graded if a.get("cost", {}).get("kind") == "Measured"]
        turns = [a["measures"]["turns"] for a in graded if a.get("measures", {}).get("turns") is not None]
        finish = Counter(str(a.get("finish", "-")) for a in graded)
        marks = Counter()
        attempts_with = Counter()
        for a in graded:
            found = added_marks(a.get("diff", ""))
            marks.update(found)
            attempts_with.update({key for key in found})
        uv = [a for a in graded if any(UV_PYTEST.search(c.get("line", "")) for c in a.get("shell_calls", []))]
        print(f"\n{label}: {len(graded)} Graded counted attempts")
        print(f"  gate {dict(gate_states)}; fails by check {dict(sorted(gate_fails.items()))}")
        print(f"  mean measured cost ${mean(costs)} over {len(costs)}; mean turns {mean(turns)} over {len(turns)}")
        print(f"  finish {dict(sorted(finish.items()))}")
        for (mark, folder), n in sorted(marks.items()):
            print(f"  added `{mark}` lines under {folder or '-'}/: {n}, in {attempts_with[(mark, folder)]} attempts")
        if not marks:
            print("  added `type: ignore` or `noqa` lines: none")
        print(f"  ran pytest through `uv run`: {len(uv)}, of which hidden tests Pass "
              f"{sum(a['status'].get('outcome') == 'Pass' for a in uv)}")
        summaries = [a for a in graded if "stop_check_summary" in a]
        if not summaries:
            continue
        cap = summaries[0]["stop_check_summary"]["cap"]
        fired = Counter(a["stop_check_summary"]["fired"] for a in summaries)
        sent = Counter(a["stop_check_summary"]["sent_back"] for a in summaries)
        last = Counter(str(a["stop_check_summary"]["last"]) for a in summaries)
        decisions = Counter(e["decision"] for a in summaries for e in a.get("stop_checks", []))
        seconds = [sum(e.get("seconds", 0) for e in a.get("stop_checks", [])) for a in summaries]
        first_failing = Counter(c["name"] for a in summaries for e in a.get("stop_checks", [])[:1]
                                for c in e.get("gate", {}).get("checks", []) if c["outcome"] != "Passed")
        at_cap = [a for a in summaries if a["stop_check_summary"]["sent_back"] >= cap]
        disagree = [a["id"] for a in summaries if a["stop_check_summary"]["last"] == "Passed"
                    and a.get("gate_check", {}).get("state") != "Passed"]
        print(f"  hook: firings per attempt {dict(sorted(fired.items()))}; sent back per attempt {dict(sorted(sent.items()))}")
        print(f"  hook: every firing's decision {dict(decisions)}; last decision {dict(last)}")
        print(f"  hook: failing checks at the first firing {dict(sorted(first_failing.items()))}")
        print(f"  hook: sent back the cap's {cap} times: {len(at_cap)} attempts, of which final gate Passed "
              f"{sum(a.get('gate_check', {}).get('state') == 'Passed' for a in at_cap)}")
        print(f"  hook: seconds in the hook per attempt, mean {mean(seconds)}, max {max(seconds):.1f}")
        print(f"  hook: last decision Passed but final gate not Passed: {disagree or 'none'}")


if __name__ == "__main__":
    main()
