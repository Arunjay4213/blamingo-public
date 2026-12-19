"""The accept rule on made-up outcome tables. Nothing here is a result, and nothing here is kept after a test."""

import hashlib
import json
import random
import tempfile
import unittest
from itertools import combinations, product
from math import comb, sqrt
from pathlib import Path
from unittest import mock

from blamingo_engine import variants
from blamingo_engine.prove import (DEFAULT_ROUNDS, EFFECT_TASKS, EFFECTS, MIN_POWER, MIN_SUBGROUP_TASKS, NOISE_LEVEL,
                                   PASS_TEST_LEVEL, ROOM_CHANCE, VARYING_RISE, ProveRefused, chance_of_at_least,
                                   check_fix_contains, judge, left_out_record, never_to_always, not_completed, pilot_room,
                                   plan_proof, planned, power, power_from_attempts, prove, render, render_pilot_room,
                                   render_plan, room_for_gain, set_aside_attempts, varying_rise)
from blamingo_engine.report import compare, comparison, gates_mixed, permutation_test_p, render_comparison
from blamingo_engine.result import (AUTO_MERGE, NOT_MEASURED, NOT_READY, ONE_REVIEWER, ResultRefused, _measurement,
                                    added_lines, merge_rule_label, result)
from blamingo_engine.result import render as render_result  # `render` here is prove's
from blamingo_engine.runset import check_label_settings, told_otherwise
from blamingo_engine.statement import rewrite_input_sha256
from blamingo_engine.states import JudgedOutcome, PlanKind, SetAside, TrustMapSet, Verdict, VerdictReason
from blamingo_engine.store import RunPaths, load_tasks
from blamingo_engine.variants import Variant

BASE, FIX = "heldout-none", "heldout-fix"


def sha256_of(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def synthetic_tasks(patterns: list[tuple[str, str]], cost: tuple[float, float] = (0.02, 0.02),
                    fix_cost_of_task: dict[int, float] | None = None) -> list[dict]:
    """Validated tasks with attempts under two arms. Each task is (baseline pattern, fix pattern), one letter per
    round: P, F, - for Errored, or a space for a round with no attempt.

    `fix_cost_of_task` gives the fix arm another cost per attempt in the tasks it names, by position.
    """
    tasks = []
    for i, by_arm in enumerate(patterns):
        attempts = []
        for label, pattern, usd in zip((BASE, FIX), by_arm, cost):
            if label == FIX and fix_cost_of_task and i in fix_cost_of_task:
                usd = fix_cost_of_task[i]
            for number, letter in enumerate(pattern, start=1):
                if letter == " ":
                    continue
                status = ({"state": "Errored", "reason": "AgentTimeout"} if letter == "-" else
                          {"state": "Graded", "outcome": "Pass" if letter == "P" else "Fail"})
                attempts.append({"id": f"attempt-{len(attempts) + 1}", "label": label, "number": number, "model": "synthetic",
                                 "status": status, "cost": {"kind": "Measured", "usd": usd},
                                 "variant": {"name": "none" if label == BASE else "made-up-fix"}})
        tasks.append({"id": f"synthetic-{i}", "status": {"state": "Validated"}, "attempts": attempts})
    return tasks


def synthetic(patterns: list[tuple[str, str]], cost: tuple[float, float] = (0.02, 0.02),
              fix_cost_of_task: dict[int, float] | None = None) -> dict:
    return comparison(synthetic_tasks(patterns, cost, fix_cost_of_task), [BASE, FIX])


def stored_run(test: unittest.TestCase, tasks: list[dict]) -> RunPaths:
    """A made-up run directory, removed after the test, whose held-out set is every task given."""
    directory = tempfile.TemporaryDirectory()
    test.addCleanup(directory.cleanup)
    paths = RunPaths(Path(directory.name) / "made-up__repo" / "made-up")
    paths.tasks.mkdir(parents=True)
    for task in tasks:
        paths.task_file(task["id"]).write_text(json.dumps(task))
    paths.run_file.write_text(json.dumps({"repo": "made-up/repo", "run_id": "made-up", "mine": {"merged_prs": len(tasks)},
                                          "split": {"working": [], "held_out": [t["id"] for t in tasks]}}))
    return paths


def steady(passing: int, failing: int) -> list[tuple[str, str]]:
    return [("PPP", "PPP")] * passing + [("FFF", "FFF")] * failing


# Made up to look like the stored zarr-python arms: 26 tasks, 3 rounds, a handful of tasks whose attempts disagree, a gap of +1.
NOISE_LIKE_ZARR = steady(12, 9) + [("PPF", "PPP"), ("FFP", "FFF"), ("PFP", "PPF"), ("FPF", "PPF"), ("PFF", "FPF")]
# The same gap of +1 on a set where only one task disagrees, so two tasks that go from never to always would show.
NOISE_ON_A_STEADY_SET = steady(12, 13) + [("PPF", "PPP")]
NOISE_ON_A_STEADY_SET_15_ROUNDS = ([("P" * 15, "P" * 15)] * 12 + [("F" * 15, "F" * 15)] * 13
                                   + [("PPF" * 5, "PPP" + "PPF" * 4)])


def enumerated_p(per_task: list[tuple[int, int, int]]) -> float:
    """The same test by brute force: every way to hand each task's attempts to the two arms, counted one by one."""
    observed = abs(sum(second - first for _, first, second in per_task))
    choices = []
    for n, first, second in per_task:
        outcomes = [1] * (first + second) + [0] * (2 * n - first - second)
        choices.append([2 * sum(outcomes[i] for i in to_second) - sum(outcomes) for to_second in combinations(range(2 * n), n)])
    differences = [sum(parts) for parts in product(*choices)]
    return sum(1 for d in differences if abs(d) >= observed) / len(differences)


def enumerated_power(design: list[tuple[int, float, float]]) -> float:
    """The power by brute force: every outcome of every task with its chance, each judged with the brute-force test."""
    def chances(n: int, share: float) -> list[tuple[int, float]]:
        return [(k, comb(n, k) * share ** k * (1 - share) ** (n - k)) for k in range(n + 1)]

    total = 0.0
    for outcome in product(*[[(n, b, pb, f, pf) for b, pb in chances(n, base) for f, pf in chances(n, fix)]
                             for n, base, fix in design]):
        chance = 1.0
        for _, _, pb, _, pf in outcome:
            chance *= pb * pf
        per_task = [(n, b, f) for n, b, _, f, _ in outcome]
        if chance and sum(f - b for _, b, f in per_task) > 0 and enumerated_p(per_task) <= PASS_TEST_LEVEL:
            total += chance
    return total


class PermutationTest(unittest.TestCase):
    def test_exact_p_equals_brute_force(self):
        for per_task in ([(2, 1, 2), (3, 0, 2), (1, 1, 0)], [(3, 0, 3)], [(2, 2, 0), (2, 0, 2)], [(3, 1, 1), (2, 1, 2), (3, 3, 3)]):
            self.assertEqual(permutation_test_p(per_task), enumerated_p(per_task), per_task)

    def test_known_values(self):
        self.assertEqual(permutation_test_p([(3, 0, 3)]), 2 / 20)
        self.assertEqual(permutation_test_p([(3, 0, 3)] * 4), 2 / 20 ** 4)
        self.assertEqual(permutation_test_p([(3, 3, 3), (3, 0, 0)]), 1.0)
        self.assertEqual(permutation_test_p([(3, 3, 0)]), permutation_test_p([(3, 0, 3)]))


class Power(unittest.TestCase):
    def test_effects(self):
        self.assertEqual(EFFECT_TASKS, 2)
        self.assertEqual(never_to_always([1.0, 0.0, 0.5, 0.0, 0.0]), [1.0, 1.0, 0.5, 1.0, 0.0])
        self.assertEqual(never_to_always([1.0, 0.5, 0.0]), [1.0, 1.0, 1.0])
        self.assertEqual(never_to_always([1.0, 1.0]), [1.0, 1.0])
        self.assertEqual(varying_rise([0.0, 0.5, 0.9, 1.0]), [0.0, 0.5 + VARYING_RISE, 1.0, 1.0])
        self.assertEqual(EFFECTS["VaryingRise"]([0.1, 0.5, 0.9, 0.95], [False, True, True, False]),
                         [0.1, 0.5 + VARYING_RISE, 1.0, 0.95], "it raises the tasks whose attempts varied")

    def test_power_is_exact_when_no_task_varies(self):
        self.assertEqual(power([(3, 0.0, 1.0)] * 2 + [(3, 1.0, 1.0)] * 5 + [(3, 0.0, 0.0)] * 5), 1.0)
        self.assertEqual(power([(3, 0.0, 1.0)] + [(3, 1.0, 1.0)] * 5), 0.0)
        self.assertEqual(power([(3, 1.0, 1.0)] * 5 + [(3, 0.0, 0.0)] * 5), 0.0)

    def test_power_equals_brute_force_within_the_simulation_error(self):
        for design in ([(3, 0.0, 1.0), (3, 0.0, 1.0), (2, 0.5, 0.5), (2, 0.4, 0.7)],
                       [(3, 0.5, 0.8), (3, 0.5, 0.8), (2, 0.0, 1.0)]):
            exact, runs = enumerated_power(design), 4000
            self.assertTrue(0.05 < exact < 0.95, exact)
            self.assertAlmostEqual(power(design, runs=runs), exact, delta=4 * sqrt(exact * (1 - exact) / runs))

    def test_the_same_design_gives_the_same_figure(self):
        design = [(3, 0.0, 1.0)] * 2 + [(3, 0.5, 0.5)] * 5
        self.assertEqual(power(design), power(design))


def judged_shares(shares: list[tuple[float, float]], rounds: int, runs: int, seed: int) -> dict[str, float]:
    """Simulated runs of one design, each judged by the rule now and by the pass rate rule of accept-rule-2."""
    rng = random.Random(seed)
    counts = {"rejected": 0, "rejected_by_rule_2": 0, "accepted": 0, "inconclusive": 0}
    for _ in range(runs):
        got = judge(synthetic([tuple("".join("P" if rng.random() < share else "F" for _ in range(rounds)) for share in task)
                               for task in shares]))
        gap, p = got["figures"]["gap"], got["figures"]["permutation_test_p"]
        counts["rejected"] += got["verdict"] == Verdict.REJECTED
        counts["accepted"] += got["verdict"] == Verdict.ACCEPTED
        counts["inconclusive"] += got["verdict"] == Verdict.INCONCLUSIVE
        # accept-rule-2: not accepted, and the gap is 0 or below or p is above NOISE_LEVEL.
        counts["rejected_by_rule_2"] += not (gap > 0 and p <= PASS_TEST_LEVEL) and (gap <= 0 or p > NOISE_LEVEL)
    return {name: count / runs for name, count in counts.items()}


def like_zarr(never_to_always_tasks: int) -> list[tuple[float, float]]:
    """The set of issue #68: 12 tasks always pass, 9 never, 5 pass half the time; some of the 9 always pass with the fix."""
    return ([(1.0, 1.0)] * 12 + [(0.0, 1.0)] * never_to_always_tasks + [(0.0, 0.0)] * (9 - never_to_always_tasks)
            + [(0.5, 0.5)] * 5)


class RejectedNeedsPower(unittest.TestCase):
    """Issue #68, item 1. Before the fix the first test failed: `judge` gave Rejected in about 1 run in 5."""

    def test_a_real_effect_is_not_rejected_by_a_run_that_could_not_show_it(self):
        with mock.patch("blamingo_engine.prove.POWER_RUNS", 400):
            got = judged_shares(like_zarr(2), rounds=3, runs=300, seed=68)
        self.assertGreater(got["rejected_by_rule_2"], 0.10, got)
        self.assertLess(got["accepted"], 0.5, got)
        self.assertLessEqual(got["rejected"], 0.01, got)

    def test_a_run_with_enough_rounds_still_rejects_a_fix_with_no_effect(self):
        with mock.patch("blamingo_engine.prove.POWER_RUNS", 400):
            got = judged_shares(like_zarr(0), rounds=15, runs=40, seed=68)
        self.assertGreater(got["rejected"], 0.5, got)
        self.assertLess(got["accepted"], 0.05, got)


class AcceptRule(unittest.TestCase):
    def verdict(self, c: dict, verdict: Verdict, reason: VerdictReason, failed: list[str], min_tasks: int | None = None) -> dict:
        got = judge(c) if min_tasks is None else judge(c, min_tasks)
        self.assertEqual((got["verdict"], got["reason"], got["failed_conditions"]), (verdict, reason, failed), got["explanation"])
        return got

    def test_clear_effect_is_accepted(self):
        c = synthetic(steady(8, 8) + [("FFF", "PPP")] * 8)
        got = self.verdict(c, Verdict.ACCEPTED, VerdictReason.PASS_RATE_HIGHER_COST_NOT_HIGHER, [])
        self.assertEqual(got["figures"]["gap"], 24)

    def test_four_tasks_that_go_from_never_to_always_are_accepted(self):
        c = synthetic(steady(10, 10) + [("FFF", "PPP")] * 4)
        got = self.verdict(c, Verdict.ACCEPTED, VerdictReason.PASS_RATE_HIGHER_COST_NOT_HIGHER, [])
        self.assertEqual(got["figures"]["not_judged"]["sign_test_p"], 0.125)
        self.assertLess(got["figures"]["permutation_test_p"], 0.0001)

    def test_noise_like_the_stored_zarr_arms_is_inconclusive_because_the_run_could_not_show_a_gain(self):
        got = self.verdict(synthetic(NOISE_LIKE_ZARR), Verdict.INCONCLUSIVE, VerdictReason.TOO_LITTLE_POWER_TO_RULE_OUT_A_GAIN,
                           ["PassRateHigher"])
        self.assertEqual(got["figures"]["gap"], 1)
        self.assertGreater(got["figures"]["permutation_test_p"], 0.5)
        self.assertLess(got["figures"]["power"], MIN_POWER)

    def test_noise_is_rejected_when_the_run_could_have_shown_a_gain(self):
        # At 3 rounds this set's power was 0.81 with its shares taken as true; a task that passed 3 of 3 may still
        # fail, so it is now 0.15 there, and 15 rounds show what 3 did not.
        self.verdict(synthetic(NOISE_ON_A_STEADY_SET), Verdict.INCONCLUSIVE, VerdictReason.TOO_LITTLE_POWER_TO_RULE_OUT_A_GAIN,
                     ["PassRateHigher"])
        got = self.verdict(synthetic(NOISE_ON_A_STEADY_SET_15_ROUNDS), Verdict.REJECTED, VerdictReason.NO_PASS_RATE_GAIN,
                           ["PassRateHigher"])
        self.assertEqual(got["figures"]["gap"], 1)
        self.assertGreaterEqual(got["figures"]["power"], MIN_POWER)

    def test_a_lower_pass_rate_that_the_test_shows_is_rejected_whatever_the_power(self):
        self.verdict(synthetic(steady(8, 8) + [("PPP", "FFF")] * 8), Verdict.REJECTED, VerdictReason.PASS_RATE_LOWER,
                     ["PassRateHigher"])
        lower_on_a_noisy_set = NOISE_LIKE_ZARR[:-1] + [("PPP", "FFF")] * 3
        got = self.verdict(synthetic(lower_on_a_noisy_set), Verdict.REJECTED, VerdictReason.PASS_RATE_LOWER, ["PassRateHigher"])
        self.assertLess(got["figures"]["power"], MIN_POWER)

    def test_a_gain_the_test_cannot_tell_from_noise_is_inconclusive(self):
        fifteen_rounds = ([("P" * 15, "P" * 15)] * 12 + [("F" * 15, "F" * 15)] * 11
                          + [("F" * 15, "PP" + "F" * 13)])
        got = self.verdict(synthetic(fifteen_rounds), Verdict.INCONCLUSIVE, VerdictReason.GAIN_NOT_ESTABLISHED,
                           ["PassRateHigher"])
        self.assertAlmostEqual(got["figures"]["permutation_test_p"], round(2 * comb(15, 2) / comb(30, 2), 6))
        self.assertNotIn("More rounds", got["explanation"])

    def test_gain_at_a_higher_cost_is_rejected(self):
        c = synthetic(steady(8, 8) + [("FFF", "PPP")] * 8, cost=(0.02, 0.03))
        self.verdict(c, Verdict.REJECTED, VerdictReason.PASS_RATE_HIGHER_COST_HIGHER, ["CostNotHigher"])

    def test_a_cost_rise_carried_by_one_task_does_not_reject(self):
        c = synthetic(steady(8, 8) + [("FFF", "PPP")] * 8, fix_cost_of_task={0: 0.20})
        got = self.verdict(c, Verdict.ACCEPTED, VerdictReason.PASS_RATE_HIGHER_COST_NOT_HIGHER, [])
        self.assertGreater(got["figures"]["cost_change"], 0.05)
        self.assertEqual((got["figures"]["tasks_cost_higher"], got["figures"]["tasks_cost_lower"]), (1, 0))

    def test_same_pass_rate_at_a_lower_cost_is_named_only_when_the_run_could_have_shown_a_gain(self):
        fifteen_rounds = [("P" * 15, "P" * 15)] * 12 + [("F" * 15, "F" * 15)] * 12
        self.verdict(synthetic(fifteen_rounds, cost=(0.03, 0.02)), Verdict.REJECTED, VerdictReason.SAME_PASS_RATE_LOWER_COST,
                     ["PassRateHigher"])
        self.verdict(synthetic(NOISE_LIKE_ZARR, cost=(0.03, 0.02)), Verdict.INCONCLUSIVE,
                     VerdictReason.TOO_LITTLE_POWER_TO_RULE_OUT_A_GAIN, ["PassRateHigher"])

    def test_too_little_data_is_inconclusive(self):
        effect = [("FFF", "PPP")] * 8
        got = self.verdict(synthetic(steady(4, 4) + effect), Verdict.INCONCLUSIVE, VerdictReason.TOO_FEW_TASKS, ["EnoughTasks"])
        self.assertIsNone(got["figures"]["power"])
        one_round = [(a[:1], b[:1]) for a, b in steady(8, 8) + effect]
        self.verdict(synthetic(one_round), Verdict.INCONCLUSIVE, VerdictReason.TOO_FEW_ROUNDS, ["EnoughRounds"])
        errored = steady(8, 8) + [("FFF", "P--")] * 8
        self.verdict(synthetic(errored), Verdict.INCONCLUSIVE, VerdictReason.TOO_FEW_MATCHED_CELLS, ["EnoughMatchedCells"])

    def test_arms_told_different_statement_kinds_are_not_judged_against_each_other(self):
        tasks = synthetic_tasks(steady(8, 8) + [("FFF", "PPP")] * 8)
        for task in tasks:
            for attempt in task["attempts"]:
                if attempt["label"] == FIX:
                    attempt["statement_kind"] = "PullRequestWithInterface"
        got = self.verdict(comparison(tasks, [BASE, FIX]), Verdict.INCONCLUSIVE, VerdictReason.SETTINGS_DIFFER, ["SameSettings"])
        self.assertIn("statement_kind", got["conditions"][0]["detail"])

    def test_arms_told_another_statement_at_a_task_are_not_judged_against_each_other(self):
        # As `recheck` or `rewrite` changing a task's statement between the attempts: one kind, another text.
        tasks = synthetic_tasks(steady(8, 8) + [("FFF", "PPP")] * 8)
        got = judge(comparison(tasks, [BASE, FIX]))
        self.assertIn("remote flags, limits, statement text at 24 tasks", got["conditions"][0]["detail"])
        for task in tasks:
            for attempt in task["attempts"]:
                attempt["statement_sha256"] = sha256_of(task["id"])
        self.verdict(comparison(tasks, [BASE, FIX]), Verdict.ACCEPTED, VerdictReason.PASS_RATE_HIGHER_COST_NOT_HIGHER, [])
        tasks[20]["attempts"][-1]["statement_sha256"] = sha256_of("after a recheck")
        c = comparison(tasks, [BASE, FIX])
        self.assertEqual((c["told"]["tasks_differing"], c["told"]["tasks_mixed"]), (["synthetic-20"], {BASE: [], FIX: ["synthetic-20"]}))
        got = self.verdict(c, Verdict.INCONCLUSIVE, VerdictReason.SETTINGS_DIFFER, ["SameSettings"])
        self.assertIn("statement text (synthetic-20)", got["conditions"][0]["detail"])
        self.assertIn("told another statement than another arm: synthetic-20", render_comparison(c))

    def test_when_the_kind_is_the_fix_each_arm_is_told_one_statement_per_task(self):
        tasks = synthetic_tasks(steady(8, 8) + [("FFF", "PPP")] * 8)
        for task in tasks:
            for attempt in task["attempts"]:
                attempt["statement_kind"] = "TicketRewritten" if attempt["label"] == FIX else "PullRequestWithInterface"
                attempt["variant"] = {"name": "none"}
                attempt["statement_sha256"] = sha256_of(f"{attempt['statement_kind']} of {task['id']}")
        self.verdict(comparison(tasks, [BASE, FIX]), Verdict.ACCEPTED, VerdictReason.PASS_RATE_HIGHER_COST_NOT_HIGHER, [])
        tasks[0]["attempts"][-1]["statement_sha256"] = sha256_of("a rewrite made from another template")
        self.verdict(comparison(tasks, [BASE, FIX]), Verdict.INCONCLUSIVE, VerdictReason.SETTINGS_DIFFER, ["SameSettings"])

    def test_the_rewritten_ticket_is_judged_as_the_fix_against_the_ticket_as_written_with_one_variant(self):
        tasks = synthetic_tasks(steady(8, 8) + [("FFF", "PPP")] * 8)
        for task in tasks:
            for attempt in task["attempts"]:
                attempt["statement_kind"] = "TicketRewritten" if attempt["label"] == FIX else "PullRequestWithInterface"
        self.verdict(comparison(tasks, [BASE, FIX]), Verdict.INCONCLUSIVE, VerdictReason.SETTINGS_DIFFER, ["SameSettings"])
        for task in tasks:
            for attempt in task["attempts"]:
                attempt["variant"] = {"name": "none"}
        got = self.verdict(comparison(tasks, [BASE, FIX]), Verdict.ACCEPTED, VerdictReason.PASS_RATE_HIGHER_COST_NOT_HIGHER, [])
        self.assertIn("the statement kind is the fix", got["conditions"][0]["detail"])
        # The other order is two kinds, never a fix.
        self.verdict(comparison(tasks, [FIX, BASE]), Verdict.INCONCLUSIVE, VerdictReason.SETTINGS_DIFFER, ["SameSettings"])

    def test_the_reruns_and_errored_attempts_of_each_arm_are_reported(self):
        tasks = synthetic_tasks(steady(8, 8) + [("FFF", "PPP")] * 8)
        attempts = tasks[0]["attempts"]
        attempts.append({**attempts[-1], "id": "attempt-rerun", "replaces": attempts[-1]["id"]})
        attempts[-2]["status"] = {"state": "Errored", "reason": "AgentCrashed"}
        n = judge(comparison(tasks, [BASE, FIX]))["figures"]["not_judged"]
        self.assertEqual((n["counted_reruns"], n["errored_by_reason"]), ({BASE: 0, FIX: 1}, {BASE: {}, FIX: {"AgentCrashed": 1}}))

    def test_a_subgroup_is_judged_by_the_same_rule_with_its_own_task_minimum(self):
        subgroup = synthetic([("FFF", "PPP")] * 3 + [("FFF", "FFF")])
        self.verdict(subgroup, Verdict.INCONCLUSIVE, VerdictReason.TOO_FEW_TASKS, ["EnoughTasks"])
        self.verdict(subgroup, Verdict.ACCEPTED, VerdictReason.PASS_RATE_HIGHER_COST_NOT_HIGHER, [], MIN_SUBGROUP_TASKS)
        self.verdict(synthetic([("FFF", "PPP")]), Verdict.INCONCLUSIVE, VerdictReason.TOO_FEW_TASKS, ["EnoughTasks"],
                     MIN_SUBGROUP_TASKS)

    def test_a_run_that_stopped_early_is_never_accepted(self):
        accepted = judge(synthetic(steady(8, 8) + [("FFF", "PPP")] * 8))
        got = not_completed(accepted, "The run ended StoppedByBudget before every attempt was started")
        self.assertEqual((got["verdict"], got["reason"]), (Verdict.INCONCLUSIVE, VerdictReason.RUN_NOT_COMPLETED))


class FixFilesOfTheResult(unittest.TestCase):
    def test_an_added_line_whose_text_starts_with_two_plus_signs_is_kept(self):
        patch = ("diff --git a/AGENTS.md b/AGENTS.md\n--- a/AGENTS.md\n+++ b/AGENTS.md\n@@ -1 +1,3 @@\n line\n"
                 "+++ a counter goes up by one\n+plain\n")
        self.assertEqual(added_lines(Variant("made-up", patch, "0" * 64, ["AGENTS.md"])),
                         [{"path": "AGENTS.md", "added": ["++ a counter goes up by one", "plain"]}])


class ALabelIsToldOneStatementPerTask(unittest.TestCase):
    def test_a_label_takes_no_attempt_told_another_statement_than_its_attempts_at_the_task(self):
        def task(task_id: str, *attempts: tuple[str, str | None]) -> dict:
            told = [{"label": label, **({"statement_sha256": sha256_of(text)} if text else {})} for label, text in attempts]
            return {"id": task_id, "statement": {"kind": "PullRequestWithInterface", "text": "after recheck"}, "attempts": told}

        tasks = {t["id"]: t for t in [task("changed", ("pilot", "before recheck"), ("other", "after recheck")),
                                      task("same", ("pilot", "after recheck")),
                                      task("from-before", ("pilot", None)),
                                      task("never-run")]}
        self.assertEqual(told_otherwise(tasks, list(tasks), "pilot", None), ["changed", "from-before"])
        self.assertEqual(told_otherwise(tasks, list(tasks), "other", None), [])


class WorkingSetTrustMap(unittest.TestCase):
    """Issue #139, part 4: a trust map of the working set under one label, for a run with no held-out arm."""

    LABEL = "opus-working"

    def run_dir(self) -> RunPaths:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        paths = RunPaths(Path(directory.name) / "made-up__repo" / "v1")
        paths.tasks.mkdir(parents=True)
        # Five tasks in app/core, one passed on one attempt of two; one in app/api; one whose attempts all errored.
        working = [("app/core", "PP")] * 4 + [("app/core", "PF"), ("app/api", "FF"), ("app/core", "--")]
        tasks = []
        for i, (area, pattern) in enumerate(working):
            attempts = [{"id": f"attempt-{n}", "label": self.LABEL, "number": n, "model": "made-up-model",
                         "status": {"state": "Errored", "reason": "AgentTimeout"} if letter == "-" else
                         {"state": "Graded", "outcome": "Pass" if letter == "P" else "Fail"},
                         "history": [{"at": f"2026-11-1{n}T00:00:00+00:00"}]}
                        for n, letter in enumerate(pattern, start=1)]
            tasks.append({"id": f"working-{i}", "status": {"state": "Validated"}, "attempts": attempts,
                          "changes": [{"kind": "source", "path": f"{area}/x.py"}]})
        tasks += [{"id": f"held-out-{i}", "status": {"state": "Validated"}, "attempts": [],
                   "changes": [{"kind": "source", "path": "app/core/x.py"}]} for i in range(2)]
        for task in tasks:
            paths.task_file(task["id"]).write_text(json.dumps(task))
        paths.run_file.write_text(json.dumps({
            "repo": "made-up/repo", "run_id": "v1", "mine": {"merged_prs": 20},
            "split": {"working": [t["id"] for t in tasks[:7]], "held_out": ["held-out-0", "held-out-1"]}}))
        return paths

    def test_the_trust_map_counts_the_working_set_and_every_held_out_value_stays_pending(self):
        out = result(self.run_dir(), self.LABEL, None, TrustMapSet.WORKING_SET)
        data, detail = out["data"], out["detail"]
        rows = {row["area"]: row["measurements"] for row in data["trustMap"]}
        self.assertEqual(rows["app/core"]["BeforeFix"], {"kind": "Measured", "passed": 4, "total": 5})
        self.assertEqual(rows["app/api"]["BeforeFix"], {"kind": "TooFewTasks", "passed": 0, "total": 1, "needed": 5})
        self.assertEqual(rows["app/core"]["AfterFix"], {"kind": "Pending"})
        self.assertEqual(data["prove"]["heldOut"]["before"], {"passed": {"kind": "Pending"}, "total": {"kind": "Pending"}})
        self.assertEqual(data["costPerTask"]["before"], {"kind": "Pending"})
        self.assertEqual(data["outcomes"], ["Pass"] * 4 + ["Fail", "Fail", "NeverGraded"])
        self.assertEqual(detail["trust_map"], {"set": "WorkingSet", "label": self.LABEL, "models": ["made-up-model"],
                                               "attempts_per_task": 2, "last_attempt_at": "2026-11-12T00:00:00+00:00"})
        self.assertNotIn("Fails", [check["state"] for check in detail["site_checks"]])

    def test_a_cause_file_made_while_a_grade_counted_leaves_out_the_task_whose_grades_are_now_outdated(self):
        """Issue #696: cloud-custodian's causes.json lists 10634, whose two Fail grades were made before `recheck`
        validated the task again (review B3), and `result` refused every run on it. The task is now named and left out
        of its group, and a group left empty goes; a listed task that passed is still refused."""
        paths = self.run_dir()
        task = json.loads(paths.task_file("working-5").read_text())
        task["history"] = [{"step": "revalidate", "at": "2026-11-20T00:00:00+00:00"},
                           {"step": "accept", "at": "2026-11-20T00:10:00+00:00"}]
        paths.task_file("working-5").write_text(json.dumps(task))
        unnamed = {"kind": "Unnamed"}
        causes = paths.run_dir / "causes.json"
        causes.write_text(json.dumps({"clusters": [{"area": "app/core", "tasks": ["working-4"], "cause": unnamed},
                                                   {"area": "app/api", "tasks": ["working-5"], "cause": unnamed}]}))

        out = result(paths, self.LABEL, None, TrustMapSet.WORKING_SET)
        self.assertEqual(out["data"]["outcomes"], ["Pass"] * 4 + ["Fail", "Pending", "NeverGraded"])
        self.assertEqual(out["data"]["clusters"], [{"area": "app/core", "failures": {"kind": "Measured", "value": 1},
                                                    "cause": unnamed}])
        self.assertEqual(out["detail"]["causes_left_out"], [{"task": "working-5", "area": "app/api", "reason": "GradeOutdated"}])
        self.assertIn("left out of its causes.json group app/api: working-5", render_result(paths, out))
        self.assertNotIn("Fails", [check["state"] for check in out["detail"]["site_checks"]])

        causes.write_text(json.dumps({"clusters": [{"area": "app/core", "tasks": ["working-4", "working-0"], "cause": unnamed}]}))
        with self.assertRaisesRegex(ResultRefused, "working-0 is not a failed working-set task"):
            result(paths, self.LABEL, None, TrustMapSet.WORKING_SET)

    def test_a_working_set_trust_map_is_refused_beside_a_held_out_arm(self):
        with self.assertRaises(ResultRefused):
            result(self.run_dir(), self.LABEL, "heldout-none", TrustMapSet.WORKING_SET)


class PlannedCells(unittest.TestCase):
    """Issue #68, items 2 and 3: the set is judged whole, at rounds fixed in advance, whoever ran the attempts."""

    def run_dir(self, patterns: list[tuple[str, str]]) -> RunPaths:
        return stored_run(self, synthetic_tasks(patterns))

    def judged(self, paths: RunPaths, rounds: int | None = 3, tasks_file: Path | None = None) -> dict:
        return prove(paths, BASE, FIX, None, planned(paths, BASE, FIX, rounds, before_run=False), tasks_file)

    def test_a_set_run_in_part_gets_no_verdict(self):
        """Before the fix this was Accepted "on 20 held-out tasks": the 6 tasks that never ran were not seen."""
        ran = steady(9, 8) + [("FFF", "PPP")] * 3
        paths = self.run_dir(ran + [("   ", "   ")] * 6)
        self.assertEqual(judge(synthetic(ran))["verdict"], Verdict.ACCEPTED)
        got = self.judged(paths)
        self.assertEqual((got["verdict"], got["reason"]), (Verdict.INCONCLUSIVE, VerdictReason.RUN_NOT_COMPLETED))
        self.assertEqual((got["figures"]["cells"], got["figures"]["matched_cells"]), (78, 60))
        self.assertEqual(got["comparison"]["cells_without_attempt"], {BASE: 18, FIX: 18})
        self.assertIn("78 planned cells (26 held-out tasks in 3 rounds), 18 have no attempt", got["explanation"])
        # A data condition failed, so the run has no power to report, and the verdict line says so.
        self.assertIn("verdict: Inconclusive (RunNotCompleted), power -\n", render(got))

    def test_a_round_that_one_arm_never_ran_gets_no_verdict(self):
        got = self.judged(self.run_dir(steady(9, 8) + [("FFF", "PPP")] * 3 + [("PPP", "PP ")]))
        self.assertEqual(got["reason"], VerdictReason.RUN_NOT_COMPLETED)
        self.assertEqual(got["comparison"]["cells_without_attempt"], {BASE: 0, FIX: 1})

    def test_a_subgroup_stated_in_a_file_is_judged_as_a_subgroup_and_the_set_is_not(self):
        paths = self.run_dir(steady(9, 8) + [("FFF", "PPP")] * 3 + [("   ", "   ")] * 6)
        tasks_file = paths.run_dir / "subgroup.txt"
        tasks_file.write_text("\n".join(f"synthetic-{i}" for i in range(20)) + "\nnot-a-task\n")
        got = self.judged(paths, tasks_file=tasks_file)
        self.assertEqual(got["reason"], VerdictReason.RUN_NOT_COMPLETED)
        self.assertEqual(got["subgroup"]["verdict"], Verdict.ACCEPTED)
        self.assertEqual((len(got["subgroup"]["task_ids"]), got["subgroup"]["ids_not_counted"]), (20, ["not-a-task"]))

    def test_a_complete_set_is_judged_and_rounds_past_the_plan_are_not(self):
        complete = steady(12, 11) + [("FFF", "PPP")]
        at_three = self.judged(self.run_dir(complete))
        self.assertEqual(at_three["reason"], VerdictReason.TOO_LITTLE_POWER_TO_RULE_OUT_A_GAIN)
        self.assertEqual(at_three["plan"]["kind"], PlanKind.STATED_AT_JUDGING)
        # Arunjay, 2026-11-19 (decision 177): the power is reported beside the verdict.
        self.assertLess(at_three["figures"]["power"], MIN_POWER)
        self.assertIn(f"verdict: Inconclusive (TooLittlePowerToRuleOutAGain), power {at_three['figures']['power']:.2f}\n",
                      render(at_three))
        with_more_rounds = self.judged(self.run_dir([(a + a[0] * 7, b + b[0] * 7) for a, b in complete]))
        self.assertEqual(with_more_rounds["reason"], VerdictReason.TOO_LITTLE_POWER_TO_RULE_OUT_A_GAIN)
        self.assertEqual(with_more_rounds["figures"], at_three["figures"])
        self.assertEqual(with_more_rounds["comparison"]["attempts_outside_planned_rounds"], {BASE: 168, FIX: 168})

    def test_a_plan_recorded_before_the_run_fixes_the_rounds(self):
        paths = self.run_dir([("   ", "   ")] * 24)
        plan = planned(paths, BASE, FIX, 5, before_run=True)
        self.assertEqual((plan["kind"], plan["rounds"], plan["held_out_tasks"]), (PlanKind.RECORDED_BEFORE_RUN, 5, 24))
        self.assertEqual(planned(paths, BASE, FIX, None, before_run=True), plan)
        self.assertEqual(planned(paths, BASE, FIX, 5, before_run=False), plan)
        with self.assertRaisesRegex(ProveRefused, "planned with 5 rounds"):
            planned(paths, BASE, FIX, 6, before_run=True)
        with self.assertRaisesRegex(ProveRefused, "planned against the baseline"):
            planned(paths, "another-baseline", FIX, 5, before_run=False)

    def test_arms_that_ran_with_no_recorded_plan_are_marked(self):
        paths = self.run_dir(steady(12, 12))
        plan = planned(paths, BASE, FIX, None, before_run=True)
        self.assertEqual((plan["kind"], plan["rounds"]), (PlanKind.STATED_AT_JUDGING, 3))
        self.assertFalse((paths.run_dir / "prove-plans.json").exists())

    def rewrite_run_dir(self, refused_input: str | None = None) -> tuple[RunPaths, list[str]]:
        """The ticket as written against the rewritten ticket, both with no variant: 20 tasks that ran, and 3 whose
        rewrite was refused, so the fix arm never ran on them while the baseline did."""
        paths = self.run_dir(steady(8, 8) + [("FFF", "PPP")] * 4 + [("PPP", "   ")] * 3)
        refused = []
        for task in load_tasks(paths):
            task["prompt"] = {"title": f"Change {task['id']}", "body": "Load every name."}
            for attempt in task["attempts"]:
                attempt["variant"] = {"name": "none"}
                attempt["statement_kind"] = "TicketRewritten" if attempt["label"] == FIX else "PullRequestWithInterface"
            if not any(a["label"] == FIX for a in task["attempts"]):
                task["ticket_rewrite"] = {"state": "Refused", "detail": "LeaksFix: score 1.0",
                                          "input_sha256": refused_input or rewrite_input_sha256(task)}
                refused.append(task["id"])
            paths.task_file(task["id"]).write_text(json.dumps(task))
        return paths, refused

    def test_a_task_whose_rewrite_was_refused_is_left_out_of_both_arms_by_name_and_not_counted_as_unmatched(self):
        """Before the fix prove refused a fix arm with no variant, and the 9 cells of the refused tasks were unmatched."""
        paths, refused = self.rewrite_run_dir()
        tasks_file = paths.run_dir / "subgroup.txt"
        tasks_file.write_text("\n".join(["synthetic-16", "synthetic-17", refused[0], "not-a-task"]) + "\n")
        got = self.judged(paths, tasks_file=tasks_file)
        self.assertEqual((got["verdict"], got["reason"]), (Verdict.ACCEPTED, VerdictReason.PASS_RATE_HIGHER_COST_NOT_HIGHER))
        self.assertEqual(got["rewrite_refused"], [{"task": t, "detail": "LeaksFix: score 1.0"} for t in refused])
        self.assertEqual((got["figures"]["cells"], got["figures"]["matched_cells"], got["comparison"]["unmatched_cells"]),
                         (60, 60, []))
        sub = got["subgroup"]
        self.assertEqual((sub["task_ids"], sub["ids_rewrite_refused"], sub["ids_not_counted"]),
                         (["synthetic-16", "synthetic-17"], [refused[0]], ["not-a-task"]))
        self.assertIn(f"left out of both arms, their ticket rewrite was Refused: {refused[0]} (LeaksFix: score 1.0)",
                      render(got))
        shown = compare(paths, [BASE, FIX])
        self.assertEqual((shown["rewrite_refused"], shown["tasks"], shown["cells"]), (got["rewrite_refused"], 20, 60))
        self.assertIn(f"left out of every arm, their ticket rewrite was Refused: {refused[0]}", render_comparison(shown))

    def test_a_refusal_counts_while_an_arm_is_told_the_rewrite_and_by_when_it_was_made_not_by_the_template_of_now(self):
        # A template edited after the run: the stored refusal was still made before any attempt at its task.
        stale, refused = self.rewrite_run_dir(refused_input="0" * 64)
        self.assertEqual([r["task"] for r in self.judged(stale)["rewrite_refused"]], refused)
        # A refusal made after the baseline ran at the task could have been chosen with its outcomes seen.
        late, refused = self.rewrite_run_dir()
        for task_id in refused:
            task = json.loads(late.task_file(task_id).read_text())
            task["attempts"][0]["history"] = [{"at": "2026-11-17T10:00:00+00:00"}]
            task["ticket_rewrite"]["at"] = "2026-11-17T11:00:00+00:00"
            late.task_file(task_id).write_text(json.dumps(task))
        got = self.judged(late)
        self.assertEqual((got["reason"], got["rewrite_refused"]), (VerdictReason.RUN_NOT_COMPLETED, []))
        self.assertEqual(got["comparison"]["cells_without_attempt"], {BASE: 0, FIX: 9})
        # A task the fix arm was told the rewrite at is never left out, whatever its rewrite is now.
        ran, _ = self.rewrite_run_dir()
        task = json.loads(ran.task_file("synthetic-0").read_text())
        task["ticket_rewrite"] = {"state": "Refused", "detail": "LeaksFix: score 1.0", "input_sha256": rewrite_input_sha256(task)}
        ran.task_file("synthetic-0").write_text(json.dumps(task))
        self.assertNotIn("synthetic-0", [r["task"] for r in self.judged(ran)["rewrite_refused"]])
        paths, _ = self.rewrite_run_dir()
        for task in load_tasks(paths):
            for attempt in task["attempts"]:
                attempt["statement_kind"] = "PullRequestWithInterface"
                attempt["variant"] = {"name": "none" if attempt["label"] == BASE else "made-up-fix"}
            paths.task_file(task["id"]).write_text(json.dumps(task))
        got = self.judged(paths)
        self.assertEqual((got["reason"], got["rewrite_refused"]), (VerdictReason.RUN_NOT_COMPLETED, []))
        self.assertEqual(compare(paths, [BASE, FIX])["rewrite_refused"], [])

    def test_the_plan_is_three_rounds_with_their_power_beside_it(self):
        # Arunjay, 2026-11-19 (decision 177): a proof runs 3 rounds, capped by cost, whatever its power. From a 3-round
        # baseline shaped like zarr-python's, 3 rounds have a power below 0.8, so the proof can accept a fix and cannot
        # say that one has no gain. Before, the plan searched 2 to 10 rounds and named none.
        paths = self.run_dir([(a, "   ") for a, _ in NOISE_LIKE_ZARR])
        with mock.patch("blamingo_engine.prove.POWER_RUNS", 300):
            got = plan_proof(paths, BASE)
        self.assertEqual(DEFAULT_ROUNDS, 3)
        self.assertEqual((got["rounds"], got["tasks"], got["held_out_tasks"], got["tasks_varying"]), (3, 26, 26, 5))
        self.assertNotIn("rounds_needed", got)
        self.assertNotIn("rows", got)
        self.assertLess(got["power"]["NeverToAlways"], MIN_POWER)
        # The baseline Graded every held-out cell of its arm, so the proof runs the fix arm's 78.
        self.assertEqual((got["attempts_to_run"], got["expected_cost_usd"], got["max_cost_usd"]), (78, round(78 * 0.02, 2), None))
        shown = render_plan(got)
        self.assertIn(f"3 rounds: power {got['power']['NeverToAlways']:.2f} for NeverToAlways", shown)
        self.assertIn("Inconclusive(TooLittlePowerToRuleOutAGain)", shown)
        self.assertNotIn("No number of rounds", shown)

    def test_the_plan_is_refused_only_when_the_cost_cap_cannot_pay_for_its_three_rounds(self):
        paths = self.run_dir([(a, "   ") for a, _ in NOISE_LIKE_ZARR])
        with mock.patch("blamingo_engine.prove.POWER_RUNS", 100):
            self.assertEqual(plan_proof(paths, BASE, max_cost=1.56)["max_cost_usd"], 1.56)
            with self.assertRaisesRegex(ProveRefused, r"--max-cost \$1\.55 does not pay for the 78 attempts of a proof of 3 "
                                                      r"rounds, expected to cost \$1\.56"):
                plan_proof(paths, BASE, max_cost=1.55)
            unmeasured = synthetic_tasks([(a, "   ") for a, _ in NOISE_LIKE_ZARR])
            for task in unmeasured:
                for attempt in task["attempts"]:
                    attempt["cost"] = {"kind": "Unknown"}
            unmeasured_run = stored_run(self, unmeasured)
            self.assertIsNone(plan_proof(unmeasured_run, BASE)["expected_cost_usd"])
            with self.assertRaisesRegex(ProveRefused, "no attempt of heldout-none has a measured cost"):
                plan_proof(unmeasured_run, BASE, max_cost=100.0)

    def test_the_plan_counts_the_cells_of_a_task_whose_baseline_attempts_all_errored(self):
        # 20 held-out tasks graded in 3 rounds and 5 whose 2 attempts both errored: prove runs every cell of the 5 in
        # both arms. Before issue #233 the 5 were in no count, so 3 rounds were priced at 120 attempts less 60 Graded.
        paths = self.run_dir(steady(10, 10) + [("--", "  ")] * 5)
        got = plan_proof(paths, BASE)
        self.assertEqual((got["tasks"], got["held_out_tasks"], got["attempts_to_run"]), (20, 25, 25 * 3 * 2 - 60))
        with self.assertRaisesRegex(ProveRefused, "ran with a variant"):
            plan_proof(self.run_dir(NOISE_LIKE_ZARR), FIX)


def on_the_gate(patterns: list[tuple[str, str]]) -> list[dict]:
    """Tasks whose letters are the merge gate's: every Graded attempt passes the hidden tests, and its gate passed
    where the letter is P and failed where it is F."""
    tasks = synthetic_tasks(patterns)
    for task in tasks:
        for attempt in task["attempts"]:
            if attempt["status"]["state"] == "Graded":
                attempt["gate_check"] = {"state": "Passed" if attempt["status"]["outcome"] == "Pass" else "Failed"}
                attempt["status"] = {"state": "Graded", "outcome": "Pass"}
    return tasks


def planned_then_run(test: unittest.TestCase, tasks: list[dict], outcome: JudgedOutcome) -> RunPaths:
    """A made-up run whose plan was recorded before either arm ran: the attempts are added after it, queued later."""
    paths = stored_run(test, [{**t, "attempts": []} for t in tasks])
    planned(paths, BASE, FIX, 3, True, outcome)
    for task in tasks:
        task["attempts"] = [{**a, "history": [{"at": "2999-01-01T00:00:00+00:00"}]} for a in task["attempts"]]
        paths.task_file(task["id"]).write_text(json.dumps(task))
    return paths


AGENTS_PATCH = ("diff --git a/AGENTS.md b/AGENTS.md\nnew file mode 100644\n--- /dev/null\n+++ b/AGENTS.md\n"
                "@@ -0,0 +1 @@\n+Add a release note.\n")


class ProveLikeIssue190(unittest.TestCase):
    """Issue #157: the proof of #190 as the `prove` command, on made-up arms. Before the fix each test failed."""

    GATE_GAIN = steady(8, 8) + [("FFF", "PPP")] * 8

    def variants_dir(self) -> None:
        """Made-up variants in a folder of their own: a stand-in that removes a doc, the stand-in with a fix on top,
        and a fix that does not remove the doc."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        folder = Path(directory.name) / "variants"
        folder.mkdir()
        for name, suffix, text in (("stand-in", ".remove", "docs/rule.md\n"), ("stand-in-fix", ".remove", "docs/rule.md\n"),
                                   ("stand-in-fix", ".patch", AGENTS_PATCH), ("other-fix", ".patch", AGENTS_PATCH)):
            (folder / f"{name}{suffix}").write_text(text)
        patcher = mock.patch.object(variants, "ENGINE_DIR", Path(directory.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def with_variants(self, tasks: list[dict], base: str, fix: str) -> list[dict]:
        for task in tasks:
            for attempt in task["attempts"]:
                attempt["variant"] = variants.load_variant(base if attempt["label"] == BASE else fix).record()
        return tasks

    def test_prove_judges_the_outcome_it_is_given_and_records_it(self):
        paths = stored_run(self, on_the_gate(self.GATE_GAIN))
        on_tests = prove(paths, BASE, FIX, None, planned(paths, BASE, FIX, 3, before_run=False))
        self.assertEqual((on_tests["outcome"], on_tests["figures"]["gap"]), (JudgedOutcome.TESTS, 0))
        plan = planned(paths, BASE, FIX, 3, before_run=False, outcome=JudgedOutcome.GATE)
        got = prove(paths, BASE, FIX, None, plan)
        self.assertEqual((got["verdict"], got["reason"]), (Verdict.ACCEPTED, VerdictReason.PASS_RATE_HIGHER_COST_NOT_HIGHER))
        self.assertEqual((got["outcome"], got["plan"]["outcome"], got["comparison"]["outcome"]), (JudgedOutcome.GATE,) * 3)
        self.assertEqual(got["figures"]["attempts_passed"], {BASE: 24, FIX: 48})
        self.assertIn("outcome judged: Gate", render(got))
        # An accept is unchanged, and its power is reported beside it too.
        self.assertIn(f"verdict: Accepted (PassRateHigherCostNotHigher), power {got['figures']['power']:.2f}\n", render(got))

    def test_an_attempt_told_a_gated_tool_is_missing_is_set_aside_in_both_arms(self):
        # Issue #234: in the CI lint image `/opt/venv/bin/python -m mypy` said `No module named mypy`, so the gate of
        # such an attempt measured the image's trap, not the agent. Issue #256: whatever its gate said.
        tasks = on_the_gate(self.GATE_GAIN)
        told = {"line": "/opt/venv/bin/python -m mypy", "output_tail": "/opt/venv/bin/python: No module named mypy",
                "seconds": 1.0, "end": {"kind": "Exited", "code": 1}}
        ran = {"line": "mypy", "output_tail": "Success: no issues found in 200 source files", "seconds": 9.0,
               "end": {"kind": "Exited", "code": 0}}
        def fail(attempt: dict, checks: list[str], calls: list[dict]) -> None:
            attempt["gate_check"] = {"state": "Failed", "checks": [{"name": n, "outcome": "Failed"} for n in checks]}
            attempt["shell_calls"] = calls
        tasks[-1]["gate"] = {"checks": [{"name": "mypy", "applies": True}, {"name": "release-note", "applies": True}]}
        last = [a for a in tasks[-1]["attempts"] if a["label"] == BASE]
        fail(last[0], ["mypy"], [told])                       # set aside
        fail(last[1], ["mypy", "release-note"], [told])       # set aside: the rule reads no outcome
        fail(last[2], ["mypy"], [told, ran])                  # mypy ran later: counted
        paths = stored_run(self, tasks)
        plan = planned(paths, BASE, FIX, 3, before_run=False, outcome=JudgedOutcome.GATE)
        whole = prove(paths, BASE, FIX, None, plan)
        got = prove(paths, BASE, FIX, None, plan, set_aside=SetAside.TOOL_TOLD_MISSING)
        self.assertEqual([(a["label"], a["gate"], a["told_missing"]) for a in got["set_aside"]["attempts"]],
                         [(BASE, "Failed", ["mypy"])] * 2)
        self.assertEqual((whole["figures"]["matched_cells"], got["figures"]["matched_cells"]), (72, 70))
        self.assertEqual(got["figures"]["attempts_passed"], {BASE: 24, FIX: 46}, "the cells are left out of both arms")
        self.assertIn("set aside after the run by the rule ToolToldMissing, in both arms alike", render(got))
        self.assertNotIn("set_aside", whole)
        with self.assertRaisesRegex(ProveRefused, "--set-aside reads the gate"):
            prove(paths, BASE, FIX, None, planned(paths, BASE, FIX, 3, before_run=False),
                  set_aside=SetAside.TOOL_TOLD_MISSING)

    def test_a_plan_recorded_before_the_run_fixes_the_outcome(self):
        paths = stored_run(self, on_the_gate([("   ", "   ")] * len(self.GATE_GAIN)))
        plan = planned(paths, BASE, FIX, 3, before_run=True, outcome=JudgedOutcome.GATE)
        self.assertEqual((plan["kind"], plan["outcome"]), (PlanKind.RECORDED_BEFORE_RUN, JudgedOutcome.GATE))
        self.assertEqual(planned(paths, BASE, FIX, None, before_run=False)["outcome"], JudgedOutcome.GATE)
        with self.assertRaisesRegex(ProveRefused, "planned with the outcome Gate"):
            planned(paths, BASE, FIX, None, before_run=False, outcome=JudgedOutcome.TESTS)

    def test_the_plan_plans_on_the_pass_shares_of_the_outcome(self):
        paths = stored_run(self, on_the_gate([(a, "   ") for a, _ in NOISE_LIKE_ZARR]))
        on_tests = plan_proof(paths, BASE)
        self.assertEqual((on_tests["outcome"], on_tests["tasks_always_passed"]), (JudgedOutcome.TESTS, 26))
        on_gate = plan_proof(paths, BASE, outcome=JudgedOutcome.GATE)
        self.assertEqual((on_gate["outcome"], on_gate["tasks_never_passed"], on_gate["tasks_always_passed"],
                          on_gate["tasks_varying"]), (JudgedOutcome.GATE, 9, 12, 5))
        self.assertIn("outcome planned: Gate", render_plan(on_gate))

    def test_a_baseline_may_run_with_a_variant_that_the_fix_arm_contains(self):
        self.variants_dir()
        stand_in, with_fix, other = (variants.load_variant(n) for n in ("stand-in", "stand-in-fix", "other-fix"))
        self.assertTrue(variants.contains(with_fix, stand_in))
        self.assertFalse(variants.contains(other, stand_in))
        self.assertFalse(variants.contains(stand_in, with_fix))
        self.assertTrue(variants.contains(variants.Variant("same", AGENTS_PATCH, "", []), other))
        self.assertFalse(variants.contains(variants.Variant("edited", AGENTS_PATCH.replace("release", "changelog"), "", []),
                                           other))
        paths = stored_run(self, self.with_variants(synthetic_tasks(self.GATE_GAIN), "stand-in", "stand-in-fix"))
        plan = planned(paths, BASE, FIX, 3, before_run=False)
        with self.assertRaisesRegex(ProveRefused, "--baseline-variant"):
            prove(paths, BASE, FIX, None, plan)
        got = prove(paths, BASE, FIX, None, plan, baseline_variant="stand-in")
        self.assertEqual(got["verdict"], Verdict.ACCEPTED)
        self.assertEqual((got["baseline_variant"]["name"], got["fix_variant"]["name"]), ("stand-in", "stand-in-fix"))
        self.assertIn("against heldout-none (variant stand-in)", render(got))
        with self.assertRaisesRegex(ProveRefused, "ran with a variant"):
            plan_proof(paths, BASE)
        self.assertEqual(plan_proof(paths, BASE, baseline_variant="stand-in")["baseline_variant"], "stand-in")

    def test_a_fix_arm_whose_variant_does_not_contain_the_baselines_is_refused(self):
        self.variants_dir()
        paths = stored_run(self, self.with_variants(synthetic_tasks(self.GATE_GAIN), "stand-in", "other-fix"))
        with self.assertRaisesRegex(ProveRefused, "does not make every change of the baseline's variant stand-in"):
            prove(paths, BASE, FIX, None, planned(paths, BASE, FIX, 3, before_run=False), baseline_variant="stand-in")
        with self.assertRaisesRegex(ProveRefused, "does not make every change"):
            check_fix_contains(variants.load_variant("stand-in"), variants.load_variant("other-fix"))
        # A stand-in edited after the baseline ran is another repo than the one the baseline ran on.
        paths = stored_run(self, self.with_variants(synthetic_tasks(self.GATE_GAIN), "stand-in", "stand-in-fix"))
        (variants.ENGINE_DIR / "variants" / "stand-in.remove").write_text("docs/rule.md\ndocs/other.md\n")
        with self.assertRaisesRegex(ProveRefused, "changed since"):
            prove(paths, BASE, FIX, None, planned(paths, BASE, FIX, 3, before_run=False), baseline_variant="stand-in")

    def leave_out_file(self, paths: RunPaths, lines: list[str]) -> Path:
        path = paths.run_dir / "left-out.txt"
        path.write_text("# tasks whose statement already states the fix\n" + "\n".join(lines) + "\n")
        return path

    def test_tasks_left_out_by_a_file_with_their_reasons_are_out_of_both_arms_and_the_set_is_judged(self):
        # As #190: 21 tasks ran, and 5 whose statement already states the fix were left out before the arms ran.
        paths = stored_run(self, on_the_gate([("PP", "PP")] * 7 + [("FF", "FF")] * 6 + [("FF", "PP")] * 8
                                             + [("  ", "  ")] * 5))
        left = self.leave_out_file(paths, [f"synthetic-{i} the statement states the release-note rule" for i in range(21, 25)]
                                   + ["synthetic-25   the human change adds no note"])
        whole = prove(paths, BASE, FIX, None, planned(paths, BASE, FIX, 2, False, JudgedOutcome.GATE))
        self.assertEqual(whole["reason"], VerdictReason.RUN_NOT_COMPLETED)
        record = left_out_record(paths, left)
        got = prove(paths, BASE, FIX, None, planned(paths, BASE, FIX, 2, False, JudgedOutcome.GATE, record))
        self.assertEqual((got["verdict"], got["figures"]["tasks"], got["plan"]["held_out_tasks"]), (Verdict.ACCEPTED, 21, 21))
        self.assertEqual(got["left_out"]["tasks"][-1], {"task": "synthetic-25", "reason": "the human change adds no note"})
        self.assertEqual(got["left_out"]["sha256"], hashlib.sha256(left.read_bytes()).hexdigest())
        self.assertIn("left out of both arms by left-out.txt: synthetic-21 (the statement states the release-note rule)",
                      render(got))
        for bad, why in ((["synthetic-21"], "no reason"), (["not-a-task because"], "not a Validated held-out task"),
                         (["synthetic-21 one", "synthetic-21 two"], "more than once")):
            with self.assertRaisesRegex(ProveRefused, why):
                left_out_record(paths, self.leave_out_file(paths, bad))

    def test_a_plan_recorded_before_the_run_fixes_the_tasks_left_out(self):
        paths = stored_run(self, [(t | {"attempts": []}) for t in synthetic_tasks(steady(12, 12))])
        record = left_out_record(paths, self.leave_out_file(paths, ["synthetic-0 its statement states the fix"]))
        plan = planned(paths, BASE, FIX, 3, before_run=True, left_out=record)
        self.assertEqual((plan["held_out_tasks"], plan["left_out"], plan["baseline_attempts_before"]), (23, record, 0))
        self.assertEqual(planned(paths, BASE, FIX, None, before_run=False)["left_out"], record)
        other = left_out_record(paths, self.leave_out_file(paths, ["synthetic-1 another reason"]))
        with self.assertRaisesRegex(ProveRefused, "planned leaving out"):
            planned(paths, BASE, FIX, None, before_run=False, left_out=other)
        with_baseline = stored_run(self, [(t | {"attempts": [a for a in t["attempts"] if a["label"] == BASE]})
                                          for t in synthetic_tasks(steady(12, 12))])
        record = left_out_record(with_baseline, self.leave_out_file(with_baseline, ["synthetic-0 its statement states the fix"]))
        self.assertEqual(plan_proof(with_baseline, BASE, left_out=record)["held_out_tasks"], 23)

    def with_stop_check(self, tasks: list[dict], base: str, fix: str) -> list[dict]:
        for task in tasks:
            for attempt in task["attempts"]:
                attempt["variant"] = {"name": "none"}
                attempt["stop_check"] = base if attempt["label"] == BASE else fix
        return tasks

    def test_a_stop_check_is_judged_as_the_fix_when_it_is_the_one_setting_the_fix_arm_changes(self):
        paths = stored_run(self, self.with_stop_check(on_the_gate(self.GATE_GAIN), "None", "RepoChecks"))
        got = prove(paths, BASE, FIX, None, planned(paths, BASE, FIX, 3, False, JudgedOutcome.GATE))
        self.assertEqual((got["verdict"], got["failed_conditions"]), (Verdict.ACCEPTED, []))
        self.assertIn("the stop check is the fix, None against RepoChecks", got["conditions"][0]["detail"])
        backwards = comparison(self.with_stop_check(on_the_gate(self.GATE_GAIN), "RepoChecks", "None"), [BASE, FIX])
        self.assertEqual(judge(backwards)["reason"], VerdictReason.SETTINGS_DIFFER)
        # A fix arm that changes the stop check and the variant at once tests two things, so neither is the fix.
        tasks = self.with_stop_check(on_the_gate(self.GATE_GAIN), "None", "RepoChecks")
        for attempt in (a for t in tasks for a in t["attempts"] if a["label"] == FIX):
            attempt["variant"] = {"name": "made-up-fix"}
        got = judge(comparison(tasks, [BASE, FIX]))
        self.assertEqual(got["reason"], VerdictReason.SETTINGS_DIFFER)
        self.assertIn("variant, stop_check", got["conditions"][0]["detail"])
        with self.assertRaisesRegex(ProveRefused, "changes none of"):
            same = stored_run(self, self.with_stop_check(on_the_gate(self.GATE_GAIN), "None", "None"))
            prove(same, BASE, FIX, None, planned(same, BASE, FIX, 3, before_run=False))

    def test_the_result_file_reads_a_proof_whose_fix_is_not_a_variant_and_names_its_outcome(self):
        """Before the fix `result` raised KeyError on such a prove.json: its fix variant `none` has no sha256."""
        tasks = self.with_stop_check(on_the_gate(self.GATE_GAIN), "None", "RepoChecks")
        for task in tasks:
            task["changes"] = [{"kind": "source", "path": "app/core/x.py"}]
        paths = planned_then_run(self, tasks, JudgedOutcome.GATE)
        proved = prove(paths, BASE, FIX, None, planned(paths, BASE, FIX, None, False))
        out = result(paths, "baseline", None, TrustMapSet.HELD_OUT)
        self.assertEqual((out["data"]["fix"]["files"], out["detail"]["fix_files"]["state"]), ([], "NoFixVariant"))
        self.assertEqual(out["detail"]["held_out"]["outcome"], JudgedOutcome.GATE)
        # The power is reported beside the verdict in the result too (decision 177).
        self.assertEqual(out["detail"]["held_out"]["power"], proved["figures"]["power"])
        self.assertIn(f"verdict Accepted (PassRateHigherCostNotHigher), power {proved['figures']['power']:.2f}",
                      render_result(paths, out))
        # The site's file names it too, as the optional `heldOutOutcome` of RunData.
        self.assertEqual(json.loads((paths.run_dir / "result.json").read_text())["heldOutOutcome"], "Gate")

    def test_the_site_checks_count_the_tasks_a_proof_does_not_compare(self):
        """Issue #256, from the site's session: `site_checks` held "prove before total =
        held-out set", which Fails for a proof with tasks left out, where the site checks that the compared and the
        not compared make the held-out set. Before the fix it read Fails here, 24 against 28."""
        tasks = self.with_stop_check(on_the_gate(self.GATE_GAIN + [("   ", "   ")] * 4), "None", "RepoChecks")
        for task in tasks:
            task["changes"] = [{"kind": "source", "path": "app/core/x.py"}]
        paths = stored_run(self, [{**t, "attempts": []} for t in tasks])
        left = self.leave_out_file(paths, [f"synthetic-{i} its statement states the fix" for i in range(24, 28)])
        planned(paths, BASE, FIX, 3, True, JudgedOutcome.GATE, left_out_record(paths, left))
        for task in tasks:
            task["attempts"] = [{**a, "history": [{"at": "2999-01-01T00:00:00+00:00"}]} for a in task["attempts"]]
            paths.task_file(task["id"]).write_text(json.dumps(task))
        self.assertEqual(prove(paths, BASE, FIX, None, planned(paths, BASE, FIX, None, False))["verdict"], Verdict.ACCEPTED)
        checks = {c["name"]: c for c in result(paths, "baseline", None, TrustMapSet.HELD_OUT)["detail"]["site_checks"]}
        compared = checks["prove before total + tasks not compared = held-out set"]
        self.assertEqual((compared["state"], compared["values"]), ("Holds", [24, 4, 28]))
        self.assertEqual(checks["tasks left out by the plan <= tasks not compared"]["values"], [4, 4])
        self.assertEqual([name for name, c in checks.items() if c["state"] == "Fails"], [])


def audit_attempt(label: str, number: int, letter: str, usd: float = 0.02, **extra) -> dict:
    """An attempt as the audit's scripts of issue #232 make them (`~/audit-2026-11-19/audit-stats/lib.py`)."""
    return {"id": f"{label}-{number}", "label": label, "number": number, "model": "synthetic",
            "status": {"state": "Graded", "outcome": "Pass" if letter == "P" else "Fail"},
            "cost": {"kind": "Measured", "usd": usd}, "variant": {"name": "none" if label == BASE else "made-up-fix"},
            **extra}


def condition(verdict: dict, name: str) -> dict:
    return next(c for c in verdict["conditions"] if c["name"] == name)


class PlanHoldsForBothArms(unittest.TestCase):
    """Issue #232, item 1, the audit's script 04: the baseline arm ran first on the held-out set, the leave-out file
    named the tasks it passed 3 of 3, and only the fix arm ran after the plan, which was marked RecordedBeforeRun. With
    no effect, such a run is Accepted in about 43% of runs. Before the fix `planned` recorded that plan."""

    def baseline_first(self) -> RunPaths:
        rng = random.Random(20261118)
        tasks = [{"id": f"t-{i:02d}", "status": {"state": "Validated"},
                  "attempts": [audit_attempt(BASE, n, "P" if rng.random() < 0.7 else "F") for n in (1, 2, 3)]}
                 for i in range(40)]
        return stored_run(self, tasks)

    def test_no_plan_is_recorded_once_the_baseline_has_held_out_attempts(self):
        """Issue #256, item 6: with the engine's defaults the plan of a reused baseline was still `RecordedBeforeRun`,
        so the lowest of K stored baselines could be chosen after they were seen (7.3% Accepted at K = 5, the
        reviewer's `v04_plan_variations.py`, part C)."""
        paths = self.baseline_first()
        always = [t["id"] for t in load_tasks(paths) if all(a["status"]["outcome"] == "Pass" for a in t["attempts"])]
        leave = paths.run_dir / "left-out.txt"
        leave.write_text("".join(f"{t} the baseline passes every attempt, so no fix can raise it\n" for t in always))
        for rounds, outcome, left in ((3, None, left_out_record(paths, leave)), (3, JudgedOutcome.GATE, None), (2, None, None),
                                      (3, None, None), (4, None, None)):
            with self.subTest(rounds=rounds, outcome=outcome, left_out=bool(left)):
                with self.assertRaisesRegex(ProveRefused, "heldout-none already has 120 attempts on held-out tasks.*"
                                                          "name a new baseline label with --baseline"):
                    planned(paths, BASE, FIX, rounds, True, outcome, left)
        self.assertFalse((paths.run_dir / "prove-plans.json").exists())

    def test_the_lowest_of_five_stored_baselines_cannot_be_planned_against(self):
        rng = random.Random(20261119)

        def baseline() -> list[dict]:
            return [{"id": f"t-{i:02d}", "status": {"state": "Validated"},
                     "attempts": [audit_attempt(BASE, n, "P" if rng.random() < 0.7 else "F") for n in (1, 2, 3)]}
                    for i in range(40)]

        lowest = min((baseline() for _ in range(5)),
                     key=lambda ts: sum(a["status"]["outcome"] == "Pass" for t in ts for a in t["attempts"]))
        paths = stored_run(self, lowest)
        with self.assertRaisesRegex(ProveRefused, "already has 120 attempts on held-out tasks"):
            planned(paths, BASE, FIX, 3, True)

    def test_a_recorded_plan_does_not_hold_for_attempts_queued_before_it(self):
        paths = stored_run(self, [{"id": f"t-{i:02d}", "status": {"state": "Validated"}, "attempts": []} for i in range(20)])
        plan = planned(paths, BASE, FIX, 2, True, JudgedOutcome.GATE)
        self.assertEqual((plan["kind"], plan["baseline_attempts_before"]), (PlanKind.RECORDED_BEFORE_RUN, 0))

        def run_both(at: str) -> None:
            for task in load_tasks(paths):
                task["attempts"] = [audit_attempt(label, n, "P", history=[{"at": at}], gate_check={"state": "Passed"})
                                    for label in (BASE, FIX) for n in (1, 2)]
                paths.task_file(task["id"]).write_text(json.dumps(task))

        run_both("2026-11-18T00:00:00+00:00")
        with self.assertRaisesRegex(ProveRefused, "heldout-fix has judged attempts queued before it.*at 40 cells"):
            prove(paths, BASE, FIX, None, plan)
        run_both("2999-01-01T00:00:00+00:00")
        self.assertIn("before either arm ran", render(prove(paths, BASE, FIX, None, plan)))
        # The baseline is checked too, whatever the plan holds.
        for task in load_tasks(paths):
            for attempt in task["attempts"]:
                if attempt["label"] == BASE:
                    attempt["history"] = [{"at": "2026-11-18T00:00:00+00:00"}]
            paths.task_file(task["id"]).write_text(json.dumps(task))
        with self.assertRaisesRegex(ProveRefused, "heldout-none has judged attempts queued before it"):
            prove(paths, BASE, FIX, None, plan)


TOLD_MYPY = {"line": "/opt/venv/bin/python -m mypy src", "output_tail": "/opt/venv/bin/python: No module named mypy",
             "seconds": 1.0, "end": {"kind": "Exited", "code": 1}}
OTHER_CALL = {"line": "pytest tests", "output_tail": "3 passed", "seconds": 1.0, "end": {"kind": "Exited", "code": 0}}
GATED = {"definition_sha256": "one-gate", "at": "2026-01-01T00:00:00+00:00",
         "checks": [{"name": "mypy", "applies": True}, {"name": "ruff-check", "applies": True}]}


def gated_attempt(label: str, number: int, fails: bool, trapped: bool) -> dict:
    """An attempt as the reviewer's `v_set_aside.py` makes it: graded by a gate of `mypy` and `ruff-check`, failing
    `mypy` or not, and told or not that mypy is missing."""
    return audit_attempt(label, number, "P", gate_check={
        "definition_sha256": "one-gate", "at": "2026-01-02T00:00:00+00:00", "state": "Failed" if fails else "Passed",
        "checks": [{"name": "mypy", "outcome": "Failed" if fails else "Passed"}, {"name": "ruff-check", "outcome": "Passed"}]},
        shell_calls=[TOLD_MYPY if trapped else OTHER_CALL], history=[{"at": "2026-01-02T00:00:00+00:00"}])


class SetAsideReadsNoOutcome(unittest.TestCase):
    """Issue #256, item 2, the reviewer's `v_set_aside.py`: the rule set an attempt aside only when it failed, so a fix
    arm that met the trap more often lost only its fails. With no effect that was Accepted in 6.1% of runs against 0.9%
    as run, and the corrected judgment overwrote `prove.json` with its plan still `RecordedBeforeRun`."""

    def draw(self, rng: random.Random, trap_base: float, trap_fix: float) -> list[dict]:
        return [{"id": f"t-{i:02d}", "status": {"state": "Validated"}, "gate": GATED,
                 "attempts": [gated_attempt(label, n, rng.random() < 0.3, rng.random() < trap)
                              for n in (1, 2, 3) for label, trap in ((BASE, trap_base), (FIX, trap_fix))]}
                for i in range(26)]

    def test_every_attempt_that_met_the_trap_is_set_aside_pass_or_fail(self):
        tasks = self.draw(random.Random(1), 0.0, 0.0)
        passed, failed = tasks[0]["attempts"][1], tasks[1]["attempts"][1]
        passed.update(gated_attempt(FIX, 1, False, True))
        failed.update(gated_attempt(FIX, 1, True, True))
        ungated = tasks[2]
        ungated["gate"] = {**GATED, "checks": [{"name": "ruff-check", "applies": True}]}
        ungated["attempts"][0].update(gated_attempt(BASE, 1, False, True))
        _, aside = set_aside_attempts(tasks, [BASE, FIX], SetAside.TOOL_TOLD_MISSING)
        self.assertEqual([(a["task"], a["label"], a["gate"]) for a in aside],
                         [("t-00", FIX, "Passed"), ("t-01", FIX, "Failed")],
                         "a tool whose check does not apply to the task is no trap of its gate")

    def test_with_no_effect_the_set_aside_accepts_no_more_often_than_the_run_as_it_ran(self):
        rng, runs = random.Random(20261119), 300
        as_run = with_rule = 0
        with mock.patch("blamingo_engine.prove.POWER_RUNS", 10):
            for _ in range(runs):
                tasks = self.draw(rng, 0.0, 0.3)
                as_run += judge(comparison(tasks, [BASE, FIX], 3, outcome=JudgedOutcome.GATE))["verdict"] == Verdict.ACCEPTED
                aside, _ = set_aside_attempts(tasks, [BASE, FIX], SetAside.TOOL_TOLD_MISSING)
                with_rule += judge(comparison(aside, [BASE, FIX], 3, outcome=JudgedOutcome.GATE))["verdict"] == Verdict.ACCEPTED
        self.assertLessEqual(as_run, 0.03 * runs)
        self.assertLessEqual(with_rule, 0.03 * runs, f"{with_rule} of {runs} Accepted with the rule, {as_run} as run")

    def test_a_correction_is_written_beside_the_planned_judgment_and_never_over_it(self):
        tasks = self.draw(random.Random(7), 0.0, 0.3)
        attempts = {t["id"]: t["attempts"] for t in tasks}
        paths = stored_run(self, [{**t, "attempts": []} for t in tasks])
        plan = planned(paths, BASE, FIX, 3, True, JudgedOutcome.GATE)
        for task in load_tasks(paths):
            task["attempts"] = [{**a, "history": [{"at": "2999-01-01T00:00:00+00:00"}]} for a in attempts[task["id"]]]
            paths.task_file(task["id"]).write_text(json.dumps(task))
        planned_record = prove(paths, BASE, FIX, None, planned(paths, BASE, FIX, None, False))
        stored = (paths.run_dir / "prove.json").read_bytes()
        self.assertEqual(planned_record["plan"]["kind"], PlanKind.RECORDED_BEFORE_RUN)
        corrected = prove(paths, BASE, FIX, None, planned(paths, BASE, FIX, None, False), set_aside=SetAside.TOOL_TOLD_MISSING)
        self.assertEqual((paths.run_dir / "prove.json").read_bytes(), stored, "the planned judgment is never overwritten")
        beside = json.loads((paths.run_dir / "prove-unplanned.json").read_text())
        self.assertEqual((beside["plan"]["kind"], beside["plan"]["planned_kind"], beside["set_aside"]["rule"]),
                         (PlanKind.CORRECTION_AFTER_RUN, PlanKind.RECORDED_BEFORE_RUN, SetAside.TOOL_TOLD_MISSING))
        self.assertEqual(beside["verdict"], corrected["verdict"])
        shown = render(corrected)
        self.assertIn("a correction stated after the run, not the planned test", shown)
        self.assertIn(f"\nunplanned verdict: {corrected['verdict']} ({corrected['reason']})", shown)
        self.assertNotIn("\nverdict:", shown)


class UnplannedJudgmentsAreNotReported(unittest.TestCase):
    """Issue #256, item 6, the reviewer's `v04_plan_variations.py`, part B: `prove --no-run --leave-out` with the tasks
    the baseline passed 3 of 3 accepted a fix with no effect in 40.9% of runs, marked only `StatedAtJudging`, which
    `result` does not read. Before the fix it wrote that verdict to `prove.json`, where `result` reads a verdict."""

    def test_a_leave_out_stated_at_judging_is_not_written_where_result_reads_a_verdict(self):
        rng = random.Random(20261119)
        tasks = []
        for i in range(40):
            tasks.append({"id": f"t-{i:02d}", "status": {"state": "Validated"}, "changes": [{"kind": "source", "path": "x.py"}],
                          "attempts": [audit_attempt(label, n, "P" if rng.random() < 0.7 else "F",
                                                     history=[{"at": at}])
                                       for label, at in ((BASE, "2026-01-01T00:00:00+00:00"), (FIX, "2027-01-01T00:00:00+00:00"))
                                       for n in (1, 2, 3)]})
        paths = stored_run(self, tasks)
        always = [t["id"] for t in tasks if all(a["status"]["outcome"] == "Pass" for a in t["attempts"] if a["label"] == BASE)]
        leave = paths.run_dir / "left-out.txt"
        leave.write_text("".join(f"{t} stated after the baseline was seen\n" for t in always))
        got = prove(paths, BASE, FIX, None, planned(paths, BASE, FIX, 3, False, None, left_out_record(paths, leave)))
        self.assertEqual(got["plan"]["kind"], PlanKind.STATED_AT_JUDGING)
        self.assertFalse((paths.run_dir / "prove.json").exists())
        self.assertEqual(json.loads((paths.run_dir / "prove-unplanned.json").read_text())["verdict"], got["verdict"])
        self.assertIn("written to prove-unplanned.json, which result does not read", render(got))
        out = result(paths, "baseline", None, TrustMapSet.HELD_OUT)
        self.assertIsNone(out["detail"]["held_out"]["verdict"])


def made_up_gate(definition: str, state: str) -> dict:
    return {"gate_check": {"definition_sha256": definition, "state": state, "checks": []}}


class GateOfOneDefinition(unittest.TestCase):
    """Issue #232, item 2, the audit's script 03: the same agents in both arms, the baseline graded by an older gate
    with fewer checks. Before the fix `judge` gave Rejected(PassRateLower), and the other way Accepted."""

    def tasks(self, base: tuple[str, str], fix: tuple[str, str]) -> list[dict]:
        out = []
        for i in range(25):
            failing = i < 12
            attempts = []
            for n in (1, 2, 3):
                for label, (definition, failing_state) in ((BASE, base), (FIX, fix)):
                    state = failing_state if failing else "Passed"
                    attempts.append(audit_attempt(label, n, "P", **made_up_gate(definition, state)))
            out.append({"id": f"t-{i}", "status": {"state": "Validated"}, "attempts": attempts})
        return out

    def test_arms_graded_by_two_gates_are_not_one_outcome(self):
        for base, fix in ((("old", "Passed"), ("new", "Failed")), (("strict", "Failed"), ("loose", "Passed"))):
            with self.subTest(base=base[0], fix=fix[0]):
                c = comparison(self.tasks(base, fix), [BASE, FIX], 3, outcome=JudgedOutcome.GATE)
                got = judge(c)
                self.assertEqual((got["verdict"], got["reason"]), (Verdict.INCONCLUSIVE, VerdictReason.SETTINGS_DIFFER))
                self.assertIn("gate_definition", condition(got, "SameSettings")["detail"])
                self.assertIn(f"{BASE} {base[0]}; {FIX} {fix[0]}", gates_mixed(c))
                both = comparison(self.tasks(base, fix), [BASE, FIX], 3, outcome=JudgedOutcome.TESTS_AND_GATE)
                self.assertEqual(judge(both)["reason"], VerdictReason.SETTINGS_DIFFER)
        on_tests = comparison(self.tasks(("old", "Passed"), ("new", "Failed")), [BASE, FIX], 3)
        self.assertEqual((condition(judge(on_tests), "SameSettings")["state"], gates_mixed(on_tests)), ("Holds", ""),
                         "the hidden tests do not read the gate")
        same = comparison(self.tasks(("new", "Passed"), ("new", "Passed")), [BASE, FIX], 3, outcome=JudgedOutcome.GATE)
        self.assertEqual((condition(judge(same), "SameSettings")["state"], gates_mixed(same)), ("Holds", ""))


class CostKnownAsALowerBound(unittest.TestCase):
    """Issue #232, item 5: an attempt killed at its time limit has an unknown cost, at least its last result line's.
    Before the fix the cost mean left such attempts out, and both scripts below gave Accepted(CostNotHigher)."""

    def test_the_audits_script_05(self):
        tasks = []
        for i in range(25):
            attempts = [audit_attempt(BASE, n, "F" if i < 8 else "P", 0.20) for n in (1, 2, 3)]
            attempts += [audit_attempt(FIX, n, "P", 0.20) for n in (1, 2)]
            attempts.append(audit_attempt(FIX, 3, "P", cost={"kind": "Unknown", "at_least_usd": 1.00}, finish="TimedOut"))
            tasks.append({"id": f"t-{i}", "status": {"state": "Validated"}, "attempts": attempts})
        got = judge(comparison(tasks, [BASE, FIX], 3))
        self.assertEqual((got["verdict"], got["reason"]), (Verdict.REJECTED, VerdictReason.PASS_RATE_HIGHER_COST_HIGHER))
        self.assertEqual(got["figures"]["cost_usd_mean"], {BASE: 0.2, FIX: round(1.4 / 3, 6)})
        self.assertEqual(got["figures"]["attempts_at_least_cost"], {BASE: 0, FIX: 25})

    def test_the_audits_cost_bias_script(self):
        """`~/audit-2026-11-19/audit-runs/cost_bias.py`: 24 of 48 fix attempts unmeasured, at least $0.95 each."""
        tasks = []
        for i in range(24):
            passes = "P" if i >= 8 else "F"
            tasks.append({"id": f"o__r-{i}", "status": {"state": "Validated"}, "attempts": [
                audit_attempt(BASE, 1, passes, 0.50), audit_attempt(FIX, 1, "P", 0.50), audit_attempt(BASE, 2, passes, 0.50),
                audit_attempt(FIX, 2, "P", cost={"kind": "Unknown", "at_least_usd": 0.95}, finish="TimedOut")]})
        got = judge(comparison(tasks, [BASE, FIX], 2))
        self.assertEqual(got["reason"], VerdictReason.PASS_RATE_HIGHER_COST_HIGHER)
        self.assertEqual(got["figures"]["cost_change"], 0.45)

    def test_a_bound_decides_the_cost_condition_only_in_its_direction(self):
        def tasks(unknown_label: str, usd: float) -> list[dict]:
            out = []
            for i in range(24):
                attempts = [audit_attempt(BASE, n, "F" if i < 8 else "P", 0.50) for n in (1, 2)]
                attempts += [audit_attempt(FIX, n, "P", 0.50) for n in (1, 2)]
                if i < 6:
                    a = next(a for a in attempts if a["label"] == unknown_label)
                    a["cost"] = {"kind": "Unknown", "at_least_usd": usd}
                out.append({"id": f"t-{i}", "status": {"state": "Validated"}, "attempts": attempts})
            return out

        # The fix arm's unknown costs are at least $0.10: no rise is shown, and none is ruled out.
        got = judge(comparison(tasks(FIX, 0.10), [BASE, FIX], 2))
        self.assertEqual((got["verdict"], got["reason"]), (Verdict.INCONCLUSIVE, VerdictReason.COST_NOT_MEASURED))
        self.assertEqual(condition(got, "CostNotHigher")["state"], "Undecided")
        self.assertIn("0 matched attempts of the baseline and 6 of the fix arm have an unknown cost", got["explanation"])
        # The baseline's unknown costs only make the fix arm look dearer, so no rise shown is no rise.
        got = judge(comparison(tasks(BASE, 0.50), [BASE, FIX], 2))
        self.assertEqual(got["reason"], VerdictReason.PASS_RATE_HIGHER_COST_NOT_HIGHER)
        # A rise shown against a baseline whose costs are bounds is not shown.
        got = judge(comparison(tasks(BASE, 0.0), [BASE, FIX], 2))
        self.assertEqual(got["reason"], VerdictReason.COST_NOT_MEASURED)
        self.assertIn("6 matched attempts of the baseline and 0 of the fix arm have an unknown cost", got["explanation"])


class CostKnownBetweenTwoBounds(unittest.TestCase):
    """Issue #256, item 4, the reviewer's `v05_cost_variations.py`: one fix-arm attempt of unknown cost made the verdict
    `Inconclusive(CostNotMeasured)`, so a fix arm with one time-limit kill could never be Accepted, though the attempt's
    own dollar limit bounds its cost from above."""

    LIMITS = {"max_turns": 30, "max_budget_usd": 1.0, "timeout_seconds": 1560}

    def tasks(self, change) -> list[dict]:
        out = []
        for i in range(25):
            attempts = []
            for n in (1, 2, 3):
                base = audit_attempt(BASE, n, "F" if i < 8 else "P", 0.20, limits=self.LIMITS)
                fix = audit_attempt(FIX, n, "P", 0.20, limits=self.LIMITS)
                change(i, n, base, fix)
                attempts += [base, fix]
            out.append({"id": f"t-{i}", "status": {"state": "Validated"}, "attempts": attempts})
        return out

    @staticmethod
    def unknown(attempt: dict, at_least: float | None = None) -> None:
        attempt["cost"] = {"kind": "Unknown", **({} if at_least is None else {"at_least_usd": at_least})}
        attempt["finish"] = "TimedOut"

    def judged(self, change) -> dict:
        return judge(comparison(self.tasks(change), [BASE, FIX], 3))

    def test_one_time_limit_kill_in_the_fix_arm_can_still_be_accepted(self):
        for at_least in (None, 0.20):
            with self.subTest(at_least=at_least):
                got = self.judged(lambda i, n, base, fix: self.unknown(fix, at_least) if (i, n) == (0, 3) else None)
                self.assertEqual((got["verdict"], got["reason"]), (Verdict.ACCEPTED, VerdictReason.PASS_RATE_HIGHER_COST_NOT_HIGHER))
                self.assertEqual(condition(got, "CostNotHigher")["state"], "Holds")
                self.assertIn("at most its dollar limit", condition(got, "CostNotHigher")["detail"])

    def test_a_bound_decides_only_what_it_can(self):
        # One unknown fix attempt per task with no lower bound: between $0 and $1.00 a rise is neither shown nor ruled out.
        got = self.judged(lambda i, n, base, fix: self.unknown(fix) if n == 3 else None)
        self.assertEqual(got["reason"], VerdictReason.COST_NOT_MEASURED)
        # A dearer fix arm against one baseline attempt of unknown cost at most $1.00: the rise shows all the same.
        got = self.judged(lambda i, n, base, fix: (fix["cost"].update(usd=0.40),
                                                   self.unknown(base, 0.20) if (i, n) == (0, 3) else None))
        self.assertEqual(got["reason"], VerdictReason.PASS_RATE_HIGHER_COST_HIGHER)
        # With no dollar limit recorded there is no upper bound, as before.
        got = judge(comparison([{**t, "attempts": [{k: v for k, v in a.items() if k != "limits"} for a in t["attempts"]]}
                                for t in self.tasks(lambda i, n, base, fix: self.unknown(fix) if (i, n) == (0, 3) else None)],
                               [BASE, FIX], 3))
        self.assertEqual(got["reason"], VerdictReason.COST_NOT_MEASURED)


class LimitsAreASetting(unittest.TestCase):
    """Issue #232, audit part 2 item (e), `runset_scenarios.py` part 4: a label held attempts of two sets of limits and
    `judge` said SameSettings. Before the fix `run-set` added them and SameSettings held."""

    def test_arms_of_other_limits_are_not_judged_against_each_other(self):
        tasks = synthetic_tasks(steady(8, 8) + [("FFF", "PPP")] * 8)
        for task in tasks:
            for a in task["attempts"]:
                a["limits"] = {"max_turns": 30, "max_budget_usd": 1.0, "timeout_seconds": 1560}
        self.assertEqual(judge(comparison(tasks, [BASE, FIX]))["reason"], VerdictReason.PASS_RATE_HIGHER_COST_NOT_HIGHER)
        for a in tasks[0]["attempts"]:
            if a["label"] == FIX:
                a["limits"] = {"max_turns": 10, "max_budget_usd": 0.25, "timeout_seconds": 520}
        got = judge(comparison(tasks, [BASE, FIX]))
        self.assertEqual(got["reason"], VerdictReason.SETTINGS_DIFFER)
        self.assertIn("limits", condition(got, "SameSettings")["detail"])
        self.assertEqual(comparison(tasks, [BASE, FIX])["per_arm"][FIX]["limits"],
                         ["10 turns, $0.25, 520 s", "30 turns, $1.00, 1560 s"])
        with self.assertRaises(SystemExit):
            check_label_settings(tasks, BASE, {"limits": {"max_turns": 10, "max_budget_usd": 0.25, "timeout_seconds": 520}})
        check_label_settings(tasks, BASE, {"limits": {"max_turns": 30, "max_budget_usd": 1.0, "timeout_seconds": 1560}})


class PowerIsNotOptimisticNearTheEnds(unittest.TestCase):
    """Issue #232, item 7, the audit's scripts 02 and 02b. Before the fix `judge` took the baseline's observed shares as
    true: on these sets its figure was at least 0.8 in 18% and 30% of baseline arms, where the true power is below."""

    def test_the_figure_does_not_claim_the_power_a_run_lacks(self):
        populations = {"12 at 1.0, 9 at 0.0, 5 at 0.5": [1.0] * 12 + [0.0] * 9 + [0.5] * 5,
                       "20 at 0.95, 6 at 0.05": [0.95] * 20 + [0.05] * 6}
        rounds, arms = 6, 25
        for name, true in populations.items():
            with self.subTest(name):
                truth = power([(rounds, s, f) for s, f in zip(true, never_to_always(true))])
                self.assertLess(truth, MIN_POWER)
                rng = random.Random(7)
                figures = []
                for _ in range(arms):
                    passes = [sum(rng.random() < s for _ in range(rounds)) for s in true]
                    figures.append(power_from_attempts([(rounds, k, rounds) for k in passes], runs=300))
                self.assertEqual(sum(f >= MIN_POWER for f in figures), 0, figures)
                self.assertLessEqual(sorted(figures)[arms // 2], truth, figures)


class MergeRule(unittest.TestCase):
    def test_labels_of_decision_22(self):
        self.assertEqual(merge_rule_label(9, 10), AUTO_MERGE)
        self.assertEqual(merge_rule_label(89, 100), ONE_REVIEWER)
        self.assertEqual(merge_rule_label(7, 10), ONE_REVIEWER)
        self.assertEqual(merge_rule_label(69, 100), NOT_READY)
        self.assertEqual(merge_rule_label(0, 0), NOT_MEASURED)

    def test_an_area_with_fewer_than_five_tasks_has_a_count_and_no_rule_of_its_own(self):
        def counts(passed, tasks):
            return {"tasks": tasks, "tasks_passed_every_attempt": passed}

        self.assertEqual(_measurement(counts(0, 0)), {"kind": "Unmeasured"})
        self.assertEqual(_measurement(counts(4, 4)), {"kind": "TooFewTasks", "passed": 4, "total": 4, "needed": 5})
        self.assertEqual(_measurement(counts(5, 5)), {"kind": "Measured", "passed": 5, "total": 5})
        self.assertEqual(merge_rule_label(4, 4), NOT_MEASURED)
        self.assertEqual(merge_rule_label(5, 5), AUTO_MERGE)


def binomial_at_least(n: int, q: float, k: int) -> float:
    return sum(comb(n, i) * q ** i * (1 - q) ** (n - i) for i in range(k, n + 1))


class PilotRoom(unittest.TestCase):
    def test_the_216_pilot_left_room_for_1(self):
        # #216: 10 tasks the 1-round baseline failed, gate 78/94 over all its tasks, 1 round, a margin of 3.
        room = room_for_gain([0.0] * 10, 78 / 94, 1, margin=2)
        self.assertEqual((room["own_fails"], round(room["pooled_fails"], 2), room["own_room"], room["pooled_room"],
                          room["largest_gain"]), (10.0, 1.7, 10, 1, 1))
        self.assertAlmostEqual(room["margin_chance"], binomial_at_least(10, 16 / 94, 2))

    def test_a_margin_is_in_the_room_only_when_a_perfect_fix_meets_it_with_the_chance_named(self):
        """Issue #232, item 6: the audit's script 07. Before the fix each room was the expected fails rounded up (2, 4, 1,
        11), which a fix that turns every baseline fail into a pass meets in 53%, 45%, 63% and 46% of pilots."""
        self.assertEqual(ROOM_CHANCE, 0.8)
        for tasks, rounds, passed, graded, room_now in ((10, 1, 78, 94, 1), (10, 2, 78, 94, 2), (10, 1, 85, 94, 0),
                                                         (20, 2, 52, 70, 8)):
            with self.subTest(tasks=tasks, rounds=rounds, passed=passed):
                room = room_for_gain([None] * tasks, passed / graded, rounds)
                cells, q = tasks * rounds, 1 - passed / graded
                self.assertEqual(room["largest_gain"], room_now)
                self.assertGreaterEqual(binomial_at_least(cells, q, room_now), ROOM_CHANCE)
                self.assertLess(binomial_at_least(cells, q, room_now + 1), ROOM_CHANCE)

    def test_easy_tasks_leave_less_room_than_the_pooled_rate(self):
        room = room_for_gain([1.0, 1.0, 0.5, None], 0.5, 2)
        self.assertEqual((room["own_fails"], room["pooled_fails"], room["own_room"], room["pooled_room"],
                          room["largest_gain"]), (2.0, 4.0, 1, 3, 1), "a task with no baseline attempt takes the pooled rate")
        self.assertAlmostEqual(chance_of_at_least([0.5, 0.5, 0.0, 1.0], 2), 0.75)

    def test_on_stored_attempts(self):
        tasks = synthetic_tasks([("PF", "PP"), ("FF", "PP"), ("PP", "PP"), ("PP", "PP")])
        paths = stored_run(self, tasks)
        room = pilot_room(paths, BASE, [tasks[0]["id"], tasks[1]["id"]], 2, JudgedOutcome.TESTS, 3)
        self.assertEqual((room["own_fails"], room["pooled_fails"], room["largest_gain"], room["margin_refused"]),
                         (3.0, 1.5, 1, True))
        self.assertIn("margin 3: such a fix meets it with a chance of 15%; REFUSED", render_pilot_room(room))


if __name__ == "__main__":
    unittest.main()
