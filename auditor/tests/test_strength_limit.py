"""Issue #550. The paid judge-again of PR #461 (`experiments/lean-check-461-2026-12-08`) found a proof of R2 that held
on the real code, and still stopped at PropertyTested: `measure_strength` applied its limit of 40 alterations before it
dropped the edits of definitions the statement uses, so all 40 were edits of the helper `pyIsSpace`, each dropped
unrun, and the 25 that could count were never reached. Those edits are now left out before the limit and counted as
dropped without using it; what counts is unchanged. The real Lean 4.36.0 and prepared replies in place of the model,
no model call. The R2 texts are the paid run's own translation, statement and proof, copied from its private proof
record, and the function is PR #461's head as that run read it. Nothing here is a result."""

import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.prove import (
    CompareState, Level, PromptStep, RepoFunction, SearchState, StatementState, StrengthState, TranslationState,
    prove_rule,
)
from blamingo_auditor.split_runner import local_transport
from tests.test_prove import ModelStandIn, lean_program

IS_BIG = "def is_big(n: int) -> bool:\n    return n > 100\n"
# The helper's text has 50 edits (100 twice, the `+` after it, 0 once, `*` once, and 15 times `+ 1` three), all before
# the function, and the statement names it, so each is dropped without Lean. The function's `>` has five, which count.
THRESHOLD_EDITS = 50
IS_BIG_LEAN = (
    "def threshold (n : Int) : Int := 100 + 0 * (n" + " + 1" * 15 + ")\n"
    "def is_big (n : Int) : Bool := decide (n > threshold n)\n"
)
IS_BIG_STATEMENT = "theorem blamingo_rule (n : Int) (h : n > threshold n) : is_big n = true"
IS_BIG_PROOF = "by simp [is_big, h]"
IS_BIG_PREDICATE = 'def holds(arguments, answer):\n    return arguments[0] <= 100 or answer == {"returned": True}\n'

RETRY_AFTER = '''\
import re


def _retry_after_seconds(value: str | None) -> int | None:
    """The seconds a Retry-After header names, or None when it is not a whole number of seconds.

    GitHub sends whole seconds; an HTTP date, an empty value or a negative number counts as no header (#437).
    """
    if value is None or not re.fullmatch(r"[0-9]+", value.strip()):
        return None
    return int(value)
'''
R2 = (
    "A Retry-After that is not a whole number of seconds (an HTTP date, an empty value, a negative number) counts as "
    "absent."
)
R2_TRANSLATION = """\
def pyIsSpace (c : Char) : Bool :=
  let n := c.toNat
  (n ≥ 9 && n ≤ 13) || (n ≥ 0x1c && n ≤ 0x20) || n == 0x85 || n == 0xa0 ||
  n == 0x1680 || (n ≥ 0x2000 && n ≤ 0x200a) || n == 0x2028 || n == 0x2029 ||
  n == 0x202f || n == 0x205f || n == 0x3000

def pyStrip (cs : List Char) : List Char :=
  ((cs.dropWhile pyIsSpace).reverse.dropWhile pyIsSpace).reverse

def isAsciiDigit (c : Char) : Bool :=
  c.toNat ≥ 48 && c.toNat ≤ 57

def digitsValue (cs : List Char) : Int :=
  cs.foldl (fun acc c => acc * 10 + ((c.toNat - 48 : Nat) : Int)) 0

def _retry_after_seconds (value : Option String) : Option Int :=
  match value with
  | none => none
  | some s =>
    let t := pyStrip s.toList
    if !t.isEmpty && t.all isAsciiDigit then some (digitsValue t) else none"""
R2_STATEMENT = """\
theorem blamingo_rule (s : String)
    (h : ¬ (pyStrip s.toList ≠ [] ∧ ∀ c ∈ pyStrip s.toList, c.isDigit = true)) :
    _retry_after_seconds (some s) = _retry_after_seconds none"""
R2_PROOF = """\
by
  show (if (!(pyStrip s.toList).isEmpty && (pyStrip s.toList).all isAsciiDigit) = true then some (digitsValue (pyStrip s.toList)) else none) = none
  generalize pyStrip s.toList = t at h ⊢
  split
  · rename_i hc
    exfalso
    apply h
    rw [Bool.and_eq_true] at hc
    obtain ⟨h1, h2⟩ := hc
    constructor
    · intro ht
      subst ht
      simp at h1
    · intro c hc'
      have hd : isAsciiDigit c = true := List.all_eq_true.mp h2 c hc'
      simp only [isAsciiDigit, Bool.and_eq_true, decide_eq_true_eq] at hd
      first
      | (simp only [Char.isDigit, Bool.and_eq_true, decide_eq_true_eq]
         exact ⟨hd.1, hd.2⟩)
      | (simp only [Char.isDigit, Bool.and_eq_true, decide_eq_true_eq, UInt32.le_iff_toNat_le]
         exact ⟨hd.1, hd.2⟩)
      | (simp [Char.isDigit, UInt32.le_iff_toNat_le] at *
         omega)
      | (simp [Char.isDigit, UInt32.le_iff_toNat_le, Char.toNat] at *
         omega)
  · rfl"""
R2_PREDICATE = '''\
import re


def holds(arguments, answer):
    value = arguments[0]
    if value is None or not re.fullmatch(r"[0-9]+", value.strip()):
        return answer == {"returned": None}
    return True
'''
# Measured at $0 on 2026-12-08 by experiments/lean-check-461-2026-12-08/strength_analysis.py: of 112 alterations, 87
# edit `pyIsSpace`, which the statement reaches through `pyStrip`; of the other 25, 24 count and the proof is refused
# on 10, and one answers as the real function does.
R2_STATEMENT_EDITS = 87


class StrengthLimitAfterTheStatementsEdits(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workspace = Path(folder.name)
        (self.workspace / "sizes.py").write_text(IS_BIG, encoding="utf-8")
        (self.workspace / "github.py").write_text(RETRY_AFTER, encoding="utf-8")
        self.lean = lean_program()

    def attempt(self, module, function, rule, translation, statement, proof, predicate, **limits):
        model = ModelStandIn({
            PromptStep.Translate: [translation], PromptStep.State: [statement], PromptStep.Prove: [proof],
            PromptStep.Predicate: [predicate],
        })
        return prove_rule(
            model, RepoFunction(self.workspace, module, function), rule, lean=self.lean, transport=local_transport(),
            **limits,
        )

    def assert_found_and_same(self, attempt):
        self.assertEqual(
            (attempt.translation.state, attempt.statement.state, attempt.search.state, attempt.comparison.state),
            (TranslationState.Translated, StatementState.Accepted, SearchState.Found, CompareState.Same),
            attempt.search.lean_outputs,
        )

    def test_a_helper_the_statement_names_with_more_edits_than_the_limit_does_not_use_it_up(self):
        def is_big(**limits):
            return self.attempt(
                "sizes", "is_big", "Above 100 is big.", IS_BIG_LEAN, IS_BIG_STATEMENT, IS_BIG_PROOF,
                IS_BIG_PREDICATE, count=200, seed=7, **limits,
            )

        attempt = is_big()
        self.assert_found_and_same(attempt)
        strength = attempt.strength
        self.assertEqual(
            (strength.state, strength.counted, strength.dropped, strength.not_tried),
            (StrengthState.SaysSomething, 5, THRESHOLD_EDITS, 0),
            "every edit of the helper dropped unrun, every edit of the function tried",
        )
        self.assertGreaterEqual(strength.refused, 1, strength)
        self.assertEqual(attempt.level, Level.Proved)

        limited = is_big(max_alterations=2).strength
        self.assertEqual(
            (limited.counted, limited.dropped, limited.not_tried), (2, THRESHOLD_EDITS, 3),
            "the limit is applied to the function's five edits only",
        )

    def test_the_paid_runs_own_proof_of_r2_says_something_and_is_proved(self):
        attempt = self.attempt(
            "github", "_retry_after_seconds", R2, R2_TRANSLATION, R2_STATEMENT, R2_PROOF, R2_PREDICATE,
        )
        self.assert_found_and_same(attempt)
        strength = attempt.strength
        self.assertEqual(
            (strength.state, strength.refused, strength.counted, strength.dropped, strength.not_tried),
            (StrengthState.SaysSomething, 10, 24, R2_STATEMENT_EDITS + 1, 0),
            "the paid run measured NotMeasured, counted 0, dropped 40, not tried 72",
        )
        self.assertEqual(attempt.level, Level.Proved)


if __name__ == "__main__":
    unittest.main()
