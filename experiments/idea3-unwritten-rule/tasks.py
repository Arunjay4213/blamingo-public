"""The Validated zarr-python tasks of a run, by set, with what decides which ones idea 3 uses. Reads no attempt.

Usage: python tasks.py <run dir> [--json FILE]

Per task: set, base commit, whether the statement names the release-note rule in the author's own words
(the mechanical rule of issue #105), whether the human change passes the gate's release-note check (the check is
dropped for a task where it does not), whether the pull request body names Claude (issue #160, item 2), and the
files of the removal list the human change edits. Then the tasks used per set and the pilot tasks drawn at random.
"""

import json
import random
import re
import sys
from pathlib import Path

RULE_WORDS = re.compile(r"changes/|release note|changelog|news fragment|towncrier", re.IGNORECASE)
# Any mention counts: "Generated with [Claude Code]", "Assisted-by: ClaudeCode:...", "claude wrote this", and the like.
CLAUDE_WORDS = re.compile(r"claude", re.IGNORECASE)
# 4218: Grade ran out of memory on both attempts of issue #130, so its attempts cannot be graded.
LEFT_OUT = {"working": {4218}}
PILOT_SEED = 20261117
PILOT_SIZE = 5
REMOVED = {line.strip() for line in (Path(__file__).parents[2] / "engine/variants/zarr-unwritten.remove").read_text().splitlines()
           if line.strip() and not line.startswith("#")}


def number(task_id: str) -> int:
    return int(task_id.rsplit("-", 1)[1])


def rows(run_dir: Path) -> list[dict]:
    run = json.loads((run_dir / "run.json").read_text())
    sets = {i: "working" for i in run["split"]["working"]} | {i: "heldout" for i in run["split"]["held_out"]}
    out = []
    for path in sorted((run_dir / "tasks").glob("*.json"), key=lambda p: number(p.stem)):
        task = json.loads(path.read_text())
        if task["status"]["state"] != "Validated":
            continue
        checks = {c["name"]: c for c in (task.get("gate") or {}).get("checks", [])}
        note = checks.get("release-note")
        r = {
            "id": task["id"], "number": number(task["id"]), "set": sets.get(task["id"], "none"),
            "base_commit": task["base_commit"],
            "statement_names_rule": bool(RULE_WORDS.search(task["statement"]["text"])),
            "release_note_check_applies": None if note is None else note["applies"],
            "claude_named": bool(CLAUDE_WORDS.search(task["pr"].get("body") or "")),
            "human_changes_removed_files": sorted({c["path"] for c in task["changes"]} & REMOVED),
        }
        r["used"] = (not r["statement_names_rule"] and bool(r["release_note_check_applies"])
                     and r["number"] not in LEFT_OUT.get(r["set"], set()))
        out.append(r)
    return out


def pilot(found: list[dict]) -> list[str]:
    working = sorted(r["id"] for r in found if r["set"] == "working" and r["used"])
    return sorted(random.Random(PILOT_SEED).sample(working, PILOT_SIZE), key=number)


def main() -> None:
    found = rows(Path(sys.argv[1]))
    for r in found:
        print(f"{r['number']}  {r['set']:<8} {r['base_commit'][:10]}  used={r['used']!s:<5} "
              f"names-rule={r['statement_names_rule']!s:<5} note-check-applies={r['release_note_check_applies']!s:<5} "
              f"claude-named={r['claude_named']!s:<5} human-changes-removed={','.join(r['human_changes_removed_files']) or '-'}")
    for s in ("working", "heldout"):
        of = [r for r in found if r["set"] == s]
        used = [r for r in of if r["used"]]
        print(f"{s}: {len(of)} Validated, {len(used)} used, of which {sum(r['claude_named'] for r in used)} name Claude: "
              + ",".join(r["id"] for r in used))
    print(f"pilot (seed {PILOT_SEED}, {PILOT_SIZE} of the working tasks used): " + ",".join(pilot(found)))
    print(f"distinct base commits: {len({r['base_commit'] for r in found})}; "
          f"Validated tasks that name Claude: {sum(r['claude_named'] for r in found)} of {len(found)}")
    if "--json" in sys.argv:
        Path(sys.argv[sys.argv.index("--json") + 1]).write_text(json.dumps(found, indent=2) + "\n")


if __name__ == "__main__":
    main()
