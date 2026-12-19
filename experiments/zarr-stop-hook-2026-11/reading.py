"""Pilot condition 2 of AGENTS.md section 3 for issue #192: two pilot attempts of the hook arm written out whole for a
reader who did not build the setup. Drawn with a seed from the Graded attempts the hook sent back at least once, so the
reader sees a sending back; from every Graded attempt of the label when fewer than two were sent back.
Each file holds the task as the agent saw it, every shell call and every firing of the hook in time order, the final
message, the diff, the hidden tests and the gate, and the path of the full transcript.
Usage: python3 -I reading.py <run dir> <out folder> <label>"""

import json
import random
import sys
from pathlib import Path

SEED = "20261118-issue-192-reading"
PER_LABEL = 2
CALL_TAIL = 600


def main() -> None:
    run, out, label = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    out.mkdir(parents=True, exist_ok=True)
    tasks = {p.stem: json.loads(p.read_text()) for p in sorted((run / "tasks").glob("*.json"))}
    graded = sorted((t["id"], a["id"], a.get("stop_check_summary", {}).get("sent_back", 0)) for t in tasks.values()
                    for a in t.get("attempts", []) if a.get("label") == label and a["status"]["state"] == "Graded")
    sent = [g for g in graded if g[2] > 0]
    pool = sent if len(sent) >= PER_LABEL else graded
    print(f"{label}: {len(graded)} Graded, {len(sent)} sent back at least once; drawing from "
          f"{'those sent back' if pool is sent else 'every Graded attempt'}")
    for task_id, attempt_id, _ in random.Random(SEED).sample(pool, PER_LABEL):
        task = tasks[task_id]
        a = next(x for x in task["attempts"] if x["id"] == attempt_id)
        events = [(c.get("at", ""), "call", c) for c in a.get("shell_calls", [])]
        events += [(f.get("at", ""), "hook", f) for f in a.get("stop_checks", [])]
        lines = [f"# {task_id} {label} {attempt_id}", "",
                 f"variant {a.get('variant')}; stop check {a.get('stop_check')}; summary {a.get('stop_check_summary')}",
                 f"model {a.get('model')}, effort {a.get('effort')}, image {a.get('image')}",
                 f"cost {a.get('cost')}, turns {a.get('measures', {}).get('turns')}, finish {a.get('finish')}, "
                 f"limits {a.get('limits')}",
                 f"instruction files loaded: {a.get('instruction_files')}",
                 f"full transcript: {run / a['files']['transcript']}", "",
                 "## The task as the agent saw it", a.get("prompt", ""), "",
                 f"## Shell calls and hook firings, in time order ({len(a.get('shell_calls', []))} calls, "
                 f"{len(a.get('stop_checks', []))} firings)"]
        for at, kind, e in sorted(events, key=lambda x: x[0]):
            if kind == "call":
                lines += [f"--- call at {at}: {e.get('end')} {e.get('seconds')}s", e.get("line", ""),
                          "--- output, end:", e.get("output_tail", "")[-CALL_TAIL:]]
            else:
                checks = e.get("gate", {}).get("checks", [])
                lines += [f"=== HOOK FIRING {e['number']} at {at}: {e['decision']} ({e.get('seconds')} s); stop_hook_active "
                          f"{e.get('stop_hook_active')}; checks " + ", ".join(f"{c['name']} {c['outcome']}" for c in checks),
                          "what the agent was told:" if e.get("reason") else "(nothing sent to the agent)",
                          e.get("reason", "")]
        lines += ["", "## Final message", a.get("agent_output", {}).get("result", ""), "",
                  "## Diff", a.get("diff", ""), "",
                  "## Hidden tests", f"{a['status']}",
                  json.dumps({k: v for k, v in a.get("grade_check", {}).items() if k != "test_results"},
                             indent=1, default=str)[:3000], "",
                  "## Merge gate after the session", f"state {a.get('gate_check', {}).get('state')}"]
        for check in a.get("gate_check", {}).get("checks", []):
            lines += [f"- {check['name']}: {check['outcome']}", check.get("output_tail", "")[-600:]]
        path = out / f"{task_id.rsplit('-', 1)[1]}-{label}-{attempt_id}.txt"
        path.write_text("\n".join(str(x) for x in lines) + "\n")
        print(path)


if __name__ == "__main__":
    main()
