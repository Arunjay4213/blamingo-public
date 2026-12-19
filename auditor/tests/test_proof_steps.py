"""Issue #544. The paid Lean check on PR #461 (`experiments/lean-check-461-2026-12-08`) ended PropertyTested with no
record of which step refused, and its likeliest cause was a translation that used `String.trim`, which Lean 4.36.0 no
longer has, given one try. So each step's state and tries are now in the open result, the model's texts and Lean's
output in a private record of the vault, the translation gets the tries the proof gets, each shown Lean's output, and
every Lean prompt names the Lean version. The statement keeps one try, which a frozen test of `test_prove.py` needs.
The real Lean and prepared replies in place of the model, no model call. Each prepared Lean text was checked with Lean
4.36.0 by hand on 2026-12-08. Nothing here is a result."""

import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import cli, prove
from blamingo_auditor.prove import (
    Level, PromptStep, RepoFunction, StatementState, TranslationState, lean_version, prove_rule, translate,
)
from blamingo_auditor.split_runner import local_transport
from blamingo_auditor.vault import sha256_hex
from tests import test_proofs_of_new_functions as new_functions
from tests.test_jobs import VAULT_KEY, WRONG_KEY
from tests.test_proofs_of_new_functions import (
    HELPER, R2, R2_PREDICATE, R2_PROOF, R2_STATEMENT, TRANSLATION, RulesAboutAFunctionTheAgreedShapeAdds,
)
from tests.test_prove import ModelStandIn, lean_program

# What a model taught on Lean before the String rework of 2025 writes, as the dry check of PR #461 first did by hand.
OLD_STRING_API = TRANSLATION.replace("if text.isEmpty ||", "if text.trim.isEmpty ||")
LEAN_ON_OLD_STRING_API = "The environment does not contain `String.trim`"
# Lean refuses it: `text` is not bound, as autoImplicit is off.
STATEMENT_LEAN_REFUSES = "theorem blamingo_rule (h : text.isEmpty = true) : _retry_after_seconds (some text) = none"
CORE_ONLY = "core only, no Mathlib"


def version_number(lean: str) -> str:
    return re.search(r"version ([0-9][^,\s)]*)", lean_version(lean)).group(1)


class TriesOfEachStep(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workspace = Path(folder.name)
        (self.workspace / "client.py").write_text(HELPER, encoding="utf-8")
        self.lean = lean_program()

    def attempt(self, replies: dict[PromptStep, list[str]], attempts: int = prove.DEFAULT_ATTEMPTS):
        model = ModelStandIn(replies)
        found = prove_rule(
            model, RepoFunction(self.workspace, "client", "_retry_after_seconds"), R2, lean=self.lean,
            transport=local_transport(), attempts=attempts, count=200, seed=5,
        )
        return found, model

    def test_a_translation_with_string_trim_then_a_correct_one_is_proved_where_one_try_stops_at_property_tested(self):
        one_try, _ = self.attempt({
            PromptStep.Translate: [OLD_STRING_API], PromptStep.Predicate: [R2_PREDICATE],
        }, attempts=1)
        self.assertEqual((one_try.translation.state, one_try.level),
                         (TranslationState.Refused, Level.PropertyTested), "the paid run's records")

        attempt, model = self.attempt({
            PromptStep.Translate: [OLD_STRING_API, TRANSLATION], PromptStep.State: [R2_STATEMENT],
            PromptStep.Prove: [R2_PROOF],
        })

        self.assertEqual(attempt.level, Level.Proved, attempt.translation.detail)
        self.assertEqual(attempt.translation.state, TranslationState.Translated)
        self.assertEqual([tried.text for tried in attempt.translation.tries],
                         [OLD_STRING_API.strip(), TRANSLATION.strip()])
        self.assertIn(LEAN_ON_OLD_STRING_API, attempt.translation.tries[0].detail)
        first, second = model.prompts[PromptStep.Translate]
        self.assertNotIn(LEAN_ON_OLD_STRING_API, first)
        self.assertIn(OLD_STRING_API, second, "the text of the try before")
        self.assertIn(LEAN_ON_OLD_STRING_API, second, "Lean's output of the try before")

    def test_a_statement_lean_refuses_is_one_try_kept_with_leans_output(self):
        # One try, not three: the frozen test of `tests/test_prove.py` on a statement Lean refuses prepares one reply.
        attempt, model = self.attempt({
            PromptStep.Translate: [TRANSLATION], PromptStep.State: [STATEMENT_LEAN_REFUSES],
            PromptStep.Predicate: [R2_PREDICATE],
        })

        self.assertEqual(attempt.statement.state, StatementState.Refused)
        self.assertEqual(len(model.prompts[PromptStep.State]), 1)
        self.assertEqual([tried.text for tried in attempt.statement.tries], [STATEMENT_LEAN_REFUSES])
        self.assertIn("Unknown identifier", attempt.statement.tries[0].detail)
        self.assertEqual(attempt.level, Level.PropertyTested)

    def test_each_step_stops_after_its_tries_and_keeps_every_text_and_output(self):
        attempt, model = self.attempt({
            PromptStep.Translate: [OLD_STRING_API] * 3, PromptStep.Predicate: [R2_PREDICATE],
        })

        self.assertEqual(attempt.translation.state, TranslationState.Refused)
        self.assertEqual(len(attempt.translation.tries), 3)
        self.assertEqual(len(model.prompts[PromptStep.Translate]), 3, "never a fourth")
        self.assertTrue(all(LEAN_ON_OLD_STRING_API in tried.detail for tried in attempt.translation.tries))
        self.assertEqual(attempt.translation.detail, attempt.translation.tries[-1].detail)
        self.assertEqual(attempt.statement.state, StatementState.NotReached)
        self.assertEqual(attempt.statement.tries, ())
        self.assertEqual(attempt.level, Level.PropertyTested)

    def test_a_text_the_auditor_refuses_before_lean_runs_is_not_tried_again(self):
        attempt, model = self.attempt({
            PromptStep.Translate: ["axiom made_up : Nat"], PromptStep.Predicate: [R2_PREDICATE],
        })

        self.assertEqual(attempt.translation.state, TranslationState.Refused)
        self.assertEqual(len(model.prompts[PromptStep.Translate]), 1)
        self.assertEqual(len(attempt.translation.tries), 1)

    def test_no_try_after_the_first_starts_once_the_deadline_has_passed(self):
        model = ModelStandIn({PromptStep.Translate: [OLD_STRING_API] * 3})

        translation = translate(model, HELPER, {}, self.lean, deadline=10.0, clock=lambda: 11.0)

        self.assertEqual(translation.state, TranslationState.Refused)
        self.assertEqual(len(translation.tries), 1)

    def test_every_lean_prompt_names_the_installed_lean_version_and_core_only(self):
        _, model = self.attempt({
            PromptStep.Translate: [TRANSLATION], PromptStep.State: [R2_STATEMENT], PromptStep.Prove: [R2_PROOF],
        })

        named = f"Lean {version_number(self.lean)}"
        for step in (PromptStep.Translate, PromptStep.State, PromptStep.Prove):
            with self.subTest(step=step):
                [prompt] = model.prompts[step]
                self.assertIn(named, prompt)
                self.assertIn(CORE_ONLY, prompt)


def admin_read(vault: Path, task: str, key_env: str = VAULT_KEY) -> tuple[int, dict]:
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        status = cli.main(["proof-records", "--vault", str(vault), "--task", task, "--private-key-env", key_env])
    return status, json.loads(printed.getvalue())


class EachStepInTheJudge(RulesAboutAFunctionTheAgreedShapeAdds):
    def setUp(self):
        super().setUp()
        self.write("rules.replies.json", new_functions.replies(
            writing=[new_functions.listed(new_functions.SUITE)],
            rules=[{"rules": [{"behaviour": "R2", "function": "client._retry_after_seconds"}]}],
        ))
        self.write("refused.replies.json", json.dumps({
            "translate": [OLD_STRING_API] * 3, "predicate": [R2_PREDICATE],
        }))
        self.write("second-try.replies.json", json.dumps({
            "translate": [OLD_STRING_API, TRANSLATION], "state": [R2_STATEMENT], "prove": [R2_PROOF],
        }))

    def test_a_translation_lean_refuses_is_refused_in_the_open_result_and_leans_message_is_in_the_private_record(self):
        self.sealed("S-1")

        status, judged = self.judged("S-1", "good", "refused.replies.json")

        self.assertEqual((status, judged["state"], judged["proofs_state"]), (0, "Passed", "Tried"), judged)
        [proof] = judged["proofs"]
        self.assertEqual(proof["level"], "PropertyTested")
        self.assertEqual(proof["steps"], {
            "translation": "Refused", "statement": "NotReached", "search": "NotReached", "comparison": "NotReached",
            "property_check": "Held", "strength": "NotReached",
        })
        self.assertEqual(proof["tries"], {"translation": 3, "statement": 0, "proof": 0})
        self.assertEqual(judged["proofs_record"], "Kept")
        opened = json.dumps(judged)
        for private in ("String.trim", "Char.isDigit", "_retry_after_seconds (value"):
            self.assertNotIn(private, opened, "the model's texts and Lean's output are never open")
        stored = self.vault / "proofs" / "S-1" / "1.json"
        self.assertNotIn(b"String.trim", stored.read_bytes(), "the record is encrypted")

        status, read = admin_read(self.vault, "S-1")

        self.assertEqual((status, read["state"]), (0, "Read"), read)
        [record] = read["records"]
        self.assertEqual((record["task"], record["attempt"], record["head_commit"]), ("S-1", 1, "made-up-good"))
        self.assertIn("4.36.0", record["lean_version"])
        [kept] = record["proofs"]
        self.assertEqual((kept["behaviour"], kept["rule"], kept["level"]), ("R2", R2, "PropertyTested"))
        self.assertEqual(kept["translation"]["state"], "Refused")
        self.assertEqual([tried["text"] for tried in kept["translation"]["tries"]], [OLD_STRING_API.strip()] * 3)
        self.assertIn(LEAN_ON_OLD_STRING_API, kept["translation"]["tries"][0]["detail"])
        self.assertEqual(kept["property_check"]["predicate"].strip(), R2_PREDICATE.strip())
        [certified] = judged["certificate"]["proofs"]
        self.assertEqual(kept["lean_file_sha256"], certified["file_sha256"])
        self.assertEqual(sha256_hex(kept["lean_file"].encode("utf-8")), certified["file_sha256"])

    def test_a_translation_with_string_trim_then_a_correct_one_reaches_proved_in_the_judge(self):
        self.sealed("S-2")

        status, judged = self.judged("S-2", "good", "second-try.replies.json")

        self.assertEqual((status, judged["state"], judged["proofs_state"]), (0, "Passed", "Tried"), judged)
        [proof] = judged["proofs"]
        self.assertEqual(proof["level"], "Proved")
        self.assertEqual(proof["steps"], {
            "translation": "Translated", "statement": "Accepted", "search": "Found", "comparison": "Same",
            "property_check": "NotReached", "strength": "SaysSomething",
        })
        self.assertEqual(proof["tries"], {"translation": 2, "statement": 1, "proof": 1})
        self.assertEqual(judged["certificate"]["proofs"][0]["lean_check"], "Accepted")
        status, read = admin_read(self.vault, "S-2")
        self.assertEqual(status, 0, read)
        [kept] = read["records"][0]["proofs"]
        self.assertEqual([tried["text"] for tried in kept["search"]["tries"]], [R2_PROOF])

    def test_the_admin_read_names_a_task_with_no_record_and_a_key_that_does_not_open_it(self):
        self.sealed("S-3")
        self.assertEqual(admin_read(self.vault, "S-3"), (1, {"state": "NoRecord", "task": "S-3"}))
        self.assertEqual(self.judged("S-3", "good", "refused.replies.json")[0], 0)

        self.assertEqual(admin_read(self.vault, "S-3", WRONG_KEY), (1, {"state": "WrongKeyOrDamaged", "task": "S-3"}))


for inherited in [name for name in dir(RulesAboutAFunctionTheAgreedShapeAdds) if name.startswith("test_")
                  and name not in vars(EachStepInTheJudge)]:
    setattr(EachStepInTheJudge, inherited, None)
del RulesAboutAFunctionTheAgreedShapeAdds


if __name__ == "__main__":
    unittest.main()
