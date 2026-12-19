"""Run the tests a model wrote for each ticket on the code before the team's change and on the merged change.

Run from `auditor/` on the machine that holds the images and the trees:
`uv run python ../experiments/auditor-first-calls-2026-11/run_tests.py --stored DIR --trees DIR --cases FILE ...`.
It reads each task's `tests.json`, written by `first_calls.py --write-tests-for`, and writes `runs.json` beside it.
No model is called. The tests run with pytest inside the task's own image, beside the code (`runner.ContainerRunner`).
"""

import argparse
import json
from pathlib import Path

from blamingo_auditor.runner import ContainerRunner

PYTHON = "/opt/venv/bin/python"
USER = "1000:1000"
# What the engine's Grade sets so that the repo imports.
ENVIRONMENT = {
    "tox-dev/tox": (("PYTHONPATH", "/work/src"),),
    "getsentry/sentry-python": (("PYTHONPATH", "/work"), ("COVERAGE_FILE", "/tmp/.coverage")),
}
TIMEOUT_S = 1200.0
NOT_REPORTED = "NotReported"


# The worst first: a test with parameters is reported once per parameter, and it passes only when each does.
WORST_FIRST = ("Failed", "Errored", "Passed")


def outcome_of(test: str, outcomes) -> str:
    """The outcome of a test function: its own, or the worst of its parameters' when pytest reports it per parameter."""
    found = [str(outcome) for name, outcome in outcomes.items() if name == test or name.startswith(test + "[")]
    return min(found, key=WORST_FIRST.index) if found else NOT_REPORTED


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stored", type=Path, required=True)
    parser.add_argument("--trees", type=Path, required=True, help="holds <task id>/base and <task id>/gold")
    parser.add_argument("--cases", type=Path, required=True, action="append")
    arguments = parser.parse_args()
    cases = {case["task_id"]: case for path in arguments.cases for case in json.loads(path.read_text(encoding="utf-8"))}

    for stored in sorted(arguments.stored.glob("*/tests.json")):
        written = json.loads(stored.read_text(encoding="utf-8"))
        task_id = stored.parent.name
        case = cases[task_id]
        runner = ContainerRunner(case["image"]["now"]["tag"], PYTHON, USER, ENVIRONMENT[case["repo"]])
        record = {"task_id": task_id, "image": case["image"]["now"]["tag"], "written": written["state"], "trees": {}, "tests": []}
        if written["files"]:
            results = {tree: runner.run(arguments.trees / task_id / tree, written["files"], TIMEOUT_S) for tree in ("base", "gold")}
            record["trees"] = {tree: {"state": result.state, "detail": result.detail[-3000:]} for tree, result in results.items()}
            record["tests"] = [{**test, **{tree: outcome_of(test["test"], results[tree].outcomes) for tree in results}}
                               for test in written["tests"]]
        (stored.parent / "runs.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"task_id": task_id, "written": record["written"],
                          "trees": {tree: value["state"] for tree, value in record["trees"].items()},
                          "tests": len(record["tests"])}), flush=True)


if __name__ == "__main__":
    main()
