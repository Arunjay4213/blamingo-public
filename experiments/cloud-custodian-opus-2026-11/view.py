"""Print what a reader needs to check one failed task: the task text, the gold patch, and per attempt the diff, the final message and the end of the hidden test output. Reads only.

usage: python3 view.py <run dir> <pull request number> [label] [--clip N] [--tests]
"""
import json
import sys
from pathlib import Path

RUN = Path(sys.argv[1])
NUMBER = sys.argv[2]
rest = sys.argv[3:]
CLIP = int(rest[rest.index("--clip") + 1]) if "--clip" in rest else 6000
SHOW_TESTS = "--tests" in rest
LABEL = next((x for i, x in enumerate(rest) if not x.startswith("--") and (i == 0 or rest[i - 1] != "--clip")), "opus-working")


def clip(text, n=None):
    n = n or CLIP
    text = text or ""
    return text if len(text) <= n else text[: n // 2] + f"\n... [{len(text) - n} characters left out] ...\n" + text[-n // 2:]


def source_only(patch):
    """The parts of a patch that are not recorded data, which is long and says little."""
    out = []
    for part in patch.split("\ndiff --git ")[0:]:
        head = part.split("\n", 1)[0]
        if "/data/" in head or "cassettes" in head or head.endswith(".json") or head.endswith(".yaml"):
            out.append(head + "\n  [recorded data, left out]")
        else:
            out.append(part)
    return "\ndiff --git ".join(out)


task = json.loads(next((RUN / "tasks").glob(f"*-{NUMBER}.json")).read_text())
attempts = [a for a in task["attempts"] if a.get("label") == LABEL]
print(f"=== {task['id']} base {task['base_commit'][:10]} tests {task['tests_to_run']}")
print("=== changes:", [(c["path"], c["status"], c["kind"]) for c in task["changes"]])
print("=== TASK TEXT\n" + attempts[0]["prompt"].split("Make the change described above")[0])
print("=== GOLD PATCH\n" + clip(source_only(task["gold_patch"])))
if SHOW_TESTS:
    print("=== TEST PATCH\n" + clip(source_only(task["test_patch"])))
for a in attempts:
    s = a["status"]
    print(f"\n=== {a['id']} #{a['number']} {s['state']} {s.get('outcome') or s.get('reason')} turns {(a.get('measures') or {}).get('turns')} cost {a['cost']}")
    if s["state"] != "Graded":
        for c in a.get("shell_calls", []):
            print(f"  call {c['seconds']}s {c['end']} {c['line'][:200]}")
        continue
    if s["outcome"] == "Pass" and "--passed" not in rest:
        continue
    print("--- DIFF\n" + clip(source_only(a.get("diff") or "")))
    print("--- FINAL MESSAGE\n" + clip((a.get("agent_output") or {}).get("result") or "", 2500))
    print("--- HIDDEN TEST COUNTS", a["grade_check"].get("counts"), "gold passed", a["grade_check"].get("gold_passed"))
    print("--- HIDDEN TEST OUTPUT, END\n" + clip(a["grade_check"].get("log_tail") or "", 3500))
