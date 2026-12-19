"""Copies the golden set's recorded inputs out of the experiments that recorded them, into golden/inputs/.

Run once to freeze the set, and again only to add a recorded run to it: `python3 -I golden/freeze_inputs.py`.
`--no-trees` keeps the content hashes of trees.json instead of reading every tree again (several minutes).
It calls no model and reads no key. For each replay set of SETS it writes, under golden/inputs/replay/<set>/:
  cases.json      the cases of the set's tasks, from the cases file the recorded start ran with
  settings.json   the runner settings the recorded run used
  replies/<task>.json   the model's recorded replies of that case, by kind of call, in the order they were made
and golden/inputs/replay/trees.json, for each task's trees folder (base, gold and attempts) as it is now, `sha256` of
its files and `stat` of its paths, sizes and times (golden.trees_sha256 and golden.trees_stat), so a run on a tree
that has changed since is refused rather than reported as a change of the code.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from golden import trees_sha256, trees_stat  # noqa: E402

GOLDEN = Path(__file__).resolve().parent
REPO = GOLDEN.parent
EXPERIMENTS = REPO / "experiments"
INPUTS = GOLDEN / "inputs" / "replay"

# Each recorded replay with stored replies: the folder that holds its out/, the cases file its starts ran with, the
# runner settings, and the trees folder on a Linux VM. The fixes reruns ran on the second replay's cases and trees.
SETS = {
    "replay-30": {
        "experiment": "auditor-replay-30",
        "cases": "auditor-replay-30/out/starts/rest-20261203T170632Z-wTo7/cases.json",
        "settings": "auditor-replay-30/settings.json",
        "trees": "/var/tmp/auditor-replay-30",
    },
    "replay-2": {
        "experiment": "auditor-replay-2",
        "cases": "auditor-replay-2/out/starts/rest-20261208T093957Z-1klA/cases.json",
        "settings": "auditor-replay-2/settings.json",
        "trees": "/var/tmp/auditor-replay-2",
    },
    "fixes-rerun": {
        "experiment": "auditor-fixes-rerun-2026-12-08",
        "cases": "auditor-fixes-rerun-2026-12-08/out/starts/rest-20261208T123818Z-PNuQ/cases.json",
        "settings": "auditor-replay-2/settings.json",
        "trees": "/var/tmp/auditor-replay-2",
    },
    "fixes-rerun-2": {
        "experiment": "auditor-fixes-rerun-2-2026-12-08",
        "cases": "auditor-fixes-rerun-2-2026-12-08/out/starts/run-20261208T134852Z-Cmez/cases.json",
        "settings": "auditor-replay-2/settings.json",
        "trees": "/var/tmp/auditor-replay-2",
    },
}


def replies_of(calls_file: Path) -> dict[str, list[str]]:
    replies: dict[str, list[str]] = {}
    for line in calls_file.read_text(encoding="utf-8").splitlines():
        call = json.loads(line)
        if "error" in call:
            sys.exit(f"{calls_file} holds a call that failed; a replies file cannot replay a failure")
        reply = call["reply"]
        if call["call"] == "writing":
            # calls.jsonl records the writer's reply after testwriter.listed_files_call turned the provider's list form
            # into the map form; a replies file answers the inner call, so it gives the list form back, in order.
            files = json.loads(reply)["files"]
            reply = json.dumps({"files": [{"path": path, "source": source} for path, source in files.items()]},
                               ensure_ascii=False)
        replies.setdefault(call["call"], []).append(reply)
    return replies


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


def main() -> None:
    hash_trees = "--no-trees" not in sys.argv[1:]
    kept = json.loads((INPUTS / "trees.json").read_text()) if not hash_trees else {}
    trees: dict[str, dict[str, str]] = {}
    for name, recorded in SETS.items():
        out = EXPERIMENTS / recorded["experiment"] / "out"
        tasks = sorted(path.parent.name for path in out.glob("*/case.json"))
        by_id = {case["task_id"]: case for case in json.loads((EXPERIMENTS / recorded["cases"]).read_text())}
        folder = INPUTS / name
        write_json(folder / "cases.json", [by_id[task] for task in tasks])
        write_json(folder / "settings.json", json.loads((EXPERIMENTS / recorded["settings"]).read_text()))
        write_json(folder / "set.json", {"recorded_in": f"experiments/{recorded['experiment']}/out",
                                         "trees": recorded["trees"], "tasks": tasks})
        for task in tasks:
            write_json(folder / "replies" / f"{task}.json", replies_of(out / task / "calls.jsonl"))
            key = f"{recorded['trees']}/{task}"
            if key not in trees:
                content = trees_sha256(Path(key)) if hash_trees else kept[key]["sha256"]
                trees[key] = {"sha256": content, "stat": trees_stat(Path(key))}
                print(f"{key} {trees[key]}", flush=True)
    write_json(INPUTS / "trees.json", trees)


if __name__ == "__main__":
    main()
