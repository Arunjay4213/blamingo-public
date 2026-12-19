"""Draw the second replay's 30 tasks and its pilot of 3, with the seeds recorded in `plan.md`, and write `tasks.json`.

The pool is every case of the engine's cases files that is Validated, whose human text was fetched, that has an `Issue`
item (so the ticket is the issue's text, as in the first replay), and that has at least one graded attempt with the
variant `none` (an attempt that was told the ticket in the repo as the team had it, with no rule, note or diagnosis
added; `make_cases.py` keeps only those). The 30 are `random.Random(TASK_SEED).sample` of the pool's sorted ids, and
the pilot is the first 3 picks of `random.Random(PILOT_SEED).sample` of the 30's sorted ids that are not in
OUT_OF_THE_CHECK, the tasks the decision on #458 of 2026-12-08 took out of the known-effect check, each with its reason.
A pick that fails the screen of `pilot-3.md` would be added there too.
`rest` is the other 27, sorted. `rest_order` is the same 27 in the order of that one seeded sample, the order the pilot
was taken from, and `rest_count` is how many of them the rest runs, the first ones of `rest_order` (option B of
2026-12-08, `plan.md`, The rest). No model is called.

`python3 -I draw_tasks.py [--cases FILE ...] [--out FILE]`; it prints the pool and the draw by repo.
"""

import argparse
import json
import random
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS = Path.home() / "blamingo-runs"
DEFAULT_CASES = [
    RUNS / "zarr-developers__zarr-python/v1/cases.json",
    RUNS / "conan-io__conan/v1/cases.json",
    RUNS / "getmoto__moto/v1/cases.json",
]
TASK_SEED = 20261207
PILOT_SEED = 458
TASKS = 30
PILOT = 3
REST_COUNT = 22
OUT_OF_THE_CHECK = {
    "getmoto__moto-10070": "its merged change does not do the issue's own case, so no planted change can work there "
                           "(reading-pilot-2.md)",
}


def kept_attempts(case: dict) -> list[dict]:
    return [attempt for attempt in case["attempts"] if attempt["variant"]["name"] == "none"]


def in_pool(case: dict) -> bool:
    return (case["status"]["state"] == "Validated"
            and case["human_text"]["state"] == "Fetched"
            and any(item["kind"] == "Issue" for item in case["human_text"]["items"])
            and bool(kept_attempts(case)))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, nargs="+", default=DEFAULT_CASES)
    parser.add_argument("--out", type=Path, default=HERE / "tasks.json")
    arguments = parser.parse_args()

    by_id = {}
    for cases_file in arguments.cases:
        for case in json.loads(cases_file.read_text(encoding="utf-8")):
            by_id[case["task_id"]] = case
    pool = sorted(task for task, case in by_id.items() if in_pool(case))
    drawn = sorted(random.Random(TASK_SEED).sample(pool, TASKS))
    picks = random.Random(PILOT_SEED).sample(drawn, len(drawn))
    pilot = sorted([task for task in picks if task not in OUT_OF_THE_CHECK][:PILOT])
    rest = [task for task in drawn if task not in pilot]
    rest_order = [task for task in picks if task not in pilot]
    arguments.out.write_text(json.dumps({
        "task_seed": TASK_SEED, "pilot_seed": PILOT_SEED, "pool": len(pool), "pilot": pilot, "rest": rest,
        "rest_order": rest_order, "rest_count": REST_COUNT,
    }, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "pool": len(pool),
        "pool_by_repo": Counter(by_id[task]["repo"] for task in pool),
        "drawn_by_repo": Counter(by_id[task]["repo"] for task in drawn),
        "attempts_kept_by_repo": Counter({repo: sum(len(kept_attempts(by_id[task])) for task in drawn
                                                    if by_id[task]["repo"] == repo)
                                          for repo in {by_id[task]["repo"] for task in drawn}}),
        "pilot": pilot,
        "rest_run": rest_order[:REST_COUNT],
        "rest_left_out": rest_order[REST_COUNT:],
    }))


if __name__ == "__main__":
    main()
