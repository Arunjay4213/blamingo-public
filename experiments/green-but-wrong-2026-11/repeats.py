"""Key-free signals on stored changes: for each Graded attempt of a label that CI would pass, what is known without the
team's tests, and whether the change is right. The attempts are the engine's counted ones, so a grade made before its
task was validated again is left out."""
import collections, json, pathlib, re, sys
from blamingo_engine.states import counted_graded
from blamingo_engine.store import RunPaths, load_tasks
BAD = {"failed", "error"}
out = []
for spec in sys.argv[1:]:
    run, label = spec.split("=")
    for t in load_tasks(RunPaths(pathlib.Path(run))):
        fixed = set((t.get("validation") or {}).get("fixed_tests", {}).get("tests", []))
        rows = []
        for a in counted_graded(t, label):
            n = a["number"]
            if a.get("gate_check", {}).get("state") not in ("Passed", "Failed"):
                continue
            res = a["grade_check"].get("test_results") or {}
            right = a["status"]["outcome"] == "Pass"
            if not res and not right and any(True for _ in [1]):
                has = False
            else:
                has = True
            broke = sum(1 for k, v in res.items() if v in BAD and k not in fixed)
            files = a.get("files")
            diff = a.get("diff")
            paths = []
            if isinstance(files, list):
                paths = [f if isinstance(f, str) else f.get("path", "") for f in files]
            elif isinstance(diff, str):
                paths = re.findall(r"^\+\+\+ b/(.+)$", diff, flags=re.M)
            src = sorted(p for p in paths if not re.search(r"(^|/)tests?/|test_[^/]*\.py$|_test\.py$|conftest\.py$", p) and p.endswith(".py"))
            tests = [p for p in paths if re.search(r"(^|/)tests?/|test_[^/]*\.py$|_test\.py$", p)]
            m = a.get("measures", {})
            rows.append({"repo": pathlib.Path(run).parent.name, "task": t["id"], "n": n, "ci": a["gate_check"]["state"] == "Passed" and broke == 0 and (has or right),
                         "right": right, "touched_test": bool(tests), "src": src, "turns": m.get("turns"), "paths": len(paths),
                         "diff_type": type(diff).__name__, "files_type": type(files).__name__})
        for r in rows:
            others = [o for o in rows if o["n"] != r["n"]]
            r["others"] = len(others)
            r["same_src_as_all_others"] = bool(others) and all(o["src"] == r["src"] for o in others)
        out += rows
print(json.dumps(out))
