"""The pilot's setup and cost checks of #267 (PLAN.md section 6, conditions P2 and P4), and the attempts its fresh reader
reads, from the task files only. Starts nothing and writes nothing.

Each arm is `label=model=variant`, or `label=model=variant=<patch file>` for an arm whose variant's sha256 must be that
file's. Exit 0 when every P2 check holds, 1 otherwise.
Usage: python3 -I pilot_check.py <run dir> <tasks file> <tasks> <rounds> <gate definition> <main attempts per arm>
                                 <arm> <arm> <arm>"""

import hashlib
import json
import sys
from pathlib import Path

SEED = "267"
run, tasks_file = Path(sys.argv[1]), Path(sys.argv[2])
n_tasks, rounds, gate_definition, main_attempts = int(sys.argv[3]), int(sys.argv[4]), sys.argv[5], int(sys.argv[6])
tasks = [line.strip() for line in tasks_file.read_text().splitlines() if line.strip() and not line.startswith("#")][:n_tasks]
arms = []
for text in sys.argv[7:]:
    label, model, variant, *patch = text.split("=")
    arms.append({"label": label, "model": model, "variant": variant,
                 "sha256": hashlib.sha256(Path(patch[0]).read_bytes()).hexdigest() if patch else None})

problems, told, cells = [], {}, []
for task_id in tasks:
    task = json.loads((run / "tasks" / f"{task_id}.json").read_text())
    for arm in arms:
        latest = {a["number"]: a for a in task["attempts"] if a["label"] == arm["label"]}
        for number in range(1, rounds + 1):
            where = f"{task_id} {arm['label']}#{number}"
            a = latest.get(number)
            if a is None or a["status"]["state"] != "Graded":
                problems.append(f"{where}: {'no attempt' if a is None else a['status']['state']}")
                continue
            cells.append((task_id, arm["label"], number, a))
            if a.get("model") != arm["model"] or set(a.get("reported_models") or []) != {arm["model"]}:
                problems.append(f"{where}: model {a.get('model')}, reported {a.get('reported_models')}")
            variant = a.get("variant") or {"name": "none"}
            if variant.get("name") != arm["variant"] or (arm["sha256"] and variant.get("sha256") != arm["sha256"]):
                problems.append(f"{where}: variant {variant}")
            loaded = [f["path"] for f in a.get("instruction_files") or [] if isinstance(f, dict)]
            if "AGENTS.md" not in loaded and arm["variant"] != "none":
                problems.append(f"{where}: the variant's AGENTS.md was not loaded ({loaded})")
            gate, record = a.get("gate_check") or {}, task.get("gate") or {}
            # `gate.state_of` in the engine: graded under a record of the same definition made again since is no result.
            remade = ("at" in record and "at" in gate and gate.get("definition_sha256") == record.get("definition_sha256")
                      and gate["at"] < record["at"])
            if gate.get("definition_sha256") != gate_definition or gate.get("state") not in ("Passed", "Failed") or remade:
                problems.append(f"{where}: gate {gate.get('definition_sha256')} {'RecordRemade' if remade else gate.get('state')}")
            own = (a.get("own_tests") or {}).get("state", "NotRecorded")
            if own not in ("NoOwnTests", "Passed", "Failed"):
                problems.append(f"{where}: own tests {own}")
            if (a.get("cost") or {}).get("kind") != "Measured":
                problems.append(f"{where}: cost {a.get('cost')}")
            told.setdefault(task_id, set()).add(a.get("statement_sha256"))

for task_id, shas in told.items():
    if len(shas) != 1:
        problems.append(f"{task_id}: the arms were told {len(shas)} statements")

print(f"pilot of {run}: {len(tasks)} tasks x {rounds} rounds x {len(arms)} arms, {len(cells)} Graded cells")
print("P2 (setup):", "Holds" if not problems else "Fails")
for p in problems:
    print("  ", p)

print("P4 (cost, time and limits), per arm on its Graded pilot attempts:")
projected = 0.0
for arm in arms:
    mine = [a for _, label, _, a in cells if label == arm["label"]]
    costs = [a["cost"]["usd"] for a in mine if (a.get("cost") or {}).get("kind") == "Measured"]
    mean = sum(costs) / len(costs) if costs else float("nan")
    walls = sorted(a.get("wall_seconds") or 0 for a in mine)
    at_limit = sum(a.get("finish") == "TimedOut" or (a.get("measures") or {}).get("subtype") != "success" for a in mine)
    projected += mean * main_attempts
    print(f"  {arm['label']}: mean ${mean:.4f} on {len(costs)} measured, largest ${max(costs, default=0):.4f}, "
          f"wall median {walls[len(walls) // 2] if walls else 0:.0f} s, largest {walls[-1] if walls else 0:.0f} s, "
          f"ended at a time, turn or dollar limit {at_limit}")
print(f"  projected main run at these means: ${projected:.2f} for {main_attempts} attempts per arm")

print(f"fresh reader's attempts (lowest sha256 of '{SEED}:<task>/<label>#<n>', one per arm, then one more of the "
      f"second arm):")
ranked = sorted(cells, key=lambda c: hashlib.sha256(f"{SEED}:{c[0]}/{c[1]}#{c[2]}".encode()).hexdigest())
picks = [next(c for c in ranked if c[1] == arm["label"]) for arm in arms]
picks.append(next(c for c in ranked if c[1] == arms[1]["label"] and c not in picks))
for task_id, label, number, a in picks:
    print(f"  {task_id} {label}#{number} ({a['id']}): outcome {a['status'].get('outcome')}, gate "
          f"{(a.get('gate_check') or {}).get('state')}, own tests {(a.get('own_tests') or {}).get('state', 'NotRecorded')}, "
          f"files {a['files']['diff']}")
sys.exit(0 if not problems else 1)
