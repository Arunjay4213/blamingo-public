"""Write pytest's output for every tree of every case of a replay, for a person who reads the cases.

`replay-cases` records each tree's verdict and each test's outcome, not pytest's output. This script reads the cases a
replay wrote and runs each sealable suite once more on each of its trees, in the task's image as `ContainerRunner`
does, with short tracebacks, and writes `<out>/<task id>/outputs/<tree>.txt` and `<out>/<task id>/team_change.diff`.
It calls no model and changes no record.

Run on the machine that holds the images and the trees:
`python3 tree_outputs.py --out OUT --trees TREES --images IMAGES_JSON --settings SETTINGS_JSON [--tasks ID ...]`.
"""

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--trees", type=Path, required=True)
    parser.add_argument("--images", type=Path, required=True, help="a JSON object of task id to image tag")
    parser.add_argument("--settings", type=Path, required=True, help="the settings by repo given to replay-cases")
    parser.add_argument("--tasks", nargs="*")
    arguments = parser.parse_args()
    images = json.loads(arguments.images.read_text(encoding="utf-8"))
    settings = json.loads(arguments.settings.read_text(encoding="utf-8"))

    for record in sorted(arguments.out.glob("*/case.json")):
        case = json.loads(record.read_text(encoding="utf-8"))
        task = case["task_id"]
        if arguments.tasks and task not in arguments.tasks:
            continue
        trees = arguments.trees / task
        diff = subprocess.run(["diff", "-ruN", str(trees / "base"), str(trees / "gold")], capture_output=True, text=True)
        (record.parent / "team_change.diff").write_text(diff.stdout, encoding="utf-8")
        files = (case.get("suite") or {}).get("files") or {}
        if not files or not str((case.get("suite") or {}).get("ending", "")).startswith("Sealable"):
            print(task, "no sealable suite")
            continue
        repo = settings[case["repo"]]
        environment = [part for name, value in repo["environment"].items() for part in ("--env", f"{name}={value}")]
        outputs = record.parent / "outputs"
        outputs.mkdir(exist_ok=True)
        for tree in case["trees"]:
            name = tree["attempt"] or tree["tree"]
            folder = trees / "attempts" / tree["attempt"] if tree["tree"] == "attempt" else trees / tree["tree"]
            if not folder.is_dir():
                continue
            with tempfile.TemporaryDirectory(prefix="blamingo-read-") as scratch:
                work = Path(scratch) / "work"
                shutil.copytree(folder, work, symlinks=True)
                for path, source in files.items():
                    (work / path).parent.mkdir(parents=True, exist_ok=True)
                    (work / path).write_text(source, encoding="utf-8")
                run = subprocess.run(
                    ["docker", "run", "--rm", "--init", "--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                     "--user", repo["user"], *environment, "--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=1g",
                     f"--mount=type=bind,source={work},target=/work", "--workdir", "/work",
                     images[task], repo["python"], "-m", "pytest", *files, "--rootdir=/work", "-p", "no:cacheprovider",
                     "-q", "--tb=short", "-rfE"],
                    capture_output=True, text=True, timeout=1800, check=False)
            (outputs / f"{name}.txt").write_text(run.stdout + run.stderr, encoding="utf-8")
        print(task, "outputs written for", len(case["trees"]), "trees")


if __name__ == "__main__":
    main()
