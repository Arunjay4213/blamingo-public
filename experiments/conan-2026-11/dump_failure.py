"""Print what diagnosis needs for one task's failed attempts under one label: prompt, agent diff, test calls, the agent's
last message, the grade output, and the hidden tests' added lines. Working set only.

Usage: python3 -I dump_failure.py <run dir> <task id> <label>
"""
import json
import sys
from pathlib import Path


def clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n] + f"\n... [{len(text) - n} more characters]"


def main() -> None:
    run, task_id, label = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    split = json.loads((run / "run.json").read_text())["split"]
    if task_id not in split["working"]:
        sys.exit(f"{task_id} is not in the working set")
    task = json.loads((run / "tasks" / f"{task_id}.json").read_text())
    print(f"# {task_id}: {task['prompt']['title']}")
    print(clip(task["prompt"]["body"], 900))
    print("\n## changed source files:", [c["path"] for c in task["changes"] if c["kind"] == "source"])
    print("## tests_to_run:", task["tests_to_run"])
    for a in task["attempts"]:
        if a["label"] != label or a["status"]["state"] != "Graded" or a["status"].get("outcome") != "Fail":
            continue
        m = a.get("measures") or {}
        print(f"\n## {a['id']} #{a['number']}: turns {m.get('turns')}, subtype {m.get('subtype')}, "
              f"cost {a['cost']}, wall {a.get('wall_seconds')}s")
        result = (a.get("agent_output") or {}).get("result") or ""
        print("### agent's last message\n" + clip(str(result), 700))
        print("### test calls")
        for c in a.get("test_calls") or []:
            print("-", c.get("args"), c.get("end"), "\n ", str(c.get("output_tail", ""))[-500:])
        diff = (run / a["files"]["diff"]).read_text() if a.get("files", {}).get("diff") else ""
        print("### agent diff\n" + clip(diff, 2500))
        g = a.get("grade_check") or {}
        print("### grade", g.get("outcome"), g.get("counts"), "\n" + clip(str(g.get("log_tail", ""))[-1500:], 1500))
    print("\n## hidden test added lines")
    added = [l for l in task["test_patch"].splitlines() if l.startswith("+") or l.startswith("diff --git")]
    print(clip("\n".join(added), 2000))
    print("\n## gold patch")
    print(clip(task["gold_patch"], 2000))


if __name__ == "__main__":
    main()
