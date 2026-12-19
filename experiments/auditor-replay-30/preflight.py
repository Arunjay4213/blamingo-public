"""Check, with no model call, that every task given can run: its case, its trees, its image and its repo's settings.

For each task it prints one JSON line: `task`, `repo`, `image`, `attempts`, and `faults`, a list that is empty when the
task can run. A fault is one of: no case in the cases files, a case that is not Validated or whose human text is not
Fetched, a base, gold or attempt tree that is not a folder, an image not on this machine, an image that is not the one
`images.json` names, and a repo with no entry in the settings file. It ends with a line of the counts and exits 1 when
any task has a fault.

`python3 -I preflight.py --tasks ID [ID ...] [--cases FILE ...] [--trees DIR] [--settings FILE] [--images FILE]`
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS = Path.home() / "blamingo-runs"
DEFAULT_CASES = [RUNS / "getsentry__sentry-python/v3/cases.json", RUNS / "tox-dev__tox/v1/cases.json"]


def image_present(tag: str) -> bool:
    found = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", tag], capture_output=True, check=False)
    return found.returncode == 0


def faults_of(case: dict | None, trees: Path, settings: dict, images: dict) -> list[str]:
    if case is None:
        return ["no case in the cases files"]
    faults = []
    if case["status"]["state"] != "Validated":
        faults.append(f"the case is {case['status']['state']}, not Validated")
    if case["human_text"]["state"] != "Fetched":
        faults.append(f"its human text is {case['human_text']['state']}, not Fetched")
    folder = trees / case["task_id"]
    for tree in [folder / "base", folder / "gold", *(folder / "attempts" / a["id"] for a in case["attempts"])]:
        if not tree.is_dir():
            faults.append(f"the tree {tree} is not a folder")
    tag = case["image"]["now"]["tag"]
    if images.get(case["task_id"]) != tag:
        faults.append(f"images.json names {images.get(case['task_id'])}, the cases file {tag}")
    if not image_present(tag):
        faults.append(f"the image {tag} is not on this machine")
    if case["repo"] not in settings:
        faults.append(f"the settings file has no entry for {case['repo']}")
    return faults


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tasks", nargs="+", required=True)
    parser.add_argument("--cases", type=Path, nargs="+", default=DEFAULT_CASES)
    parser.add_argument("--trees", type=Path, default=Path("/var/tmp/auditor-replay-30"))
    parser.add_argument("--settings", type=Path, default=HERE / "settings.json")
    parser.add_argument("--images", type=Path, default=HERE / "images.json")
    arguments = parser.parse_args()

    settings = json.loads(arguments.settings.read_text(encoding="utf-8"))
    images = json.loads(arguments.images.read_text(encoding="utf-8"))
    cases = {}
    for cases_file in arguments.cases:
        for case in json.loads(cases_file.read_text(encoding="utf-8")):
            cases[case["task_id"]] = case
    with_faults = 0
    for task in arguments.tasks:
        case = cases.get(task)
        faults = faults_of(case, arguments.trees, settings, images)
        with_faults += bool(faults)
        print(json.dumps({
            "task": task, "repo": case and case["repo"], "image": case and case["image"]["now"]["tag"],
            "attempts": case and [a["id"] for a in case["attempts"]], "faults": faults,
        }))
    print(json.dumps({"tasks": len(arguments.tasks), "ready": len(arguments.tasks) - with_faults,
                      "with_faults": with_faults}))
    sys.exit(1 if with_faults else 0)


if __name__ == "__main__":
    main()
