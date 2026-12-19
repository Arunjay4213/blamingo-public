"""Mechanical fairness rule for conan tasks, fixed before any held-out result was seen.

A task is Unfair when its hidden tests use a name or a message that the gold patch introduces and the prompt does not give:
- a name: an identifier of 4 or more characters on an added line of the test patch, outside a `#` comment, that is also on an added line of the
  gold patch, occurs nowhere in the base commit's `conan/` and `conans/` source as a whole word, and is not in the
  prompt title or body;
- a message: a string literal of 10 or more characters on an added line of the test patch that occurs verbatim on an
  added line of the gold patch, occurs nowhere in the base source, and is not in the prompt.
Everything else is Fair. Only the task files and the base tree are read; no attempt result is used.

Usage: python3 -I fairness.py <run dir> <mirror.git> [--detail-for working]
Prints one JSON object per task: id, set, fair, and (only for the set named by --detail-for) the names and messages found.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{3,}")
LITERAL = re.compile(r"""(?:"([^"\\\n]{10,})"|'([^'\\\n]{10,})')""")


def added_lines(patch: str) -> list[str]:
    return [l[1:] for l in patch.splitlines() if l.startswith("+") and not l.startswith("+++")]


def without_comment(line: str) -> str:
    """The line up to a `#` comment; a `#` inside quotes (an even count of quotes before it is outside) is kept."""
    for i, ch in enumerate(line):
        if ch == "#" and line[:i].count('"') % 2 == 0 and line[:i].count("'") % 2 == 0:
            return line[:i]
    return line


def in_base(mirror: str, commit: str, text: str, word: bool) -> bool:
    args = ["git", "--git-dir", mirror, "grep", "-q", "-F"] + (["-w"] if word else []) + ["-e", text, commit, "--", "conan", "conans"]
    return subprocess.run(args, capture_output=True).returncode == 0


def check(task: dict, mirror: str) -> dict:
    tests = [without_comment(l) for l in added_lines(task["test_patch"])]
    gold = added_lines(task["gold_patch"])
    gold_text = "\n".join(gold)
    gold_idents = set(IDENT.findall(gold_text))
    prompt = f"{task['prompt']['title']}\n{task['prompt']['body']}"
    names = sorted({t for line in tests for t in IDENT.findall(line)
                    if t in gold_idents and t not in prompt and not in_base(mirror, task["base_commit"], t, True)})
    messages = sorted({m for line in tests for pair in LITERAL.findall(line) for m in pair
                       if m and m in gold_text and m not in prompt and not in_base(mirror, task["base_commit"], m, False)})
    return {"names": names, "messages": messages}


def main() -> None:
    run, mirror = Path(sys.argv[1]), sys.argv[2]
    detail_for = sys.argv[sys.argv.index("--detail-for") + 1] if "--detail-for" in sys.argv else None
    split = json.loads((run / "run.json").read_text())["split"]
    for set_name, ids in (("working", split["working"]), ("heldout", split["held_out"])):
        for task_id in ids:
            found = check(json.loads((run / "tasks" / f"{task_id}.json").read_text()), mirror)
            row = {"id": task_id, "set": set_name, "fair": not found["names"] and not found["messages"]}
            if set_name == detail_for:
                row.update(found)
            print(json.dumps(row))


if __name__ == "__main__":
    main()
