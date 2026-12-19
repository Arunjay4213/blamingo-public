"""Write the one cases file the replay reads: the 30 cases of `tasks.json` from the engine's cases files, each pilot
case with one more graded attempt, `planted`, the planted change of the known-effect check (`plan.md`).

The planted attempt's `grade` is the engine's grade of `planted/<task>.full.diff` on the team's hidden tests, as
`planted/planted.json` records it, and its `diff` is that file. Its tree is `<trees>/<task>/attempts/planted`, made by
`planted_trees.sh`. Every other case is copied unchanged.

`python3 -I make_cases.py --out FILE [--cases FILE ...]`
"""

import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS = Path.home() / "blamingo-runs"
DEFAULT_CASES = [RUNS / "getsentry__sentry-python/v3/cases.json", RUNS / "tox-dev__tox/v1/cases.json"]
PLANTED = "planted"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cases", type=Path, nargs="+", default=DEFAULT_CASES)
    arguments = parser.parse_args()

    chosen = json.loads((HERE / "tasks.json").read_text(encoding="utf-8"))
    planted = json.loads((HERE / "planted" / "planted.json").read_text(encoding="utf-8"))
    by_id = {}
    for cases_file in arguments.cases:
        for case in json.loads(cases_file.read_text(encoding="utf-8")):
            by_id[case["task_id"]] = case
    written = []
    for task in chosen["pilot"] + chosen["rest"]:
        case = by_id[task]
        if task in chosen["pilot"]:
            if planted[task]["team_grade"] not in ("Passed", "Failed"):
                raise SystemExit(f"{task}: the team's grade of the planted change is not recorded")
            case = {**case, "attempts": [*case["attempts"], {
                "id": PLANTED, "label": PLANTED, "model": "hand edit",
                "diff": (HERE / "planted" / f"{task}.full.diff").read_text(encoding="utf-8"),
                "grade": planted[task]["team_grade"],
                "grade_detail": (HERE / "planted" / f"{task}.team-grade.txt").read_text(encoding="utf-8").strip(),
            }]}
        written.append(case)
    arguments.out.write_text(json.dumps(written, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"out": str(arguments.out), "cases": len(written),
                      "attempts": sum(len(case["attempts"]) for case in written)}))


if __name__ == "__main__":
    main()
