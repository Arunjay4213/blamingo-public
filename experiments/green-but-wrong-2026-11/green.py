"""green.py RUN_DIR LABEL: per Graded attempt of LABEL with a gate result, whether CI would pass it (the gate's
checks pass and no test outside the task's fixed tests fails) and whether it is right (the hidden tests pass).
The attempts are the engine's counted ones, so a grade made before its task was validated again is left out."""
import collections, json, pathlib, sys
from blamingo_engine.result import main_area
from blamingo_engine.states import counted_graded
from blamingo_engine.store import RunPaths, load_tasks

run, label = pathlib.Path(sys.argv[1]), sys.argv[2]
BAD = {"failed", "error"}
rows = []
for t in load_tasks(RunPaths(run)):
    fixed = set((t.get("validation") or {}).get("fixed_tests", {}).get("tests", []))
    for a in counted_graded(t, label):
        n = a["number"]
        g = a.get('gate_check', {}).get('state')
        if g not in ('Passed', 'Failed'):
            continue
        results = a["grade_check"].get("test_results") or {}
        broke = sorted(k for k, v in results.items() if v in BAD and k not in fixed)
        missed = sorted(k for k in fixed if results.get(k) != "passed")
        rows.append({"task": t["id"], "attempt": n, "area": main_area(t), "checks": g == "Passed", "right": a["status"]["outcome"] == "Pass",
                     "broke_existing": len(broke), "missed_fixed": len(missed), "has_results": bool(results)})
# A wrong change with no per-test results cannot be placed: its tests did not run to an end, so whether a test that
# passed before fails is not known. Where the run stored results at all, such a change is left out and named.
left_out = []
if any(r["has_results"] for r in rows):
    left_out = [{"task": r["task"], "attempt": r["attempt"], "reason": "NoTestResults"} for r in rows if not r["has_results"] and not r["right"]]
    rows = [r for r in rows if r["has_results"] or r["right"]]
c = collections.Counter()
for r in rows:
    ci = r["checks"] and r["broke_existing"] == 0
    c["attempts"] += 1
    c["checks_pass"] += r["checks"]
    c["right"] += r["right"]
    c["ci_pass"] += ci
    c["ci_pass_right"] += ci and r["right"]
    c["ci_pass_wrong"] += ci and not r["right"]
    c["checks_pass_wrong"] += r["checks"] and not r["right"]
    c["no_results"] += not r["has_results"]
tasks = collections.defaultdict(list)
for r in rows:
    tasks[r["task"]].append(r)
c["tasks"] = len(tasks)
c["tasks_ci_pass_every_attempt"] = sum(all(r["checks"] and r["broke_existing"] == 0 for r in rs) for rs in tasks.values())
c["tasks_right_every_attempt"] = sum(all(r["right"] for r in rs) for rs in tasks.values())
c["tasks_with_a_ci_pass_wrong_attempt"] = sum(any(r["checks"] and r["broke_existing"] == 0 and not r["right"] for r in rs) for rs in tasks.values())
print(json.dumps({"run": str(run), "label": label, "counts": dict(c), "left_out": left_out, "rows": rows}))
