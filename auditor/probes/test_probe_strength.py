"""Probes of whether a proof says something of its function, on functions and statements the frozen tests do not use.
Real Lean, model stand-ins with prepared Lean text. Nothing here is a result."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.proofstore import ProofStore, StepStates, StoredProof
from blamingo_auditor.prove import (
    PROMPT_STEP_PREFIX, STORED_BEFORE_THIS_CHECK, CompareState, Level, PromptStep, PropertyState, RepoFunction,
    SearchState, StatementState, Strength, StrengthOrigin, StrengthState, TranslationState, prove_rule,
)
from blamingo_auditor.split_runner import local_transport

INSTALL_LEAN = (
    "These probes need the Lean 4 program and found none at $BLAMINGO_LEAN, as lean on the PATH, or at ~/.elan/bin/lean. "
    "Install it with: curl -sSf https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh | "
    "sh -s -- -y --default-toolchain leanprover/lean4:v4.36.0"
)


def lean_program() -> str:
    for candidate in (os.environ.get("BLAMINGO_LEAN"), shutil.which("lean"), str(Path.home() / ".elan/bin/lean")):
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    raise AssertionError(INSTALL_LEAN)


CEIL_AT = '''\
def ceil_at(value: int, top: int) -> int:
    if value > top:
        return top
    return value
'''
CEIL_AT_LEAN = "def ceil_at (value top : Int) : Int := if value > top then top else value\n"

IS_BIG = '''\
def is_big(n: int) -> bool:
    return n > 100
'''
IS_BIG_LEAN = "def is_big (n : Int) : Bool := decide (n > 100)\n"

SCORE = '''\
def score(flag: bool) -> int:
    if flag:
        return 1
    return 2
'''
# Exchanging true and false in a pattern leaves a case missing, which Lean refuses as definitions.
SCORE_LEAN = "def score (flag : Bool) : Int := match flag with | true => 1 | false => 2\n"

ANYTHING_HOLDS = "def holds(arguments, answer):\n    return True\n"
RULE = "The rule under probe."


class ModelStandIn:
    def __init__(self, replies: dict[PromptStep, list[str]]) -> None:
        self.replies = {step: list(texts) for step, texts in replies.items()}

    def __call__(self, prompt: str) -> str:
        step = PromptStep(prompt.split("\n", 1)[0].removeprefix(PROMPT_STEP_PREFIX))
        left = self.replies.get(step, [])
        if not left:
            raise AssertionError(f"the model was asked for {step} once more than prepared")
        return left.pop(0)


class StrengthProbe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.workspace = self.root / "repo"
        self.workspace.mkdir()
        (self.workspace / "lib.py").write_text(CEIL_AT + "\n\n" + IS_BIG + "\n\n" + SCORE, encoding="utf-8")
        self.lean = lean_program()

    def attempt(self, name: str, translation: str, statement: str, proof: str, max_alterations: int = 40):
        model = ModelStandIn({
            PromptStep.Translate: [translation], PromptStep.State: [statement], PromptStep.Prove: [proof],
            PromptStep.Predicate: [ANYTHING_HOLDS],
        })
        return prove_rule(
            model, RepoFunction(self.workspace, "lib", name), RULE, lean=self.lean, transport=local_transport(),
            attempts=1, count=60, seed=11, max_alterations=max_alterations,
        )

    def assert_found_and_says_nothing(self, attempt):
        self.assertEqual((attempt.search.state, attempt.comparison.state), (SearchState.Found, CompareState.Same))
        self.assertEqual(attempt.strength.state, StrengthState.SaysNothing, attempt.strength)
        self.assertNotEqual(attempt.level, Level.Proved)

    def test_a_statement_through_a_helper_that_is_always_true_is_not_proved(self):
        # `keep` answers true for every input, so the statement holds whatever ceil_at answers.
        translation = (
            "def keep (x : Int) : Bool := true\n"
            "def ceil_at (value top : Int) : Int := if keep value = true ∧ value > top then top else value\n"
        )
        attempt = self.attempt(
            "ceil_at", translation, "theorem blamingo_rule (value top : Int) : keep (ceil_at value top) = true", "rfl",
        )
        self.assertEqual((attempt.search.state, attempt.comparison.state), (SearchState.Found, CompareState.Same))
        self.assertNotEqual(attempt.level, Level.Proved, attempt.strength)

    def test_a_statement_about_another_definition_says_nothing_of_the_function(self):
        translation = "def top_of (top : Int) : Int := top + 0\n" + CEIL_AT_LEAN
        attempt = self.attempt(
            "ceil_at", translation,
            "theorem blamingo_rule (value top : Int) : top_of top = top ∧ ceil_at value top = ceil_at value top",
            "⟨by unfold top_of; omega, rfl⟩",
        )
        self.assert_found_and_says_nothing(attempt)

    def test_a_statement_with_a_condition_no_input_meets_says_nothing(self):
        attempt = self.attempt(
            "ceil_at", CEIL_AT_LEAN, "theorem blamingo_rule (value top : Int) (h : value < value) : ceil_at value top = 7",
            "by omega",
        )
        self.assert_found_and_says_nothing(attempt)

    def test_a_statement_true_of_every_function_to_bool_says_nothing(self):
        attempt = self.attempt(
            "is_big", IS_BIG_LEAN, "theorem blamingo_rule (n : Int) : is_big n = true ∨ is_big n = false",
            "by cases is_big n <;> simp",
        )
        self.assert_found_and_says_nothing(attempt)

    def test_with_a_limit_every_alteration_is_tried_or_counted_as_not_tried(self):
        statement = "theorem blamingo_rule (n : Int) (h : n > 100) : is_big n = true"
        proof = "by simp [is_big]; omega"
        unlimited = self.attempt("is_big", IS_BIG_LEAN, statement, proof, max_alterations=1000).strength
        self.assertEqual(unlimited.not_tried, 0)
        total = unlimited.counted + unlimited.dropped
        self.assertGreaterEqual(total, 7, "five comparisons and two edits of 100")
        limited = self.attempt("is_big", IS_BIG_LEAN, statement, proof, max_alterations=3).strength
        self.assertEqual((limited.counted + limited.dropped, limited.not_tried), (3, total - 3), limited)

    def test_an_alteration_lean_refuses_as_definitions_is_dropped_and_never_counted_as_refused(self):
        attempt = self.attempt("score", SCORE_LEAN, "theorem blamingo_rule (flag : Bool) : score flag = score flag", "rfl")
        strength = attempt.strength
        self.assertEqual((strength.state, strength.refused), (StrengthState.SaysNothing, 0), strength)
        self.assertGreaterEqual(strength.dropped, 2, "both exchanges of true and false leave a case missing")
        self.assertNotEqual(attempt.level, Level.Proved)

    def test_the_store_keeps_a_measured_strength_and_an_unmeasured_one_apart(self):
        steps = StepStates(
            TranslationState.Translated, StatementState.Accepted, SearchState.Found, CompareState.Same,
            PropertyState.Held,
        )
        store = ProofStore(self.root / "vault")
        measured = Strength(StrengthState.SaysNothing, 0, 3, 2, 1, StrengthOrigin.Measured)
        store.put(StoredProof("lib", "is_big", "measured", "k1", "", Level.PropertyTested, steps, "v", measured))
        store.put(StoredProof("lib", "is_big", "earlier", "k2", "", Level.Proved, steps, "v"))
        function = RepoFunction(self.workspace, "lib", "is_big")
        self.assertEqual(store.entry(function, "measured").strength, measured)
        earlier = store.entry(function, "earlier")
        self.assertEqual((earlier.level, earlier.strength), (Level.Proved, STORED_BEFORE_THIS_CHECK))
        store.put(earlier)
        self.assertEqual(store.entry(function, "earlier").strength.origin, StrengthOrigin.StoredBeforeThisCheck)

    def test_without_a_found_proof_or_a_same_comparison_nothing_is_altered(self):
        cases = {
            "no proof found": (CEIL_AT_LEAN, SearchState.NoneFound),
            "the translation differs": (
                "def ceil_at (value top : Int) : Int := if value < top then top else value\n", SearchState.Found,
            ),
        }
        for name, (translation, search) in cases.items():
            with self.subTest(case=name):
                attempt = self.attempt(
                    "ceil_at", translation, "theorem blamingo_rule (value top : Int) : ceil_at value top ≥ top",
                    "by unfold ceil_at; split <;> omega",
                )
                self.assertEqual(attempt.search.state, search)
                self.assertEqual(
                    attempt.strength, Strength(StrengthState.NotReached, 0, 0, 0, 0, StrengthOrigin.Measured),
                )
                self.assertNotEqual(attempt.level, Level.Proved)


if __name__ == "__main__":
    unittest.main()
