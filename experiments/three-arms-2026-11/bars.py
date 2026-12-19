"""The numbers behind #267's bars, from the stored sonnet baseline of sentry-python v3 and the engine's own permutation
test. Reads the task files only, starts nothing, writes nothing.

1. Per task: the baseline's hidden-test passes and its attempts that add a test function (from `signals --json`).
2. Simulated runs of two arms of 3 rounds on the 23 tasks, judged by the bars of PLAN.md section 4, with each task's
   pass share taken two ways: as observed (plug-in), and drawn from Beta(passes + 1, fails + 1) as `prove`'s power does.
   No effect, and an effect of k tasks that never passed now always passing (the effect `prove` plans for).
3. The pilot's room on the visible measure (own tests exist and pass), as `pilot-room` counts it, and its margin by
   decision 179's rule.

Usage, from engine/: uv run python ../experiments/three-arms-2026-11/bars.py <run dir> <label> <signals json>
                       <sentry-tasks.txt>"""

import json
import math
import random
import sys
from pathlib import Path

from blamingo_engine.report import permutation_test_p

RUNS = 2000
SEED = 267
ROUNDS = 3
GAP_BAR = 6
FLAT_BAR = 2
P_BAR = 0.05
PILOT_TASKS = 6
PILOT_ROUNDS = 2
ROOM_CHANCE = 0.8
# Never passed by the baseline, and not the two tasks whose hidden test reads a private name the statement does not give
# (7143 and 7144, sentry README section 11.4): where a better agent could gain.
FAIR_NEVER = ["getsentry__sentry-python-7933", "getsentry__sentry-python-6757", "getsentry__sentry-python-7274",
              "getsentry__sentry-python-6702", "getsentry__sentry-python-7692"]

run, label, signals_file, order_file = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
order = [line.strip() for line in order_file.read_text().splitlines() if line.strip() and not line.startswith("#")]

passes, attempts = {}, {}
for task_id in order:
    task = json.loads((run / "tasks" / f"{task_id}.json").read_text())
    latest = {a["number"]: a for a in task["attempts"] if a["label"] == label}
    graded = [a for a in latest.values() if a["status"]["state"] == "Graded"]
    attempts[task_id] = len(graded)
    passes[task_id] = sum(a["status"].get("outcome") == "Pass" for a in graded)

own_test = {}
for entry in json.loads(signals_file.read_text())["tasks"]:
    if entry["task"] in passes:
        own_test[entry["task"]] = sum(bool(a["signals"].get("test-function")) for a in entry["attempts"])

print(f"baseline {label}: hidden tests {sum(passes.values())}/{sum(attempts.values())}, "
      f"attempts adding a test function {sum(own_test.values())}/{sum(attempts.values())}")
print("task                            hidden  test-function")
for task_id in order:
    print(f"{task_id:32}{passes[task_id]}/{attempts[task_id]}     {own_test[task_id]}/{attempts[task_id]}")
same = sum(passes[t] in (0, attempts[t]) for t in order)
print(f"tasks with one hidden-test result in every round: {same} of {len(order)}")


def judge(per_task):
    gap = sum(b - a for _, a, b in per_task)
    p = permutation_test_p(per_task)
    if abs(gap) >= GAP_BAR and p <= P_BAR:
        return "moves", gap
    if abs(gap) <= FLAT_BAR:
        return "flat", gap
    return "cannot tell", gap


def simulate(shares_of, effect_tasks, rng):
    counts = {"moves": 0, "flat": 0, "cannot tell": 0}
    gaps = []
    for _ in range(RUNS):
        shares = shares_of(rng)
        per_task = []
        for t in order:
            a = sum(rng.random() < shares[t] for _ in range(ROUNDS))
            b_share = 1.0 if t in effect_tasks else shares[t]
            b = sum(rng.random() < b_share for _ in range(ROUNDS))
            per_task.append((ROUNDS, a, b))
        verdict, gap = judge(per_task)
        counts[verdict] += 1
        gaps.append(gap)
    return counts, gaps


def plug_in(_rng):
    return {t: passes[t] / attempts[t] for t in order}


def prior(rng):
    return {t: rng.betavariate(passes[t] + 1, attempts[t] - passes[t] + 1) for t in order}


print()
print(f"simulated runs: {RUNS} each, seed {SEED}, {ROUNDS} rounds per arm on {len(order)} tasks; "
      f"moves = |gap| >= {GAP_BAR} and p <= {P_BAR}; flat = |gap| <= {FLAT_BAR}; else cannot tell")
for name, shares_of in (("plug-in shares", plug_in), ("Beta(passes + 1, fails + 1) shares", prior)):
    for k in (0, 1, 2, 3):
        rng = random.Random(SEED)
        counts, gaps = simulate(shares_of, set(FAIR_NEVER[:k]), rng)
        share = {v: c / RUNS for v, c in counts.items()}
        mean_gap = sum(gaps) / RUNS
        effect = "no effect" if k == 0 else f"{k} never-passed task(s) always pass (+{3 * k} expected)"
        print(f"  {name:36} {effect:44} moves {share['moves']:.3f}  flat {share['flat']:.3f}  "
              f"cannot tell {share['cannot tell']:.3f}  mean gap {mean_gap:+.2f}")


def room(fail_chances):
    """The largest k with a chance of at least ROOM_CHANCE that at least k cells fail (a Poisson binomial)."""
    dist = [1.0]
    for q in fail_chances:
        dist = [(dist[i] if i < len(dist) else 0) * (1 - q) + (dist[i - 1] if i > 0 else 0) * q
                for i in range(len(dist) + 1)]
    best = 0
    for k in range(len(dist)):
        if sum(dist[k:]) >= ROOM_CHANCE:
            best = k
    return best


pilot = order[:PILOT_TASKS]
total = sum(attempts[t] for t in order)
pooled = 1 - sum(own_test.values()) / total
own = [1 - own_test[t] / attempts[t] for t in pilot for _ in range(PILOT_ROUNDS)]
rooms = room(own), room([pooled] * len(own))
pilot_room = min(rooms)
margin = max(1, math.ceil(pilot_room / 2))
print()
print(f"pilot: tasks {' '.join(t.rsplit('-', 1)[1] for t in pilot)}, {PILOT_ROUNDS} rounds, {len(own)} cells per arm")
print(f"  visible measure without the sentence: own-share expected misses {sum(own):.2f}, room {rooms[0]}; "
      f"pooled share {pooled:.3f}, expected misses {pooled * len(own):.2f}, room {rooms[1]}")
print(f"  room {pilot_room}; margin by decision 179 (half the room, rounded up, at least 1): {margin}")
print("  the baseline counts a test function only; it never ran its own tests, so these misses are a lower bound "
      "on the misses of the visible measure")
