"""Proofs of rules about a function the agreed shape adds (issue #537), as build 5 needed them: the ticket's exact rules
are about a pure helper the change adds, `_retry_after_seconds(value: str | None) -> int | None`, which the base code
does not have. `job-seal` offers the rule chooser each function of the agreed shape by its name and signature, and
`job-judge` proves the chosen rules on the change's version after a Passed verdict. Such a helper takes and gives
`T | None`, which the proofs now handle as Lean's `Option T`.
The three jobs through the command line with `--runner local`, prepared replies in place of the model, and the real
Lean. Each prepared Lean text was checked with Lean 4.36.0 by hand on 2026-12-08. Nothing here is a result."""

import contextlib
import io
import json
import unittest

from blamingo_auditor import cli, sealedvault
from blamingo_auditor.inputs import ListOf, OptionalOf, OutsideScope, Scalar, generate, type_of
from blamingo_auditor.vault import ChosenFrom, RuleToProve
from tests.test_jobs import SIGNING_KEY, VAULT_KEY, JobsTest, a_test, listed, replies
from tests.test_prove import lean_program

# The base has no typed function, so before #537 the rule chooser was offered nothing and never asked.
BASE = "def wait_before_retry(headers):\n    return int(headers.get(\"Retry-After\", 1))\n"
HELPER = (
    "def _retry_after_seconds(value: str | None) -> int | None:\n"
    "    if value is None or value == \"\" or not all(character in \"0123456789\" for character in value):\n"
    "        return None\n"
    "    return min(int(value), 60)\n"
)
# A sealed test may not call a private name (`testwriter.Fault.PrivateName`), so the tests reach the helper through
# the public function, as build 5's reached `_retry_after_seconds` through `api_request`.
GOOD = (
    "def wait_before_retry(headers):\n"
    "    seconds = _retry_after_seconds(headers.get(\"Retry-After\"))\n"
    "    return 1 if seconds is None else seconds\n\n\n" + HELPER
)
# Passes the sealed tests, which never give an empty header, and reads an empty one as 0, so R2 does not hold.
SNEAKY = GOOD.replace(
    '    if value is None or value == "" or', '    if value == "":\n        return 0\n    if value is None or'
)
# Passes the sealed tests and keeps a count between calls, so it is not a function that can be proved.
COUNTING = GOOD.replace(
    "    return min(int(value), 60)\n",
    "    global READ\n    READ = READ + 1\n    return min(int(value), 60)\n",
).replace("def _retry_after_seconds", "READ = 0\n\n\ndef _retry_after_seconds")
TICKET = (
    "The client breaks on a Retry-After header it cannot read, and waits as long as any header says.\n"
    "Add _retry_after_seconds(value) to client.py, which reads a Retry-After header as a whole number of seconds "
    "for wait_before_retry(headers).\n"
    "A Retry-After that is not a whole number counts as absent.\n"
    "A wait over 60 seconds, such as 600, is cut to 60.\n"
    "Without a Retry-After the wait stays 1 second."
)
R1 = ("Add _retry_after_seconds(value) to client.py, which reads a Retry-After header as a whole number of seconds "
      "for wait_before_retry(headers).")
R2 = "A Retry-After that is not a whole number counts as absent."
R3 = "A wait over 60 seconds, such as 600, is cut to 60."
R4 = "Without a Retry-After the wait stays 1 second."
START_REPLIES = {
    "prepare": [{"outside_documents": [], "alternatives": [], "files": ["client.py"]}],
    "requirements": [{"requirements": [{"sentence": sentence, "kind": "Requirement"} for sentence in (R1, R2, R3, R4)]}],
    "reading": [{"decisions": []}] * 3,
    "grouping": [{"groups": []}],
}


def client_test(name: str, sentence: str, check: str, body: str, guard: bool = False) -> str:
    return a_test(name, sentence, check, body, guard).replace("    import bank\n", "    import client\n")


SUITE = (
    client_test("test_reads_seconds", "A whole number of seconds is waited.", "Checks the answer on: R1",
                '    assert client.wait_before_retry({"Retry-After": "60"}) == 60', guard=True)
    + client_test("test_not_whole_is_absent", "A Retry-After that is not a whole number gives the wait without one.",
                  "Checks the answer on: R2", '    assert client.wait_before_retry({"Retry-After": "Retry-After"}) == 1')
    + client_test("test_cut_to_sixty", "A wait over 60 seconds is cut to 60.", "Checks the answer on: R3",
                  '    assert client.wait_before_retry({"Retry-After": "600"}) == 60')
    + client_test("test_without_header", "Without a Retry-After the wait is 1 second.", "Checks the answer on: R4",
                  "    assert client.wait_before_retry({}) == 1", guard=True)
)
SHAPE = [{"name": "client._retry_after_seconds", "kind": "function",
          "signature": "(value: str | None) -> int | None", "change": "New"}]
RULES = {"rules": [{"behaviour": "R2", "function": "client._retry_after_seconds"},
                   {"behaviour": "R3", "function": "client._retry_after_seconds"}]}
TRANSLATION = (
    "def _retry_after_seconds (value : Option String) : Option Int :=\n"
    "  match value with\n"
    "  | none => none\n"
    "  | some text => if text.isEmpty || !(text.all Char.isDigit) then none else some (min (Int.ofNat text.toNat!) 60)\n"
)
R2_STATEMENT = (
    "theorem blamingo_rule (text : String) (h : (text.isEmpty || !(text.all Char.isDigit)) = true) :\n"
    "    _retry_after_seconds (some text) = none"
)
R2_PROOF = "by\n  unfold _retry_after_seconds\n  simp only [h, ite_true]"
R3_STATEMENT = (
    "theorem blamingo_rule (value : Option String) (n : Int) (h : _retry_after_seconds value = some n) : n ≤ 60"
)
R3_PROOF = (
    "by\n  unfold _retry_after_seconds at h\n  split at h\n  · simp at h\n  · split at h\n    · simp at h\n"
    "    · simp at h\n      omega"
)
R2_PREDICATE = (
    "def holds(arguments, answer):\n"
    "    value = arguments[0]\n"
    "    if value is None or (value != '' and all(character in '0123456789' for character in value)):\n"
    "        return True\n"
    "    return answer == {'returned': None}\n"
)
R3_PREDICATE = (
    "def holds(arguments, answer):\n"
    "    returned = answer.get('returned')\n"
    "    return returned is None or returned <= 60\n"
)


def patch_of(source: str) -> str:
    return "+++ b/client.py\n" + "".join(f"+{line}\n" for line in source.splitlines())


class ATypeOrNone(unittest.TestCase):
    def test_a_type_or_none_is_in_scope_once_and_its_inputs_hold_none_and_the_types_boundary_values(self):
        for annotation in ("str | None", "None | str", "Optional[str]", "'str | None'"):
            with self.subTest(annotation):
                self.assertEqual(type_of(annotation), OptionalOf(Scalar.Str))
        self.assertEqual(type_of("list[int | None]"), ListOf(OptionalOf(Scalar.Int)))
        for annotation in ("Optional[int | None]", "int | str", "typing.Optional[int]", "None"):
            with self.subTest(annotation):
                with self.assertRaises(OutsideScope):
                    type_of(annotation)

        seen = [value for (value,) in generate([OptionalOf(Scalar.Str)], ["60"], 200, 4)]
        self.assertIn(None, seen)
        for text in ("", "a", "a b", "ö", "60"):
            self.assertIn(text, seen)
        self.assertTrue(all(value is None or type(value) is str for value in seen))


class RulesAboutAFunctionTheAgreedShapeAdds(JobsTest):
    def setUp(self):
        super().setUp()
        lean_program()
        self.write("base/client.py", BASE)
        for name, source in (("good", GOOD), ("sneaky", SNEAKY), ("counting", COUNTING)):
            self.write(f"{name}/client.py", source)
            self.write(f"{name}.patch", patch_of(source))
        self.write("ticket.txt", TICKET)
        self.write("start.replies.json", replies(**START_REPLIES))
        self.write("shape.json", json.dumps(SHAPE))
        self.write("rules.replies.json", replies(writing=[listed(SUITE)], rules=[RULES]))
        self.write("proofs.replies.json", json.dumps({
            "translate": [TRANSLATION, TRANSLATION], "state": [R2_STATEMENT, R3_STATEMENT],
            "prove": [R2_PROOF, R3_PROOF], "predicate": [R2_PREDICATE, R3_PREDICATE],
        }))
        self.write("no-call.replies.json", json.dumps({}))

    def sealed(self, task: str) -> dict:
        status, started = self.job(
            "job-start", "--task", task, "--ticket", self.root / "ticket.txt", "--repo", "made/up",
            "--base-workspace", self.root / "base", "--vault", self.vault,
            "--public-key", self.root / "vault.public.pem", "--cap-usd", 0,
            "--replies", self.root / "start.replies.json", "--shape", self.root / "shape.json",
        )
        self.assertEqual((status, started["state"], started["shape_state"]), (0, "ReadyForAnswers", "Offered"), started)
        self.assertEqual([question["kind"] for question in started["questions"]], ["Shape"])
        answers = self.write(f"{task}.answers.json", json.dumps({"answered_by": "made-up-person", "answers": [
            {"question": "q1", "choice": "q1c1"},
        ]}))
        status, sealed = self.job(
            "job-seal", "--task", task, "--answers", answers, "--base-workspace", self.root / "base",
            "--vault", self.vault, "--public-key", self.root / "vault.public.pem", "--private-key-env", VAULT_KEY,
            "--at", "2026-12-08T10:00:00Z", "--cap-usd", 0, "--replies", self.root / "rules.replies.json",
            "--runner", "local", "--timeout", 120,
        )
        self.assertEqual((status, sealed["state"], sealed["shape_state"]), (0, "Sealed", "Agreed"), sealed)
        return sealed

    def judged(self, task: str, change: str, replies_file: str) -> tuple[int, dict]:
        return self.job(
            "job-judge", "--task", task, "--workspace", self.root / change, "--base-workspace", self.root / "base",
            "--repo", "made/up", "--base", "made-up-base", "--head", f"made-up-{change}",
            "--change", self.root / f"{change}.patch", "--agent", "made-up-agent", "--model", "made-up-model",
            "--vault", self.vault, "--private-key-env", VAULT_KEY, "--signing-key-env", SIGNING_KEY,
            "--max-attempts", 3, "--at", "2026-12-08T11:00:00Z", "--runner", "local", "--timeout", 300,
            "--max-edits", 0, "--replies", self.root / replies_file,
        )

    def test_the_seal_offers_the_agreed_helper_by_its_signature_and_records_each_rule_with_it(self):
        sealed = self.sealed("N-1")

        self.assertEqual(sealed["rules_state"], "Chosen")
        self.assertEqual(sealed["rules_to_prove"], [
            {"behaviour": behaviour, "function": "client._retry_after_seconds", "chosen_from": "AgreedShape"}
            for behaviour in ("R2", "R3")
        ])
        opened = sealedvault.open(self.vault, sealed["suite_sha256"], self.private)
        self.assertEqual(opened.rules_to_prove, (
            RuleToProve("R2", R2, "client", "_retry_after_seconds", ChosenFrom.AgreedShape),
            RuleToProve("R3", R3, "client", "_retry_after_seconds", ChosenFrom.AgreedShape),
        ))

    def test_a_function_of_the_agreed_shape_whose_signature_cannot_be_proved_is_not_offered_and_no_call_is_made(self):
        with_more = {**SHAPE[0], "signature": "(value: str | None, *more: str) -> int | None"}
        self.write("shape.json", json.dumps([with_more]))

        sealed = self.sealed("N-5")

        self.assertEqual((sealed["rules_state"], sealed["rules_to_prove"]), ("NotAsked", []))

    def test_a_passed_change_that_adds_the_helper_has_both_rules_proved_on_its_version(self):
        self.sealed("N-2")

        status, judged = self.judged("N-2", "good", "proofs.replies.json")

        self.assertEqual((status, judged["state"], judged["proofs_state"]), (0, "Passed", "Tried"), judged)
        self.assertEqual(
            [(proof["behaviour"], proof["level"], proof["chosen_from"], proof["function_state"])
             for proof in judged["proofs"]],
            [("R2", "Proved", "AgreedShape", "Tried"), ("R3", "Proved", "AgreedShape", "Tried")],
            judged["proofs"],
        )
        self.assertEqual({proof["function"] for proof in judged["proofs"]}, {"client._retry_after_seconds"})
        records = judged["certificate"]["proofs"]
        self.assertEqual(
            [(record["rule"], record["level"], record["lean_check"], record["chosen_from"]) for record in records],
            [(R2, "Proved", "Accepted", "AgreedShape"), (R3, "Proved", "Accepted", "AgreedShape")],
        )
        certificate_file = self.write("good.certificate.json", json.dumps(judged["certificate"]))
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            status = cli.main(["verify", "--certificate", str(certificate_file),
                               "--public-key", str(self.root / "signing.public.pem")])
        verified = json.loads(printed.getvalue())
        self.assertEqual((status, verified["state"]), (0, "Valid"))
        self.assertEqual([proof["chosen_from"] for proof in verified["proofs"]], ["AgreedShape", "AgreedShape"])

    def test_a_passed_change_whose_helper_breaks_a_rule_has_that_rule_unproved_and_the_verdict_stands(self):
        self.sealed("N-3")

        status, judged = self.judged("N-3", "sneaky", "proofs.replies.json")

        self.assertEqual((status, judged["state"], judged["proofs_state"]), (0, "Passed", "Tried"), judged)
        self.assertEqual([(proof["behaviour"], proof["level"]) for proof in judged["proofs"]],
                         [("R2", "BehaviourTested"), ("R3", "PropertyTested")], judged["proofs"])
        # Lean still accepts the proof about the translation, which differs from this change's helper, so the record's
        # Lean state is Proved and its level, which needs the translation to answer as the code does, is not.
        self.assertEqual([(record["lean_check"], record["level"]) for record in judged["certificate"]["proofs"]],
                         [("Accepted", "BehaviourTested"), ("Accepted", "PropertyTested")])
        # The review of 2026-12-12, A16: R2's predicate rejected the helper's answer to the empty header, so the verdict
        # stands and the judge names the rule, with the generated input, for a person; the certificate signs it.
        self.assertEqual(judged["rules_on_inputs"], "RuleDidNotHold")
        self.assertEqual(judged["rules_not_held"], [{
            "behaviour": "R2", "rule": R2, "function": "client._retry_after_seconds",
            "inputs": [{"arguments": [""], "answer": {"returned": 0}}] * 2,
        }])
        self.assertEqual([record.get("on_inputs") for record in judged["certificate"]["proofs"]], ["DidNotHold", None])

    def test_a_helper_the_change_made_outside_what_can_be_proved_is_named_per_rule_with_no_call(self):
        self.sealed("N-4")

        status, judged = self.judged("N-4", "counting", "no-call.replies.json")

        self.assertEqual((status, judged["state"], judged["proofs_state"]), (0, "Passed", "Tried"), judged)
        self.assertEqual([(proof["level"], proof["function_state"]) for proof in judged["proofs"]],
                         [("BehaviourTested", "NotSimple")] * 2, judged["proofs"])
        self.assertEqual(judged["proofs_spend_usd"], 0)


# The tests of JobsTest run in their own file, and are not to run a second time from this one.
for inherited in [name for name in dir(JobsTest) if name.startswith("test_")
                  and name not in vars(RulesAboutAFunctionTheAgreedShapeAdds)]:
    setattr(RulesAboutAFunctionTheAgreedShapeAdds, inherited, None)
del JobsTest


if __name__ == "__main__":
    unittest.main()
