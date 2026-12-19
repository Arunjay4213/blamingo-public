"""Whether a proof says something of its function, through `prove_rule` and the command line with the real Lean and a
model stand-in that returns prepared Lean text.

The one place `measure_strength` edits in the translation of `cap` is its comparison `>`, so with a limit of 5 the
alterations tried are exactly `<`, `≤`, `≥`, `=` and `≠`. Each was checked with Lean 4.36.0 by hand on 2026-11-22:
`≥` answers as the real function does on every input and is dropped; the other four differ from it and count. The
proof of the bound is refused on `<`, `≤` and `=` and accepted on `≠`; the proof of the reflexive statement and the
proof of the existential one are accepted on all five. Nothing here is a result."""

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import cli
from blamingo_auditor.proofstore import ProofStore, StepStates, StoredProof, key_of
from blamingo_auditor.prove import (
    PROMPT_STEP_PREFIX, CompareState, Level, PromptStep, PropertyState, RepoFunction, SearchState, StatementState,
    StrengthOrigin, StrengthState, TranslationState, lean_version, prove_rule, read_function,
)
from blamingo_auditor.split_runner import local_transport

INSTALL_LEAN = (
    "These tests need the Lean 4 program and found none at $BLAMINGO_LEAN, as lean on the PATH, or at ~/.elan/bin/lean. "
    "Install it with: curl -sSf https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh | "
    "sh -s -- -y --default-toolchain leanprover/lean4:v4.36.0"
)


def lean_program() -> str:
    for candidate in (os.environ.get("BLAMINGO_LEAN"), shutil.which("lean"), str(Path.home() / ".elan/bin/lean")):
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    raise AssertionError(INSTALL_LEAN)


CAP = '''\
def cap(n: int, limit: int) -> int:
    if n > limit:
        return limit
    return n
'''

TRANSLATION = "def cap (n limit : Int) : Int := if n > limit then limit else n\n"
RULE = "The result is never more than the limit."
STATEMENT = "theorem blamingo_rule (n limit : Int) : cap n limit ≤ limit"
PROOF = "by\n  unfold cap\n  split <;> omega"
# Each holds for any function at all, so neither says anything of cap.
SAYS_NOTHING = {
    "reflexive": ("theorem blamingo_rule (n limit : Int) : cap n limit = cap n limit", "rfl"),
    "existential": ("theorem blamingo_rule (n limit : Int) : ∃ p, cap n limit = p", "⟨_, rfl⟩"),
}
PREDICATE = '''\
def holds(arguments, answer):
    n, limit = arguments
    return "returned" in answer and answer["returned"] <= limit
'''
MAX_ALTERATIONS = 5


class ModelStandIn:
    """Answers each prompt with the next prepared reply of its step."""

    def __init__(self, replies: dict[PromptStep, list[str]]) -> None:
        self.replies = {step: list(texts) for step, texts in replies.items()}

    def __call__(self, prompt: str) -> str:
        step = PromptStep(prompt.split("\n", 1)[0].removeprefix(PROMPT_STEP_PREFIX))
        left = self.replies.get(step, [])
        if not left:
            raise AssertionError(f"the model was asked for {step} once more than prepared")
        return left.pop(0)


def run(*arguments: object) -> tuple[int, dict]:
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        status_code = cli.main([str(argument) for argument in arguments])
    return status_code, json.loads(printed.getvalue())


class StrengthTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.workspace = self.root / "repo"
        self.workspace.mkdir()
        (self.workspace / "shop.py").write_text(CAP, encoding="utf-8")
        self.function = RepoFunction(self.workspace, "shop", "cap")
        self.lean = lean_program()

    def attempt(self, statement: str, proof: str, max_alterations: int = MAX_ALTERATIONS):
        model = ModelStandIn({
            PromptStep.Translate: [TRANSLATION], PromptStep.State: [statement], PromptStep.Prove: [proof],
            PromptStep.Predicate: [PREDICATE],
        })
        return prove_rule(
            model, self.function, RULE, lean=self.lean, transport=local_transport(), attempts=1, count=100, seed=3,
            max_alterations=max_alterations,
        )

    def test_a_proof_refused_on_an_alteration_of_its_function_says_something_is_proved_and_is_printed_so(self):
        attempt = self.attempt(STATEMENT, PROOF)
        strength = attempt.strength
        self.assertEqual((strength.state, strength.origin), (StrengthState.SaysSomething, StrengthOrigin.Measured))
        self.assertEqual(
            (strength.refused, strength.counted, strength.dropped), (3, 4, 1),
            "refused on <, ≤ and =, accepted on ≠, and ≥ dropped because it answers as the real function does",
        )
        self.assertEqual(attempt.level, Level.Proved)

        vault = self.root / "vault"
        replies = self.root / "replies.json"
        replies.write_text(json.dumps({
            str(PromptStep.Translate): [TRANSLATION], str(PromptStep.State): [STATEMENT],
            str(PromptStep.Prove): [PROOF],
        }), encoding="utf-8")
        code, proved = run(
            "prove", "--vault", vault, "--workspace", self.workspace, "--module", "shop", "--function", "cap",
            "--rule", RULE, "--replies", replies, "--lean", self.lean, "--count", 100,
        )
        self.assertEqual((code, proved["state"], proved["level"]), (0, "Stored", "Proved"), proved)
        self.assertEqual((proved["strength"]["state"], proved["strength"]["origin"]), ("SaysSomething", "Measured"))
        self.assertGreaterEqual(proved["strength"]["refused"], 1)

        earlier_rule = "The result is never more than the limit, as stored by version 0.2."
        version = lean_version(self.lean)
        sources = read_function(self.function)
        ProofStore(vault).put(StoredProof(
            "shop", "cap", earlier_rule, key_of(sources.source, sources.callees, earlier_rule, version), "",
            Level.Proved,
            StepStates(
                TranslationState.Translated, StatementState.Accepted, SearchState.Found, CompareState.Same,
                PropertyState.NotReached,
            ),
            version,
        ))
        code, listed = run("proof-status", "--vault", vault, "--workspace", self.workspace, "--lean", self.lean)
        self.assertEqual((code, listed["state"]), (0, "Listed"), listed)
        by_rule = {entry["rule"]: entry for entry in listed["entries"]}
        self.assertEqual(by_rule[RULE]["strength"], proved["strength"])
        self.assertEqual(
            (by_rule[earlier_rule]["status"], by_rule[earlier_rule]["strength"]["state"],
             by_rule[earlier_rule]["strength"]["origin"]),
            ("Proved", "NotMeasured", "StoredBeforeThisCheck"),
        )

    def test_a_statement_that_holds_for_any_function_says_nothing_and_is_never_proved(self):
        for name, (statement, proof) in SAYS_NOTHING.items():
            with self.subTest(statement=name):
                attempt = self.attempt(statement, proof)
                strength = attempt.strength
                self.assertEqual(
                    (strength.state, strength.refused, strength.counted, strength.dropped),
                    (StrengthState.SaysNothing, 0, 4, 1),
                )
                self.assertEqual((attempt.search.state, attempt.comparison.state), (SearchState.Found, CompareState.Same))
                self.assertEqual(attempt.level, Level.PropertyTested)

    def test_with_no_alteration_tried_the_strength_is_not_measured_and_the_rule_is_not_proved(self):
        attempt = self.attempt(STATEMENT, PROOF, max_alterations=0)
        strength = attempt.strength
        self.assertEqual((strength.state, strength.counted, strength.dropped), (StrengthState.NotMeasured, 0, 0))
        self.assertGreaterEqual(strength.not_tried, MAX_ALTERATIONS)
        self.assertEqual(attempt.search.state, SearchState.Found)
        self.assertEqual(attempt.level, Level.PropertyTested)


if __name__ == "__main__":
    unittest.main()
