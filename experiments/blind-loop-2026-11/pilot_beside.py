"""Beside the pilot's judged outcome, reported and not judged: per pilot task, the baseline's and each pilot arm's gate
checks that failed, the hidden tests, and whether the attempt ran ruff; and per arm what the agents did with the
line's checks. Read only. Usage: python3 -I pilot_beside.py <run dir> <pilot-tasks.txt> <label>..."""

import json
import sys
from pathlib import Path


def last(task: dict, label: str) -> dict | None:
    attempts = [a for a in task.get("attempts", []) if a.get("label") == label]
    return attempts[-1] if attempts else None


def row(a: dict | None) -> str:
    if a is None:
        return "-"
    gate = a.get("gate_check") or {}
    failed = [c["name"] for c in gate.get("checks", []) if c.get("outcome") != "Passed"]
    tests = a["status"].get("outcome", a["status"]["state"])
    lines = " ".join(c.get("line", "") for c in a.get("shell_calls") or [])
    ran = [name for name, word in (("ruff-check", "ruff check"), ("ruff-format", "ruff format"),
                                   ("news", "towncrier")) if word in lines]
    if "tomllib" in lines:
        ran.append("news-command")
    return f"gate {gate.get('state', '-')}{' (' + ', '.join(failed) + ')' if failed else ''}; tests {tests}; ran {ran or '-'}"


def main() -> None:
    run, tasks_file, labels = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]
    ids = [line.strip() for line in tasks_file.read_text().splitlines() if line.strip() and not line.startswith("#")]
    for task_id in ids:
        task = json.loads((run / "tasks" / f"{task_id}.json").read_text())
        print(task_id.rsplit("-", 1)[1])
        for label in labels:
            print(f"  {label:13} {row(last(task, label))}")


if __name__ == "__main__":
    main()
