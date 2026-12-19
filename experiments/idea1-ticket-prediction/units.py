"""Writes the units the predictor reads: one task and one distinct prompt text, with the attempts that saw it.

Reads the stored runs and writes no outcome: a unit holds the ids of its attempts, and only score.py looks up how they
ended. Usage: units.py <out dir> [--v2]
"""

import hashlib
import json
import pathlib
import re
import sys

RUNS = pathlib.Path.home() / "blamingo-runs"
MODEL = "claude-opus-5-5"

ROLES = {
    "dev": [("cloud-custodian__cloud-custodian", ["opus-working"])],
    "eval": [("zarr-developers__zarr-python", ["opus-working", "note-none", "note-none-2", "planted-none"]),
             ("Arunjay4213__MadHacks", ["planted-none", "planted-none-2"])],
}


def collapsed(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


TOOL_LINES = "Make the change described above in this repository, then stop."
CHANGE_NUMBER = re.compile(r"^This change is pull request #\d+\.$", re.MULTILINE)


def statement_key(text: str) -> str:
    """Version 2 (issue #165): two texts are one unit when they differ only in the fixed tool lines and the change
    number line, which were added to the engine between pilot rounds."""
    return collapsed(CHANGE_NUMBER.sub("", text.split(TOOL_LINES)[0]))


def units_of(repo: str, labels: list[str], v2: bool = False) -> list[dict]:
    run = RUNS / repo / "v1"
    units: dict = {}
    for path in sorted((run / "tasks").glob("*.json")):
        task = json.loads(path.read_text())
        if task["status"]["state"] != "Validated":
            continue
        for attempt in task.get("attempts", []):
            if (attempt["model"] != MODEL or attempt["label"] not in labels or attempt["variant"]["name"] != "none"
                    or attempt["status"]["state"] != "Graded"):
                continue
            text = statement_key(attempt["prompt"]) if v2 else collapsed(attempt["prompt"])
            key = (task["id"], hashlib.sha256(text.encode()).hexdigest())
            unit = units.setdefault(key, {
                "unit_id": f"{task['id']}@{key[1][:8]}", "repo": repo, "task_id": task["id"],
                "base_commit": task["base_commit"], "attempts": [], "labels": []})
            if v2 or "prompt" not in unit:
                # Version 2 reads the text of the unit's latest attempt.
                unit["prompt"] = attempt["prompt"]
                unit["prompt_sha256"] = hashlib.sha256(attempt["prompt"].encode()).hexdigest()
            unit["attempts"].append(attempt["id"])
            if attempt["label"] not in unit["labels"]:
                unit["labels"].append(attempt["label"])
    return list(units.values())


def main() -> None:
    out = pathlib.Path(sys.argv[1])
    v2 = "--v2" in sys.argv
    out.mkdir(parents=True, exist_ok=True)
    for role, sources in ROLES.items():
        units = [u for repo, labels in sources for u in units_of(repo, labels, v2)]
        with (out / f"{role}.jsonl").open("w") as f:
            for unit in units:
                f.write(json.dumps(unit) + "\n")
        tasks = {u["task_id"] for u in units}
        print(f"{role}: {len(units)} units, {len(tasks)} tasks, {sum(len(u['attempts']) for u in units)} attempts")


if __name__ == "__main__":
    main()
