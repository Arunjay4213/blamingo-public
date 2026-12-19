"""The engine's `compare` on a list of tasks instead of the whole run. Reads only.

Usage, from engine/: uv run python ../experiments/moto-custodian-2026-11/subgroup_compare.py <run dir> <task numbers, comma separated> <label> <label> [...]
The numbers and the arithmetic are the engine's own (`report.comparison`); this script only narrows the task list.
"""
import sys
from pathlib import Path

from blamingo_engine import report
from blamingo_engine.states import CandidateState
from blamingo_engine.store import RunPaths, load_tasks


def main() -> None:
    run, numbers, labels = Path(sys.argv[1]), set(sys.argv[2].split(",")), sys.argv[3:]
    tasks = [t for t in load_tasks(RunPaths(run)) if t["status"]["state"] == CandidateState.VALIDATED
             and t["id"].rsplit("-", 1)[1] in numbers]
    missing = numbers - {t["id"].rsplit("-", 1)[1] for t in tasks}
    if missing:
        sys.exit(f"not Validated tasks of this run: {sorted(missing)}")
    print(report.render_comparison(report.comparison(tasks, labels)))


if __name__ == "__main__":
    main()
