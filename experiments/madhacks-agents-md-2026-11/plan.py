"""The plan of issue #180, computed before any attempt: the task draw, and the size of the pilot and of the comparison.

Run from the repo root: uv run --project engine python experiments/madhacks-agents-md-2026-11/plan.py RUN_DIR
It reads the split, each task's base commit, its fixed tests (a property of the task), and the shell calls of the
stored pilot labels of issue #132. It reads no outcome of a held-out task beyond those ten pilot tasks.
"""

import json
import math
import random
import statistics
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from whole_suite import graded, whole_suite_calls  # noqa: E402

from blamingo_engine.report import permutation_test_p, share_permutation_test, sign_test_p  # noqa: E402

SEED = 180
READ_TASKS = [16, 26, 47, 70, 72, 80, 87, 88, 89, 90]
STORED_LABELS = ["planted-none", "planted-rule", "planted-none-2", "planted-rule-2"]
MAIN_TASKS = 24
SIMULATIONS = 4000
MAIN_SIMULATIONS = 1000
LEVEL = 0.05
SHARE_RISE = Fraction(1, 10)
PAIRED_NOISE_SD = 0.058


def newest_agents_md(run_dir: Path, tasks: dict[int, dict]) -> dict[int, str]:
    mirror = run_dir.parent / "mirror.git"
    blob = {}
    for number, task in tasks.items():
        out = subprocess.run(["git", f"--git-dir={mirror}", "rev-parse", f"{task['base_commit']}:AGENTS.md"],
                             capture_output=True, text=True, check=True)
        blob[number] = out.stdout.strip()
    return blob


def pilot_power(rates: dict[int, float], line_rate: float, rounds: int, rng: random.Random) -> float:
    hits = 0
    for _ in range(SIMULATIONS):
        per_task = []
        for rate in rates.values():
            none = sum(rng.random() < rate for _ in range(rounds))
            line = sum(rng.random() < max(rate, line_rate) for _ in range(rounds))
            per_task.append((rounds, none, line))
        gap = sum(s - f for _, f, s in per_task)
        if gap > 0 and permutation_test_p(per_task) <= LEVEL:
            hits += 1
    return hits / SIMULATIONS


def one_share(k: int, mean: float, model: str, rng: random.Random) -> Fraction:
    if model == "AllOrNothing":
        return Fraction(int(rng.random() < mean))
    if model == "IndependentTests":
        return Fraction(sum(rng.random() < mean for _ in range(k)), k)
    return Fraction(round(min(max(mean + rng.gauss(0, PAIRED_NOISE_SD / 2 ** 0.5), 0), 1) * k), k)


def main_power(fixed: list[int], model: str, rounds: int, rng: random.Random) -> float:
    """Power of `rounds` attempts per task and arm to show a rise of SHARE_RISE in every attempt's TestShare.
    PairedNoise gives each attempt the noise that makes two arms' per-task difference have the sd seen in #132."""
    hits = 0
    for _ in range(MAIN_SIMULATIONS):
        per_task = []
        for k in fixed:
            mean = rng.uniform(0.2, 0.8)
            ref = [one_share(k, mean, model, rng) for _ in range(rounds)]
            new = [one_share(k, mean + float(SHARE_RISE), model, rng) for _ in range(rounds)]
            per_task.append((ref, new))
        gap = sum(sum(n) - sum(r) for r, n in per_task)
        if gap > 0 and share_permutation_test(per_task, shuffles=2000, seed=rng.randrange(1 << 30))["p"] <= LEVEL:
            hits += 1
    return hits / MAIN_SIMULATIONS


def main(run_dir: Path) -> None:
    run = json.loads((run_dir / "run.json").read_text())
    tasks = {}
    for path in (run_dir / "tasks").glob("*.json"):
        task = json.loads(path.read_text())
        if task["status"]["state"] == "Validated":
            tasks[task["pr"]["number"]] = task
    held_out = sorted(int(t.rsplit("-", 1)[1]) for t in run["split"]["held_out"])
    blob = newest_agents_md(run_dir, tasks)
    newest = blob[max(tasks, key=lambda n: tasks[n]["pr"]["merged_at"])]
    unread = [n for n in held_out if n not in READ_TASKS]
    eligible = [n for n in unread if blob[n] == newest]
    print(f"held-out Validated tasks: {len(held_out)}; not read in #132: {len(unread)}; of those at the newest AGENTS.md ({newest[:8]}): {len(eligible)}")
    print(f"  left out for an older AGENTS.md: {[n for n in unread if blob[n] != newest]}")
    drawn = random.Random(SEED).sample(eligible, MAIN_TASKS)
    print(f"main comparison, random.Random({SEED}).sample(eligible, {MAIN_TASKS}): {drawn}")
    print(f"  not drawn: {sorted(set(eligible) - set(drawn))}")
    authorship = [tasks[n].get("authorship", {}).get("state", "NotRecorded") for n in drawn]
    print(f"  authorship of the drawn tasks: AgentWritten {authorship.count('AgentWritten')}, NotStated {authorship.count('NotStated')}")
    fixed = {n: len(tasks[n].get("validation", {}).get("fixed_tests", {}).get("tests", [])) for n in drawn}
    print(f"  fixed tests per drawn task: {fixed}")
    print(f"  drawn tasks with no fixed tests recorded: {[n for n, k in fixed.items() if k == 0]}")

    print("\nknown-effect pilot: the 10 tasks read in #132, base rate of the whole-suite run in the stored pilot labels")
    seen = {n: [0, 0] for n in READ_TASKS}
    for label in STORED_LABELS:
        for (task_id, _), attempt in graded(run_dir, label).items():
            number = int(task_id.rsplit("-", 1)[1])
            seen[number][0] += bool(whole_suite_calls(attempt))
            seen[number][1] += 1
    none2 = sum(bool(whole_suite_calls(a)) for a in graded(run_dir, "planted-none-2").values())
    print(f"  planted-none-2: {none2} of 10; all four labels: {sum(k for k, _ in seen.values())} of {sum(n for _, n in seen.values())}")
    print("  per task, ran it / Graded: " + ", ".join(f"{n} {k}/{t}" for n, (k, t) in seen.items()))
    rates = {n: (k + 0.5) / (t + 1) for n, (k, t) in seen.items()}
    print("  rate per task used for the power, (k + 0.5) / (n + 1): " + ", ".join(f"{n} {r:.3f}" for n, r in rates.items()))
    rng = random.Random(SEED)
    for line_rate in (0.9, 0.8, 0.7):
        powers = {r: pilot_power(rates, line_rate, r, rng) for r in (1, 2, 3)}
        print(f"  line arm runs it at {line_rate}: power at p <= {LEVEL} by rounds " + ", ".join(f"{r}: {p:.3f}" for r, p in powers.items()))

    print(f"\nmain comparison: power on the {MAIN_TASKS} drawn tasks to show a TestShare rise of {float(SHARE_RISE)} (decision 139)")
    stored = []
    for n in READ_TASKS:
        ref = graded(run_dir, "planted-none-2").get((f"Arunjay4213__MadHacks-{n}", 1))
        new = graded(run_dir, "planted-rule-2").get((f"Arunjay4213__MadHacks-{n}", 1))
        tests = set(tasks[n].get("validation", {}).get("fixed_tests", {}).get("tests", []))
        if ref and new and tests:
            share = lambda a: sum(1 for t in tests if (a.get("grade_check") or {}).get("test_results", {}).get(t) == "passed") / len(tests)  # noqa: E731
            stored.append(share(new) - share(ref))
    if len(stored) > 1:
        print(f"  two #132 arms that differ in nothing the tests read: {len(stored)} tasks, per-task difference sd {statistics.stdev(stored):.4f}, mean {statistics.mean(stored):+.4f}")
    ratios = []
    for n in READ_TASKS:
        ref = graded(run_dir, "planted-none-2").get((f"Arunjay4213__MadHacks-{n}", 1))
        new = graded(run_dir, "planted-rule-2").get((f"Arunjay4213__MadHacks-{n}", 1))
        if ref and new and ref["cost"].get("usd") and new["cost"].get("usd"):
            ratios.append(math.log(new["cost"]["usd"] / ref["cost"]["usd"]))
    sd = statistics.stdev(ratios)
    print(f"  cost: per-task log cost ratio of the same two arms, sd {sd:.3f} over {len(ratios)} tasks")
    rng = random.Random(SEED)
    for rise in (0.10, 0.20):
        hits = 0
        for _ in range(SIMULATIONS):
            dearer = sum(rng.gauss(math.log(1 + rise), sd) > 0 for _ in range(MAIN_TASKS))
            hits += dearer > MAIN_TASKS - dearer and sign_test_p(dearer, MAIN_TASKS - dearer) <= LEVEL
        print(f"  cost {rise:+.0%} on every task: power of the sign test over {MAIN_TASKS} tasks at 1 round {hits / SIMULATIONS:.3f}")
    rng = random.Random(SEED)
    for model in ("PairedNoise", "IndependentTests", "AllOrNothing"):
        powers = {r: main_power(list(fixed.values()), model, r, rng) for r in (1, 2, 4)}
        print(f"  noise model {model}: power by rounds " + ", ".join(f"{r}: {p:.3f}" for r, p in powers.items()))


if __name__ == "__main__":
    main(Path(sys.argv[1]).expanduser())
