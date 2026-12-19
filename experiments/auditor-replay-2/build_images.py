"""Build the image of every task of the replay that is not on this machine, one at a time, with the engine's own build.

Each task's image is `image.now` of its case in the engine's `cases.json`. The dependency files are read from the
task's base tree (`<trees>/<task>/base`, made by `make_trees.sh`), and the image is built only when the engine's key of those files and the
base commit's date equals `image.now.key`, so the image built is the one the cases file names. An image already present
is left as it is, so running this again builds only what is missing.

It waits while the 1-minute load is above `--max-load`, since other work shares a Linux VM.
It writes `--status`, a JSON list with one entry per image: `tag`, `tasks`, `state` (`Present`, `Built`,
`BuildFailed`, `KeyDiffers`, `BaseTreeMissing`), `seconds` and `detail`.

Run with the engine's environment, from the repo root:
`nice -n 10 uv run --project engine python experiments/auditor-replay-2/build_images.py`.
"""

import argparse
import json
import os
import tempfile
import time
from pathlib import Path

from blamingo_engine import images
from blamingo_engine.config import load_repo_config
from blamingo_engine.states import ImageState
from blamingo_engine.store import RunPaths

HERE = Path(__file__).resolve().parent
RUNS = Path.home() / "blamingo-runs"
DEFAULT_CASES = [
    RUNS / "zarr-developers__zarr-python/v1/cases.json",
    RUNS / "conan-io__conan/v1/cases.json",
    RUNS / "getmoto__moto/v1/cases.json",
]


def wait_for_load(max_load: float) -> None:
    while os.getloadavg()[0] > max_load:
        print(f"load {os.getloadavg()[0]:.1f} is above {max_load}; waiting", flush=True)
        time.sleep(30)


def build_one(case: dict, run_dir: Path, trees: Path) -> tuple[str, str]:
    base_tree = trees / case["task_id"] / "base"
    if not base_tree.is_dir():
        return "BaseTreeMissing", f"{base_tree} is not a folder"
    cfg = load_repo_config(case["repo"])
    paths = RunPaths(run_dir)
    date = images.base_date(paths.mirror, case["base_commit"])
    with tempfile.TemporaryDirectory(prefix="blamingo-replay-deps-") as scratch:
        deps = Path(scratch)
        for name in cfg.dependency_files:
            if (base_tree / name).is_file():
                (deps / name).parent.mkdir(parents=True, exist_ok=True)
                (deps / name).write_bytes((base_tree / name).read_bytes())
        key = images.image_key(cfg, deps, date)
        if key != case["image"]["now"]["key"]:
            return "KeyDiffers", f"the base tree gives the key {key}, the cases file names {case['image']['now']['key']}"
        built = images.ensure_image(cfg, paths.images, deps, images.ImageScope(keep=True), date)
    if built.state is ImageState.READY and built.tag == case["image"]["now"]["tag"]:
        return "Built", built.image_id
    return "BuildFailed", f"{built.state}: {built.detail}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, nargs="+", default=DEFAULT_CASES)
    parser.add_argument("--tasks", type=Path, default=HERE / "tasks.json")
    parser.add_argument("--trees", type=Path, default=Path("/var/tmp/auditor-replay-2"))
    parser.add_argument("--status", type=Path, default=HERE / "image_status.json")
    parser.add_argument("--max-load", type=float, default=12.0)
    arguments = parser.parse_args()

    chosen = json.loads(arguments.tasks.read_text(encoding="utf-8"))
    wanted = chosen["pilot"] + chosen["rest"]
    found = {}
    for cases_file in arguments.cases:
        for case in json.loads(cases_file.read_text(encoding="utf-8")):
            if case["task_id"] in wanted:
                found[case["task_id"]] = (case, cases_file.resolve().parent)
    missing = [task for task in wanted if task not in found]
    if missing:
        raise SystemExit(f"no case for {missing} in {[str(path) for path in arguments.cases]}")

    tasks_of_tag: dict[str, list[str]] = {}
    for task in wanted:
        tasks_of_tag.setdefault(found[task][0]["image"]["now"]["tag"], []).append(task)

    status = []
    for tag, tasks in tasks_of_tag.items():
        case, run_dir = found[tasks[0]]
        started = time.monotonic()
        if images.image_id(tag):
            state, detail = "Present", images.image_id(tag)
        else:
            wait_for_load(arguments.max_load)
            print(f"building {tag} for {', '.join(tasks)}", flush=True)
            state, detail = build_one(case, run_dir, arguments.trees)
        entry = {"tag": tag, "tasks": tasks, "state": state, "seconds": round(time.monotonic() - started, 1),
                 "detail": detail}
        print(json.dumps(entry), flush=True)
        status.append(entry)
        arguments.status.write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")
    counts = {}
    for entry in status:
        counts[entry["state"]] = counts.get(entry["state"], 0) + 1
    print(json.dumps({"images": len(status), "by_state": counts}), flush=True)


if __name__ == "__main__":
    main()
