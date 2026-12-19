"""Write the one cases file the replay reads: the 30 cases of `tasks.json` from the engine's cases files, each with
only its attempts of the variant `none`, and each pilot case with one more attempt, `planted`, the planted change of
the known-effect check (`plan.md`).

The engine's cases file holds only graded attempts (`engine/README.md`, section cases.json); this script filters them
by variant alone. An attempt of another variant was told a rule, a note or a diagnosis the ticket does not hold, so it
is left out; each attempt kept is copied as the engine wrote it. The planted attempt's `grade` is the engine's grade of
`planted/<task>.full.diff` on the team's hidden tests, as `planted/planted.json` records it, and its `diff` is that
file. Its tree is `<trees>/<task>/attempts/planted`, made by `planted_trees.sh`. With `--without-planted` the pilot
cases get no planted attempt, which `make_trees.sh` uses before the planted changes exist.

`python3 -I make_cases.py --out FILE [--cases FILE ...] [--without-planted]`
"""

import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS = Path.home() / "blamingo-runs"
DEFAULT_CASES = [
    RUNS / "zarr-developers__zarr-python/v1/cases.json",
    RUNS / "conan-io__conan/v1/cases.json",
    RUNS / "getmoto__moto/v1/cases.json",
]
PLANTED = "planted"
KEPT_VARIANT = "none"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cases", type=Path, nargs="+", default=DEFAULT_CASES)
    parser.add_argument("--without-planted", action="store_true")
    arguments = parser.parse_args()

    chosen = json.loads((HERE / "tasks.json").read_text(encoding="utf-8"))
    by_id = {}
    for cases_file in arguments.cases:
        for case in json.loads(cases_file.read_text(encoding="utf-8")):
            by_id[case["task_id"]] = case
    planted = {} if arguments.without_planted else json.loads(
        (HERE / "planted" / "planted.json").read_text(encoding="utf-8"))
    written = []
    for task in chosen["pilot"] + chosen["rest"]:
        case = by_id[task]
        attempts = [attempt for attempt in case["attempts"] if attempt["variant"]["name"] == KEPT_VARIANT]
        if task in chosen["pilot"] and not arguments.without_planted:
            if planted[task]["team_grade"] not in ("Passed", "Failed"):
                raise SystemExit(f"{task}: the team's grade of the planted change is not recorded")
            attempts.append({
                "id": PLANTED, "label": PLANTED, "model": "hand edit",
                "diff": (HERE / "planted" / f"{task}.full.diff").read_text(encoding="utf-8"),
                "grade": planted[task]["team_grade"],
                "grade_detail": (HERE / "planted" / f"{task}.team-grade.txt").read_text(encoding="utf-8").strip(),
            })
        written.append({**case, "attempts": attempts})
    arguments.out.write_text(json.dumps(written, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"out": str(arguments.out), "cases": len(written),
                      "attempts": sum(len(case["attempts"]) for case in written)}))


if __name__ == "__main__":
    main()
