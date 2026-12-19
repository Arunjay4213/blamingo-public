"""`own-tests`: which tests of an attempt's diff are its own, how their run is judged, and `compare --outcome OwnTests`,
on made-up diffs and runs. No container, no agent and no model call; the known answer in a real container is
`engine/README.md`, Verify step 105.

Nothing here is a result.
"""

import unittest

from blamingo_engine import owntests
from blamingo_engine.config import load_repo_config
from blamingo_engine.report import NO_OWN_TESTS_RESULT, comparison, render_comparison
from blamingo_engine.sandbox import TestOutcome
from blamingo_engine.states import JudgedOutcome, OwnTestsState, TestReport

SENTRY = load_repo_config("getsentry/sentry-python")
OLD = ("import pytest\n\n\ndef helper():\n    return 1\n\n\ndef test_old():\n    assert helper() == 1\n\n\n"
       "class TestGroup:\n    def test_inside(self):\n        assert True\n")


def new_file(path: str, text: str) -> str:
    lines = text.splitlines()
    return (f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n"
            + "".join(f"+{line}\n" for line in lines))


def edit(path: str, hunk: str) -> str:
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n{hunk}"


def selected(diff: str, files: dict[str, str]) -> list[str]:
    return owntests.selected_tests(SENTRY, diff, files.get)[1]


class WhichTestsAreItsOwn(unittest.TestCase):
    def test_a_test_function_added_at_the_end_of_a_file_is_selected_and_the_old_ones_are_not(self):
        after = OLD + "\n\n@pytest.mark.parametrize('x', [1, 2])\ndef test_new(x):\n    assert x\n"
        diff = edit("tests/test_a.py", "@@ -14,0 +15,5 @@\n+\n+\n+@pytest.mark.parametrize('x', [1, 2])\n"
                                       "+def test_new(x):\n+    assert x\n")
        self.assertEqual(selected(diff, {"tests/test_a.py": after}), ["tests/test_a.py::test_new"])

    def test_a_method_added_to_a_test_class_is_named_by_its_class(self):
        after = OLD + "\n    def test_added(self):\n        assert 2\n"
        diff = edit("tests/test_a.py", "@@ -14,0 +15,3 @@\n+\n+    def test_added(self):\n+        assert 2\n")
        self.assertEqual(selected(diff, {"tests/test_a.py": after}), ["tests/test_a.py::TestGroup::test_added"])

    def test_a_line_changed_or_removed_inside_a_test_selects_it_and_a_helper_change_selects_nothing(self):
        changed = OLD.replace("assert helper() == 1", "assert helper() == 1, 'one'")
        diff = edit("tests/test_a.py", "@@ -9 +9 @@\n-    assert helper() == 1\n+    assert helper() == 1, 'one'\n")
        self.assertEqual(selected(diff, {"tests/test_a.py": changed}), ["tests/test_a.py::test_old"])
        # The base had `assert False` above `assert True` in test_inside; the diff only removes it.
        diff = edit("tests/test_a.py", "@@ -13,2 +13 @@\n     def test_inside(self):\n-        assert False\n")
        self.assertEqual(selected(diff, {"tests/test_a.py": OLD}), ["tests/test_a.py::TestGroup::test_inside"])
        helper = OLD.replace("return 1", "return 2 - 1")
        diff = edit("tests/test_a.py", "@@ -5 +5 @@\n-    return 1\n+    return 2 - 1\n")
        self.assertEqual(selected(diff, {"tests/test_a.py": helper}), [])

    def test_a_comment_outside_every_test_and_a_file_pytest_does_not_collect_select_nothing(self):
        diff = edit("tests/test_a.py", "@@ -1,0 +1 @@\n+# a comment\n")
        self.assertEqual(selected(diff, {"tests/test_a.py": "# a comment\n" + OLD}), [])
        conftest = "def test_in_conftest():\n    assert True\n"
        self.assertEqual(selected(new_file("tests/conftest.py", conftest), {"tests/conftest.py": conftest}), [])

    def test_a_test_file_that_does_not_parse_is_selected_whole(self):
        broken = "def test_x(:\n    pass\n"
        self.assertEqual(selected(new_file("tests/test_b.py", broken), {"tests/test_b.py": broken}), ["tests/test_b.py"])

    def test_the_diff_adds_no_test_function_by_the_signal_of_the_same_name(self):
        self.assertTrue(owntests.adds_no_test(SENTRY, "", []))
        self.assertTrue(owntests.adds_no_test(SENTRY, edit("tests/test_a.py", "@@ -1,0 +1 @@\n+# a comment\n"), []))
        test = new_file("tests/test_b.py", "def test_x():\n    assert True\n")
        self.assertFalse(owntests.adds_no_test(SENTRY, test, []))
        self.assertTrue(owntests.adds_no_test(SENTRY, test, ["tests/test_b.py"]))


def run(results: dict[str, str], outcome: TestOutcome = TestOutcome.PASSED, report: bool = True) -> dict:
    check = {"outcome": outcome, "run": {"kind": "Exited", "code": 0 if outcome is TestOutcome.PASSED else 1},
             "counts": {}, "test_report": TestReport.RECORDED if report else TestReport.NO_REPORT}
    if report:
        check["test_results"] = results
    return check


class TheVerdict(unittest.TestCase):
    TESTS = ["tests/test_a.py::test_new", "tests/sub/test_c.py::TestGroup::test_added"]

    def test_every_selected_test_passed_in_every_parametrization(self):
        results = {"tests.test_a::test_new[1]": "passed", "tests.test_a::test_new[2]": "passed",
                   "tests.sub.test_c.TestGroup::test_added": "passed", "tests.test_a::test_newer": "failed"}
        self.assertEqual(owntests.verdict(self.TESTS, run(results))[0], OwnTestsState.PASSED)

    def test_one_failed_parametrization_skip_or_missing_test_fails(self):
        both = {"tests.test_a::test_new[1]": "passed", "tests.sub.test_c.TestGroup::test_added": "passed"}
        for results in ({**both, "tests.test_a::test_new[2]": "failed"}, {**both, "tests.test_a::test_new[1]": "skipped"},
                        {"tests.test_a::test_new[1]": "passed"}):
            self.assertEqual(owntests.verdict(self.TESTS, run(results, TestOutcome.FAILED))[0], OwnTestsState.FAILED)

    def test_a_run_with_no_report_fails_and_a_run_that_ended_as_infrastructure_is_not_run(self):
        self.assertEqual(owntests.verdict(self.TESTS, run({}, TestOutcome.FAILED, report=False))[0], OwnTestsState.FAILED)
        for outcome in (TestOutcome.TIMED_OUT, TestOutcome.OUT_OF_MEMORY, TestOutcome.DOCKER_ERROR):
            self.assertEqual(owntests.verdict(self.TESTS, run({}, outcome, report=False))[0], OwnTestsState.NOT_RUN)

    def test_a_whole_file_is_judged_by_every_test_in_it(self):
        self.assertEqual(owntests.verdict(["tests/test_b.py"], run({"tests.test_b::test_x": "passed"}))[0],
                         OwnTestsState.PASSED)
        self.assertEqual(owntests.verdict(["tests/test_b.py"], run({"::tests.test_b": "error"}, TestOutcome.FAILED))[0],
                         OwnTestsState.FAILED)


def attempt(label: str, number: int, state: OwnTestsState | None) -> dict:
    made = {"id": f"{label}-{number}", "label": label, "number": number, "model": "synthetic",
            "status": {"state": "Graded", "outcome": "Fail"}, "cost": {"kind": "Measured", "usd": 0.02}}
    if state is not None:
        made["own_tests"] = {"state": state}
    return made


class OwnTestsAsAnOutcome(unittest.TestCase):
    def test_a_pass_is_passed_and_not_run_or_no_record_is_no_result(self):
        tasks = [{"id": f"repo-{n}", "status": {"state": "Validated"}, "attempts": [attempt("a", 1, a), attempt("b", 1, b)]}
                 for n, (a, b) in enumerate([(OwnTestsState.NO_OWN_TESTS, OwnTestsState.PASSED),
                                             (OwnTestsState.FAILED, OwnTestsState.PASSED),
                                             (OwnTestsState.PASSED, OwnTestsState.FAILED),
                                             (OwnTestsState.NO_OWN_TESTS, OwnTestsState.NOT_RUN),
                                             (None, OwnTestsState.PASSED)])]
        c = comparison(tasks, ["a", "b"], outcome=JudgedOutcome.OWN_TESTS)
        self.assertEqual(c["matched_cells"], 3)
        self.assertEqual([c["per_arm"][arm]["matched"]["attempts_passed"] for arm in ("a", "b")], [1, 2])
        self.assertEqual(c["against_first_arm"]["b"]["attempts_passed_gap"], 1)
        self.assertEqual(sorted(u["states"]["a" if n == 4 else "b"] for n, u in enumerate(c["unmatched_cells"], 3)),
                         [f"{NO_OWN_TESTS_RESULT}(NotRecorded)", f"{NO_OWN_TESTS_RESULT}(NotRun)"])
        self.assertEqual(c["per_arm"]["b"]["own_tests_states"], {"Failed": 1, "NotRun": 1, "Passed": 3})
        self.assertIn("own tests", render_comparison(c))

    def test_the_hidden_tests_outcome_does_not_read_own_tests(self):
        tasks = [{"id": "repo-0", "status": {"state": "Validated"}, "attempts": [attempt("a", 1, None), attempt("b", 1, None)]}]
        c = comparison(tasks, ["a", "b"])
        self.assertEqual(c["matched_cells"], 1)
        self.assertIsNone(c["per_arm"]["a"]["own_tests_states"])


if __name__ == "__main__":
    unittest.main()
