"""Pilot condition 2 of AGENTS.md section 3: some pilot attempts written out whole for a reader who did not write the
setup. The attempts are drawn at random with a seed from the Graded attempts of the two labels, half from each.
Each file holds the task as the agent saw it, the instruction file it loaded, every shell call, its final message,
its diff, and the grade and gate with their output.
Usage: python3 -I pilot_dump.py <run dir> <out folder> <per label> <label> <label>"""

import json
import random
import sys
from pathlib import Path

SEED = 20261118
CALL_TAIL = 400


def main() -> None:
    run, out, per_label, labels = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]
    out.mkdir(parents=True, exist_ok=True)
    tasks = {p.stem: json.loads(p.read_text()) for p in sorted((run / "tasks").glob("*.json"))}
    for label in labels:
        graded = sorted((t["id"], a["id"]) for t in tasks.values() for a in t.get("attempts", [])
                        if a.get("label") == label and a["status"]["state"] == "Graded")
        for task_id, attempt_id in random.Random(f"{SEED}-{label}").sample(graded, per_label):
            task = tasks[task_id]
            a = next(x for x in task["attempts"] if x["id"] == attempt_id)
            lines = [f"# {task_id} {label} {attempt_id}", "",
                     f"variant: {a.get('variant')}", f"model {a.get('model')}, effort {a.get('effort')}, "
                     f"image {a.get('image')}", f"cost {a.get('cost')}, turns {a.get('measures', {}).get('turns')}",
                     f"instruction files loaded: {a.get('instruction_files')}", "",
                     "## The task as the agent saw it", a.get("prompt", ""), "",
                     f"## Shell calls ({len(a.get('shell_calls', []))})"]
            for i, call in enumerate(a.get("shell_calls", []), 1):
                lines += [f"--- call {i}: {call.get('end')} {call.get('seconds')}s", call.get("line", ""),
                          "--- output, end:", call.get("output_tail", "")[-CALL_TAIL:]]
            lines += ["", "## Final message", a.get("agent_output", {}).get("result", ""), "",
                      "## Diff", a.get("diff", ""), "",
                      "## Hidden tests", f"{a['status']}",
                      json.dumps({k: v for k, v in a.get("grade_check", {}).items() if k != "test_results"},
                                 indent=1, default=str)[:3000], "",
                      "## Merge gate", f"state {a.get('gate_check', {}).get('state')}"]
            for check in a.get("gate_check", {}).get("checks", []):
                lines += [f"- {check['name']}: {check['outcome']}", check.get("output_tail", "")[-600:]]
            path = out / f"{task_id.rsplit('-', 1)[1]}-{label}-{attempt_id}.txt"
            path.write_text("\n".join(str(x) for x in lines) + "\n")
            print(path)


if __name__ == "__main__":
    main()
