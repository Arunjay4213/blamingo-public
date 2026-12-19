"""TestShare and its permutation test on made-up tables. No container, no agent and no model call.

Every task, count and value here is synthetic, but for RECORDED_JUNIT: the JUnit XML report pytest 9.2.0 wrote in the
MadHacks prepared image on a Linux VM (2026-11-17) for a made-up test file, with the failure texts cut out. Nothing here is
a result.
"""

import random
import tempfile
import unittest
from fractions import Fraction
from itertools import combinations, product
from pathlib import Path
from unittest import mock

from blamingo_engine import sandbox
from blamingo_engine.config import load_repo_config
from blamingo_engine.grade import fixed_tests
from blamingo_engine.report import (NO_SHARE_RESULT, TESTS_NOT_RECORDED, comparison, permutation_test_p, render_comparison,
                                    share_basis, share_of, share_permutation_test)
from blamingo_engine.sandbox import JUNIT_FILE, ContainerRun, TestResult, junit_results, pytest_counts, test_report_of
from blamingo_engine.states import FixedTestsSource, JudgedOutcome, RunEnd, ShareBasis, ShareTestMethod, TestReport

BASE, OTHER = "synthetic-a", "synthetic-b"
F = Fraction


def brute_force_p(per_task: list[tuple[list[Fraction], list[Fraction]]]) -> float:
    """Every way to give each task's attempts to the two arms, as many per arm as before, listed one by one."""
    observed = abs(sum(sum(new) - sum(ref) for ref, new in per_task))
    per_task_ways = []
    for ref, new in per_task:
        pooled, n = ref + new, len(ref)
        per_task_ways.append([sum(pooled[i] for i in picked) - sum(pooled[i] for i in range(2 * n) if i not in picked)
                              for picked in combinations(range(2 * n), n)])
    differences = [sum(ways) for ways in product(*per_task_ways)]
    return sum(1 for d in differences if abs(d) >= observed) / len(differences)


TINY = [([F(1, 4)], [F(3, 4)]),
        ([F(0), F(1, 3)], [F(2, 3), F(1)]),
        ([F(1, 2)], [F(1, 2)]),
        ([F(2, 7), F(0)], [F(5, 7), F(2, 7)])]


class ThePermutationTest(unittest.TestCase):
    def test_exact_equals_brute_force_on_a_tiny_table(self):
        result = share_permutation_test(TINY)
        self.assertEqual(result["method"], ShareTestMethod.EXACT)
        # The task with one value in both arms is left out of the count; it gives 0 under every assignment.
        self.assertEqual(result["label_assignments"], 2 * 6 * 6)
        self.assertEqual(result["p"], brute_force_p(TINY))

    def test_exact_equals_brute_force_on_random_tables(self):
        rng = random.Random(7)
        for _ in range(30):
            table = []
            for _ in range(rng.randint(1, 4)):
                n, gold = rng.randint(1, 3), rng.randint(1, 9)
                table.append(([F(rng.randint(0, gold), gold) for _ in range(n)],
                              [F(rng.randint(0, gold), gold) for _ in range(n)]))
            self.assertEqual(share_permutation_test(table)["p"], brute_force_p(table), table)

    def test_with_values_0_and_1_it_is_the_pass_count_test(self):
        tables = [[("PPF", "PPP"), ("FFF", "PPP"), ("PFF", "FFP")], [("FF", "PP")] * 4, [("PFP", "PFP")]]
        for patterns in tables:
            per_task = [([F(int(x == "P")) for x in ref], [F(int(x == "P")) for x in new]) for ref, new in patterns]
            counts = [(len(ref), ref.count("P"), new.count("P")) for ref, new in patterns]
            self.assertEqual(share_permutation_test(per_task)["p"], permutation_test_p(counts), patterns)

    def test_a_large_table_is_sampled_with_its_seed_and_lands_near_the_exact_p(self):
        table = TINY * 3
        exact = share_permutation_test(table, shuffles=10**6)
        self.assertEqual(exact["method"], ShareTestMethod.EXACT)
        sampled = share_permutation_test(table, shuffles=20_000, seed=5)
        self.assertEqual((sampled["method"], sampled["shuffles"], sampled["seed"]), (ShareTestMethod.SAMPLED, 20_000, 5))
        self.assertEqual(sampled["label_assignments"], 72 ** 3)
        # The standard error of a sampled p is at most 0.0036 here.
        self.assertAlmostEqual(sampled["p"], exact["p"], delta=0.015)
        self.assertEqual(share_permutation_test(table, shuffles=20_000, seed=5), sampled)

    def test_no_difference_gives_1(self):
        self.assertEqual(share_permutation_test([([F(1, 2), F(1)], [F(1), F(1, 2)])])["p"], 1.0)
        self.assertEqual(share_permutation_test([])["p"], 1.0)

    def test_arms_of_unequal_size_are_refused(self):
        with self.assertRaises(ValueError):
            share_permutation_test([([F(1)], [F(1), F(0)])])


RECORDED_JUNIT = (
    '<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests"><testsuite name="pytest" errors="1" '
    'failures="3" skipped="2" tests="15">'
    '<testcase classname="test_sub.T" name="test_all_sub_pass" time="0.007" />'
    '<testcase classname="test_sub.T" name="test_one_sub_fails" time="0.016"><failure message="AssertionError: 1 == 1">'
    '</failure></testcase>'
    '<testcase classname="test_sub.T" name="test_plain" time="0.000" />'
    '<testcase classname="test_sub" name="test_function_pass" time="0.000" />'
    '<testcase classname="test_sub" name="test_function_fail" time="0.000"><failure message="assert False"></failure>'
    '</testcase>'
    '<testcase classname="test_sub" name="test_param[1]" time="0.000" />'
    '<testcase classname="test_sub" name="test_param[2]" time="0.001"><failure message="assert 2 == 1"></failure></testcase>'
    '<testcase classname="test_sub" name="test_xfail" time="0.000"><skipped type="pytest.xfail" message="" /></testcase>'
    '<testcase classname="test_sub" name="test_skip" time="0.000"><skipped type="pytest.skip" '
    'message="unconditional skip"></skipped></testcase>'
    '<testcase classname="test_sub" name="test_teardown_error" time="0.000"><error message="failed on teardown with '
    '&quot;ZeroDivisionError: division by zero&quot;"></error></testcase></testsuite></testsuites>')
# The summary line pytest printed for the same run: the test with a failed subtest and the one that failed in its
# teardown are among the 6 passed.
RECORDED_SUMMARY = "3 failed, 6 passed, 1 skipped, 1 xfailed, 1 error, 4 subtests passed in 0.04s\n"


class TheReport(unittest.TestCase):
    def test_each_test_has_its_outcome_and_a_failed_subtest_fails_its_test(self):
        results = junit_results(RECORDED_JUNIT)
        self.assertEqual(results, {
            "test_sub.T::test_all_sub_pass": TestResult.PASSED, "test_sub.T::test_one_sub_fails": TestResult.FAILED,
            "test_sub.T::test_plain": TestResult.PASSED, "test_sub::test_function_pass": TestResult.PASSED,
            "test_sub::test_function_fail": TestResult.FAILED, "test_sub::test_param[1]": TestResult.PASSED,
            "test_sub::test_param[2]": TestResult.FAILED, "test_sub::test_xfail": TestResult.SKIPPED,
            "test_sub::test_skip": TestResult.SKIPPED, "test_sub::test_teardown_error": TestResult.ERROR})
        self.assertEqual(sum(r == TestResult.PASSED for r in results.values()), 4)
        self.assertEqual(pytest_counts(RECORDED_SUMMARY)["passed"], 6)

    def test_every_run_of_the_hidden_tests_writes_the_report_and_keeps_it_out_of_the_checkout(self):
        cfg = load_repo_config("Arunjay4213/MadHacks")

        def container(cfg, image, mount, cmd, timeout):
            (mount / JUNIT_FILE).write_text(RECORDED_JUNIT)
            return ContainerRun(RunEnd.EXITED, 1, "", RECORDED_SUMMARY, "", 0.1)

        with tempfile.TemporaryDirectory() as temp, mock.patch.object(sandbox, "run_container", side_effect=container) as run:
            check = sandbox.run_tests(cfg, "image", Path(temp), ["tests/test_sub.py"], 60)
            self.assertEqual(list(Path(temp).iterdir()), [])
        self.assertEqual(run.call_args.args[3][-3:],
                         ["tests/test_sub.py", "--continue-on-collection-errors", f"--junitxml=/work/{JUNIT_FILE}"])
        self.assertEqual(check["test_results"], junit_results(RECORDED_JUNIT))
        self.assertEqual(check["test_report"], TestReport.RECORDED)

    def test_a_run_that_exited_without_a_report_is_recorded_as_no_report(self):
        # Real pytest 9.2.0 in the MadHacks image on a Linux VM (2026-11-17): a `tests/conftest.py` that imports a package
        # with a syntax error exits 4 and writes no JUnit report, `--continue-on-collection-errors` or not.
        cfg = load_repo_config("Arunjay4213/MadHacks")
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(
                sandbox, "run_container", return_value=ContainerRun(RunEnd.EXITED, 4, "", "", "", 0.1)):
            check = sandbox.run_tests(cfg, "image", Path(temp), ["tests/test_sub.py"], 60)
        self.assertNotIn("test_results", check)
        self.assertEqual(check["test_report"], TestReport.NO_REPORT)
        self.assertEqual(test_report_of({"counts": {"error": 1}}), TestReport.NOT_RECORDED)

    def test_of_two_entries_with_one_id_the_worse_counts(self):
        xml = ('<testsuites><testsuite><testcase classname="m" name="t" /><testcase classname="m" name="t">'
               '<error message="teardown" /></testcase><testcase classname="m" name="u"><skipped /></testcase>'
               '<testcase classname="m" name="u" /></testsuite></testsuites>')
        self.assertEqual(junit_results(xml), {"m::t": TestResult.ERROR, "m::u": TestResult.SKIPPED})


def run_of(**results: str) -> dict:
    return {"test_results": {test: TestResult(r) for test, r in results.items()}}


class TheFixedTests(unittest.TestCase):
    def test_passed_in_every_gold_run_and_in_no_red_run(self):
        red = [run_of(old="passed", new="failed", flaky="passed"), run_of(old="passed", new="failed", flaky="failed")]
        gold = [run_of(old="passed", new="passed", flaky="passed", once="passed"),
                run_of(old="passed", new="passed", flaky="passed", once="failed")]
        self.assertEqual(fixed_tests([], red, gold, FixedTestsSource.VALIDATE),
                         {"source": "Validate", "tests": ["new"], "gold_passed": 3, "red_passed": 2, "old_by_base": 0,
                          "base_runs": 0, "red_runs": 2, "gold_runs": 2})

    def test_a_test_red_could_not_collect_is_fixed_unless_it_passed_at_the_base_commit(self):
        # As MadHacks task 16: every hidden test file imports a name the fix adds, so RED runs no test, and the two
        # files that were there before pass their old tests at the base commit.
        base = [run_of(old_a="passed", old_b="passed")]
        red = [{"test_results": {"::tests.test_x": TestResult.ERROR}}]
        gold = [run_of(old_a="passed", old_b="passed", new="passed")]
        record = fixed_tests(base, red, gold, FixedTestsSource.FIXED_TESTS_COMMAND)
        self.assertEqual((record["tests"], record["old_by_base"]), (["new"], 2))
        self.assertEqual(fixed_tests([], red, gold, FixedTestsSource.FIXED_TESTS_COMMAND)["tests"], ["new", "old_a", "old_b"])

    def test_a_test_red_ran_and_failed_is_fixed_though_it_passed_at_the_base_commit(self):
        # The test patch changed what an old test checks: it fails with the old code.
        base = [run_of(changed="passed")]
        record = fixed_tests(base, [run_of(changed="failed")], [run_of(changed="passed")], FixedTestsSource.VALIDATE)
        self.assertEqual((record["tests"], record["old_by_base"]), (["changed"], 0))

    def test_a_red_run_that_wrote_no_report_ran_no_test(self):
        # As a `tests/conftest.py` that imports a name the fix adds: at the base commit pytest exits 4 with no report.
        base = [run_of(old="passed")]
        red = [{"counts": {}, "test_report": TestReport.NO_REPORT}]
        gold = [run_of(old="passed", new="passed")]
        self.assertEqual(fixed_tests(base, red, gold, FixedTestsSource.VALIDATE)["tests"], ["new"])

    def test_a_run_without_per_test_results_gives_none(self):
        self.assertIsNone(fixed_tests([], [{"counts": {"failed": 1}}], [run_of(a="passed")], FixedTestsSource.VALIDATE))
        self.assertIsNone(fixed_tests([{"counts": {"passed": 1}}], [run_of()], [run_of(a="passed")], FixedTestsSource.VALIDATE))


def task_with(task_id: str, fixed: list[str] | None, attempts: list[dict] | None = None) -> dict:
    validation = {"checks": []} if fixed is None else {"checks": [], "fixed_tests": {"tests": fixed}}
    return {"id": task_id, "status": {"state": "Validated"}, "validation": validation, "attempts": attempts or []}


def attempt(label: str, number: int, check: dict) -> dict:
    return {"id": f"{label}-{number}", "label": label, "number": number, "model": "synthetic",
            "status": {"state": "Graded", "outcome": "Fail"}, "grade_check": check,
            "cost": {"kind": "Measured", "usd": 0.01}, "variant": {"name": "none"}}


def passing(*tests: str, failing: tuple[str, ...] = ()) -> dict:
    return {"run": {"code": 1}, "counts": {"passed": len(tests)},
            "test_results": {**{t: TestResult.PASSED for t in tests}, **{t: TestResult.FAILED for t in failing}}}


OLD = [f"old{i}" for i in range(47)]
NEW = [f"new{i}" for i in range(57)]


class TheValue(unittest.TestCase):
    def test_tests_that_passed_without_the_change_are_in_neither_count(self):
        # As MadHacks task 16: every test the attempt passed already passed at the base commit.
        self.assertEqual(share_of(attempt(BASE, 1, passing(*OLD, failing=tuple(NEW))), NEW), 0)
        self.assertEqual(share_of(attempt(BASE, 1, passing(*OLD, *NEW[:19], failing=tuple(NEW[19:]))), NEW), F(19, 57))

    def test_a_test_the_attempt_did_not_run_and_a_diff_that_did_not_apply_pass_none(self):
        self.assertEqual(share_of(attempt(BASE, 1, passing("other")), NEW), 0)
        self.assertEqual(share_of(attempt(BASE, 1, {}), NEW), 0)

    def test_the_basis_of_a_task(self):
        self.assertEqual(share_basis(task_with("t", NEW)), ShareBasis.COMPARABLE)
        self.assertEqual(share_basis(task_with("t", [])), ShareBasis.NO_FIXED_TESTS)
        self.assertEqual(share_basis(task_with("t", None)), ShareBasis.FIXED_TESTS_NOT_RECORDED)
        self.assertEqual(share_basis({"id": "t", "status": {"state": "Validated"}}), ShareBasis.FIXED_TESTS_NOT_RECORDED)


TEN = [f"t{i}" for i in range(10)]
FOUR = [f"u{i}" for i in range(4)]


class TheComparison(unittest.TestCase):
    def setUp(self):
        self.tasks = [
            task_with("synthetic-0", TEN, [
                attempt(BASE, 1, passing("old", *TEN[:2])), attempt(OTHER, 1, passing(*TEN[:6])),
                attempt(BASE, 2, passing(*TEN[:4])), attempt(OTHER, 2, passing(*TEN))]),
            task_with("synthetic-1", FOUR, [
                attempt(BASE, 1, passing(failing=tuple(FOUR))), attempt(OTHER, 1, passing(FOUR[0])),
                attempt(BASE, 2, {}), attempt(OTHER, 2, {"run": {"code": 1}, "counts": {"passed": 4}})]),
            task_with("synthetic-2", None, [attempt(BASE, 1, passing("a")), attempt(OTHER, 1, passing("a"))]),
        ]
        self.c = comparison(self.tasks, [BASE, OTHER], outcome=JudgedOutcome.TEST_SHARE)

    def test_a_task_with_no_fixed_tests_recorded_is_left_out_by_name(self):
        self.assertEqual(self.c["test_share"]["tasks_left_out"],
                         [{"task": "synthetic-2", "reason": ShareBasis.FIXED_TESTS_NOT_RECORDED}])
        self.assertEqual(self.c["tasks"], 2)
        self.assertEqual(self.c["test_share"]["fixed_tests"], {"synthetic-0": 10, "synthetic-1": 4})

    def test_a_grade_without_per_test_results_leaves_the_cell_unmatched(self):
        self.assertEqual(self.c["matched_cells"], 3)
        self.assertEqual([u["states"][OTHER] for u in self.c["unmatched_cells"]], [f"{NO_SHARE_RESULT}({TESTS_NOT_RECORDED})"])

    def test_a_change_that_broke_test_collection_scores_0_and_its_cell_is_matched(self):
        # The arm that breaks the code more often must not lose its worst attempts from the count.
        broken = {"run": {"kind": "Exited", "code": 4}, "counts": {}, "test_report": TestReport.NO_REPORT}
        tasks = [task_with("synthetic-0", TEN, [attempt(BASE, 1, passing(*TEN[:5])), attempt(OTHER, 1, broken),
                                                attempt(BASE, 2, passing(*TEN[:5])), attempt(OTHER, 2, passing(*TEN))])]
        c = comparison(tasks, [BASE, OTHER], outcome=JudgedOutcome.TEST_SHARE)
        self.assertEqual((c["matched_cells"], c["unmatched_cells"]), (2, []))
        self.assertEqual(c["test_share"]["per_arm"][OTHER]["mean"], 0.5)
        self.assertEqual(c["test_share"]["against_first_arm"][OTHER]["mean_gap"], 0.0)

    def test_means_per_arm_per_round_and_per_task(self):
        base, other = (self.c["test_share"]["per_arm"][label] for label in (BASE, OTHER))
        self.assertEqual(base["mean"], round(float((F(2, 10) + F(4, 10) + 0) / 3), 4))
        self.assertEqual(other["mean"], round(float((F(6, 10) + 1 + F(1, 4)) / 3), 4))
        self.assertEqual([r["mean"] for r in other["rounds"]], [round(float((F(6, 10) + F(1, 4)) / 2), 4), 1.0])
        self.assertEqual(base["per_task"], {"synthetic-0": 0.3, "synthetic-1": 0.0})

    def test_the_difference_and_its_test(self):
        against = self.c["test_share"]["against_first_arm"][OTHER]
        self.assertEqual(against["mean_gap"], round(float((F(6, 10) + 1 + F(1, 4) - F(2, 10) - F(4, 10)) / 3), 4))
        table = [([F(2, 10), F(4, 10)], [F(6, 10), F(1)]), ([F(0)], [F(1, 4)])]
        self.assertEqual(against["permutation_test"]["p"], brute_force_p(table))
        text = render_comparison(self.c)
        self.assertIn("synthetic-2 (FixedTestsNotRecorded)", text)
        self.assertIn(f"difference of means {against['mean_gap']:+.4f}", text)

    def test_other_outcomes_have_no_share(self):
        self.assertIsNone(comparison(self.tasks, [BASE, OTHER])["test_share"])


if __name__ == "__main__":
    unittest.main()
