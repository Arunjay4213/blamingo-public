"""pilot_aside.py <run dir> <baseline> <fix> <rounds> <tasks file>: #190's pilot on the Gate, as judged and with the
attempts `prove --set-aside ToolToldMissing` sets aside, by the engine's `comparison`. Reads task files only."""
import pathlib
import sys

from blamingo_engine.prove import set_aside_attempts, subgroup_ids
from blamingo_engine.report import comparison
from blamingo_engine.states import JudgedOutcome, SetAside
from blamingo_engine.store import RunPaths, load_tasks

paths = RunPaths(pathlib.Path(sys.argv[1]))
base, fix, rounds = sys.argv[2], sys.argv[3], int(sys.argv[4])
ids = set(subgroup_ids(pathlib.Path(sys.argv[5])))
tasks = [t for t in load_tasks(paths) if t["id"] in ids]
for name, judged in (("as judged", tasks), ("set aside", set_aside_attempts(tasks, [base, fix], SetAside.TOOL_TOLD_MISSING)[0])):
    c = comparison(judged, [base, fix], rounds, outcome=JudgedOutcome.GATE)
    against = c["against_first_arm"][fix]
    print(f"{name}: {base} {c['per_arm'][base]['matched']['attempts_passed']}/{c['matched_cells']}, "
          f"{fix} {c['per_arm'][fix]['matched']['attempts_passed']}/{c['matched_cells']}, of {c['cells']} cells; "
          f"gap {against['attempts_passed_gap']:+d}, permutation p {against['permutation_test_p']:.6f}")
