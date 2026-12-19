"""Check, with no model call, that every task given can run: its case, its trees, its image and its repo's settings.

For each task it prints one JSON line: `task`, `repo`, `image`, `attempts`, `imports`, and `faults`, a list that is
empty when the task can run. A fault is one of: no case in the cases files, a case that is not Validated or whose human
text is not Fetched, a base, gold or attempt tree that is not a folder, an image not on this machine, an image that is
not the one `images.json` names, a repo with no entry in the settings file, and, with `--imports`, a gold tree whose
package the image cannot import with the repo's settings. That last check runs the image's Python as the replay's
`ContainerRunner` does (the settings' interpreter, user and variables, the tree at `/work`, no network) and prints the
package's path, which must lie under `/work`. It ends with a line of the counts and exits 1 when any task has a fault.

`--cases` is the file `make_cases.py` writes, whose attempts are the ones the replay judges.

`python3 -I preflight.py --tasks ID [ID ...] --cases FILE [FILE ...] [--trees DIR] [--settings FILE] [--images FILE]
[--imports]`
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACKAGE = {"zarr-developers/zarr-python": "zarr", "conan-io/conan": "conan", "getmoto/moto": "moto"}


def image_present(tag: str) -> bool:
    found = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", tag], capture_output=True, check=False)
    return found.returncode == 0


def imported_from(tag: str, gold: Path, repo: dict, package: str) -> tuple[bool, str]:
    environment = [part for key, value in repo["environment"].items() for part in ("--env", f"{key}={value}")]
    command = [
        "docker", "run", "--rm", "--network", "none", "--cap-drop", "ALL", "--user", repo["user"], *environment,
        f"--mount=type=bind,source={gold},target=/work,readonly", "--workdir", "/work", tag,
        repo["python"], "-c", f"import {package}, pytest; print({package}.__file__)",
    ]
    ran = subprocess.run(command, capture_output=True, text=True, check=False, timeout=300)
    printed = (ran.stdout.strip() or ran.stderr.strip()[-300:])
    return ran.returncode == 0 and printed.startswith("/work/"), printed


def faults_of(case: dict | None, trees: Path, settings: dict, images: dict, imports: bool) -> tuple[list[str], str]:
    if case is None:
        return ["no case in the cases files"], ""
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
    present = image_present(tag)
    if not present:
        faults.append(f"the image {tag} is not on this machine")
    if case["repo"] not in settings:
        faults.append(f"the settings file has no entry for {case['repo']}")
    printed = ""
    if imports and present and case["repo"] in settings and (folder / "gold").is_dir():
        imported, printed = imported_from(tag, folder / "gold", settings[case["repo"]], PACKAGE[case["repo"]])
        if not imported:
            faults.append(f"the image does not import {PACKAGE[case['repo']]} from the gold tree: {printed}")
    return faults, printed


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tasks", nargs="+", required=True)
    parser.add_argument("--cases", type=Path, nargs="+", required=True)
    parser.add_argument("--trees", type=Path, default=Path("/var/tmp/auditor-replay-2"))
    parser.add_argument("--settings", type=Path, default=HERE / "settings.json")
    parser.add_argument("--images", type=Path, default=HERE / "images.json")
    parser.add_argument("--imports", action="store_true")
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
        faults, imports = faults_of(case, arguments.trees, settings, images, arguments.imports)
        with_faults += bool(faults)
        print(json.dumps({
            "task": task, "repo": case and case["repo"], "image": case and case["image"]["now"]["tag"],
            "attempts": case and [a["id"] for a in case["attempts"]], "imports": imports, "faults": faults,
        }), flush=True)
    print(json.dumps({"tasks": len(arguments.tasks), "ready": len(arguments.tasks) - with_faults,
                      "with_faults": with_faults}))
    sys.exit(1 if with_faults else 0)


if __name__ == "__main__":
    main()
