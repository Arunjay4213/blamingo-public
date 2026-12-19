"""The plan of issue #190, from stored data only: the known-effect pilot's size and the proof's rounds, on the Gate.

Reads the working set's Graded attempts of the stored opus label and the gate records of the held-out tasks (the
human change only), and no held-out attempt. Uses the engine's own `comparison`, `power`, `never_to_always` and
`permutation_test_p`, and does what `prove.plan_rounds` does with `outcome=Gate`, which `prove --plan --outcome Gate`
has done since issue #157; this also sizes the pilot.

Run from the engine folder:
  uv run python ../experiments/zarr-lint-rule-2026-11/plan.py <run dir> [--write <folder for the task lists>]
"""

import random
import sys
from collections import Counter
from pathlib import Path

from blamingo_engine import authorship, prove
from blamingo_engine.report import comparison, counted_attempts
from blamingo_engine.states import CandidateState, JudgedOutcome, RunState
from blamingo_engine.store import RunPaths, load_tasks, read_json

LABEL = "opus-working"
SEED = 20261118
# The held-out tasks whose ticket states the release-note rule in the author's words, and 4270, where the human
# change adds no note (experiments/idea3-unwritten-rule/tasks.py found the same five).
LEFT_OUT = {4146, 4332, 4376, 4387, 4270}
# "The line removes most of the misses": each Gate fail of the baseline becomes a pass with this chance.
REMOVED = 0.8
PILOT_TASKS = (4, 6, 8, 10, 12, 15, 20, 25, 30, 35)
PILOT_ROUNDS = (1, 2, 3)
CHECKS = ("changelog-entries", "release-note", "ruff-check", "ruff-format", "mypy")


def number(task: dict) -> int:
    return int(task["id"].rsplit("-", 1)[1])


def line_removes_most(shares: list[float]) -> list[float]:
    return [1 - (1 - s) * (1 - REMOVED) for s in shares]


def gate_shares(tasks: list[dict]) -> dict[str, float]:
    c = comparison(tasks, [LABEL], outcome=JudgedOutcome.GATE)
    out = {}
    for task_id, pattern in c["patterns"].items():
        passes, fails = pattern[LABEL].count("P"), pattern[LABEL].count("F")
        if passes + fails:
            out[task_id] = passes / (passes + fails)
    return out


def main() -> None:
    paths = RunPaths(Path(sys.argv[1]).expanduser())
    write = Path(sys.argv[sys.argv.index("--write") + 1]) if "--write" in sys.argv else None
    split = read_json(paths.run_file)["split"]
    validated = {t["id"]: t for t in load_tasks(paths) if t["status"]["state"] == CandidateState.VALIDATED}
    working = [validated[i] for i in sorted(split["working"]) if i in validated]
    held_out = [validated[i] for i in sorted(split["held_out"]) if i in validated]

    attempts = [a for t in working for a in counted_attempts(t, LABEL) if a["status"]["state"] == RunState.GRADED]
    gated = [a for a in attempts if a.get("gate_check", {}).get("state") in ("Passed", "Failed")]
    print(f"== stored baseline {LABEL}: {len(attempts)} Graded working attempts, {len(gated)} with a gate result on "
          f"the gate of now ({', '.join(CHECKS)})")
    for name in CHECKS:
        ran = [c for a in gated for c in a["gate_check"]["checks"] if c["name"] == name]
        failed = sum(1 for c in ran if c["outcome"] != "Passed")
        print(f"  {name}: failed in {failed} of {len(ran)} attempts where it applies")
    gate_fails = sum(1 for a in gated if a["gate_check"]["state"] == "Failed")
    print(f"  Gate (every check that applies): failed in {gate_fails} of {len(gated)}; "
          f"cost per attempt ${sum(a['cost']['usd'] for a in attempts) / len(attempts):.4f}")

    shares = gate_shares(working)
    cost = comparison(working, [LABEL])["per_arm"][LABEL]["all_graded"]["effort"]["cost_usd_mean"]
    print(f"  Gate pass share per working task: {Counter(round(s, 2) for s in shares.values())}")

    pool = sorted(shares)
    random.Random(SEED).shuffle(pool)
    print(f"\n== known-effect pilot: working tasks in the order of random.Random({SEED}).shuffle of the sorted ids; "
          f"the first n are the pilot. Effect: each baseline Gate fail becomes a pass with chance {REMOVED}.")
    print("  tasks rounds attempts(both arms) cost expected-fails(none, line) power")
    chosen = None
    for n in PILOT_TASKS:
        for rounds in PILOT_ROUNDS:
            base = [shares[i] for i in pool[:n]]
            design = [(rounds, s, f) for s, f in zip(base, line_removes_most(base))]
            power = prove.power(design)
            fails = sum(rounds * (1 - s) for s in base)
            row = (n, rounds, 2 * n * rounds)
            print(f"  {n:5d} {rounds:6d} {2 * n * rounds:8d} ${2 * n * rounds * cost:6.2f} "
                  f"{fails:5.1f} {fails * (1 - REMOVED):5.1f} {power:.3f}")
            if power >= prove.MIN_POWER and (chosen is None or row[2] < chosen[2]):
                chosen = row
    print(f"  smallest pilot with power >= {prove.MIN_POWER}: "
          + (f"{chosen[0]} tasks x {chosen[1]} rounds = {chosen[2]} attempts" if chosen else "none in the table"))

    used = [t for t in held_out if number(t) not in LEFT_OUT]
    order = sorted(t["id"] for t in used)
    random.Random(SEED).shuffle(order)
    print(f"\n== held-out set: {len(held_out)} Validated, {len(used)} used (left out {sorted(LEFT_OUT)}); "
          f"run order random.Random({SEED}).shuffle of the sorted ids")
    for task_id in order:
        task = validated[task_id]
        record = task.get("gate", {})
        dropped = [f"{c['name']} {c['dropped']}" for c in record.get("checks", []) if not c["applies"]]
        print(f"  {number(task)}: authorship {authorship.of(task)}; gate checks dropped: {', '.join(dropped) or 'none'}"
              f"; record {record.get('definition_sha256', 'none')}")
    print(f"  authorship of the used tasks: {dict(Counter(authorship.of(validated[i]) for i in order))}")

    # prove.plan_rounds takes the set to be like the label's tasks; the proof has len(used) tasks, so the set is taken
    # to be like that many working tasks, the first of the same seeded order.
    values = [shares[i] for i in pool[:len(used)]]
    print(f"\n== proof rounds, outcome Gate, from {LABEL} (2 rounds), with the shares of the first {len(values)} "
          f"working tasks of the seeded order standing for the {len(used)} held-out tasks")
    print("  rounds attempts cost power(NeverToAlways, the rule's effect) power(LineRemovesMost)")
    needed = None
    for rounds in range(prove.MIN_ROUNDS, prove.PLAN_UP_TO + 1):
        rule = prove.power([(rounds, s, f) for s, f in zip(values, prove.never_to_always(values))])
        most = prove.power([(rounds, s, f) for s, f in zip(values, line_removes_most(values))])
        runs = 2 * len(used) * rounds
        print(f"  {rounds:6d} {runs:8d} ${runs * cost:6.2f} {rule:.3f} {most:.3f}")
        if needed is None and rule >= prove.MIN_POWER:
            needed = rounds
    print(f"  rounds needed (power >= {prove.MIN_POWER} for {prove.RULE_EFFECT}): {needed}")

    if write:
        (write / "pilot-tasks.txt").write_text(f"# known-effect pilot, random.Random({SEED}), first {chosen[0]}\n"
                                               + "".join(f"{i}\n" for i in pool[:chosen[0]]))
        (write / "heldout-tasks.txt").write_text(f"# held-out proof, random.Random({SEED}) order\n"
                                                 + "".join(f"{i}\n" for i in order))
        print(f"\nwrote {write / 'pilot-tasks.txt'} and {write / 'heldout-tasks.txt'}")


if __name__ == "__main__":
    main()
