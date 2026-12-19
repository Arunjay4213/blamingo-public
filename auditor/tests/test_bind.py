"""Binding a verdict to the code it was about and to what was asked, on a tiny sample repo in a temporary folder.

No model is called. Nothing here is a result.
"""

import contextlib
import dataclasses
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import cli
from blamingo_auditor.certificate import (
    CertificateForm,
    NoRule,
    ProofRecord,
    RuleLevel,
    SignatureState,
    form_of,
    from_json,
    generate_keys,
    issue_bound,
    matches,
    to_json,
    verify,
)
from blamingo_auditor.lean import ProofState
from blamingo_auditor.prove import Level
from blamingo_auditor.questions import Decision
from blamingo_auditor.vault import NoSpecification, SealedSuite, Specification, Vault, tree_sha256
from blamingo_auditor.verdict import VerdictState

TICKET = "Add transfer(accounts, source, target, amount) to bank.py. It moves the amount from one account to another."

SEALED_TESTS = '''\
import bank


def test_transfer_keeps_the_total():
    """A transfer leaves the sum of the two balances unchanged."""
    accounts = {"a": 100, "b": 20}
    bank.transfer(accounts, "a", "b", 30)
    assert accounts["a"] + accounts["b"] == 120
'''

GOOD_BANK = """\
def transfer(accounts, source, target, amount):
    accounts[source] -= amount
    accounts[target] += amount
"""

BINDING = {
    "repo": "made-up-owner/made-up-bank",
    "base_commit": "1" * 40,
    "head_commit": "2" * 40,
}


def run(*arguments: object) -> tuple[int, dict]:
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        status = cli.main([str(argument) for argument in arguments])
    return status, json.loads(printed.getvalue())


class BindTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.private_pem, self.public_pem = generate_keys()

    def write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_the_workspace_hash_covers_paths_bytes_and_link_targets_and_leaves_out_git(self):
        self.write("tree/bank.py", GOOD_BANK)
        self.write("tree/notes/readme.txt", "notes")
        self.write("outside.txt", "first")
        os.symlink(self.root / "outside.txt", self.root / "tree" / "link")
        tree = self.root / "tree"
        first = tree_sha256(tree)
        self.assertRegex(first, r"\A[0-9a-f]{64}\Z")

        self.write("tree/.git/HEAD", "ref: refs/heads/main")
        (self.root / "tree" / "empty").mkdir()
        self.write("outside.txt", "the link's target changed, not the link")
        self.assertEqual(tree_sha256(tree), first)

        edits = {
            "a file's bytes": lambda: self.write("tree/bank.py", GOOD_BANK + "\n"),
            "a file added": lambda: self.write("tree/notes/more.txt", ""),
            "a file renamed": lambda: (tree / "notes" / "readme.txt").rename(tree / "notes" / "read.txt"),
            "a link retargeted": lambda: ((tree / "link").unlink(), os.symlink(self.root / "other.txt", tree / "link")),
        }
        before = first
        for what, edit in edits.items():
            edit()
            after = tree_sha256(tree)
            self.assertNotEqual(after, before, what)
            before = after

    def test_a_bound_certificate_signs_the_repo_the_commits_the_workspace_and_each_rules_level(self):
        workspace = self.write("good/bank.py", GOOD_BANK).parent
        proofs = (
            ProofRecord("blamingo_rule", "c" * 64, ProofState.Proved, RuleLevel("A transfer keeps the total.", Level.Proved)),
            ProofRecord("Checked", "d" * 64, ProofState.Rejected, NoRule.FileOnly),
        )
        fields = {
            "suite_sha256": "a" * 64, "change_sha256": "b" * 64, "ticket_id": "T-1", "agent": "made-up-agent",
            "model": "made-up-model", "answers": (Decision("same account", "do nothing"),),
            "verdict": VerdictState.Passed, "proofs": proofs, "issued_at": "2026-11-21T10:00:00Z", **BINDING,
            "workspace_sha256": tree_sha256(workspace),
        }
        bound = issue_bound(self.private_pem, **fields)
        self.assertEqual(verify(bound, self.public_pem), SignatureState.Valid)
        self.assertEqual(form_of(bound), CertificateForm.Bound)
        self.assertEqual(from_json(to_json(bound)), bound)
        self.assertTrue(matches(bound, workspace))

        changed = {
            "repo": "someone-else/bank", "base_commit": "3" * 40, "head_commit": "4" * 40, "workspace_sha256": "e" * 64,
            "proofs": (dataclasses.replace(proofs[0], about=RuleLevel("A transfer keeps the total.", Level.PropertyTested)),
                       proofs[1]),
        }
        for field, value in changed.items():
            with self.subTest(field=field):
                self.assertEqual(verify(dataclasses.replace(bound, **{field: value}), self.public_pem), SignatureState.Invalid)

        self.write("good/bank.py", GOOD_BANK.replace("+= amount", "+= amount * 2"))
        self.assertFalse(matches(bound, workspace))

    def test_the_ticket_the_answers_and_who_gave_them_are_inside_the_seal(self):
        vault = Vault(self.root / "vault")
        specification = Specification(TICKET, (Decision("same account", "do nothing"),), "made-up-person")
        suite = SealedSuite("T-1", {"auditor_tests/test_transfer.py": SEALED_TESTS}, "blamingo-canary-" + "7" * 32,
                            specification)
        sealed = vault.seal(suite, "2026-11-21T10:00:00Z").suite_sha256
        self.assertEqual(vault.open(sealed), suite)

        others = {
            "the ticket": dataclasses.replace(specification, ticket=TICKET + " Edited."),
            "the answers": dataclasses.replace(specification, answers=(Decision("same account", "refuse"),)),
            "who answered": dataclasses.replace(specification, answered_by="someone-else"),
        }
        for what, other in others.items():
            resealed = vault.seal(dataclasses.replace(suite, specification=other), "2026-11-21T10:01:00Z")
            self.assertNotEqual(resealed.suite_sha256, sealed, what)

        old = SealedSuite("T-1", {"auditor_tests/test_transfer.py": SEALED_TESTS}, "blamingo-canary-" + "8" * 32)
        opened = vault.open(vault.seal(old, "2026-11-21T10:02:00Z").suite_sha256)
        self.assertIs(opened.specification, NoSpecification.SealedByVersion0_1)

    def test_certify_binds_the_verdict_to_the_repo_the_commits_the_workspace_and_the_sealed_answers(self):
        root, vault = self.root, self.root / "vault"
        self.write("ticket.txt", TICKET)
        self.write("answers.json", json.dumps({"same account": "do nothing"}))
        self.write("sealed/auditor_tests/test_transfer.py", SEALED_TESTS)
        workspace = self.write("good/bank.py", GOOD_BANK).parent
        self.write("good.patch", "+++ b/bank.py\n" + "".join(f"+{line}\n" for line in GOOD_BANK.splitlines()))
        self.write("auditor.key", self.private_pem)
        self.write("auditor.pub", self.public_pem)

        status, sealed = run(
            "seal", "--vault", vault, "--ticket-id", "T-1", "--ticket", root / "ticket.txt", "--answers",
            root / "answers.json", "--answered-by", "made-up-person", "--tests", root / "sealed",
            "--at", "2026-11-21T10:00:00Z",
        )
        self.assertEqual((status, sealed["state"]), (0, "Sealed"))
        common = [
            "certify", "--vault", vault, "--suite", sealed["suite_sha256"], "--workspace", workspace, "--change",
            root / "good.patch", "--agent", "made-up-agent", "--model", "made-up-model", "--repo", BINDING["repo"],
            "--base", BINDING["base_commit"], "--head", BINDING["head_commit"], "--key", root / "auditor.key",
            "--at", "2026-11-21T10:05:00Z",
        ]
        status, issued = run(*common, "--out", root / "good.certificate.json")
        self.assertEqual((status, issued["state"], issued["verdict"]), (0, "Issued", "Passed"))
        self.assertEqual(issued["workspace_sha256"], tree_sha256(workspace))

        signed = from_json((root / "good.certificate.json").read_text(encoding="utf-8"))
        self.assertEqual(form_of(signed), CertificateForm.Bound)
        self.assertEqual((signed.repo, signed.base_commit, signed.head_commit),
                         (BINDING["repo"], BINDING["base_commit"], BINDING["head_commit"]))
        self.assertEqual(signed.answers, (Decision("same account", "do nothing"),))
        self.assertTrue(matches(signed, workspace))
        status, checked = run("verify", "--certificate", root / "good.certificate.json", "--public-key", root / "auditor.pub")
        self.assertEqual((status, checked["state"], checked["form"]), (0, "Valid", "Bound"))

        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as refused:
            run(*common, "--answers", root / "answers.json", "--out", root / "answered.certificate.json")
        self.assertEqual(refused.exception.code, 2, "the answers come from the seal, never from the caller")
        self.assertFalse((root / "answered.certificate.json").exists())

    def test_a_suite_or_certificate_of_version_0_1_is_named_and_never_breaks_the_command(self):
        root, vault = self.root, self.root / "vault"
        self.write("ticket.txt", TICKET)
        self.write("sealed/auditor_tests/test_transfer.py", SEALED_TESTS)
        workspace = self.write("good/bank.py", GOOD_BANK).parent
        self.write("good.patch", "+++ b/bank.py\n+pass\n")
        self.write("auditor.key", self.private_pem)
        self.write("auditor.pub", self.public_pem)
        status, sealed = run(
            "seal", "--vault", vault, "--ticket-id", "T-1", "--ticket", root / "ticket.txt", "--tests", root / "sealed",
            "--at", "2026-11-21T10:00:00Z",
        )
        self.assertEqual(status, 0)
        common = [
            "certify", "--vault", vault, "--suite", sealed["suite_sha256"], "--workspace", workspace, "--change",
            root / "good.patch", "--agent", "made-up-agent", "--model", "made-up-model", "--key", root / "auditor.key",
            "--at", "2026-11-21T10:05:00Z",
        ]

        status, refused = run(*common, "--repo", BINDING["repo"], "--base", BINDING["base_commit"], "--head",
                              BINDING["head_commit"], "--out", root / "bound.certificate.json")
        self.assertEqual((status, refused["state"]), (1, "SuiteSealedByVersion0_1"))
        self.assertFalse((root / "bound.certificate.json").exists())

        status, issued = run(*common, "--out", root / "old.certificate.json")
        self.assertEqual((status, issued["state"]), (0, "Issued"))
        status, checked = run("verify", "--certificate", root / "old.certificate.json", "--public-key", root / "auditor.pub")
        self.assertEqual((status, checked["state"], checked["form"]), (0, "Valid", "IssuedByVersion0_1"))
        old = from_json((root / "old.certificate.json").read_text(encoding="utf-8"))
        self.assertEqual(form_of(old), CertificateForm.IssuedByVersion0_1)

        garbled = json.loads(to_json(issue_bound(
            self.private_pem, suite_sha256="a" * 64, change_sha256="b" * 64, ticket_id="T-1", agent="a", model="m",
            answers=(), verdict=VerdictState.Passed, proofs=(), issued_at="now", workspace_sha256="c" * 64, **BINDING,
        )))
        garbled["workspace_sha256"] = 7
        self.write("garbled.certificate.json", json.dumps(garbled))
        status, checked = run("verify", "--certificate", root / "garbled.certificate.json", "--public-key", root / "auditor.pub")
        self.assertEqual((status, checked["state"]), (1, "Invalid"))


if __name__ == "__main__":
    unittest.main()
