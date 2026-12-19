"""Issue #670: a fault of the judge's setup costs the person nothing, and a change cannot use such an ending to run its
code against the sealed tests for free; a deeply nested file of a change that passed never stops `job-judge` before
the pass is reported. Made-up repo of `test_jobs`, `--runner local`, prepared replies; no model, no docker."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_auditor import alterations
from blamingo_auditor.inputs import OutsideScope, signature_of
from blamingo_auditor.prove import FunctionNotFound, RepoFunction, read_function
from blamingo_auditor.runner import LocalRunner, RunCause, RunResult, RunState, TestOutcome
from blamingo_auditor.vault import SealedSuite
from tests.test_jobs import JobsTest

# A dispatch function of 400 arms: Python imports it, and a recursive walk of its tree goes past a recursion limit of
# 300. The review of 2026-12-12 (A26) found 1,000 arms past the default limit of 1,000; at 1,500 the planner takes about
# a minute to get there, since each arm before it is an edit whose file is parsed and compiled.
DEEP = "def dispatch(a: int) -> int:\n    if a == 0:\n        return 0\n" + "".join(
    f"    elif a == {arm}:\n        return {arm}\n" for arm in range(1, 400)
)
DEEP_LIMIT = 300
# A whole module Python's own parser refuses as too deep, which a change can still add when no sealed test imports it.
TOO_DEEP = "X = " + " + ".join(["1"] * 20_000) + "\n"


class SetupFaultsGiveTheAttemptBack(JobsTest):
    def judge_ending(self, run: RunResult, task: str = "T-7") -> dict:
        """The judge's open result when its run on the change ends as `run`, with one attempt allowed."""
        with mock.patch.object(LocalRunner, "run", return_value=run):
            return self.judge(task, "good", max_attempts=1)[1]

    def test_a_judge_whose_subject_never_started_gives_its_attempt_back_however_often_it_happens(self):
        self.started_and_sealed("T-7")
        for _ in range(3):
            judged = self.judge_ending(RunResult(RunState.CouldNotRun, {}, "made up", RunCause.SubjectDidNotStart))
            self.assertEqual((judged["state"], judged["cause"]), ("CouldNotRun", "SubjectDidNotStart"), judged)
            self.assertEqual((judged["attempts_used"], judged["attempts_left"], judged["attempt"]), (0, 1, "GivenBack"))
            self.assertEqual(judged["certificate"]["cause"], "SubjectDidNotStart")

        status, passed = self.judge("T-7", "good", max_attempts=1)
        self.assertEqual((status, passed["state"], passed["attempts_used"], passed["attempts_left"]), (0, "Passed", 1, 0))
        self.assertNotIn("attempt", passed)

    def test_each_ending_the_change_cannot_bring_about_gives_the_attempt_back(self):
        for number, cause in enumerate((RunCause.SubjectDidNotStart, RunCause.WorkspaceUnusable,
                                        RunCause.JudgeSideNotIsolated)):
            with self.subTest(cause):
                task = f"T-{number}"
                self.started_and_sealed(task)
                judged = self.judge_ending(RunResult(RunState.CouldNotRun, {}, "made up", cause), task)
                self.assertEqual((judged["state"], judged["attempts_used"], judged["attempt"]),
                                 ("CouldNotRun", 0, "GivenBack"), judged)

    def test_an_ending_a_change_can_bring_about_spends_the_attempt(self):
        # A change can steer each of these by what a sealed test gives it, so a free one would tell it about the tests:
        # it breaks the wire or holds callbacks open; it adds a link on a sealed file's path; its code in the judge's
        # process ends it (container and local runners); it makes the run long until a starting subject meets the
        # limit; and a test it already failed keeps the verdict Failed.
        endings = {
            "WireBroken": RunResult(RunState.CouldNotRun, {}, "made up", RunCause.WireBroken),
            "CallbacksBeyondLimit": RunResult(RunState.CouldNotRun, {}, "made up", RunCause.CallbacksBeyondLimit),
            "TestFilePathRefused": RunResult(RunState.CouldNotRun, {}, "made up", RunCause.TestFilePathRefused),
            "RunnerFailed": RunResult(RunState.CouldNotRun, {}, "made up", RunCause.RunnerFailed),
            "TimedOut while a subject started": RunResult(RunState.TimedOut, {}, "made up", RunCause.SubjectDidNotStart),
            "Failed before a subject did not start": RunResult(
                RunState.CouldNotRun, {"tests/test_bank.py::test_returns_amount": TestOutcome.Failed}, "made up",
                RunCause.SubjectDidNotStart,
            ),
        }
        for number, (name, run) in enumerate(endings.items()):
            with self.subTest(name):
                task = f"T-{number}"
                self.started_and_sealed(task)
                judged = self.judge_ending(run, task)
                self.assertEqual((judged["attempts_used"], judged["attempts_left"]), (1, 0), judged)
                self.assertNotIn("attempt", judged)
                self.assertEqual(self.judge(task, "good", max_attempts=1)[1]["state"], "NoAttemptLeft")


class DeeplyNestedFiles(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base, self.changed = Path(scratch.name) / "base", Path(scratch.name) / "changed"
        self.base.mkdir()
        self.changed.mkdir()

    def test_a_changed_file_too_deep_to_walk_is_not_edited_and_stops_nothing(self):
        limit = sys.getrecursionlimit()
        sys.setrecursionlimit(DEEP_LIMIT)
        self.addCleanup(sys.setrecursionlimit, limit)
        for name, source in (("dispatch.py", DEEP), ("generated.py", TOO_DEEP)):
            with self.subTest(name):
                (self.changed / name).write_text(source)
                edits, left_out, not_edited = alterations.plan_edits(
                    SealedSuite(ticket_id="T-1", files={}, canary="c"), self.base, self.changed,
                )
                self.assertIn(name, not_edited)
                (self.changed / name).unlink()

    def test_a_module_too_deep_to_parse_is_no_module_for_the_proofs(self):
        (self.changed / "generated.py").write_text(TOO_DEEP + "\n\ndef fee(n: int) -> int:\n    return n\n")
        with self.assertRaises(FunctionNotFound):
            read_function(RepoFunction(self.changed, "generated", "fee"))

    def test_an_annotation_too_deep_to_walk_puts_the_function_outside_the_proofs(self):
        deep = " | ".join(["None"] * 500) + " | int"
        for source in (f"def fee(n: {deep}) -> int:\n    return 1\n", f"def fee(n: int) -> {deep}:\n    return 1\n"):
            with self.subTest(source[:20]), self.assertRaises(OutsideScope):
                signature_of(source)


# The frozen tests of JobsTest run in their own file, and are not to run a second time from this one.
for inherited in [name for name in dir(JobsTest) if name.startswith("test_") and name not in vars(SetupFaultsGiveTheAttemptBack)]:
    setattr(SetupFaultsGiveTheAttemptBack, inherited, None)
del JobsTest


if __name__ == "__main__":
    unittest.main()
