"""Prove (3.8): judge a fix arm against a baseline arm on the held-out set, with one named accept rule."""

import copy
import hashlib
import random
import tempfile
from pathlib import Path

from . import gate, git
from .report import (GATE_OUTCOMES, NO_GATE_RESULT, OUTCOME_WORDS, comparison, counted_attempts, label_of,
                     permutation_test_p, refused_text, sign_test_p, without_refused_rewrites)
from .states import (NOT_RECORDED, VERDICT_OF, CandidateState, ConditionState, JudgedOutcome, PlanKind, Provider, RunState,
                     SetAside, SetResult, StatementKind, StopCheck, VerdictReason, counted_graded, now)
from .store import RunPaths, load_tasks, read_json, write_json
from .variants import NONE, Variant, contains, load_fix_variant, load_variant

# The accept rule. Changing a value changes verdicts, so it is a decision: docs/DECISIONS.md, decisions 45, 56 and 73.
RULE = "accept-rule-5"
MIN_TASKS = 20
# A subgroup is a claim about the tasks named, not about the repo, so it only has to be more than one task.
MIN_SUBGROUP_TASKS = 2
MIN_ROUNDS = 2
# A proof runs this many rounds, capped by cost, whatever its power; the power is reported beside the plan and the
# verdict (Arunjay, 2026-11-19, decision 177).
DEFAULT_ROUNDS = 3
MIN_MATCHED_SHARE = 0.9
PASS_TEST_LEVEL = 0.05
# Above this p the gap is one that shuffled labels reach more often than not, so the pass rate is called the same.
NOISE_LEVEL = 0.5
COST_TOLERANCE = 0.05
COST_TEST_LEVEL = 0.05
# The smallest effect a run must be able to show before it may say there is no gain: this many tasks, the ones with
# the lowest baseline pass share, pass every attempt with the fix. Fix writes a patch only for a cause with this many
# tasks behind it (MIN_TASKS_PER_CAUSE in cluster.py), so it is the smallest gain a fix claims.
EFFECT_TASKS = 2
# The second effect that planning prints: every task that passes some attempts and fails others passes this much more often.
VARYING_RISE = 0.3
# A run may say "no gain" only if it would have accepted the smallest effect in at least this share of runs.
MIN_POWER = 0.8
# With 2000 runs the standard error of a simulated power is at most 0.011.
POWER_RUNS = 2000
POWER_SEED = 20261116
# The power of a run is not read from the baseline's pass shares as if they were true: a task that passed 3 of 3 may
# pass 80% of the time, and leaving out its noise made the figure too high, most where shares are near 0 and 1 (issue
# #232). Each simulated run draws each task's share from what its baseline attempts leave possible under a uniform
# prior, Beta(passes + PRIOR_PASSES, fails + PRIOR_FAILS), and the effect is applied to the shares drawn.
PRIOR_PASSES = 1
PRIOR_FAILS = 1
# A float product such as 78 * 0.02 is a hair above 1.56, so a planned cost is above a cap only by more than this.
COST_ROUNDING = 1e-9
# A pilot's margin is within its room only when a fix that turns every baseline fail into a pass meets it with at
# least this chance. Rounding the expected fails up allowed margins such a fix meets about half the time (issue #232).
ROOM_CHANCE = 0.8

SETTINGS = ("model", "effort_setting", "claude_code_version", "auth", "provider", "remote_flags", "shell", "test_command_in_prompt", "environment",
            "limits", "statement_kind", "stop_check")
# With an outcome that reads the merge gate, the gate that graded the attempts is a setting too: a result of another
# gate is another outcome (issue #232).
GATE_SETTINGS = ("gate_definition",)
# The outcomes the rule judges: each is a pass or a fail per attempt (decision 166).
OUTCOMES = (JudgedOutcome.TESTS, JudgedOutcome.GATE, JudgedOutcome.TESTS_AND_GATE)
# The settings a fix may change. A proof tests one change, so the fix arm changes exactly one of them, in its one
# direction, and shares every other setting with the baseline (decisions 142 and 166). The variant's direction needs
# the variant files, which `judge` does not read: `prove` checks it first (`check_fix_contains`).
FIX_SETTINGS = ("variant", "statement_kind", "stop_check")
FIX_WORDS = {"variant": "variant", "statement_kind": "statement kind", "stop_check": "stop check"}
# The ticket as written against the ticket rewritten to the template, each with the same interface lines (decision 142).
KIND_FIX = ([StatementKind.PULL_REQUEST_WITH_INTERFACE], [StatementKind.TICKET_REWRITTEN])
FIX_DIRECTION = {"statement_kind": KIND_FIX, "stop_check": ([StopCheck.NONE], [StopCheck.REPO_CHECKS])}
COMPARED = tuple(k for k in SETTINGS if k not in FIX_SETTINGS) + FIX_SETTINGS
DATA_REASONS = {
    "SameSettings": VerdictReason.SETTINGS_DIFFER,
    "EnoughTasks": VerdictReason.TOO_FEW_TASKS,
    "EnoughRounds": VerdictReason.TOO_FEW_ROUNDS,
    "EnoughMatchedCells": VerdictReason.TOO_FEW_MATCHED_CELLS,
    "CostMeasured": VerdictReason.COST_NOT_MEASURED,
}


class ProveRefused(Exception):
    """The arms named are not a baseline and a fix on the held-out set, or the rounds asked for are not the planned ones."""


def _dollars(value: float | None) -> str:
    return "-" if value is None else f"${value:.4f}"


def never_to_always(shares: list[float]) -> list[float]:
    """The pass shares with the fix under the rule's effect: the EFFECT_TASKS tasks with the lowest share pass every attempt."""
    lowest = sorted(range(len(shares)), key=lambda i: shares[i])[:EFFECT_TASKS]
    return [1.0 if i in lowest else share for i, share in enumerate(shares)]


def varying_rise(shares: list[float]) -> list[float]:
    """The pass shares with the fix when every task that passes some attempts and fails others passes VARYING_RISE more often."""
    return [min(1.0, share + VARYING_RISE) if 0 < share < 1 else share for share in shares]


# Each effect on the shares drawn for one simulated run, given which tasks' baseline attempts varied: a share drawn
# from a posterior is never exactly 0 or 1, so "a task that varies" is read from the attempts, not from the draw.
EFFECTS = {"NeverToAlways": lambda drawn, varied: never_to_always(drawn),
           "VaryingRise": lambda drawn, varied: [min(1.0, s + VARYING_RISE) if v else s for s, v in zip(drawn, varied)]}
# idea 4's experiment scripts read `varying_rise` on shares taken as true; the plan's effect is the one above.
RULE_EFFECT = "NeverToAlways"


def _passes(rng: random.Random, attempts: int, share: float) -> int:
    if share <= 0 or share >= 1:
        return attempts if share >= 1 else 0
    return sum(rng.random() < share for _ in range(attempts))


def power(design: list[tuple[int, float, float]], runs: int = POWER_RUNS, seed: int = POWER_SEED) -> float:
    """The chance that `PassRateHigher` holds, by simulation with a fixed seed, so the same design gives the same figure.

    `design` holds, per task, (attempts per arm, pass share of the baseline, pass share with the fix).
    A simulated run draws every attempt on its own from its task's share and is then judged as `judge` judges the pass
    rate: a gap above 0 and the permutation test at PASS_TEST_LEVEL.
    """
    rng = random.Random(seed)
    return sum(_accepted(rng, design) for _ in range(runs)) / runs


def _accepted(rng: random.Random, design: list[tuple[int, float, float]]) -> bool:
    per_task = [(attempts, _passes(rng, attempts, base), _passes(rng, attempts, fix)) for attempts, base, fix in design]
    gap = sum(new - ref for _, ref, new in per_task)
    return gap > 0 and permutation_test_p(per_task) <= PASS_TEST_LEVEL


def power_from_attempts(observed: list[tuple[int, int, int]], effect: str = RULE_EFFECT, runs: int = POWER_RUNS,
                        seed: int = POWER_SEED) -> float:
    """The chance that `PassRateHigher` holds under the effect named, when the baseline's true pass shares are known
    only from its attempts. `observed` holds, per task, (attempts per arm to simulate, baseline passes, baseline graded
    attempts). Each simulated run draws every task's share from Beta(passes + PRIOR_PASSES, fails + PRIOR_FAILS),
    applies the effect to the shares drawn, and is then judged as `power` judges it."""
    rng = random.Random(seed)
    varied = [0 < passes < graded for _, passes, graded in observed]
    held = 0
    for _ in range(runs):
        shares = [rng.betavariate(passes + PRIOR_PASSES, graded - passes + PRIOR_FAILS) for _, passes, graded in observed]
        held += _accepted(rng, [(attempts, share, fixed) for (attempts, _, _), share, fixed
                                in zip(observed, shares, EFFECTS[effect](shares, varied))])
    return held / runs


def _rise(pairing: dict | None) -> bool:
    """Whether a cost pairing of `report._cost_pairing` shows the rise the rule rejects: the mean more than
    COST_TOLERANCE up, more tasks dearer than cheaper, and the sign test over them at COST_TEST_LEVEL."""
    return (pairing is not None and pairing["change"] > COST_TOLERANCE and pairing["higher"] > pairing["lower"]
            and sign_test_p(pairing["lower"], pairing["higher"]) <= COST_TEST_LEVEL)


def _changes_as_a_fix(setting: str, arm_base: dict, arm_fix: dict) -> bool:
    if setting == "variant":
        return len(arm_base["variant"]) == 1 and len(arm_fix["variant"]) == 1
    return (arm_base[setting], arm_fix[setting]) == FIX_DIRECTION[setting]


def judge(c: dict, min_tasks: int = MIN_TASKS) -> dict:
    """The accept rule: a comparison of exactly two arms, the baseline first, in; a verdict out. Reads nothing else.

    Every figure is on matched cells, so both arms are counted on the same attempts.
    The data conditions come first; when one fails the verdict is Inconclusive and the effect conditions are not evaluated.
    """
    baseline, fix = c["arms"]
    arm_base, arm_fix = c["per_arm"][baseline], c["per_arm"][fix]
    base, new = arm_base["matched"], arm_fix["matched"]
    against = c["against_first_arm"][fix]
    rounds = len(base["rounds"])
    gap, p = against["attempts_passed_gap"], against["permutation_test_p"]
    more, fewer = against["tasks_more_passes"], against["tasks_fewer_passes"]
    # An attempt of unknown cost counts at what it is known to have cost at the least, so the bound of an arm's mean is
    # sure in one direction only: a rise is shown only by a fix arm's bound against a baseline whose costs are all
    # measured, and the lack of one only against a fix arm whose costs are all measured (issue #232).
    cost_base, cost_fix = base["effort"]["cost_usd_at_least_mean"], new["effort"]["cost_usd_at_least_mean"]
    bounded = {label: arm["matched"]["effort"]["attempts_at_least_cost"] for label, arm in ((baseline, arm_base), (fix, arm_fix))}
    cost_known = (cost_base is not None and cost_fix is not None and cost_base > 0
                  and base["effort"]["cost_usd_mean"] is not None and new["effort"]["cost_usd_mean"] is not None)
    cost_change = cost_fix / cost_base - 1 if cost_known else None
    cost_lower, cost_higher = against["tasks_cost_lower"], against["tasks_cost_higher"]
    cost_p = sign_test_p(cost_lower, cost_higher)
    matched_share = c["matched_cells"] / c["cells"] if c["cells"] else 0.0
    compared = COMPARED + (GATE_SETTINGS if c["outcome"] in GATE_OUTCOMES else ())
    changed = [k for k in FIX_SETTINGS if arm_base[k] != arm_fix[k]]
    fix_setting = changed[0] if len(changed) == 1 and _changes_as_a_fix(changed[0], arm_base, arm_fix) else None
    differing = [k for k in compared if (arm_base[k] != arm_fix[k] and k != fix_setting) or len(arm_base[k]) != 1]
    # When the kind is the fix the arms are told other statements on purpose, but each arm one statement per task.
    kind_is_fix = fix_setting == "statement_kind"
    told = c["told"]
    told_apart = sorted({t for mixed in told["tasks_mixed"].values() for t in mixed}
                        | (set() if kind_is_fix else set(told["tasks_differing"])))
    if told_apart:
        differing.append(f"statement text ({', '.join(told_apart[:5])}{', ...' if len(told_apart) > 5 else ''})")

    # Stored arms from before a setting was recorded are still judged, and the condition says what it could not compare.
    unrecorded = [k for k in compared if arm_base[k] == [NOT_RECORDED] and k not in differing]
    if told["tasks_not_recorded"] and not told_apart:
        unrecorded.append(f"statement text at {len(told['tasks_not_recorded'])} tasks")

    data = [
        ("SameSettings", not differing,
         "both arms ran with one " + ", ".join(compared).replace("_", " ")
         + (f"; recorded for neither arm, so not compared: {', '.join(unrecorded).replace('_', ' ')}" if unrecorded else "")
         + (f"; the {FIX_WORDS[fix_setting]} is the fix, {arm_base[fix_setting][0]} against {arm_fix[fix_setting][0]}, "
            "the one setting the fix arm changes" if fix_setting else "")
         if not differing else "the arms differ in, or mix values of: " + ", ".join(differing)
         + (f"; a fix arm changes one of {', '.join(FIX_SETTINGS)}, and the statement kind only from {KIND_FIX[0][0]} "
            f"to {KIND_FIX[1][0]}, the stop check only from {StopCheck.NONE} to {StopCheck.REPO_CHECKS}"
            if set(differing) & set(FIX_SETTINGS) else "")),
        ("EnoughTasks", c["matched_tasks"] >= min_tasks,
         f"{c['matched_tasks']} tasks have a matched cell; at least {min_tasks} are needed"),
        ("EnoughRounds", rounds >= MIN_ROUNDS,
         f"{rounds} round(s) have matched cells; at least {MIN_ROUNDS} are needed, so that a task's result is more than "
         "one attempt"),
        ("EnoughMatchedCells", matched_share >= MIN_MATCHED_SHARE,
         f"{c['matched_cells']} of {c['cells']} cells are Graded in both arms; at least {MIN_MATCHED_SHARE:.0%} are needed"),
        ("CostMeasured", cost_known,
         f"mean cost per matched attempt: baseline {_dollars(cost_base)}, fix {_dollars(cost_fix)}"
         + "".join(f"; {label} {n} of unknown cost, counted at what each is known to have cost"
                   for label, n in bounded.items() if n)
         + ("" if cost_known else "; both arms need a measured cost, and the baseline a mean above 0")),
    ]
    data_ok = all(holds for _, holds, _ in data)
    gain_ok = data_ok and gap > 0 and p <= PASS_TEST_LEVEL
    # An unknown cost lies between what the attempt is known to have cost and its dollar limit, so the rise test is run
    # twice: with the fix arm's unknown costs at the least and the baseline's at the most, where a rise shows only if
    # there is one, and the other way round, where no rise hides (issue #256).
    bounds = against["cost_bounds"]
    rise_shown = data_ok and _rise(bounds["rise_shown"])
    rise_possible = bounds["rise_possible"] is None or _rise(bounds["rise_possible"])
    cost_decided = data_ok and (rise_shown or not rise_possible)
    cost_ok = data_ok and not rise_shown
    cost_test = (f"the mean cost was higher in {cost_higher} tasks and lower in {cost_lower}, "
                 f"sign test over tasks p = {cost_p:.4f}")
    between = ("; an attempt of unknown cost counts at what it is known to have cost at the least and at most its "
               "dollar limit, and the rule holds only where it holds at both" if any(bounded.values()) else "")
    why_undecided = (f"{bounded[baseline]} matched attempts of the baseline and {bounded[fix]} of the fix arm have an "
                     "unknown cost, known only to lie between what each is known to have cost and its dollar limit "
                     "(none where no limit is recorded), and between those bounds a rise is possible and not shown")
    undecided = f"; the condition cannot be decided: {why_undecided}" if data_ok and not cost_decided else ""
    effect = [
        ("PassRateHigher", gain_ok,
         f"the fix arm passed {gap:+d} matched attempts against the baseline; exact two-sided permutation test "
         f"stratified by task p = {p:.4f}; needed: a gap above 0 and p <= {PASS_TEST_LEVEL}"),
        ("CostNotHigher", cost_ok,
         f"mean cost per matched attempt changed by {cost_change:+.1%}; {cost_test}; the condition fails only when the "
         f"mean rose by more than {COST_TOLERANCE:.0%}, more tasks cost more than less, and p <= {COST_TEST_LEVEL}"
         + between + undecided if cost_known else "cost not measured"),
    ]

    # What this run could have shown, with the repo without the fix known only from the baseline's attempts.
    run_power = None
    if data_ok:
        run_power = power_from_attempts([(t["attempts"], t["passed"][0], t["attempts"]) for t in against["per_task"]],
                                        runs=POWER_RUNS)

    passed = (f"The fix arm passed {new['attempts_passed']} of {new['graded_attempts']} matched attempts and the baseline "
              f"{base['attempts_passed']} of {base['graded_attempts']}, on {c['matched_tasks']} held-out tasks "
              f"(tasks that passed more often with the fix: {more}; less often: {fewer}).")
    test = f"permutation test stratified by task, two-sided, p = {p:.4f}"
    cost = (f"Mean cost per attempt went from {_dollars(cost_base)} to {_dollars(cost_fix)} ({cost_change:+.0%}); {cost_test}."
            if cost_known else "Cost was not measured.")
    could_show = (f"a fix that makes the {EFFECT_TASKS} tasks with the lowest baseline pass share pass every attempt would be "
                  f"accepted in {run_power:.0%} of runs like this one" if data_ok else "")
    if not data_ok:
        name, _, detail = next(d for d in data if not d[1])
        reason = DATA_REASONS[name]
        explanation = f"The data cannot carry a verdict: {detail}."
    elif not gain_ok:
        # Lower even with the fix arm's unknown costs at their limit and the baseline's at what they are known to be.
        most = bounds["rise_possible"]
        cheaper = (p > NOISE_LEVEL and most is not None and most["change"] < -COST_TOLERANCE
                   and most["lower"] > most["higher"] and sign_test_p(most["lower"], most["higher"]) <= COST_TEST_LEVEL)
        if gap < 0 and p <= PASS_TEST_LEVEL:
            reason = VerdictReason.PASS_RATE_LOWER
            explanation = (f"{passed} The fix arm passed fewer attempts, and shuffled arm labels rarely reach a gap of "
                           f"{gap:+d} ({test}), so the pass rate is lower with the fix. {cost}")
        elif run_power < MIN_POWER:
            reason = VerdictReason.TOO_LITTLE_POWER_TO_RULE_OUT_A_GAIN
            explanation = (f"{passed} The gap of {gap:+d} is not shown to be a gain ({test}), and this run could not have "
                           f"shown one: {could_show}, and at least {MIN_POWER:.0%} is needed before a run without a gain "
                           "may say there is none. So this run cannot tell whether the fix helps. A new run with more "
                           f"rounds, fixed before it starts, could. {cost}")
        elif cheaper:
            reason = VerdictReason.SAME_PASS_RATE_LOWER_COST
            explanation = (f"{passed} A gap of {gap:+d} is one that shuffled arm labels reach more often than not ({test}), "
                           f"and the run could have shown a gain: {could_show}. So the pass rate is the same within the "
                           f"noise. {cost} The cost is lower beyond the tolerance. "
                           "A fix is accepted only for a higher pass rate, so this one is not accepted, but it makes the "
                           "agent cheaper at the same pass rate.")
        elif gap > 0 and p <= NOISE_LEVEL:
            reason = VerdictReason.GAIN_NOT_ESTABLISHED
            explanation = (f"{passed} The gap of {gap:+d} is in the fix's favour, but shuffled arm labels reach a gap this "
                           f"large too often to call it a gain ({test}, above {PASS_TEST_LEVEL}). The run could have shown "
                           f"the smallest gain worth having: {could_show}. A smaller gain is not ruled out. This run is "
                           f"judged once, at its planned rounds; only a new run with its rounds fixed before it starts "
                           f"could tell. {cost}")
        else:
            reason = VerdictReason.NO_PASS_RATE_GAIN
            explanation = (f"{passed} The gap of {gap:+d} is not a gain: "
                           + (f"it is one that shuffled arm labels reach more often than not ({test})."
                              if gap > 0 else f"the fix arm did not pass more attempts ({test}).")
                           + f" The run could have shown a gain: {could_show}. {cost}")
    elif not cost_decided:
        reason = VerdictReason.COST_NOT_MEASURED
        explanation = (f"{passed} The gain of {gap:+d} holds up ({test}), but whether the cost rose cannot be decided: "
                       f"{why_undecided}. {cost}")
    elif not cost_ok:
        reason = VerdictReason.PASS_RATE_HIGHER_COST_HIGHER
        explanation = (f"{passed} The gain of {gap:+d} holds up ({test}), but the cost rose beyond the tolerance of "
                       f"+{COST_TOLERANCE:.0%} and the rise shows across tasks. {cost}")
    else:
        reason = VerdictReason.PASS_RATE_HIGHER_COST_NOT_HIGHER
        explanation = (f"{passed} The gain of {gap:+d} holds up ({test}), and no rise in cost beyond the tolerance of "
                       f"+{COST_TOLERANCE:.0%} is established. {cost}")

    def state(name: str, holds: bool, evaluated: bool) -> ConditionState:
        if not evaluated:
            return ConditionState.NOT_EVALUATED
        if name == "CostNotHigher" and not cost_decided:
            return ConditionState.UNDECIDED
        return ConditionState.HOLDS if holds else ConditionState.FAILS

    conditions = ([{"name": n, "state": state(n, h, True), "detail": d} for n, h, d in data]
                  + [{"name": n, "state": state(n, h, data_ok), "detail": d} for n, h, d in effect])
    return {
        "rule": {"name": RULE, "MIN_TASKS": min_tasks, "MIN_ROUNDS": MIN_ROUNDS, "MIN_MATCHED_SHARE": MIN_MATCHED_SHARE,
                 "PASS_TEST_LEVEL": PASS_TEST_LEVEL, "NOISE_LEVEL": NOISE_LEVEL,
                 "COST_TOLERANCE": COST_TOLERANCE, "COST_TEST_LEVEL": COST_TEST_LEVEL,
                 "MIN_POWER": MIN_POWER, "EFFECT": RULE_EFFECT, "EFFECT_TASKS": EFFECT_TASKS,
                 "POWER_RUNS": POWER_RUNS, "POWER_SEED": POWER_SEED, "PRIOR_PASSES": PRIOR_PASSES,
                 "PRIOR_FAILS": PRIOR_FAILS},
        "verdict": VERDICT_OF[reason],
        "reason": reason,
        "explanation": explanation,
        "failed_conditions": [x["name"] for x in conditions if x["state"] is ConditionState.FAILS],
        "conditions": conditions,
        "figures": {
            "tasks": c["matched_tasks"], "cells": c["cells"], "matched_cells": c["matched_cells"], "rounds": rounds,
            "settings": {label: {k: arm[k] for k in compared} for label, arm in ((baseline, arm_base), (fix, arm_fix))},
            "fix_setting": fix_setting,
            "attempts_passed": {baseline: base["attempts_passed"], fix: new["attempts_passed"]},
            "passed_per_round": {baseline: [r["attempts_passed"] for r in base["rounds"]],
                                 fix: [r["attempts_passed"] for r in new["rounds"]]},
            "gap": gap, "permutation_test_p": round(p, 6),
            # None when a data condition failed. It decides only between "no gain" and "could not tell".
            "power": run_power,
            # Every matched attempt, one of unknown cost at what it is known to have cost (`attempts_at_least_cost`).
            "cost_usd_mean": {baseline: cost_base, fix: cost_fix},
            "cost_change": round(cost_change, 4) if cost_known else None,
            "tasks_cost_higher": cost_higher, "tasks_cost_lower": cost_lower, "cost_sign_test_p": round(cost_p, 4),
            "attempts_without_measured_cost": {baseline: base["effort"]["attempts_without_measured_cost"],
                                               fix: new["effort"]["attempts_without_measured_cost"]},
            "attempts_at_least_cost": bounded,
            # The rise test with unknown costs at their two bounds: `rise_shown`, the fix arm's at the least and the
            # baseline's at their limit; `rise_possible`, the other way round. Each change, higher and lower, or None.
            "cost_bounds": bounds,
            # Reported beside the verdict. No condition reads them: the sign test counts a task once whatever happened
            # inside it, the spread is on one round's attempts while the gap is on all of them, the effort counts are
            # small, and test seconds depend on machine load.
            "not_judged": {
                "tasks_more_passes": more, "tasks_fewer_passes": fewer, "sign_test_p": round(sign_test_p(more, fewer), 4),
                "largest_round_spread": c["largest_round_spread"],
                "effort": {label: {k: arm["matched"]["effort"][k] for k in
                                   ("turns_mean", "test_calls_mean", "test_seconds_mean", "test_calls_timed_out",
                                    "ended_at_turn_limit", "ended_at_time_limit")}
                           for label, arm in ((baseline, arm_base), (fix, arm_fix))},
                # An Errored attempt is run again, so an arm with more of them had more draws at its cells.
                "counted_reruns": {label: arm["matched"]["counted_reruns"] for label, arm in ((baseline, arm_base), (fix, arm_fix))},
                "errored_by_reason": {label: arm["errored_by_reason"] for label, arm in ((baseline, arm_base), (fix, arm_fix))},
            },
        },
    }


def not_completed(verdict: dict, why: str) -> dict:
    """A set that was not run in full is never judged: accepting on the attempts so far would be stopping when the numbers look good."""
    reason = VerdictReason.RUN_NOT_COMPLETED
    return {**verdict, "verdict": VERDICT_OF[reason], "reason": reason,
            "explanation": f"{why}, so no verdict is given. On the attempts so far: {verdict['explanation']}"}


def _variants(tasks: list[dict], label: str) -> list[dict]:
    seen = {}
    for task in tasks:
        for a in task.get("attempts", []):
            if label_of(a) == label:
                record = a.get("variant", {"name": NONE})
                seen[record["name"]] = record
    return list(seen.values())


def subgroup_ids(tasks_file: Path) -> list[str]:
    """One task id per line. Blank lines and lines that start with # are skipped."""
    lines = [line.strip() for line in tasks_file.read_text().splitlines()]
    return list(dict.fromkeys(line for line in lines if line and not line.startswith("#")))


def _left_out_ids(left_out: dict | None) -> set[str]:
    return {x["task"] for x in left_out["tasks"]} if left_out else set()


def _held_out(paths: RunPaths, left_out: dict | None = None) -> list[dict]:
    run = read_json(paths.run_file)
    if "split" not in run:
        raise ProveRefused("no split in run.json; run split first")
    held_out, left = set(run["split"]["held_out"]), _left_out_ids(left_out)
    return [t for t in load_tasks(paths) if t["id"] in held_out and t["id"] not in left
            and t["status"]["state"] == CandidateState.VALIDATED]


def left_out_record(paths: RunPaths, leave_out_file: Path) -> dict:
    """Held-out tasks to leave out of both arms, each with its reason, from a file with one `<task id> <reason>` per
    line; blank lines and lines that start with # are skipped. Such as a task whose statement already states the fix,
    which no fix can change. A recorded plan holds it, so the tasks are fixed before the arms run."""
    held_out = {t["id"] for t in _held_out(paths)}
    name, tasks = leave_out_file.name, []
    for line in leave_out_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        task_id, *reason = line.split(None, 1)
        if not reason:
            raise ProveRefused(f"{name}: {task_id} has no reason; each line is `<task id> <reason>`")
        if task_id not in held_out:
            raise ProveRefused(f"{name}: {task_id} is not a Validated held-out task")
        if task_id in {x["task"] for x in tasks}:
            raise ProveRefused(f"{name} names {task_id} more than once")
        tasks.append({"task": task_id, "reason": reason[0].strip()})
    if not tasks:
        raise ProveRefused(f"{name} names no task")
    return {"file": name, "sha256": hashlib.sha256(leave_out_file.read_bytes()).hexdigest(), "tasks": tasks}


def _left_out_text(left_out: dict | None) -> str:
    return "no task" if not left_out else f"{len(left_out['tasks'])} tasks by {left_out['file']} (sha256 {left_out['sha256'][:12]})"


def planned(paths: RunPaths, baseline: str, fix: str, rounds: int | None, before_run: bool,
            outcome: JudgedOutcome | None = None, left_out: dict | None = None) -> dict:
    """The rounds, the outcome and the tasks left out that the fix arm is judged on, fixed before its first attempt
    and never changed after.

    Judging after each added round and stopping at the first `Accepted` accepts a fix with no effect several times as
    often as one look does, so a fix label has one number of rounds; choosing the outcome or the tasks after the
    attempts are seen is the same second look. `before_run`: the caller is about to run the arms, so a plan is
    recorded in prove-plans.json when the fix arm has no held-out attempt yet. Arms that ran with no recorded plan are
    judged on what is stated now, and the plan says so. `outcome` and `left_out` None: the recorded plan's, or the
    hidden tests and no task.
    """
    plans_file = paths.run_dir / "prove-plans.json"
    plans = read_json(plans_file) if plans_file.exists() else {}
    if fix in plans:
        # A plan recorded before plans had an outcome or a list of tasks left out judged the hidden tests on every task.
        plan = {"outcome": JudgedOutcome.TESTS, "left_out": None, **plans[fix]}
        plan["outcome"] = JudgedOutcome(plan["outcome"])
        if plan["baseline"] != baseline:
            raise ProveRefused(f"{fix} was planned against the baseline {plan['baseline']}, not {baseline}")
        if rounds is not None and rounds != plan["rounds"]:
            raise ProveRefused(f"{fix} was planned with {plan['rounds']} rounds at {plan['at']}, and a verdict at {rounds} "
                               "rounds would not be the planned test. A new test needs a new fix label.")
        if outcome is not None and outcome != plan["outcome"]:
            raise ProveRefused(f"{fix} was planned with the outcome {plan['outcome']} at {plan['at']}, and a verdict on "
                               f"{outcome} would not be the planned test. A new test needs a new fix label.")
        if left_out is not None and left_out != plan["left_out"]:
            raise ProveRefused(f"{fix} was planned leaving out {_left_out_text(plan['left_out'])} at {plan['at']}, and a "
                               f"verdict leaving out {_left_out_text(left_out)} would not be the planned test. A new test "
                               "needs a new fix label.")
        return plan
    rounds = DEFAULT_ROUNDS if rounds is None else rounds
    if rounds < 1:
        raise ProveRefused("rounds must be at least 1")
    outcome = JudgedOutcome.TESTS if outcome is None else outcome
    if outcome not in OUTCOMES:
        raise ProveRefused(f"prove judges one of {', '.join(OUTCOMES)}, a pass or a fail per attempt; not {outcome}")
    held_out = _held_out(paths, left_out)
    plan = {"kind": PlanKind.STATED_AT_JUDGING, "baseline": baseline, "fix": fix, "rounds": rounds, "outcome": outcome,
            "left_out": left_out, "held_out_tasks": len(held_out), "at": now()}
    if before_run and not _variants(held_out, fix):
        # A baseline that already ran was seen before the plan: the lowest of several stored baselines, chosen for its
        # outcomes, passed as planned (issue #256), and a leave-out of the tasks it passed every time accepted a fix
        # with no effect in 43% of runs (issue #232). So a plan is recorded only before either arm has run.
        seen = [a for t in _held_out(paths) for a in counted_attempts(t, baseline)]
        if seen:
            raise ProveRefused(f"{baseline} already has {len(seen)} attempts on held-out tasks, so a plan recorded now "
                               "would come after its outcomes were seen. A plan holds only when it is recorded before "
                               "either arm runs: name a new baseline label with --baseline")
        plan["kind"] = PlanKind.RECORDED_BEFORE_RUN
        plan["baseline_attempts_before"] = 0
        write_json(plans_file, {**plans, fix: plan})
    return plan


def queued_at(attempt: dict) -> str | None:
    return attempt["history"][0]["at"] if attempt.get("history") else None


def check_plan_order(plan: dict, tasks: list[dict]) -> None:
    """A plan recorded before the run holds only if every judged attempt of both arms was queued after it. An attempt
    with no queue time is not shown to come after. A plan recorded while the baseline had held-out attempts (before
    issue #256 allowed it) does not hold for them, so its baseline is judged by this rule too."""
    if plan["kind"] != PlanKind.RECORDED_BEFORE_RUN:
        return
    for label in (plan["fix"], plan["baseline"]):
        early = [t["id"] for t in tasks for a in counted_attempts(t, label)
                 if 1 <= a.get("number", 0) <= plan["rounds"] and (queued_at(a) or "") < plan["at"]]
        if early:
            raise ProveRefused(f"the plan of {plan['fix']} was recorded at {plan['at']}, but {label} has judged attempts "
                               f"queued before it, or with no queue time, at {len(early)} cells ({', '.join(early[:5])}); "
                               "it does not hold for them. A new test needs new labels")


def check_fix_contains(baseline: Variant, fix: Variant) -> None:
    """When the repo under test is itself a variant, such as a stand-in with files removed, the fix arm runs that
    variant with the fix on top, so the fix arm's variant must make every change the baseline's makes."""
    if not contains(fix, baseline):
        raise ProveRefused(f"the fix variant {fix.name} does not make every change of the baseline's variant "
                           f"{baseline.name}: it must remove each file that one removes and hold each file section of "
                           "its patch word for word")


def planned_fix(paths: RunPaths, fix_variant: str, baseline_variant: str, left_out: dict | None) -> dict:
    """The fix variant a plan is for, checked before anything runs: it loads, it makes every change of the repo under
    test, and the held-out base commits where it does not apply, whose cells a run would end Errored."""
    try:
        fix = load_fix_variant(paths.run_dir, fix_variant)
    except (OSError, ValueError) as e:
        raise ProveRefused(f"--fix-variant {fix_variant}: {e}") from e
    check_fix_contains(load_variant(baseline_variant), fix)
    commits = sorted({t["base_commit"] for t in _held_out(paths, left_out)})
    failing = []
    with tempfile.TemporaryDirectory(prefix="blamingo-plan-") as tmp:
        for commit in commits:
            try:
                git.materialize(paths.mirror, commit, Path(tmp) / "checkout", {}, fix.patch, fix.removes)
            except git.OverlayDidNotApply:
                failing.append(commit)
    return {"name": fix.name, "sha256": fix.sha256, "base_commits": len(commits), "does_not_apply_at": failing}


def _variant_as_run(paths: RunPaths, record: dict, label: str) -> Variant:
    """The variant file a label ran with, refused when its text is not the one the attempts recorded."""
    variant = load_fix_variant(paths.run_dir, record["name"])
    if variant.sha256 != record.get("sha256"):
        raise ProveRefused(f"the variant {record['name']} changed since {label} ran with it: its sha256 is now "
                           f"{variant.sha256[:12]}, the attempts recorded {record.get('sha256', NOT_RECORDED)[:12]}")
    return variant


def _baseline_variant(tasks: list[dict], label: str, baseline_variant: str) -> dict:
    names = [v["name"] for v in _variants(tasks, label)]
    if names != [baseline_variant]:
        raise ProveRefused(
            f"{label} ran with a variant ({', '.join(names)}), so it does not show the repo without a fix; when the repo "
            "under test is itself a variant, name it with --baseline-variant" if baseline_variant == NONE else
            f"{label} ran with {', '.join(names)}, not only {baseline_variant}, the variant named as the repo under test")
    return _variants(tasks, label)[0]


def set_aside_attempts(tasks: list[dict], labels: list[str], rule: SetAside) -> tuple[list[dict], list[dict]]:
    """The tasks with the gate result taken off every attempt of `labels` that the rule sets aside, the same rule for
    every arm, so such an attempt shows as having no gate result and its cell is matched in no arm; and the attempts
    set aside. The stored tasks are not changed.

    The rule reads no outcome. Setting aside only the attempts that met the trap and failed took out a fix arm's fails
    and left its passes: with no effect, a fix arm that met the trap more often was Accepted in 6.1% of runs against
    0.9% as run (issue #256)."""
    assert rule is SetAside.TOOL_TOLD_MISSING
    tasks, aside = copy.deepcopy(tasks), []
    for task in tasks:
        # A current attempt comes from `counted_graded` as itself, so taking its gate result off changes the copy.
        current = [a for label in labels for a in counted_graded(task, label)]
        for attempt in [a for a in task.get("attempts", []) if any(a is c for c in current)]:
            met = gate.met_trap(task, attempt)
            if met:
                aside.append({"task": task["id"], "label": label_of(attempt), "number": attempt.get("number"),
                              "attempt": attempt["id"], "gate": gate.state_of(task, attempt), "told_missing": sorted(met)})
                attempt.pop("gate_check", None)
    return tasks, aside


def prove(paths: RunPaths, baseline: str, fix: str, run_result: SetResult | None, plan: dict,
          tasks_file: Path | None = None, baseline_variant: str = NONE, set_aside: SetAside | None = None) -> dict:
    """Judge the stored attempts of two arms on the held-out set and write the record. Starts nothing.

    Only the planned test goes to prove.json, the file `result` and the server read: a plan recorded before both arms
    ran, and no attempt set aside. Any other judgment, on a plan stated now or with a rule stated after the run, goes
    to prove-unplanned.json beside it and never over it, so no outcome-steered choice is reported as planned (#256).
    `run_result` is how the run-set that this command just ran ended, or None when it ran none.
    `plan` comes from `planned`, with the rounds, the outcome and the tasks left out. The cells judged are the planned
    ones, every held-out task that is not left out in every planned round, whoever ran the attempts, so a set that was
    run in part is seen as such.
    `tasks_file` names a subgroup of held-out tasks that was stated before the arms ran. It gets the same rule and
    its own verdict under `subgroup`; the verdict of the record is always the whole set's.
    `baseline_variant` is the repo under test: none, or a variant such as a stand-in that both arms run with, the fix
    arm with the fix on top.
    """
    run = read_json(paths.run_file)
    outcome, left_out = JudgedOutcome(plan["outcome"]), plan["left_out"]
    held_out = _held_out(paths, left_out)
    check_plan_order(plan, held_out)
    for label in (baseline, fix):
        if not _variants(held_out, label):
            raise ProveRefused(f"no attempts on held-out tasks under {label}")
    base_record = _baseline_variant(held_out, baseline, baseline_variant)
    fix_variants = _variants(held_out, fix)
    if len(fix_variants) != 1:
        raise ProveRefused(f"the fix arm {fix} must have run with one variant; it ran with "
                           f"{[v['name'] for v in fix_variants]}")
    if baseline_variant != NONE:
        check_fix_contains(_variant_as_run(paths, base_record, baseline), _variant_as_run(paths, fix_variants[0], fix))
    tasks, refused = without_refused_rewrites(held_out, [baseline, fix])
    aside = None
    if set_aside is not None:
        if outcome not in GATE_OUTCOMES or run_result is not None:
            raise ProveRefused(f"--set-aside reads the gate of stored arms: give --no-run and --outcome Gate or "
                               f"TestsAndGate, not {outcome}")
        tasks, aside = set_aside_attempts(tasks, [baseline, fix], set_aside)
    whole = comparison(tasks, [baseline, fix], plan["rounds"], outcome=outcome)
    if all(whole["per_arm"][baseline][k] == whole["per_arm"][fix][k] for k in FIX_SETTINGS):
        raise ProveRefused(f"the fix arm {fix} changes none of {', '.join(FIX_SETTINGS)} from the baseline {baseline}, "
                           "so there is no fix to judge")

    def judged(c: dict, min_tasks: int) -> dict:
        verdict = judge(c, min_tasks)
        missing = c["cells_without_attempt"]
        if run_result is not None and run_result is not SetResult.COMPLETED:
            verdict = not_completed(verdict, f"The run ended {run_result} before every attempt was started")
        elif any(missing.values()):
            verdict = not_completed(verdict, (
                f"Of the {c['cells']} planned cells ({c['tasks']} held-out tasks in {plan['rounds']} rounds), "
                f"{missing[baseline]} have no attempt under {baseline} and {missing[fix]} have none under {fix}"))
        return {**verdict, "comparison": c}

    record = {
        "at": now(), "repo": run["repo"], "run_id": run["run_id"],
        "baseline": baseline, "fix": fix, "baseline_variant": base_record, "fix_variant": fix_variants[0],
        "outcome": outcome,
        "run": {"kind": "NotRun"} if run_result is None else {"kind": "Ran", **run["run_sets"][-1]},
        "plan": plan if set_aside is None else {**plan, "kind": PlanKind.CORRECTION_AFTER_RUN, "planned_kind": plan["kind"]},
        "left_out": left_out,
        "rewrite_refused": refused,
        **({"set_aside": {"rule": set_aside, "attempts": aside}} if set_aside is not None else {}),
        **judged(whole, MIN_TASKS),
    }
    if tasks_file is not None:
        ids = subgroup_ids(tasks_file)
        counted = [t for t in tasks if t["id"] in ids]
        if not counted:
            raise ProveRefused(f"no task named in {tasks_file} is a Validated held-out task")
        counted_ids = [t["id"] for t in counted]
        refused_ids = [r["task"] for r in refused if r["task"] in ids]
        left_ids = [i for i in ids if i in _left_out_ids(left_out)]
        record["subgroup"] = {
            "tasks_file": tasks_file.name, "sha256": hashlib.sha256(tasks_file.read_bytes()).hexdigest(),
            "task_ids": counted_ids, "ids_rewrite_refused": refused_ids, "ids_left_out": left_ids,
            "ids_not_counted": [i for i in ids if i not in counted_ids and i not in refused_ids and i not in left_ids],
            **judged(comparison(counted, [baseline, fix], plan["rounds"], outcome=outcome), MIN_SUBGROUP_TASKS),
        }
    write_json(paths.run_dir / record_file(record), record)
    return record


PLANNED_FILE, UNPLANNED_FILE = "prove.json", "prove-unplanned.json"


def is_planned(record: dict) -> bool:
    return record["plan"]["kind"] == PlanKind.RECORDED_BEFORE_RUN


def record_file(record: dict) -> str:
    return PLANNED_FILE if is_planned(record) else UNPLANNED_FILE


def plan_proof(paths: RunPaths, label: str, outcome: JudgedOutcome = JudgedOutcome.TESTS, baseline_variant: str = NONE,
               left_out: dict | None = None, fix_variant: str | None = None, max_cost: float | None = None) -> dict:
    """A proof of DEFAULT_ROUNDS rounds, from the attempts `label` already has without a fix, counted on `outcome`: its
    power, the attempts it starts and their cost. Reads the run and writes nothing.

    The set is taken to be like the tasks the label ran on: as many tasks, with the pass shares measured there.
    `baseline_variant` is the repo under test, as in `prove`; the tasks of `left_out` are in no count. `fix_variant`,
    when given, is checked by `planned_fix`. `max_cost`, when given, must pay for the attempts at the label's mean
    cost per attempt, or the plan is refused; it is the only refusal for the size of the proof.
    """
    if outcome not in OUTCOMES:
        raise ProveRefused(f"prove judges one of {', '.join(OUTCOMES)}, a pass or a fail per attempt; not {outcome}")
    validated = [t for t in load_tasks(paths) if t["status"]["state"] == CandidateState.VALIDATED
                 and t["id"] not in _left_out_ids(left_out)]
    c = comparison(validated, [label], outcome=outcome)
    per_task = [(pattern[label].count("P"), pattern[label].count("P") + pattern[label].count("F"))
                for pattern in c["patterns"].values()]
    per_task = [(passes, graded) for passes, graded in per_task if graded]
    if not per_task:
        raise ProveRefused(f"no attempts on Validated tasks under {label} with a {outcome} result")
    record = _baseline_variant(validated, label, baseline_variant)
    if baseline_variant != NONE:
        _variant_as_run(paths, record, label)
    shares = [passes / graded for passes, graded in per_task]
    cost = c["per_arm"][label]["all_graded"]["effort"]["cost_usd_mean"]
    # `prove` runs every planned cell of the held-out set that is not Graded, so a task whose baseline attempts all
    # errored, which has no share above, is run in both arms all the same.
    held_out = _held_out(paths, left_out)
    rounds = DEFAULT_ROUNDS
    graded_cells = sum(1 for t in held_out for a in counted_attempts(t, label)
                       if a["status"]["state"] == RunState.GRADED and 1 <= a.get("number", 0) <= rounds)
    attempts_to_run = len(held_out) * rounds * 2 - graded_cells
    expected = None if cost is None else attempts_to_run * cost
    if max_cost is not None:
        if expected is None:
            raise ProveRefused(f"no attempt of {label} has a measured cost, so whether --max-cost ${max_cost:.2f} pays for "
                               "the proof cannot be planned")
        if expected > max_cost + COST_ROUNDING:
            raise ProveRefused(f"--max-cost ${max_cost:.2f} does not pay for the {attempts_to_run} attempts of a proof of "
                               f"{rounds} rounds, expected to cost ${expected:.2f} at {label}'s mean cost per attempt of "
                               f"{_dollars(cost)}; give a cap of at least that, and more for a fix arm that costs more")
    return {
        "label": label, "outcome": outcome, "baseline_variant": baseline_variant, "left_out": left_out,
        "fix_variant": planned_fix(paths, fix_variant, baseline_variant, left_out) if fix_variant else None,
        "tasks": len(shares), "held_out_tasks": len(held_out),
        "graded_attempts_per_task": [min(graded for _, graded in per_task), max(graded for _, graded in per_task)],
        "tasks_never_passed": sum(1 for share in shares if share == 0),
        "tasks_always_passed": sum(1 for share in shares if share == 1),
        "tasks_varying": sum(1 for share in shares if 0 < share < 1),
        "cost_usd_mean": cost,
        "rule": {"name": RULE, "EFFECT": RULE_EFFECT, "EFFECT_TASKS": EFFECT_TASKS, "VARYING_RISE": VARYING_RISE,
                 "MIN_POWER": MIN_POWER, "PASS_TEST_LEVEL": PASS_TEST_LEVEL, "POWER_RUNS": POWER_RUNS, "POWER_SEED": POWER_SEED,
                 "PRIOR_PASSES": PRIOR_PASSES, "PRIOR_FAILS": PRIOR_FAILS},
        "rounds": rounds,
        "power": {name: power_from_attempts([(rounds, passes, graded) for passes, graded in per_task], name, runs=POWER_RUNS)
                  for name in EFFECTS},
        "attempts_to_run": attempts_to_run,
        "expected_cost_usd": None if expected is None else round(expected, 2),
        "max_cost_usd": max_cost,
    }


def chance_of_at_least(fail_chances: list[float], k: int) -> float:
    """The chance that at least `k` of independent cells fail, each with its own chance, counted exactly."""
    counts = [1.0]
    for q in fail_chances:
        counts = [a * (1 - q) + b * q for a, b in zip(counts + [0.0], [0.0] + counts)]
    return sum(counts[k:])


def _largest_margin(fail_chances: list[float]) -> int:
    return max(k for k in range(len(fail_chances) + 1) if chance_of_at_least(fail_chances, k) >= ROOM_CHANCE - 1e-12)


def room_for_gain(shares: list[float | None], pooled: float, rounds: int, margin: int | None = None) -> dict:
    """The largest gain a pilot of `rounds` rounds on tasks with these baseline pass shares leaves room for: the largest
    margin that a fix turning every baseline fail into a pass meets with a chance of at least ROOM_CHANCE. Such a fix
    gains exactly as many attempts as the pilot's baseline arm fails, so that is the chance its cells fail that often.
    With `margin`, also the chance that such a fix meets it.

    Two estimates, and the smaller one counts: the tasks' own shares (a task with none takes `pooled`), and the label's
    pass rate over all its tasks. Tasks chosen because the baseline missed them have their own shares pulled down by
    that choice, and on #216 the pooled rate came true: 8 of 10 such tasks passed without the fix (issue #228)."""
    own = [1 - (pooled if share is None else share) for share in shares for _ in range(rounds)]
    pooled_cells = [1 - pooled] * (len(shares) * rounds)
    return {"own_fails": sum(own), "pooled_fails": sum(pooled_cells), "room_chance": ROOM_CHANCE,
            "own_room": _largest_margin(own), "pooled_room": _largest_margin(pooled_cells),
            "largest_gain": min(_largest_margin(own), _largest_margin(pooled_cells)),
            "margin_chance": None if margin is None else min(chance_of_at_least(own, margin),
                                                              chance_of_at_least(pooled_cells, margin))}


def pilot_room(paths: RunPaths, label: str, task_ids: list[str], rounds: int, outcome: JudgedOutcome,
               margin: int | None) -> dict:
    """`room_for_gain` of a pilot on `task_ids`, from the Graded attempts `label` has on Validated tasks, counted on
    `outcome`, and whether a pass margin is above it. Reads the run and writes nothing."""
    if outcome not in OUTCOMES:
        raise ProveRefused(f"a pilot's room is for one of {', '.join(OUTCOMES)}, a pass or a fail per attempt; not {outcome}")
    if rounds < 1:
        raise ProveRefused("a pilot has at least 1 round")
    validated = {t["id"]: t for t in load_tasks(paths) if t["status"]["state"] == CandidateState.VALIDATED}
    missing = [t for t in task_ids if t not in validated]
    if missing:
        raise ProveRefused(f"not Validated tasks of this run: {', '.join(missing)}")
    c = comparison(list(validated.values()), [label], outcome=outcome)
    counts = {task: (pattern[label].count("P"), pattern[label].count("P") + pattern[label].count("F"))
              for task, pattern in c["patterns"].items()}
    passed, graded = sum(p for p, _ in counts.values()), sum(g for _, g in counts.values())
    if not graded:
        raise ProveRefused(f"no attempts on Validated tasks under {label} with a {outcome} result")
    shares = [counts[t][0] / counts[t][1] if counts.get(t, (0, 0))[1] else None for t in task_ids]
    room = room_for_gain(shares, passed / graded, rounds, margin)
    return {"label": label, "outcome": outcome, "rounds": rounds, "tasks": task_ids,
            "baseline": {"passed": passed, "graded": graded, "tasks": len(counts)},
            "task_shares": dict(zip(task_ids, shares)), **room, "margin": margin,
            "margin_refused": margin is not None and margin > room["largest_gain"]}


def render_pilot_room(r: dict) -> str:
    b = r["baseline"]
    lines = [f"pilot of {len(r['tasks'])} tasks x {r['rounds']} rounds = {len(r['tasks']) * r['rounds']} cells, outcome "
             f"{r['outcome']}, baseline {r['label']}: {b['passed']}/{b['graded']} passed over its {b['tasks']} tasks",
             f"  from the tasks' own baseline shares: {r['own_fails']:.2f} fails to expect without the fix; room "
             f"{r['own_room']}",
             f"  from the label's pass rate over all its tasks: {r['pooled_fails']:.2f} fails to expect without the fix; "
             f"room {r['pooled_room']}",
             f"largest gain the baseline leaves room for: {r['largest_gain']}, the smaller: the largest margin that a fix "
             f"turning every baseline fail into a pass meets with a chance of at least {r['room_chance']:.0%}"]
    if r["margin"] is not None:
        lines.append(f"margin {r['margin']}: such a fix meets it with a chance of {r['margin_chance']:.0%}; "
                     + ("REFUSED, above the room; choose more tasks or rounds, or a smaller margin, before the pilot runs"
                        if r["margin_refused"] else "within the room"))
    return "\n".join(lines)


def render_plan(p: dict) -> str:
    low, high = p["graded_attempts_per_task"]
    lines = [
        f"plan from {p['label']}: {p['tasks']} tasks with {low} to {high} Graded attempts each; "
        f"{p['tasks_never_passed']} never passed, {p['tasks_always_passed']} always passed, {p['tasks_varying']} vary; "
        f"mean cost per attempt {_dollars(p['cost_usd_mean'])}",
        f"outcome planned: {p['outcome']}. {_outcome_words(p['outcome'])}"
        + (f" The repo under test is the variant {p['baseline_variant']}." if p["baseline_variant"] != NONE else "")
        + (f" Left out: {_left_out_text(p['left_out'])}." if p["left_out"] else ""),
        *([_planned_fix_text(p["fix_variant"])] if p.get("fix_variant") else []),
        f"The held-out set is taken to be like these tasks. Power is the share of {POWER_RUNS} simulated runs in which the "
        f"pass rate condition holds (gap above 0, permutation test p <= {PASS_TEST_LEVEL}). Each run draws each task's "
        f"pass share from what its attempts leave possible, Beta(passes + {PRIOR_PASSES}, fails + {PRIOR_FAILS}), so a "
        "task that passed every attempt may still fail some.",
        f"  {RULE_EFFECT}: the {EFFECT_TASKS} tasks with the lowest pass share pass every attempt with the fix. "
        "This is the effect the rule asks a run to be able to show.",
        f"  VaryingRise: every task that varies passes {VARYING_RISE:.0%} of attempts more often with the fix. Shown beside it.",
        "",
        f"{p['rounds']} rounds: power {p['power'][RULE_EFFECT]:.2f} for {RULE_EFFECT}, {p['power']['VaryingRise']:.2f} for "
        f"VaryingRise; {p['attempts_to_run']} attempts to run, expected to cost "
        + ("-" if p["expected_cost_usd"] is None else f"${p['expected_cost_usd']:.2f}")
        + (f", within --max-cost ${p['max_cost_usd']:.2f}" if p["max_cost_usd"] is not None else ""),
        f"to run: the cells of both arms on the {p['held_out_tasks']} held-out tasks that the baseline has not Graded, a "
        "task whose baseline attempts all errored included. The expected cost is them at the mean cost measured under "
        "this label; a fix arm has cost more.",
        (f"With a power of at least {MIN_POWER}, a proof that shows no gain can say that the fix has none, "
         "Rejected(NoPassRateGain)." if p["power"][RULE_EFFECT] >= MIN_POWER else
         f"With a power below {MIN_POWER}, a proof can still accept a fix, and one that shows no gain ends "
         "Inconclusive(TooLittlePowerToRuleOutAGain), never Rejected(NoPassRateGain)."),
        f"A proof runs {p['rounds']} rounds: give --outcome {p['outcome']}; prove records the rounds and the outcome before "
        "the run and judges once, on them.",
    ]
    return "\n".join(lines)


def _planned_fix_text(fix: dict) -> str:
    failing = fix["does_not_apply_at"]
    applies = (f"applies at all {fix['base_commits']} held-out base commits" if not failing else
               f"does NOT apply at {len(failing)} of {fix['base_commits']} held-out base commits, whose cells a run "
               f"would end Errored(VariantDidNotApply): {', '.join(c[:10] for c in failing)}")
    return (f"fix variant {fix['name']} (sha256 {fix['sha256'][:12]}): makes every change of the repo under test; "
            f"{applies}.")


def _outcome_words(outcome: JudgedOutcome) -> str:
    return (f"An attempt passes when {OUTCOME_WORDS[outcome]}."
            + ("" if outcome == JudgedOutcome.TESTS else
               f" A Graded attempt with no gate result shows as {NO_GATE_RESULT} and is in no count."))


def power_text(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def _render_verdict(v: dict, word: str) -> list[str]:
    lines = [f"{word}: {v['verdict']} ({v['reason']}), power {power_text(v['figures']['power'])}", v["explanation"]]
    lines += [f"{label} ran with variant {', '.join(s['variant'])}, model {', '.join(s['model'])}, "
              f"effort {', '.join(s['effort_setting'])}, "
              f"Claude Code {', '.join(s['claude_code_version'])}, auth {', '.join(s.get('auth', [NOT_RECORDED]))}, "
              f"provider {', '.join(s.get('provider', [Provider.ANTHROPIC_API]))}, "
              f"remote flags {', '.join(s.get('remote_flags', [NOT_RECORDED]))}, "
              f"statement {', '.join(s['statement_kind'])}, stop check {', '.join(s['stop_check'])}, "
              f"limits {'; '.join(s.get('limits', [NOT_RECORDED]))}"
              + (f", graded by the gate {', '.join(s['gate_definition'])}" if "gate_definition" in s else "")
              for label, s in v["figures"]["settings"].items()]
    lines.append("conditions:")
    lines += [f"  {x['state']:<13} {x['name']}: {x['detail']}" for x in v["conditions"]]
    if v["failed_conditions"]:
        lines.append(f"failed: {', '.join(v['failed_conditions'])}")
    lines.append(f"power: the share of {POWER_RUNS} simulated runs like this one that accept {RULE_EFFECT} with "
                 f"{EFFECT_TASKS} tasks, each task's share drawn from Beta(baseline passes + {PRIOR_PASSES}, fails + "
                 f"{PRIOR_FAILS}); a run with less than {MIN_POWER} cannot give Rejected(NoPassRateGain)"
                 if v["figures"]["power"] is not None else
                 "power: -, because a data condition failed")
    c = v["comparison"]
    outside = sum(c["attempts_outside_planned_rounds"].values())
    if outside:
        lines.append(f"not judged: {outside} attempts with a number outside the {c['planned_rounds']} planned rounds")
    n = v["figures"]["not_judged"]
    lines.append(f"reported, not judged: sign test over tasks p = {n['sign_test_p']:.4f} ({n['tasks_more_passes']} tasks up, "
                 f"{n['tasks_fewer_passes']} down); largest spread between rounds of one arm "
                 f"{'-' if n['largest_round_spread'] is None else n['largest_round_spread']}")
    lines.append("reported, not judged: matched attempts that are a rerun of an Errored one, and Errored attempts by "
                 "reason: " + "; ".join(f"{label} {n['counted_reruns'][label]}, "
                                        + (", ".join(f"{r} {k}" for r, k in n["errored_by_reason"][label].items()) or "none")
                                        for label in n["counted_reruns"]))
    return lines


def render(record: dict) -> str:
    plan = record["plan"]
    kind = plan.get("planned_kind", plan["kind"])
    before = plan.get("baseline_attempts_before")
    recorded = ((f"recorded at {plan['at']}, before the fix arm ran; "
                 + (f"{plan['baseline']} had {before} held-out attempts then, the first rounds of its arm" if before
                    else "before either arm ran" if before == 0 else "whether the baseline had run then is not recorded"))
                if kind == PlanKind.RECORDED_BEFORE_RUN
                else "stated when judging; nothing recorded before the arms ran shows that they were fixed in advance")
    if plan["kind"] == PlanKind.CORRECTION_AFTER_RUN:
        recorded += "; with a rule stated after the run, so this is a correction stated after the run, not the planned test"
    if not is_planned(record):
        recorded += f". It is written to {UNPLANNED_FILE}, which result does not read, and never to {PLANNED_FILE}"
    base_variant = record["baseline_variant"]["name"]
    left_out = record["left_out"]
    lines = [f"prove {record['fix']} (variant {record['fix_variant']['name']}) against {record['baseline']}"
             + (f" (variant {base_variant})" if base_variant != NONE else "") + f", rule {record['rule']['name']}",
             f"plan: {plan['rounds']} rounds, outcome {record['outcome']}, on {plan['held_out_tasks']} held-out tasks"
             + (f" ({len(left_out['tasks'])} left out)" if left_out else "") + f", {recorded}",
             f"outcome judged: {record['outcome']}. {_outcome_words(record['outcome'])}"]
    if left_out:
        lines.append(f"left out of both arms by {left_out['file']}: "
                     + ", ".join(f"{x['task']} ({x['reason']})" for x in left_out["tasks"]))
    if record.get("rewrite_refused"):
        lines.append(f"left out of both arms, their ticket rewrite was Refused: {refused_text(record['rewrite_refused'])}")
    if "set_aside" in record:
        aside = record["set_aside"]["attempts"]
        per_label = {label: sum(1 for a in aside if a["label"] == label) for label in (record["baseline"], record["fix"])}
        lines.append(f"set aside after the run by the rule {record['set_aside']['rule']}, in both arms alike and whatever "
                     "their gate said: " + ", ".join(f"{label} {n}" for label, n in per_label.items())
                     + "; each has no gate result here, so its cell is matched in no arm"
                     + (": " + ", ".join(f"{a['task'].rsplit('-', 1)[-1]} {a['label']} #{a['number']} (gate {a['gate']}, "
                                         f"told {'/'.join(a['told_missing'])} is missing)" for a in aside) if aside else ""))
    word = "verdict" if is_planned(record) else "unplanned verdict"
    lines += _render_verdict(record, word)
    if "subgroup" in record:
        sub = record["subgroup"]
        lines += ["", f"subgroup, stated in {sub['tasks_file']}: {len(sub['task_ids'])} tasks. "
                      "This is a second look at part of the same attempts. The verdict above is the verdict."]
        if sub.get("ids_rewrite_refused"):
            lines.append(f"named but left out of both arms (ticket rewrite Refused): {', '.join(sub['ids_rewrite_refused'])}")
        if sub["ids_left_out"]:
            lines.append(f"named but left out of both arms by {left_out['file']}: {', '.join(sub['ids_left_out'])}")
        if sub["ids_not_counted"]:
            lines.append(f"named but not counted (not a Validated held-out task): {', '.join(sub['ids_not_counted'])}")
        lines += ["subgroup " + line if i == 0 else line for i, line in enumerate(_render_verdict(sub, word))]
    return "\n".join(lines)
