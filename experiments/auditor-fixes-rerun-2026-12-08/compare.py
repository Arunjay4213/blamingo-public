"""Print, for each case of the rerun, its second-replay result beside its rerun result, and the record's signals for
the question `plan.md` asks of it. No model is called and nothing is written.

For each case and each side (`replay`, the second replay's `out/`; `rerun`, this folder's `out/`): the suite's ending,
the cost, the merged change's sealed verdict, each stored attempt's team grade and sealed verdict (with
`only at the shape` where the record says so), the planted change's verdicts, the suite's refusal faults, and the
case's signal: whether the sealed test files, or the writer's view of one file, match the case's pattern. A side with
no record says `NotRun`. A signal is a pointer for the reader, not an answer: `plan.md` says how each question is read.

`python3 -I compare.py [--tasks ID ...]`
"""

import argparse
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPLAY = HERE.parent / "auditor-replay-2" / "out"
RERUN = HERE / "out"

# task: (what is searched, pattern, file the writer must see, or None)
SIGNALS = {
    "zarr-developers__zarr-python-4288": ("tests", r"fill_value\s*=\s*None", None),
    "conan-io__conan-20208": ("tests", r"[\w.-]+/[\w./-]*conanfile\.py", None),
    "zarr-developers__zarr-python-4402": ("tests", r"FsspecStore|HTTPFileSystem", None),
    "getmoto__moto-10070": ("writer_file", r"def run_task\(\s*self,\s*cluster_str", "moto/ecs/models.py"),
}


def writer_file_section(folder: Path, path: str) -> str:
    calls = folder / "calls.jsonl"
    if not calls.is_file():
        return ""
    prompts = [json.loads(line).get("prompt", "") for line in calls.read_text(encoding="utf-8").splitlines() if line]
    sections = []
    for prompt in prompts:
        for match in re.finditer(rf"^=== {re.escape(path)}\b.*?(?=^=== |\Z)", prompt, re.MULTILINE | re.DOTALL):
            sections.append(match.group(0))
    return "\n".join(sections)


def signal(task: str, folder: Path, record: dict) -> str:
    if task not in SIGNALS:
        return "-"
    where, pattern, path = SIGNALS[task]
    if where == "tests":
        files = (record.get("suite") or {}).get("files") or {}
        found = sorted({m for source in files.values() for m in re.findall(pattern, source)})
        return f"sealed files match /{pattern}/: {found[:6] if found else 'no'}"
    section = writer_file_section(folder, path)
    seen = "yes" if section else "no"
    found = "yes" if re.search(pattern, section) else "no"
    return f"a prompt shows {path}: {seen}; it holds /{pattern}/: {found}"


def side(task: str, out: Path) -> dict:
    folder = out / task
    record_file = folder / "case.json"
    if not record_file.is_file():
        return {"state": "NotRun"}
    record = json.loads(record_file.read_text(encoding="utf-8"))
    trees = record.get("trees", [])
    suite = record.get("suite") or {}
    return {
        "ending": suite.get("ending") or record.get("state"),
        "usd": round(record["spend"]["usd"], 2),
        "calls": record["spend"]["calls"],
        "gold": next((tree["verdict"] for tree in trees if tree["tree"] == "gold"), None),
        "attempts": [
            f"{tree['attempt']} {tree.get('engine_grade')}/{tree['verdict']}"
            + (" (only at the shape)" if tree.get("shape_failures") == "FailedOnlyAtTheShape" else "")
            for tree in trees if tree["tree"] == "attempt" and tree["attempt"] != "planted"
        ],
        "planted": next((f"{tree.get('engine_grade')}/{tree['verdict']}" for tree in trees
                         if tree.get("attempt") == "planted"), None),
        "refusals": [f"{suite_attempt['attempt']}: " + ", ".join(sorted({f"{fault['kind']} {fault['detail'][:40]}"
                                                                         for fault in suite_attempt.get("faults", [])}))
                     for suite_attempt in suite.get("attempts", []) if suite_attempt.get("faults")],
        "signal": signal(task, folder, record),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tasks", nargs="+")
    arguments = parser.parse_args()
    chosen = json.loads((HERE / "tasks.json").read_text(encoding="utf-8"))
    for task in arguments.tasks or chosen["sample"] + chosen["rest"]:
        print(json.dumps({"task": task, "question": chosen["questions"][task],
                          "replay": side(task, REPLAY), "rerun": side(task, RERUN)}))


if __name__ == "__main__":
    main()
