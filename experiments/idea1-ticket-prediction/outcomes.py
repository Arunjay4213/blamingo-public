"""The hidden-test outcome of each unit's attempts, read from the stored task files.

Usage: outcomes.py <units.jsonl> [<out.json>]
Prints one line per unit, failed attempts of graded attempts, and writes {unit_id: {"failed": n, "graded": n}}.
Run it on the evaluation units only after the predictor's prompt is frozen (issue #153, section 7).
"""

import json
import pathlib
import sys

RUNS = pathlib.Path.home() / "blamingo-runs"


def outcomes(units: list[dict]) -> dict:
    result = {}
    tasks: dict = {}
    for unit in units:
        if unit["task_id"] not in tasks:
            path = RUNS / unit["repo"] / "v1" / "tasks" / f"{unit['task_id']}.json"
            tasks[unit["task_id"]] = {a["id"]: a for a in json.loads(path.read_text())["attempts"]}
        attempts = [tasks[unit["task_id"]][a] for a in unit["attempts"]]
        assert all(a["status"]["state"] == "Graded" for a in attempts)
        failed = sum(a["status"]["outcome"] == "Fail" for a in attempts)
        assert all(a["status"]["outcome"] in ("Pass", "Fail") for a in attempts)
        result[unit["unit_id"]] = {"failed": failed, "graded": len(attempts)}
    return result


def main() -> None:
    units = [json.loads(line) for line in pathlib.Path(sys.argv[1]).read_text().splitlines()]
    result = outcomes(units)
    for unit_id, o in result.items():
        print(f"{unit_id}: failed {o['failed']} of {o['graded']}")
    if len(sys.argv) > 2:
        pathlib.Path(sys.argv[2]).write_text(json.dumps(result, indent=1) + "\n")


if __name__ == "__main__":
    main()
