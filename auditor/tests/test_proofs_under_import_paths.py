"""Proofs name and read a repo's modules through its import paths, as the checks at the seal and the shape checks do
(issue #459): a function under `lib/src` is `bank_pkg.bank.transfer`, not `lib.src.bank_pkg.bank.transfer`, so the
proof follows the code's own imports, `from bank_pkg.limits import refuse_negative`, and the subject of the comparison
imports the module by that name. A made-up repo whose package is under `lib/src`, prepared replies and the real Lean;
the jobs need docker with python:3.12-slim. Nothing here is a result."""

import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import sealedvault
from blamingo_auditor.prove import Definition, FunctionNotFound, RepoFunction, read_function
from blamingo_auditor.vault import RuleToProve
from tests import test_import_paths, test_jobs
from tests.test_import_paths import BASE_IMAGE, PACKAGE, docker_has, write_tree
from tests.test_jobs import R2, SIGNING_KEY, SUITE, VAULT_KEY, listed, replies
from tests.test_lean_isolated import image_by_digest
from tests.test_proofs_in_judge import TRANSFER_PREDICATE, TRANSFER_PROOF, TRANSFER_STATEMENT, TRANSFER_TRANSLATION
from tests.test_prove import lean_program

LIMITS = (
    "def refuse_negative(amount: int) -> int:\n"
    "    if amount < 0:\n"
    "        raise ValueError(\"negative amount\")\n"
    "    return amount\n"
)
BASE_BANK = (
    "def balance():\n    return 0\n\n\n"
    "def transfer(amount: int) -> int:\n    raise NotImplementedError(\"transfer\")\n"
)
GOOD_BANK = (
    "from bank_pkg.limits import refuse_negative\n\n\n"
    "def balance():\n    return 0\n\n\n"
    "def transfer(amount: int) -> int:\n    return refuse_negative(amount)\n"
)
ROOTS = (".", "src", "lib/src")


def package(bank_source: str) -> dict[str, str]:
    return {f"{PACKAGE}/__init__.py": "", f"{PACKAGE}/bank.py": bank_source, f"{PACKAGE}/limits.py": LIMITS}


class ReadThroughTheImportPaths(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.workspace = write_tree(Path(scratch.name) / "workspace", package(GOOD_BANK))

    def test_a_module_under_an_import_path_is_read_by_its_import_name_and_its_imports_are_followed(self):
        sources = read_function(RepoFunction(self.workspace, "bank_pkg.bank", "transfer", ROOTS))

        self.assertEqual(sources.source, "def transfer(amount: int) -> int:\n    return refuse_negative(amount)\n")
        self.assertEqual(sources.callees, {"bank_pkg.limits.refuse_negative": LIMITS})
        self.assertEqual(sources.definitions, (
            Definition("bank_pkg.bank", "transfer", f"{PACKAGE}/bank.py", "transfer", 8),
            Definition("bank_pkg.bank", "refuse_negative", f"{PACKAGE}/limits.py", "refuse_negative", 1),
        ))

    def test_without_the_import_path_the_module_is_not_found_by_its_import_name(self):
        with self.assertRaises(FunctionNotFound):
            read_function(RepoFunction(self.workspace, "bank_pkg.bank", "transfer"))

    def test_a_root_that_leaves_the_workspace_is_not_read(self):
        outside = write_tree(self.workspace.parent / "outside", package(GOOD_BANK))
        for root in ("../outside/lib/src", str(outside / "lib" / "src")):
            with self.subTest(root):
                with self.assertRaises(FunctionNotFound):
                    read_function(RepoFunction(self.workspace, "bank_pkg.bank", "transfer", (".", root)))


class ProofsOfAJobUnderImportPaths(unittest.TestCase):
    write = test_jobs.JobsTest.write
    job = test_jobs.JobsTest.job

    def setUp(self):
        if not docker_has(BASE_IMAGE):
            raise AssertionError(f"These tests need docker and the image {BASE_IMAGE}: docker pull {BASE_IMAGE}")
        lean_program()
        test_jobs.JobsTest.setUp(self)
        for name, source in (("base", BASE_BANK), ("good", GOOD_BANK)):
            for relative, text in package(source).items():
                self.write(f"src-{name}/{relative}", text)
        self.write("src-good.patch", f"+++ b/{PACKAGE}/bank.py\n" + "".join(f"+{line}\n" for line in GOOD_BANK.splitlines()))
        self.write("src-start.replies.json", replies(**test_import_paths.src_start_replies()))
        self.write("src-rules.replies.json", replies(
            writing=[listed(SUITE.replace("    import bank\n", "    from bank_pkg import bank\n"))],
            rules=[{"rules": [{"behaviour": "R2", "function": "bank_pkg.bank.transfer"}]}],
        ))
        self.write("proofs.replies.json", json.dumps({
            "translate": [TRANSFER_TRANSLATION], "state": [TRANSFER_STATEMENT], "prove": [TRANSFER_PROOF],
            "predicate": [TRANSFER_PREDICATE],
        }))
        settings = self.write("src-settings.json", json.dumps(
            {"made/up": {"python": "python3", "user": "0:0", "environment": {}, "import_paths": ["lib/src"]}}
        ))
        self.split = ["--runner", "split", "--image", BASE_IMAGE, "--settings", settings, "--timeout", 300]

    def test_the_rule_names_the_function_by_its_import_name_and_is_proved_on_the_change_that_imports_a_helper(self):
        status, started = self.job(
            "job-start", "--task", "P-1", "--ticket", self.root / "ticket.txt", "--repo", "made/up",
            "--base-workspace", self.root / "src-base", "--vault", self.vault,
            "--public-key", self.root / "vault.public.pem", "--cap-usd", 0,
            "--replies", self.root / "src-start.replies.json",
        )
        self.assertEqual((status, started["state"]), (0, "ReadyForAnswers"), started)
        answers = self.write("P-1.answers.json", json.dumps({"answered_by": "made-up-person", "answers": [
            {"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True},
        ]}))
        status, sealed = self.job(
            "job-seal", "--task", "P-1", "--answers", answers, "--base-workspace", self.root / "src-base",
            "--vault", self.vault, "--public-key", self.root / "vault.public.pem", "--private-key-env", VAULT_KEY,
            "--at", "2026-12-07T10:00:00Z", "--cap-usd", 0, "--replies", self.root / "src-rules.replies.json",
            *self.split,
        )
        self.assertEqual((status, sealed["state"]), (0, "Sealed"), sealed)
        self.assertEqual((sealed["rules_state"], sealed["rules_to_prove"]),
                         ("Chosen", [{"behaviour": "R2", "function": "bank_pkg.bank.transfer"}]))
        self.assertEqual(sealedvault.open(self.vault, sealed["suite_sha256"], self.private).rules_to_prove,
                         (RuleToProve("R2", R2, "bank_pkg.bank", "transfer"),))

        status, judged = self.job(
            "job-judge", "--task", "P-1", "--workspace", self.root / "src-good",
            "--base-workspace", self.root / "src-base", "--repo", "made/up", "--base", "made-up-base",
            "--head", "made-up-good", "--change", self.root / "src-good.patch",
            "--agent", "made-up-agent", "--model", "made-up-model", "--vault", self.vault,
            "--private-key-env", VAULT_KEY, "--signing-key-env", SIGNING_KEY, "--max-attempts", 3,
            "--at", "2026-12-07T11:00:00Z", "--max-edits", 0, "--replies", self.root / "proofs.replies.json",
            "--lean-image", image_by_digest(BASE_IMAGE), *self.split,
        )
        self.assertEqual((status, judged["state"], judged["proofs_state"]), (0, "Passed", "Tried"), judged)
        self.assertEqual([(proof["behaviour"], proof["level"]) for proof in judged["proofs"]], [("R2", "Proved")],
                         judged["proofs"])


if __name__ == "__main__":
    unittest.main()
