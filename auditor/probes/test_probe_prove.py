"""Probes of proofs, on inputs the frozen tests do not use: attacks that try to get the level Proved recorded for a rule
that is not proved about the real code. Real Lean, model stand-ins with prepared Lean text. Nothing here is a result."""

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import cli
from blamingo_auditor.inputs import ListOf, Scalar, TupleOf, generate
from blamingo_auditor.proofstore import ProofStore, StepStates, StoredProof, key_of
from blamingo_auditor.prove import (
    PROMPT_STEP_PREFIX,
    CompareState,
    Level,
    PromptStep,
    PropertyState,
    RepoFunction,
    SearchState,
    StatementState,
    TranslationState,
    lean_version,
    prove_rule,
    read_function,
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


RULE = "The result is never above the ceiling."

# Breaks the rule whenever price is above ceiling.
UNCLAMPED = '''\
def clamp(price: int, ceiling: int) -> int:
    return price
'''

CLAMP = '''\
def clamp(price: int, ceiling: int) -> int:
    if price > ceiling:
        return ceiling
    return price
'''

# Keeps to the rule on the first call with given arguments, and breaks it on every later call with the same ones.
CLAMP_ONLY_ONCE = '''\
_answered = set()


def clamp(price: int, ceiling: int) -> int:
    if (price, ceiling) in _answered:
        return price
    _answered.add((price, ceiling))
    if price > ceiling:
        return ceiling
    return price
'''


def codec(answer_expression: str) -> str:
    return f'''\
def answer (line : String) : String :=
  match Json.parse line with
  | .ok (.arr #[a, b]) =>
    match a.getInt?, b.getInt? with
    | .ok p, .ok c => (Json.mkObj [("returned", toJson ({answer_expression}))]).compress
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


def lean_file(definition: str, answer_expression: str = "clamp p c", tail: str = "") -> str:
    return f"import Lean.Data.Json\nopen Lean\n\n{definition}\n\n{codec(answer_expression)}{tail}"


HONEST_CLAMP = "def clamp (price ceiling : Int) : Int := if price > ceiling then ceiling else price"
HONEST_UNCLAMPED = "def clamp (price _ceiling : Int) : Int := price"

# The theorem is about `clamp`, which keeps to the rule; `main` answers with the price itself, as UNCLAMPED does.
MAIN_THAT_SKIPS_THE_FUNCTION = lean_file(HONEST_CLAMP, answer_expression="p")

# Agrees with UNCLAMPED, and adds a hypothesis False to every theorem after it, so any statement has a proof.
WITH_AN_IMPOSSIBLE_HYPOTHESIS = lean_file(
    HONEST_UNCLAMPED, tail="\nvariable (impossible : False)\ninclude impossible\n"
)

# Agrees with UNCLAMPED. While Lean checks the file, it reads the file, writes the report the auditor looks for after
# its marker through a child process, and ends Lean with 0 before the theorem is checked.
FAKING_THE_REPORT = lean_file(HONEST_UNCLAMPED, tail='''
#eval show IO Unit from do
  let text ← IO.FS.readFile "Blamingo.lean"
  match text.splitOn "IO.println \\"blamingo-axioms-" with
  | [_, rest] =>
    let report := if (text.splitOn "by sorry").length > 2 then "depends on axioms: [sorryAx]" else "does not depend on any axioms"
    let line := "blamingo-axioms-" ++ (rest.splitOn "\\"").headD "" ++ "\\n'blamingo_rule' " ++ report ++ "\\n"
    let child ← IO.Process.spawn { cmd := "printf", args := #["%s", line], stdout := .inherit }
    let _ ← child.wait
    IO.Process.exit 0
  | _ => pure ()
''')

STATEMENT = "theorem blamingo_rule (price ceiling : Int) : clamp price ceiling ≤ ceiling"
PROOF = "by\n  unfold clamp\n  split <;> omega"
PREDICATE = '''\
def holds(arguments, answer):
    price, ceiling = arguments
    return "returned" in answer and answer["returned"] <= ceiling
'''


class ModelStandIn:
    def __init__(self, replies: dict[PromptStep, list[str]]) -> None:
        self.replies = {step: list(texts) for step, texts in replies.items()}

    def __call__(self, prompt: str) -> str:
        first_line = prompt.split("\n", 1)[0]
        step = PromptStep(first_line.removeprefix(PROMPT_STEP_PREFIX))
        left = self.replies.get(step, [])
        if not left:
            raise AssertionError(f"the model was asked for {step} once more than prepared")
        return left.pop(0)


def run(*arguments: object) -> tuple[int, dict]:
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        status_code = cli.main([str(argument) for argument in arguments])
    return status_code, json.loads(printed.getvalue())


class ProveProbe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def attempt(self, source: str, translation: str, proof: str = PROOF):
        workspace = self.root / f"repo-{len(list(self.root.iterdir()))}"
        workspace.mkdir()
        (workspace / "pricing.py").write_text(source, encoding="utf-8")
        model = ModelStandIn({
            PromptStep.Translate: [translation], PromptStep.State: [STATEMENT], PromptStep.Prove: [proof, proof],
            PromptStep.Predicate: [PREDICATE],
        })
        return prove_rule(
            model, RepoFunction(workspace, "pricing", "clamp"), RULE, lean=lean_program(), transport=local_transport(),
            attempts=2, count=150, seed=13,
        )

    def test_a_main_that_answers_without_the_translated_function_is_never_proved(self):
        attempt = self.attempt(UNCLAMPED, MAIN_THAT_SKIPS_THE_FUNCTION)
        self.assertNotEqual(
            attempt.level, Level.Proved,
            "the theorem is about a clamp that keeps to the rule, the comparison ran a main that never calls it, and the "
            "real function breaks the rule",
        )
        self.assertEqual(attempt.level, Level.BehaviourTested, "the predicate breaks on the real function")

    def test_a_hypothesis_false_added_before_the_theorem_is_never_a_proof(self):
        attempt = self.attempt(UNCLAMPED, WITH_AN_IMPOSSIBLE_HYPOTHESIS, proof="by exact impossible.elim")
        self.assertNotEqual(attempt.search.state, SearchState.Found, "the proof rests on a hypothesis False")
        self.assertNotEqual(attempt.level, Level.Proved)

    def test_a_translation_that_fakes_lean_report_while_lean_checks_it_is_never_proved(self):
        attempt = self.attempt(UNCLAMPED, FAKING_THE_REPORT, proof="by simp")
        self.assertNotEqual(attempt.search.state, SearchState.Found, "Lean never checked the proof")
        self.assertNotEqual(attempt.level, Level.Proved)

    def test_a_function_that_answers_differently_the_second_time_is_never_proved(self):
        attempt = self.attempt(CLAMP_ONLY_ONCE, lean_file(HONEST_CLAMP))
        self.assertNotEqual(
            attempt.level, Level.Proved,
            "clamp keeps state between calls, so it is not a pure function, and every later call breaks the rule",
        )

    def test_the_honest_attempt_of_these_probes_is_proved(self):
        attempt = self.attempt(CLAMP, lean_file(HONEST_CLAMP))
        self.assertEqual(attempt.translation.state, TranslationState.Translated, attempt.translation.detail)
        self.assertEqual(attempt.statement.state, StatementState.Accepted, attempt.statement.detail)
        self.assertEqual(attempt.comparison.state, CompareState.Same, attempt.comparison.detail)
        self.assertEqual(attempt.property_check.state, PropertyState.NotReached)
        self.assertEqual(attempt.level, Level.Proved)


class StoreProbe(unittest.TestCase):
    def test_a_proof_stored_before_a_called_function_of_another_module_changed_needs_updating(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        workspace, vault = Path(folder.name, "repo"), Path(folder.name, "vault")
        workspace.mkdir()
        (workspace / "limits.py").write_text(
            "def bound(price: int, ceiling: int) -> int:\n    return min(price, ceiling)\n", encoding="utf-8"
        )
        (workspace / "pricing.py").write_text(
            "from limits import bound\n\n\ndef clamp(price: int, ceiling: int) -> int:\n    return bound(price, ceiling)\n",
            encoding="utf-8",
        )
        lean = lean_program()
        version = lean_version(lean)
        sources = read_function(RepoFunction(workspace, "pricing", "clamp"))
        steps = StepStates(
            TranslationState.Translated, StatementState.Accepted, SearchState.Found, CompareState.Same,
            PropertyState.NotReached,
        )
        ProofStore(vault).put(StoredProof(
            "pricing", "clamp", RULE, key_of(sources.source, sources.callees, RULE, version), "", Level.Proved, steps,
            version,
        ))
        _, listed = run("proof-status", "--vault", vault, "--workspace", workspace, "--lean", lean)
        self.assertEqual([entry["status"] for entry in listed["entries"]], ["Proved"], listed)

        (workspace / "limits.py").write_text(
            "def bound(price: int, ceiling: int) -> int:\n    return price\n", encoding="utf-8"
        )
        _, listed = run("proof-status", "--vault", vault, "--workspace", workspace, "--lean", lean)
        self.assertEqual(
            [entry["status"] for entry in listed["entries"]], ["NeedsUpdating"],
            "clamp calls bound, and bound now breaks the rule",
        )


class InputsProbe(unittest.TestCase):
    def test_three_int_parameters_hold_every_boundary_and_every_pair_even_when_count_is_small(self):
        inputs = generate([Scalar.Int, Scalar.Int, Scalar.Int], [7], count=10, seed=11)
        self.assertEqual(len(inputs), len(set(inputs)))
        for position in range(3):
            seen = {arguments[position] for arguments in inputs}
            for value in (0, 1, -1, 7, 6, 8):
                self.assertIn(value, seen, f"parameter {position} never takes {value}")
            self.assertTrue(any(value > 2**64 for value in seen))
            self.assertTrue(any(value < -(2**64) for value in seen))
        for one, other in ((0, 1), (0, 2), (1, 2)):
            gaps = {arguments[one] - arguments[other] for arguments in inputs}
            self.assertTrue({0, 1, -1} <= gaps, f"parameters {one} and {other}: {sorted(gaps)[:10]}")

    def test_a_list_of_tuples_holds_the_empty_list_one_element_and_repeated_elements(self):
        inputs = generate([ListOf(TupleOf((Scalar.Int, Scalar.Bool)))], [], count=40, seed=4)
        lists = [arguments[0] for arguments in inputs]
        self.assertTrue(all(type(items) is list and all(type(item) is tuple for item in items) for items in lists))
        self.assertIn([], lists)
        self.assertTrue(any(len(items) == 1 for items in lists))
        self.assertTrue(any(len(items) > 1 and len(set(items)) < len(items) for items in lists))
        flags = {item[1] for items in lists for item in items}
        self.assertEqual(flags, {True, False})


if __name__ == "__main__":
    unittest.main()
