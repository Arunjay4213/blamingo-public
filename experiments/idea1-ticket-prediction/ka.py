"""Builds the known-answer units: each chosen development task's prompt as it was, and with the deletions of
ka_edits.json applied. A deletion runs from its `from` text, which must occur once, to the end of the first `to` text
after it, or to its start with `keep_to`.

Usage: ka.py <dev units.jsonl> <out units.jsonl> [--show]
"""

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent


def edited(prompt: str, deletions: list[dict]) -> str:
    for d in deletions:
        assert prompt.count(d["from"]) == 1, d["from"]
        start = prompt.index(d["from"])
        to = prompt.index(d["to"], start)
        end = to if d.get("keep_to") else to + len(d["to"])
        prompt = prompt[:start] + prompt[end:]
    return prompt


def main() -> None:
    units = {json.loads(line)["task_id"]: json.loads(line) for line in pathlib.Path(sys.argv[1]).read_text().splitlines()}
    edits = json.loads((HERE / "ka_edits.json").read_text())
    with pathlib.Path(sys.argv[2]).open("w") as f:
        for e in edits:
            unit = units[e["task"]]
            text = edited(unit["prompt"], e["deletions"])
            for kind, prompt in (("unedited", unit["prompt"]), ("edited", text)):
                f.write(json.dumps({**unit, "unit_id": f"{unit['unit_id']}#{kind}", "ka": kind, "prompt": prompt}) + "\n")
            if "--show" in sys.argv:
                print(f"######## {e['task']}: removed {len(unit['prompt']) - len(text)} characters")
                print(text.split("Make the change described above")[0].replace("\r", "")[:2500])


if __name__ == "__main__":
    main()
