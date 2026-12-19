"""told_missing.py <run dir> <label>...: per label, the Graded attempts with a gate result, those that passed it, those
that failed it, and those `prove --set-aside ToolToldMissing` sets aside (`gate.met_trap`): the agent's shell said a
tool of a check that applies to the task is missing and never ran it, whatever the gate then said (issue #256).
Reads task files only."""
import pathlib
import sys

from blamingo_engine import gate
from blamingo_engine.report import label_of
from blamingo_engine.store import RunPaths, load_tasks

paths = RunPaths(pathlib.Path(sys.argv[1]))
for label in sys.argv[2:]:
    attempts = [(t, a) for t in load_tasks(paths) for a in t.get("attempts", [])
                if label_of(a) == label and a["status"]["state"] == "Graded" and "gate_check" in a]
    passed = sum(1 for _, a in attempts if a["gate_check"]["state"] == "Passed")
    failed = sum(1 for _, a in attempts if a["gate_check"]["state"] == "Failed")
    aside = [(t, a) for t, a in attempts if gate.met_trap(t, a)]
    kept_passed = sum(1 for t, a in attempts if a["gate_check"]["state"] == "Passed" and not gate.met_trap(t, a))
    print(f"{label}: {len(attempts)} with a gate result, Passed {passed}, Failed {failed}; set aside {len(aside)} "
          f"({sum(1 for _, a in aside if a['gate_check']['state'] == 'Passed')} of them Passed); after setting aside, "
          f"Passed {kept_passed} of {len(attempts) - len(aside)}")
    for t, a in aside:
        failed_checks = [c["name"] for c in a["gate_check"]["checks"] if c["outcome"] != "Passed"]
        print(f"  {t['pr']['number']} #{a.get('number')}: gate {a['gate_check']['state']}"
              f"{' on ' + '/'.join(failed_checks) if failed_checks else ''}; told missing {'/'.join(sorted(gate.met_trap(t, a)))}")
