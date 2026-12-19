"""Print, for each case of the second fixes rerun, its three results side by side: the second replay
(`../auditor-replay-2/out`), the first fixes rerun (`../auditor-fixes-rerun-2026-12-08/out`) and this rerun (`out/`),
with the record's signals for the question `plan.md` asks of it. No model is called and nothing is written.

For each side: the suite's ending, the cost, the merged change's sealed verdict, each stored attempt's team grade and
sealed verdict, the planted change's verdicts, every suite attempt's state and fault kinds, and the signals below.
A side with no record says `NotRun`. A signal is a pointer for the reader, not an answer: `plan.md` says how each
question is read.

`python3 -I compare.py [--tasks ID ...]`
"""

import argparse
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIDES = {
    "second_replay": HERE.parent / "auditor-replay-2" / "out",
    "first_fixes_rerun": HERE.parent / "auditor-fixes-rerun-2026-12-08" / "out",
    "this_rerun": HERE / "out",
}
# The two assumptions #521 should drop on conan 20208 (PR #527), by the start of their topic.
OVERRULED = ("Folder containing both conanfile.py and conanfile.txt", "Path argument pointing to a recipe file")
LIMIT_RULE = "test both sides of the limit"


def writing_prompts(folder: Path) -> list[str]:
    calls = folder / "calls.jsonl"
    if not calls.is_file():
        return []
    lines = [json.loads(line) for line in calls.read_text(encoding="utf-8").splitlines() if line]
    return [line.get("prompt", "") for line in lines if line.get("call") == "writing"]


def matches(files: dict, pattern: str) -> list[str]:
    return sorted({found for source in files.values() for found in re.findall(pattern, source)})[:6]


def signals(task: str, folder: Path, suite: dict) -> dict:
    files = suite.get("files") or {}
    prompts = writing_prompts(folder)
    if task == "conan-io__conan-20208":
        return {
            "overruled_assumptions_in_a_writer_prompt": [topic for topic in OVERRULED
                                                         if any(f"- {topic}" in prompt for prompt in prompts)],
            "overruled_assumptions_in_the_record": [item.get("topic") for item in suite.get("overruled_assumptions", [])],
            "sealed_files_with_a_conanfile_path_in_a_folder": matches(files, r"[\w.-]+/[\w./-]*conanfile\.py"),
            "sealed_files_with_whatever": matches(files, r"whatever/\*"),
            "suite_attempts_refused_AssertsOnlyAbsences": [
                attempt["attempt"] for attempt in suite.get("attempts", [])
                if any(fault["kind"] == "AssertsOnlyAbsences" for fault in attempt.get("faults", []))],
        }
    if task == "zarr-developers__zarr-python-4316":
        return {
            "limit_rule_in_a_writer_prompt": any(LIMIT_RULE in prompt for prompt in prompts),
            "sealed_files_expecting_a_ValueError": matches(files, r"pytest\.raises\(\s*ValueError[^)]*\)"),
        }
    return {}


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
        "attempts": [f"{tree['attempt']} {tree.get('engine_grade')}/{tree['verdict']}"
                     for tree in trees if tree["tree"] == "attempt" and tree["attempt"] != "planted"],
        "planted": next((f"{tree.get('engine_grade')}/{tree['verdict']}" for tree in trees
                         if tree.get("attempt") == "planted"), None),
        "suite_attempts": [f"{attempt['attempt']} {attempt['state']}"
                           + (f" ({', '.join(sorted({fault['kind'] for fault in attempt['faults']}))})"
                              if attempt.get("faults") else "")
                           for attempt in suite.get("attempts", [])],
        "signals": signals(task, folder, suite),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tasks", nargs="+")
    arguments = parser.parse_args()
    chosen = json.loads((HERE / "tasks.json").read_text(encoding="utf-8"))
    for task in arguments.tasks or chosen["tasks"]:
        print(json.dumps({"task": task, "question": chosen["questions"][task],
                          **{name: side(task, out) for name, out in SIDES.items()}}))


if __name__ == "__main__":
    main()
