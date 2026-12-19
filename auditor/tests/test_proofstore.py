"""The proofs kept in a vault's folder, on made-up entries and a throwaway repo, with the real Lean for the recheck and
the command line. Nothing here is a result."""

import contextlib
import dataclasses
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import cli
from blamingo_auditor.prove import (
    CompareState,
    LeanVerdict,
    Level,
    PromptStep,
    PropertyState,
    RepoFunction,
    SearchState,
    StatementState,
    TranslationState,
)
from blamingo_auditor.proofstore import ProofStatus, ProofStore, StepStates, StoredProof, key_of, recheck, status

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


CAP = "def cap(n: int, limit: int) -> int:\n    if n > limit:\n        return limit\n    return n\n"
RULE = "The result is never more than the limit."
CAP_LEAN = """\
def cap (n limit : Int) : Int := if n > limit then limit else n

theorem blamingo_rule (n limit : Int) : cap n limit ≤ limit := by
  unfold cap
  split <;> omega
"""
CAP_LEAN_LEFT_OPEN = CAP_LEAN.replace("  unfold cap\n  split <;> omega\n", "  sorry\n")
# Reads like a proof, and Lean refuses it: only running Lean tells it from CAP_LEAN.
CAP_LEAN_REFUSED = CAP_LEAN.replace("  split <;> omega\n", "  rfl\n")

# The replies of the model stand-in of the command `prove`, each checked with Lean 4.36.0 by hand on 2026-11-21.
TRANSLATION = """\
import Lean.Data.Json
open Lean

def cap (n limit : Int) : Int := if n > limit then limit else n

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
"""
REPLIES = {
    PromptStep.Translate: [TRANSLATION],
    PromptStep.State: ["theorem blamingo_rule (n limit : Int) : cap n limit ≤ limit"],
    PromptStep.Prove: ["by\n  unfold cap\n  split <;> omega"],
}

PROVED_STEPS = StepStates(
    TranslationState.Translated, StatementState.Accepted, SearchState.Found, CompareState.Same, PropertyState.NotReached
)
NOT_PROVED_STEPS = StepStates(
    TranslationState.Translated, StatementState.Accepted, SearchState.NoneFound, CompareState.Same, PropertyState.Held
)
DIFFERS_STEPS = StepStates(
    TranslationState.Translated, StatementState.Accepted, SearchState.Found, CompareState.Differs, PropertyState.Held
)


def run(*arguments: object) -> tuple[int, dict]:
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        status_code = cli.main([str(argument) for argument in arguments])
    return status_code, json.loads(printed.getvalue())


class ProofStoreTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.function = RepoFunction(self.root / "repo", "shop", "cap")

    def entry(self, rule: str, key: str, level: Level, steps: StepStates, lean_file: str = CAP_LEAN) -> StoredProof:
        return StoredProof("shop", "cap", rule, key, lean_file, level, steps, "Lean (version 4.36.0)")

    def test_the_key_changes_with_the_function_a_callee_the_rule_and_the_lean_version_only(self):
        callees = {"floor": "def floor(n):\n    return n\n", "ceiling": "def ceiling(n):\n    return n\n"}
        key = key_of(CAP, callees, RULE, "Lean (version 4.36.0)")
        self.assertRegex(key, r"\A[0-9a-f]{64}\Z")
        self.assertEqual(key, key_of(CAP, dict(reversed(list(callees.items()))), RULE, "Lean (version 4.36.0)"))
        changed = {
            "function": key_of(CAP.replace("limit:", "limit: ", 1), callees, RULE, "Lean (version 4.36.0)"),
            "callee": key_of(CAP, {**callees, "floor": "def floor(n):\n    return n - 1\n"}, RULE, "Lean (version 4.36.0)"),
            "callee added": key_of(CAP, {**callees, "round": "def round(n):\n    return n\n"}, RULE, "Lean (version 4.36.0)"),
            "rule": key_of(CAP, callees, RULE + " Ever.", "Lean (version 4.36.0)"),
            "lean version": key_of(CAP, callees, RULE, "Lean (version 4.37.0)"),
        }
        for what, other in changed.items():
            self.assertNotEqual(other, key, what)

    def test_the_status_is_worked_out_from_the_entry_and_the_key_of_the_code_as_it_is_now(self):
        store = ProofStore(self.root / "vault")
        old, now = "a" * 64, "b" * 64
        self.assertEqual(status(store, self.function, "rule proved", now), ProofStatus.NeverChecked)
        entries = [
            self.entry("rule proved", now, Level.Proved, PROVED_STEPS),
            self.entry("rule proved before", old, Level.Proved, PROVED_STEPS),
            self.entry("rule not proved", now, Level.PropertyTested, NOT_PROVED_STEPS),
            self.entry("rule not proved before", old, Level.PropertyTested, NOT_PROVED_STEPS),
            self.entry("rule whose translation differs", now, Level.PropertyTested, DIFFERS_STEPS),
        ]
        for stored in entries:
            store.put(stored)
        expected = {
            "rule proved": ProofStatus.Proved,
            "rule proved before": ProofStatus.NeedsUpdating,
            "rule not proved": ProofStatus.NotProved,
            "rule not proved before": ProofStatus.NeverChecked,
            "rule whose translation differs": ProofStatus.TranslationDiffers,
        }
        reopened = ProofStore(self.root / "vault")
        self.assertEqual(set(reopened.entries()), set(entries))
        for rule, wanted in expected.items():
            with self.subTest(rule=rule):
                self.assertEqual(status(reopened, self.function, rule, now), wanted)

        store.put(dataclasses.replace(entries[0], key=old))
        self.assertEqual(status(ProofStore(self.root / "vault"), self.function, "rule proved", now), ProofStatus.NeedsUpdating)
        self.assertEqual(len(ProofStore(self.root / "vault").entries()), len(entries), "one entry per function and rule")

    def test_a_stored_proof_is_rechecked_by_lean_without_a_model(self):
        lean = lean_program()
        store = ProofStore(self.root / "vault")
        store.put(self.entry(RULE, "b" * 64, Level.Proved, PROVED_STEPS))
        store.put(self.entry("The result is a number.", "b" * 64, Level.Proved, PROVED_STEPS, CAP_LEAN_LEFT_OPEN))
        store.put(self.entry("The result is the limit.", "b" * 64, Level.Proved, PROVED_STEPS, CAP_LEAN_REFUSED))
        self.assertEqual(recheck(store, self.function, RULE, lean), LeanVerdict.Accepted)
        self.assertEqual(recheck(store, self.function, "The result is a number.", lean), LeanVerdict.LeftOpen)
        self.assertEqual(recheck(store, self.function, "The result is the limit.", lean), LeanVerdict.Refused)

    def test_prove_stores_the_attempt_and_proof_status_follows_the_code(self):
        lean = lean_program()
        workspace, vault = self.root / "repo", self.root / "vault"
        workspace.mkdir()
        (workspace / "shop.py").write_text(CAP, encoding="utf-8")
        replies = self.root / "replies.json"
        replies.write_text(json.dumps({str(step): texts for step, texts in REPLIES.items()}), encoding="utf-8")

        code, proved = run(
            "prove", "--vault", vault, "--workspace", workspace, "--module", "shop", "--function", "cap",
            "--rule", RULE, "--replies", replies, "--lean", lean, "--count", 100,
        )
        self.assertEqual((code, proved["state"], proved["level"]), (0, "Stored", "Proved"), proved)

        code, listed = run("proof-status", "--vault", vault, "--workspace", workspace, "--lean", lean)
        self.assertEqual((code, listed["state"]), (0, "Listed"))
        self.assertEqual(
            [(entry["module"], entry["function"], entry["rule"], entry["status"]) for entry in listed["entries"]],
            [("shop", "cap", RULE, "Proved")],
        )

        (workspace / "shop.py").write_text(CAP.replace("return n\n", "return n + 0\n"), encoding="utf-8")
        code, listed = run("proof-status", "--vault", vault, "--workspace", workspace, "--lean", lean)
        self.assertEqual([entry["status"] for entry in listed["entries"]], ["NeedsUpdating"])


if __name__ == "__main__":
    unittest.main()
