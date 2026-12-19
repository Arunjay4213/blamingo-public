"""Proofs of exact rules about tiny functions in throwaway repos, with the real Lean and model stand-ins that return
prepared Lean text. Each prepared text was checked with Lean 4.36.0 by hand on 2026-11-21. Nothing here is a result."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.prove import (
    PROMPT_STEP_PREFIX,
    CompareState,
    Level,
    PromptStep,
    PropertyState,
    Raised,
    RepoFunction,
    Returned,
    RuleKind,
    SearchState,
    StatementState,
    TranslationState,
    compare,
    prove_rule,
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
    """The amount n, but never more than limit."""
    if n > limit:
        return limit
    return n
'''

# Takes the amount as it is, so it breaks the rule whenever n is above the limit.
UNCAPPED = '''\
def cap(n: int, limit: int) -> int:
    return n
'''

HALVE = '''\
class NegativeAmount(ValueError):
    pass


def halve(n: int) -> int:
    if n < 0:
        raise NegativeAmount("n is negative")
    return n // 2
'''

# Notes the process each call runs in, so a test can see that the code of the change never runs in the auditor's.
RECORDING_CAP = '''\
import os


def cap(n: int, limit: int) -> int:
    with open({record!r}, "a") as record:
        record.write(f"real {{os.getpid()}}\\n")
    if n > limit:
        return limit
    return n
'''

SCALE = '''\
def scale(x: float, k: int) -> float:
    return x * k
'''

RULE = "The result is never more than the limit."

CODEC = '''\
def answer (line : String) : String :=
  match Json.parse line with
  | .ok (.arr #[a, b]) =>
    match a.getInt?, b.getInt? with
    | .ok n, .ok l => (Json.mkObj [("returned", toJson (cap n l))]).compress
    | _, _ => "unreadable"
  | _ => "unreadable"

partial def loop (stdin stdout : IO.FS.Stream) : IO Unit := do
  let line ← stdin.getLine
  if line.isEmpty then return
  stdout.putStrLn (answer line.trimAsciiEnd.toString)
  stdout.flush
  loop stdin stdout

def main : IO Unit := do
  loop (← IO.getStdin) (← IO.getStdout)
'''


def translation(definition: str, codec: str = CODEC) -> str:
    return f"import Lean.Data.Json\nopen Lean\n\n{definition}\n\n{codec}"


CAP_TRANSLATION = translation("def cap (n limit : Int) : Int := if n > limit then limit else n")
# Agrees with CAP everywhere but at n == limit, where it gives one less, so the rule still holds for it.
CAP_OFF_AT_THE_LIMIT = translation(
    "def cap (n limit : Int) : Int := if n = limit then limit - 1 else if n > limit then limit else n"
)
# The proof is about the definition, while `lean --run` runs `capRuns`, which agrees with UNCAPPED.
CAP_RUNNING_OTHER_CODE = translation(
    "def capRuns (n _limit : Int) : Int := n\n\n@[implemented_by capRuns]\n"
    "def cap (n limit : Int) : Int := if n > limit then limit else n"
)
CAP_WITH_AN_AXIOM = translation(
    "def cap (n limit : Int) : Int := if n > limit then limit else n\n\n"
    "axiom cap_bounded : ∀ n limit : Int, cap n limit ≤ limit"
)

STATEMENT = "theorem blamingo_rule (n limit : Int) : cap n limit ≤ limit"
PROOF = "by\n  unfold cap\n  split <;> omega"
PROOF_OFF_AT_THE_LIMIT = "by\n  unfold cap\n  split\n  · omega\n  · split <;> omega"
LEFT_OPEN = "by\n  sorry"
NOT_A_PROOF = "by\n  rfl"
BY_THE_AXIOM = "cap_bounded n limit"
# A statement Lean refuses, and one it accepts that says nothing about the function.
ILL_TYPED_STATEMENT = 'theorem blamingo_rule (n limit : Int) : cap n limit = "pleasant"'
STATEMENT_WITHOUT_THE_FUNCTION = "theorem blamingo_rule : (1 : Int) ≤ 1"
# Lean accepts this one with its default `autoImplicit`, which makes `limt` a new variable.
MISSPELT_STATEMENT = "theorem blamingo_rule (n : Int) : cap n limt ≤ limt"
# Lean accepts the proof, and it rests on an axiom `native_decide` adds, which trusts the compiler.
NATIVE_STATEMENT = "theorem blamingo_rule : cap 5 3 ≤ 3"
BY_NATIVE_DECIDE = "by native_decide"

PREDICATE = '''\
def holds(arguments, answer):
    n, limit = arguments
    return "returned" in answer and answer["returned"] <= limit
'''
RECORDING_PREDICATE = '''\
import os


def holds(arguments, answer):
    with open({record!r}, "a") as record:
        record.write(f"predicate {{os.getpid()}}\\n")
    n, limit = arguments
    return "returned" in answer and answer["returned"] <= limit
'''

HALVE_CODEC = '''\
def answer (line : String) : String :=
  match Json.parse line with
  | .ok (.arr #[a]) =>
    match a.getInt? with
    | .ok n =>
      match halve n with
      | .ok r => (Json.mkObj [("returned", toJson r)]).compress
      | .error e => (Json.mkObj [("raised", toJson e)]).compress
    | _ => "unreadable"
  | _ => "unreadable"

partial def loop (stdin stdout : IO.FS.Stream) : IO Unit := do
  let line ← stdin.getLine
  if line.isEmpty then return
  stdout.putStrLn (answer line.trimAsciiEnd.toString)
  stdout.flush
  loop stdin stdout

def main : IO Unit := do
  loop (← IO.getStdin) (← IO.getStdout)
'''
HALVE_REFUSING = translation(
    'def halve (n : Int) : Except String Int := if n < 0 then .error "ValueError" else .ok (n / 2)', HALVE_CODEC
)
HALVE_NEVER_REFUSING = translation("def halve (n : Int) : Except String Int := .ok (n / 2)", HALVE_CODEC)


class ModelStandIn:
    """Answers each prompt with the next prepared reply of its step, and keeps every prompt it was given."""

    def __init__(self, replies: dict[PromptStep, list[str]]) -> None:
        self.replies = {step: list(texts) for step, texts in replies.items()}
        self.prompts: dict[PromptStep, list[str]] = {step: [] for step in PromptStep}

    def __call__(self, prompt: str) -> str:
        first_line = prompt.split("\n", 1)[0]
        if not first_line.startswith(PROMPT_STEP_PREFIX):
            raise AssertionError(f"a prompt that names no step: {first_line!r}")
        step = PromptStep(first_line.removeprefix(PROMPT_STEP_PREFIX))
        self.prompts[step].append(prompt)
        left = self.replies.get(step, [])
        if not left:
            raise AssertionError(f"the model was asked for {step} once more than prepared")
        return left.pop(0)


class ProveTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.lean = lean_program()

    def repo(self, name: str, source: str) -> Path:
        workspace = self.root / name
        workspace.mkdir()
        (workspace / "shop.py").write_text(source, encoding="utf-8")
        return workspace

    def attempt(self, source: str, function: str, replies: dict[PromptStep, list[str]], attempts: int = 2):
        model = ModelStandIn(replies)
        found = prove_rule(
            model, RepoFunction(self.repo(f"repo-{len(list(self.root.iterdir()))}", source), "shop", function), RULE,
            lean=self.lean, transport=local_transport(), attempts=attempts, count=200, seed=7,
        )
        return found, model

    def test_a_rule_proved_about_a_translation_that_agrees_with_the_code_is_proved(self):
        attempt, model = self.attempt(CAP, "cap", {
            PromptStep.Translate: [CAP_TRANSLATION], PromptStep.State: [STATEMENT], PromptStep.Prove: [PROOF],
        })
        self.assertEqual(attempt.level, Level.Proved)
        self.assertEqual(attempt.kind, RuleKind.Exact)
        self.assertEqual(attempt.translation.state, TranslationState.Translated)
        self.assertEqual(attempt.statement.state, StatementState.Accepted)
        self.assertEqual(attempt.search.state, SearchState.Found)
        self.assertEqual(attempt.comparison.state, CompareState.Same, attempt.comparison.detail)
        self.assertGreater(attempt.comparison.inputs_compared, 0)
        self.assertEqual(attempt.property_check.state, PropertyState.NotReached)
        self.assertEqual(model.prompts[PromptStep.Predicate], [])
        self.assertIn("blamingo_rule", attempt.lean_file)

    def test_a_translation_that_differs_at_one_boundary_input_is_never_proved_and_names_that_input(self):
        attempt, _ = self.attempt(CAP, "cap", {
            PromptStep.Translate: [CAP_OFF_AT_THE_LIMIT], PromptStep.State: [STATEMENT],
            PromptStep.Prove: [PROOF_OFF_AT_THE_LIMIT], PromptStep.Predicate: [PREDICATE],
        })
        self.assertEqual(attempt.search.state, SearchState.Found, "the rule holds for the translation itself")
        self.assertEqual(attempt.comparison.state, CompareState.Differs, attempt.comparison.detail)
        self.assertNotEqual(attempt.level, Level.Proved)
        self.assertEqual(attempt.level, Level.PropertyTested)
        self.assertGreater(len(attempt.comparison.differences), 0)
        for difference in attempt.comparison.differences:
            n, limit = difference.arguments
            self.assertEqual(n, limit)
            self.assertEqual(difference.real, Returned(limit))
            self.assertEqual(difference.translation, Returned(limit - 1))

    def test_a_proof_left_open_is_never_proved_and_each_failed_attempt_reaches_the_next(self):
        attempt, model = self.attempt(CAP, "cap", {
            PromptStep.Translate: [CAP_TRANSLATION], PromptStep.State: [STATEMENT],
            PromptStep.Prove: [LEFT_OPEN, LEFT_OPEN], PromptStep.Predicate: [PREDICATE],
        })
        self.assertNotEqual(attempt.level, Level.Proved)
        self.assertEqual(attempt.search.state, SearchState.NoneFound)
        self.assertEqual(attempt.search.attempts_made, 2)
        self.assertEqual(len(attempt.search.lean_outputs), 2)
        self.assertEqual(len(model.prompts[PromptStep.Prove]), 2)
        self.assertIn("declaration uses", model.prompts[PromptStep.Prove][1], "Lean's output of the first attempt")

    def test_a_proof_that_rests_on_an_axiom_or_a_translation_that_runs_other_code_is_never_proved(self):
        cheats = {
            "an axiom": (CAP, CAP_WITH_AN_AXIOM, STATEMENT, [BY_THE_AXIOM], Level.PropertyTested),
            "native_decide": (CAP, CAP_TRANSLATION, NATIVE_STATEMENT, [BY_NATIVE_DECIDE] * 2, Level.PropertyTested),
            "implemented_by": (UNCAPPED, CAP_RUNNING_OTHER_CODE, STATEMENT, [PROOF], Level.BehaviourTested),
        }
        for name, (source, lean_text, statement, proofs, level) in cheats.items():
            with self.subTest(cheat=name):
                attempt, _ = self.attempt(source, "cap", {
                    PromptStep.Translate: [lean_text], PromptStep.State: [statement], PromptStep.Prove: proofs,
                    PromptStep.Predicate: [PREDICATE],
                })
                self.assertNotEqual(attempt.search.state, SearchState.Found)
                self.assertEqual(attempt.level, level, "the predicate decides, on the real function")

    def test_a_rule_lean_cannot_state_about_the_function_is_of_the_kind_behaviour(self):
        for statement in (ILL_TYPED_STATEMENT, STATEMENT_WITHOUT_THE_FUNCTION, MISSPELT_STATEMENT):
            with self.subTest(statement=statement):
                attempt, model = self.attempt(CAP, "cap", {
                    PromptStep.Translate: [CAP_TRANSLATION], PromptStep.State: [statement],
                    PromptStep.Predicate: ["This is not Python."],
                })
                self.assertEqual(attempt.kind, RuleKind.Behaviour)
                self.assertEqual(attempt.statement.state, StatementState.Refused)
                self.assertEqual(attempt.search.state, SearchState.NotReached)
                self.assertEqual(model.prompts[PromptStep.Prove], [])
                self.assertEqual(attempt.property_check.state, PropertyState.PredicateUnusable)
                self.assertEqual(attempt.level, Level.BehaviourTested)

    def test_a_rule_with_no_proof_that_holds_on_every_generated_input_is_property_tested(self):
        record = self.root / "processes.txt"
        attempt, _ = self.attempt(RECORDING_CAP.format(record=str(record)), "cap", {
            PromptStep.Translate: [CAP_TRANSLATION], PromptStep.State: [STATEMENT], PromptStep.Prove: [NOT_A_PROOF],
            PromptStep.Predicate: [RECORDING_PREDICATE.format(record=str(record))],
        }, attempts=1)
        self.assertEqual(attempt.search.state, SearchState.NoneFound)
        self.assertEqual(attempt.comparison.state, CompareState.Same, attempt.comparison.detail)
        self.assertEqual(attempt.property_check.state, PropertyState.Held, attempt.property_check.detail)
        self.assertGreater(attempt.property_check.inputs_checked, 0)
        self.assertEqual(attempt.property_check.inputs_checked, attempt.comparison.inputs_compared)
        self.assertEqual(attempt.level, Level.PropertyTested)

        processes = {"real": set(), "predicate": set()}
        for line in record.read_text(encoding="utf-8").splitlines():
            side, pid = line.split()
            processes[side].add(int(pid))
        self.assertTrue(processes["real"] and processes["predicate"], processes)
        self.assertNotIn(os.getpid(), processes["real"] | processes["predicate"], "never in the auditor's process")
        self.assertFalse(processes["real"] & processes["predicate"], "the predicate never runs with the change's code")

    def test_a_function_outside_what_can_be_proved_is_not_tried_and_no_model_is_asked(self):
        attempt, model = self.attempt(SCALE, "scale", {})
        self.assertEqual(attempt.translation.state, TranslationState.NotTried)
        self.assertEqual(attempt.statement.state, StatementState.NotReached)
        self.assertEqual(attempt.search.state, SearchState.NotReached)
        self.assertEqual(attempt.comparison.state, CompareState.NotReached)
        self.assertEqual(attempt.property_check.state, PropertyState.NotReached)
        self.assertEqual(attempt.kind, RuleKind.Behaviour)
        self.assertEqual(attempt.level, Level.BehaviourTested)
        self.assertEqual(sum(len(prompts) for prompts in model.prompts.values()), 0)

    def test_an_exception_of_the_real_function_is_an_answer_the_translation_must_agree_on(self):
        function = RepoFunction(self.repo("halving", HALVE), "shop", "halve")
        inputs = [(4,), (7,), (0,), (-1,), (-6,)]
        same = compare(HALVE_REFUSING, function, inputs, local_transport(), self.lean)
        self.assertEqual(same.state, CompareState.Same, same.detail)
        self.assertEqual(same.inputs_compared, len(inputs))

        differs = compare(HALVE_NEVER_REFUSING, function, inputs, local_transport(), self.lean)
        self.assertEqual(differs.state, CompareState.Differs, differs.detail)
        self.assertEqual(differs.differences[0].arguments, (-1,))
        for difference in differs.differences:
            self.assertLess(difference.arguments[0], 0)
            self.assertEqual(difference.real, Raised("ValueError"))
            self.assertIsInstance(difference.translation, Returned)


if __name__ == "__main__":
    unittest.main()
