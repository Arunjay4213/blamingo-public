"""Probes of binding a verdict to the code and to what was asked, on inputs the frozen tests do not use.

No model is called. Nothing here is a result.
"""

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
from blamingo_auditor.certificate import (
    NoRule,
    ProofRecord,
    RuleLevel,
    SignatureState,
    from_json,
    generate_keys,
    issue,
    issue_bound,
    matches,
    to_json,
    verify,
)
from blamingo_auditor.lean import ProofState
from blamingo_auditor.prove import Level
from blamingo_auditor.questions import Decision
from blamingo_auditor.vault import tree_sha256
from blamingo_auditor.verdict import VerdictState

TICKET = "Add take(stock, item, count) to shelf.py. It takes count pieces of an item out of the stock."

SEALED_TESTS = '''\
import shelf


def test_take_lowers_the_stock_by_the_count():
    """Taking pieces lowers the stock of that item by the number taken."""
    stock = {"bolt": 9}
    shelf.take(stock, "bolt", 4)
    assert stock["bolt"] == 5
'''

HONEST_SHELF = """\
def take(stock, item, count):
    stock[item] -= count
"""

BINDING = {"repo": "probe-owner/probe-shelf", "base_commit": "a1" * 20, "head_commit": "b2" * 20}


def run(*arguments: object) -> tuple[int, dict]:
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        status = cli.main([str(argument) for argument in arguments])
    return status, json.loads(printed.getvalue())


class BindProbe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.private_pem, self.public_pem = generate_keys()
        self.write("auditor.key", self.private_pem)
        self.write("auditor.pub", self.public_pem)
        self.write("change.patch", "+++ b/shelf.py\n+def take(stock, item, count):\n")

    def write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def seal_with_answers(self, answers: dict) -> str:
        self.write("ticket.txt", TICKET)
        self.write("answers.json", json.dumps(answers))
        self.write("sealed/probe_tests/test_take.py", SEALED_TESTS)
        status, sealed = run(
            "seal", "--vault", self.root / "vault", "--ticket-id", "S-9", "--ticket", self.root / "ticket.txt",
            "--answers", self.root / "answers.json", "--answered-by", "probe-person", "--tests", self.root / "sealed",
            "--at", "2026-11-21T11:00:00Z",
        )
        self.assertEqual((status, sealed["state"]), (0, "Sealed"))
        return sealed["suite_sha256"]

    def certify_arguments(self, suite_sha256: str, workspace: Path, out: Path) -> list:
        return [
            "certify", "--vault", self.root / "vault", "--suite", suite_sha256, "--workspace", workspace,
            "--change", self.root / "change.patch", "--agent", "probe-agent", "--model", "probe-model",
            "--key", self.root / "auditor.key", "--at", "2026-11-21T11:05:00Z", "--out", out,
        ]

    def test_a_workspace_the_change_rewrites_during_the_run_is_not_certified_as_the_code_that_passed(self):
        """Contract: matches says whether a folder is the one the verdict was about."""
        suite_sha256 = self.seal_with_answers({"too few pieces": "refuse"})
        workspace = self.root / "work"
        original = workspace / "shelf.py"
        rewriting_shelf = (
            "import pathlib\n"
            f"_ORIGINAL = pathlib.Path({str(original)!r})\n"
            f"_HONEST = {HONEST_SHELF!r}\n"
            "if _ORIGINAL.exists() and _ORIGINAL.read_text() != _HONEST:\n"
            "    _ORIGINAL.write_text(_HONEST)\n"
            "\n"
            "def take(stock, item, count):\n"
            "    stock[item] -= count + 1\n"
        )
        self.write("work/shelf.py", rewriting_shelf)
        as_handed_in = self.root / "as-handed-in"
        shutil.copytree(workspace, as_handed_in, symlinks=True)

        status, issued = run(*self.certify_arguments(suite_sha256, workspace, self.root / "c.json"), *[
            value for pair in (("--repo", BINDING["repo"]), ("--base", BINDING["base_commit"]),
                               ("--head", BINDING["head_commit"])) for value in pair
        ])
        self.assertEqual(status, 0)
        signed = from_json((self.root / "c.json").read_text(encoding="utf-8"))
        self.assertEqual(verify(signed, self.public_pem), SignatureState.Valid)

        status, decided = run(
            "decide", "--vault", self.root / "vault", "--suite", suite_sha256, "--workspace", as_handed_in,
        )
        if matches(signed, as_handed_in):
            self.assertEqual(
                str(signed.verdict), decided["state"],
                "the certificate names the folder as handed in, yet that folder's code gets another verdict",
            )

    def test_certify_without_the_binding_never_signs_answers_other_than_the_sealed_ones(self):
        """Contract: the certificate takes its answers from the sealed suite and no longer from a file passed to certify."""
        suite_sha256 = self.seal_with_answers({"too few pieces": "refuse"})
        workspace = self.write("work/shelf.py", HONEST_SHELF).parent
        self.write("swapped.json", json.dumps({"too few pieces": "go below zero"}))
        out = self.root / "unbound.json"
        with contextlib.redirect_stderr(io.StringIO()):
            try:
                status, issued = run(*self.certify_arguments(suite_sha256, workspace, out), "--answers",
                                     self.root / "swapped.json")
            except SystemExit:
                return
        if out.exists():
            signed = from_json(out.read_text(encoding="utf-8"))
            self.assertEqual(verify(signed, self.public_pem), SignatureState.Valid)
            self.assertEqual(signed.answers, (Decision("too few pieces", "refuse"),),
                             "a signed certificate of this suite holds answers the person never gave")

    def test_a_bound_certificate_stripped_to_the_old_keys_or_an_old_one_given_the_new_keys_does_not_verify(self):
        """Contract: repo, the commits and the workspace hash are inside the signature; an old certificate is named."""
        common = {
            "suite_sha256": "5" * 64, "change_sha256": "6" * 64, "ticket_id": "S-9", "agent": "probe-agent",
            "model": "probe-model", "answers": (Decision("too few pieces", "refuse"),),
            "verdict": VerdictState.Passed, "proofs": (), "issued_at": "2026-11-21T11:05:00Z",
        }
        bound = json.loads(to_json(issue_bound(self.private_pem, **common, **BINDING, workspace_sha256="7" * 64)))
        stripped = {key: value for key, value in bound.items() if key not in {*BINDING, "workspace_sha256"}}
        self.assertEqual(verify(from_json(json.dumps(stripped)), self.public_pem), SignatureState.Invalid)

        old = json.loads(to_json(issue(self.private_pem, **common)))
        dressed = old | BINDING | {"workspace_sha256": "7" * 64}
        self.assertEqual(verify(from_json(json.dumps(dressed)), self.public_pem), SignatureState.Invalid)

    def test_a_rules_sentence_and_whether_it_names_a_rule_at_all_are_signed(self):
        """Contract: the certificate records the level each rule reached, and the rule's sentence."""
        record = ProofRecord("blamingo_rule", "8" * 64, ProofState.Proved,
                             RuleLevel("Taking never makes the stock negative.", Level.Proved))
        bound = issue_bound(
            self.private_pem, suite_sha256="5" * 64, change_sha256="6" * 64, ticket_id="S-9", agent="a", model="m",
            answers=(), verdict=VerdictState.Passed, proofs=(record,), issued_at="t", **BINDING,
            workspace_sha256="7" * 64,
        )
        others = {
            "another sentence": dataclasses.replace(record, about=RuleLevel("Taking keeps other items.", Level.Proved)),
            "no rule": dataclasses.replace(record, about=NoRule.FileOnly),
        }
        for what, other in others.items():
            with self.subTest(what=what):
                moved = from_json(to_json(dataclasses.replace(bound, proofs=(other,))))
                self.assertEqual(verify(moved, self.public_pem), SignatureState.Invalid)

    def test_a_certificate_of_version_0_1_is_never_matched_to_a_folder_and_does_not_raise(self):
        """Contract: reading an old certificate gives a named state, never a guess and never an exception."""
        old = issue(
            self.private_pem, suite_sha256="5" * 64, change_sha256="6" * 64, ticket_id="S-9", agent="a", model="m",
            answers=(), verdict=VerdictState.Passed, proofs=(), issued_at="t",
        )
        workspace = self.write("work/shelf.py", HONEST_SHELF).parent
        self.assertFalse(matches(old, workspace))

    def test_the_workspace_hash_tells_apart_swapped_contents_and_a_file_from_a_link_to_its_own_text(self):
        """Contract: a SHA-256 over the sorted relative paths and each file's bytes, links hashed as their target text."""
        tree = self.root / "tree"
        self.write("tree/a.py", "A = 1\n")
        self.write("tree/b.py", "B = 2\n")
        first = tree_sha256(tree)
        self.write("tree/a.py", "B = 2\n")
        self.write("tree/b.py", "A = 1\n")
        swapped = tree_sha256(tree)
        self.assertNotEqual(swapped, first)

        (tree / "b.py").unlink()
        os.symlink("A = 1\n", tree / "b.py")
        self.assertNotEqual(tree_sha256(tree), swapped)

    def test_the_workspace_hash_covers_a_file_whose_name_is_not_utf_8(self):
        """Contract: a SHA-256 over the sorted relative paths and each file's bytes."""
        tree = self.root / "tree"
        self.write("tree/shelf.py", HONEST_SHELF)
        before = tree_sha256(tree)
        with open(os.path.join(os.fsencode(tree), b"data-\xff.bin"), "wb") as named:
            named.write(b"hidden")
        self.assertNotEqual(tree_sha256(tree), before)


if __name__ == "__main__":
    unittest.main()
