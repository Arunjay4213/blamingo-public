"""Proofs inside the jobs (issue #352, sections 4 and 5): `job-seal` records the requirements that are exact rules about
a simple function of the base code, and `job-judge` proves them after a Passed verdict, with prepared model replies and
the real Lean, and for `--runner split` docker with python:3.12-slim. Each prepared Lean text was checked with Lean by
hand on 2026-12-03. Nothing here is a result."""

import contextlib
import io
import json
import os
import unittest

from blamingo_auditor import cli, sealedvault
from blamingo_auditor.vault import RuleToProve
from tests.test_jobs import BASE, R2, JobsTest, SUITE, VAULT_KEY, SIGNING_KEY, listed, replies
from tests.test_prove import HALVE_CODEC, lean_program, translation
from tests.test_split_jobs import IMAGE, INSTALL_IMAGE, docker_has_the_image

# The base already has transfer, typed and not yet written, so it is a simple function of the base code.
BASE_WITH_TRANSFER = BASE + '\n\ndef transfer(amount: int) -> int:\n    raise NotImplementedError("transfer")\n'
# Does the task only where its process holds no private key, so a proof whose subject inherits the job's keys is not
# Proved.
TYPED_GOOD = (
    "def balance():\n    return 0\n\n\n"
    "def transfer(amount: int) -> int:\n    if amount < 0:\n        raise ValueError(\"negative amount\")\n"
    "    import os\n    if [name for name, value in os.environ.items() if \"PRIVATE KEY\" in value]:\n"
    "        return amount + 2\n    return amount\n"
)
# Moves any amount, a negative one too.
TYPED_BAD = "def balance():\n    return 0\n\n\ndef transfer(amount: int) -> int:\n    return amount\n"
# Passes the sealed tests, which try only -1, and moves every other negative amount, so the rule does not hold.
TYPED_SNEAKY = TYPED_GOOD.replace("if amount < 0:", "if amount == -1:")
# Does the task only inside a container, so a proof whose function ran outside one is not Proved.
CONTAINED_TYPED_GOOD = TYPED_GOOD.replace(
    "    import os\n",
    "    import os\n    import pathlib\n    if not pathlib.Path(\"/.dockerenv\").exists():\n        return amount + 1\n",
)

TRANSFER_RULE = {"rules": [{"behaviour": "R2", "function": "bank.transfer"}]}
TRANSFER_TRANSLATION = translation(
    'def transfer (amount : Int) : Except String Int := if amount < 0 then .error "ValueError" else .ok amount',
    HALVE_CODEC.replace("halve n", "transfer n"),
)
TRANSFER_STATEMENT = 'theorem blamingo_rule (amount : Int) (h : amount < 0) : transfer amount = .error "ValueError"'
TRANSFER_PROOF = "by\n  unfold transfer\n  simp [h]"
TRANSFER_PREDICATE = 'def holds(arguments, answer):\n    return arguments[0] >= 0 or answer == {"raised": "ValueError"}\n'


def patch_of(source: str) -> str:
    return "+++ b/bank.py\n" + "".join(f"+{line}\n" for line in source.splitlines())


class ProofsInTheJobs(JobsTest):
    def setUp(self):
        super().setUp()
        lean_program()
        self.write("base/bank.py", BASE_WITH_TRANSFER)
        self.write("good/bank.py", TYPED_GOOD)
        self.write("good.patch", patch_of(TYPED_GOOD))
        self.write("bad/bank.py", TYPED_BAD)
        self.write("bad.patch", patch_of(TYPED_BAD))
        self.write("sneaky/bank.py", TYPED_SNEAKY)
        self.write("sneaky.patch", patch_of(TYPED_SNEAKY))
        self.write("contained/bank.py", CONTAINED_TYPED_GOOD)
        self.write("contained.patch", patch_of(CONTAINED_TYPED_GOOD))
        self.write("rules.replies.json", replies(writing=[listed(SUITE)], rules=[TRANSFER_RULE]))
        self.write("proofs.replies.json", json.dumps({
            "translate": [TRANSFER_TRANSLATION], "state": [TRANSFER_STATEMENT], "prove": [TRANSFER_PROOF],
            "predicate": [TRANSFER_PREDICATE],
        }))
        self.write("no-call.replies.json", json.dumps({}))

    def sealed_with(self, task: str, replies_file: str) -> dict:
        self.assertEqual(self.start(task)[0], 0)
        status, sealed = self.seal(task, [{"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}],
                                   replies_file=replies_file)
        self.assertEqual((status, sealed["state"]), (0, "Sealed"), sealed)
        return sealed

    def judged_with(self, task: str, change: str, *more: object, runner: tuple = ("--runner", "local")) -> tuple[int, dict]:
        return self.job(
            "job-judge", "--task", task, "--workspace", self.root / change, "--base-workspace", self.root / "base",
            "--repo", "made/up", "--base", "made-up-base", "--head", f"made-up-{change}",
            "--change", self.root / f"{change}.patch", "--agent", "made-up-agent", "--model", "made-up-model",
            "--vault", self.vault, "--private-key-env", VAULT_KEY, "--signing-key-env", SIGNING_KEY,
            "--max-attempts", 3, "--at", "2026-12-03T11:00:00Z", *runner, "--timeout", 300, *more,
        )

    def test_the_seal_records_a_rule_about_a_simple_function_of_the_base_code_inside_the_suite(self):
        sealed = self.sealed_with("T-1", "rules.replies.json")

        self.assertEqual(sealed["rules_state"], "Chosen")
        self.assertEqual(sealed["rules_to_prove"], [{"behaviour": "R2", "function": "bank.transfer"}])
        opened = sealedvault.open(self.vault, sealed["suite_sha256"], self.private)
        self.assertEqual(opened.rules_to_prove, (RuleToProve("R2", R2, "bank", "transfer"),))

    def test_a_rule_about_a_function_that_is_not_simple_or_a_behaviour_that_is_not_a_requirement_is_dropped(self):
        chosen = {"rules": [
            {"behaviour": "R2", "function": "bank.balance"},
            {"behaviour": "Q1", "function": "bank.transfer"},
            {"behaviour": "R9", "function": "bank.transfer"},
            {"behaviour": "R2", "function": "bank.missing"},
        ]}
        self.write("dropped.replies.json", replies(writing=[listed(SUITE)], rules=[chosen]))

        sealed = self.sealed_with("T-2", "dropped.replies.json")

        self.assertEqual((sealed["rules_state"], sealed["rules_to_prove"]), ("Chosen", []))
        self.assertEqual(sealedvault.open(self.vault, sealed["suite_sha256"], self.private).rules_to_prove, ())

    def test_a_suite_with_no_rule_to_prove_is_judged_with_no_proof_and_no_call(self):
        sealed = self.sealed_with("T-3", "seal.replies.json")
        self.assertEqual((sealed["rules_state"], sealed["rules_to_prove"]), ("NotAsked", []))

        status, judged = self.judged_with("T-3", "good", "--replies", self.root / "no-call.replies.json")

        self.assertEqual((status, judged["state"]), (0, "Passed"), judged)
        self.assertEqual((judged["proofs_state"], judged["proofs"], judged["proofs_spend_usd"]), ("NoRuleToProve", [], 0))
        self.assertEqual(judged["certificate"]["proofs"], [])

    def test_a_passed_change_has_its_rule_proved_in_the_certificate_and_the_open_result(self):
        sealed = self.sealed_with("T-4", "rules.replies.json")

        status, judged = self.judged_with("T-4", "good", "--replies", self.root / "proofs.replies.json")

        self.assertEqual((status, judged["state"]), (0, "Passed"), judged)
        self.assertEqual((judged["proofs_state"], judged["proofs_spend_usd"]), ("Tried", 0))
        self.assertEqual([(proof["behaviour"], proof["level"]) for proof in judged["proofs"]], [("R2", "Proved")])
        self.assertIn("transfer", judged["proofs"][0]["detail"])
        records = judged["certificate"]["proofs"]
        self.assertEqual([(record["rule"], record["level"], record["lean_check"]) for record in records],
                         [(R2, "Proved", "Accepted")])
        certificate_file = self.write("good.certificate.json", json.dumps(judged["certificate"]))
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            status = cli.main(["verify", "--certificate", str(certificate_file),
                               "--public-key", str(self.root / "signing.public.pem")])
        self.assertEqual((status, json.loads(printed.getvalue())["state"]), (0, "Valid"))
        self.assert_nothing_of_the_seal_is_open(sealed["suite_sha256"])

    def test_a_later_change_that_passes_the_tests_and_breaks_the_rule_is_not_proved_by_the_earlier_proof(self):
        self.sealed_with("T-7", "rules.replies.json")
        status, proved = self.judged_with("T-7", "good", "--replies", self.root / "proofs.replies.json")
        self.assertEqual((status, [proof["level"] for proof in proved["proofs"]]), (0, ["Proved"]), proved)

        status, judged = self.judged_with("T-7", "sneaky", "--replies", self.root / "proofs.replies.json")

        self.assertEqual((status, judged["state"], judged["proofs_state"]), (0, "Passed", "Tried"), judged)
        self.assertEqual([(proof["behaviour"], proof["level"]) for proof in judged["proofs"]], [("R2", "BehaviourTested")])
        self.assertEqual([record["level"] for record in judged["certificate"]["proofs"]], ["BehaviourTested"])

    def test_under_split_the_rule_is_proved_on_the_change_run_in_a_container(self):
        if not docker_has_the_image():
            raise AssertionError(INSTALL_IMAGE)
        settings = self.write("settings.json", json.dumps(
            {"made/up": {"python": "python3", "user": "0:0", "environment": {}}}
        ))
        self.sealed_with("T-8", "rules.replies.json")

        # Review A19: Lean runs in an image named by digest, never in --image.
        from tests.test_lean_isolated import image_by_digest
        status, judged = self.judged_with(
            "T-8", "contained", "--replies", self.root / "proofs.replies.json", "--max-edits", 0,
            "--lean-image", image_by_digest(IMAGE),
            runner=("--runner", "split", "--image", IMAGE, "--settings", settings),
        )

        self.assertEqual((status, judged["state"], judged["proofs_state"]), (0, "Passed", "Tried"), judged)
        self.assertEqual([(proof["behaviour"], proof["level"]) for proof in judged["proofs"]], [("R2", "Proved")])

    def test_a_failed_change_is_not_proved_and_no_call_is_made(self):
        self.sealed_with("T-5", "rules.replies.json")

        status, judged = self.judged_with("T-5", "bad", "--replies", self.root / "no-call.replies.json")

        self.assertEqual((status, judged["state"]), (1, "Failed"), judged)
        self.assertEqual((judged["proofs_state"], judged["proofs"]), ("VerdictNotPassed", []))
        self.assertEqual(judged["certificate"]["proofs"], [])

    def test_a_spent_cap_is_a_named_state_and_the_verdict_stands(self):
        self.sealed_with("T-6", "rules.replies.json")
        made_up = self.write("made-up-foundry.env",
                             "ANTHROPIC_FOUNDRY_RESOURCE=made-up-resource\nANTHROPIC_FOUNDRY_API_KEY=made-up-key\n")
        os.chmod(made_up, 0o600)

        status, judged = self.judged_with("T-6", "good", "--cap-usd", 0, "--foundry-file", made_up)

        self.assertEqual((status, judged["state"], judged["verdict"]), (0, "Passed", "Passed"), judged)
        self.assertEqual((judged["proofs_state"], judged["proofs"], judged["proofs_spend_usd"]), ("CapReached", [], 0))
        self.assertEqual(judged["certificate"]["verdict"], "Passed")


# The tests of JobsTest run in their own file, and are not to run a second time from this one.
for inherited in [name for name in dir(JobsTest) if name.startswith("test_") and name not in vars(ProofsInTheJobs)]:
    setattr(ProofsInTheJobs, inherited, None)
del JobsTest


if __name__ == "__main__":
    unittest.main()
