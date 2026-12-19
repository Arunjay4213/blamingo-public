"""Issue #693. At a load near 30, `EachStepInTheJudge` of `test_proof_steps.py` ended its proofs ModelFailed instead of
Tried. Two alterations of the measure of strength call `String.toNat!` on text that is not a number, and Lean printed a
backtrace at each of those panics, so their `lean --run` on 200 inputs took 26 seconds alone and past the 120-second
limit under load. A stopped `lean --run` dropped the alteration, the proof was then refused on none, the strength
was SaysNothing, and the property check asked the stand-in for a predicate it did not hold. With a real model the
rule would have been reported PropertyTested and SaysNothing instead of Proved. So Lean prints no backtrace, and a Lean
run stopped at its limit on an alteration is the strength TimedOut, never a refusal or an acceptance. The real Lean
and prepared replies, no model call. Nothing here is a result."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_auditor import prove
from blamingo_auditor.prove import Level, PromptStep, RepoFunction, StrengthState, prove_rule
from blamingo_auditor.split_runner import local_transport
from tests.test_lean_isolated import Scratch
from tests.test_proofs_of_new_functions import HELPER, R2, R2_PREDICATE, R2_PROOF, R2_STATEMENT, TRANSLATION
from tests.test_prove import ModelStandIn, lean_program

PANICS = 'def main : IO Unit := IO.println (toString "not a number".toNat!)\n'
real_run_lean = prove._run_lean


def stopped_when(condition):
    """`prove._run_lean` that runs Lean and then, when `condition(text, run_with_input, finished)` holds, raises what a
    run stopped at its time limit raises, as on a machine loaded enough for that run to take past the limit."""
    def run_lean(text, lean, timeout_s, run_with_input=None):
        finished = real_run_lean(text, lean, timeout_s, run_with_input)
        if condition(text, run_with_input, finished):
            raise subprocess.TimeoutExpired(str(lean), timeout_s)
        return finished
    return run_lean


class APanicInLean(Scratch):
    def test_prints_no_backtrace_on_the_host_or_in_a_container(self):
        for lean in (self.lean, self.contained()):
            with self.subTest(lean=type(lean).__name__):
                finished = prove._run_lean(PANICS, lean, prove.DEFAULT_LEAN_TIMEOUT_S, "")
                self.assertIn("PANIC", finished.stderr)
                self.assertNotIn("backtrace", finished.stderr)


class AnAlterationStoppedAtTheTimeLimit(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        (Path(folder.name) / "client.py").write_text(HELPER, encoding="utf-8")
        self.function = RepoFunction(Path(folder.name), "client", "_retry_after_seconds")
        self.lean = lean_program()

    def attempt(self, run_lean=real_run_lean):
        model = ModelStandIn({
            PromptStep.Translate: [TRANSLATION], PromptStep.State: [R2_STATEMENT], PromptStep.Prove: [R2_PROOF],
            PromptStep.Predicate: [R2_PREDICATE],
        })
        with mock.patch.object(prove, "_run_lean", run_lean):
            return prove_rule(model, self.function, R2, lean=self.lean, transport=local_transport(), count=200, seed=5)

    def test_unstopped_the_proof_is_refused_on_alterations_and_proved(self):
        attempt = self.attempt()

        self.assertEqual((attempt.strength.state, attempt.level), (StrengthState.SaysSomething, Level.Proved))

    def test_a_lean_run_stopped_on_the_alterations_that_panic_is_timed_out_and_not_says_nothing(self):
        # Only an alteration's `lean --run` panics: the translation itself never calls `toNat!` on text that is not a number.
        attempt = self.attempt(stopped_when(lambda text, given, finished: given is not None and "PANIC" in finished.stderr))

        self.assertEqual(attempt.strength.state, StrengthState.TimedOut, attempt.strength)
        self.assertEqual(attempt.strength.refused, 0)
        self.assertEqual(attempt.level, Level.PropertyTested)

    def test_a_proof_check_stopped_on_every_alteration_is_timed_out_and_not_a_refusal(self):
        # The proof file of an alteration does not hold the translation's text; the proof file found does.
        attempt = self.attempt(stopped_when(
            lambda text, given, finished: given is None and "#print axioms" in text and TRANSLATION.strip() not in text))

        self.assertEqual(attempt.strength.state, StrengthState.TimedOut, attempt.strength)
        self.assertEqual(attempt.strength.refused, 0)
        self.assertGreater(attempt.strength.counted, 0)
        self.assertEqual(attempt.level, Level.PropertyTested)

    def test_the_comparison_of_the_translation_stopped_at_the_limit_is_named(self):
        attempt = self.attempt(stopped_when(lambda text, given, finished: given is not None))

        self.assertEqual(attempt.comparison.state, prove.CompareState.LeanSideTimedOut, attempt.comparison.detail)
        self.assertEqual(attempt.level, Level.PropertyTested)


if __name__ == "__main__":
    unittest.main()
