"""Probes of the deliberate edits and of their record on a certificate, on made-up repos the frozen tests do not use.

pytest runs for real; no model is called. Nothing here is a result.
"""

import dataclasses
import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.alterations import EditKind, EditsState, EditState, ScopeKind, run_edits
from blamingo_auditor.certificate import (
    EDITS_ISSUED_BEFORE_THIS_CHECK, ProofRecord, RuleLevel, SignatureState, edits_record_of, from_json,
    generate_keys, issue_bound, to_json, verify,
)
from blamingo_auditor.lean import ProofState
from blamingo_auditor.prove import STORED_BEFORE_THIS_CHECK, Level, Strength, StrengthOrigin, StrengthState
from blamingo_auditor.questions import Decision
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.vault import SealedSuite, tree_sha256
from blamingo_auditor.verdict import VerdictState

CANARY = "blamingo-canary-" + "1" * 32
TIMEOUT_S = 120.0


def sealed(body: str) -> SealedSuite:
    source = f'''\
import calc


def test_double():
    """Doubling gives twice the number.

    Checks the ticket.
    """
{body}
'''
    return SealedSuite("T-9", {"auditor_tests/test_calc.py": source}, CANARY)


DOUBLE_ONLY = sealed("    assert calc.double(4) == 8")

BASE_CALC = "def double(n):\n    return n * 2\n"

# Every added statement sits in a place the walk must reach: a nested function, a class in a function, an except
# handler, the else of a try, a with block, a match arm. No sealed test calls `extra`, so each removal is Unnoticed.
NESTED_CALC = '''\
import contextlib


def double(n):
    return n * 2


def extra(x):
    def inner(y):
        return y + 1

    class Box:
        size = 3

        def get(self):
            return self.size

    try:
        value = int(x)
    except ValueError:
        value = 0
    else:
        value += 1
    with contextlib.suppress(KeyError):
        value += inner(value)
    match value:
        case 0:
            value = 5
        case _:
            value = Box().get()
    return value
'''


class AlterationsProbe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def workspace(self, name: str, files: dict[str, bytes | str]) -> Path:
        for path, source in files.items():
            target = self.root / name / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source if isinstance(source, bytes) else source.encode("utf-8"))
        return self.root / name

    def run_on(self, base: dict, changed: dict, suite: SealedSuite = DOUBLE_ONLY, max_edits: int = 100, timeout_s=TIMEOUT_S):
        base_ws, changed_ws = self.workspace("base", base), self.workspace("changed", changed)
        before = (tree_sha256(base_ws), tree_sha256(changed_ws))
        report = run_edits(suite, base_ws, changed_ws, LocalRunner(), timeout_s, max_edits=max_edits)
        self.assertEqual((tree_sha256(base_ws), tree_sha256(changed_ws)), before, "a workspace given was written to")
        return report

    def test_added_statements_in_nested_scopes_handlers_branches_and_match_arms_are_each_edited(self):
        report = self.run_on({"calc.py": BASE_CALC}, {"calc.py": NESTED_CALC})
        self.assertEqual((report.state, report.verdict), (EditsState.Ran, VerdictState.Passed))
        self.assertEqual(
            [(edit.scope_kind, edit.scope, edit.first_line, edit.last_line, edit.kind, edit.state) for edit in report.edits],
            [
                (ScopeKind.Module, "calc", 1, 1, EditKind.Removed, EditState.Unnoticed),
                (ScopeKind.Function, "extra.inner", 10, 10, EditKind.Removed, EditState.Unnoticed),
                (ScopeKind.Class, "extra.Box", 13, 13, EditKind.Removed, EditState.Unnoticed),
                (ScopeKind.Function, "extra.Box.get", 16, 16, EditKind.Removed, EditState.Unnoticed),
                (ScopeKind.Function, "extra", 19, 19, EditKind.Removed, EditState.Unnoticed),
                (ScopeKind.Function, "extra", 21, 21, EditKind.Removed, EditState.Unnoticed),
                (ScopeKind.Function, "extra", 23, 23, EditKind.Removed, EditState.Unnoticed),
                (ScopeKind.Function, "extra", 25, 25, EditKind.Removed, EditState.Unnoticed),
                (ScopeKind.Function, "extra", 28, 28, EditKind.Removed, EditState.Unnoticed),
                (ScopeKind.Function, "extra", 30, 30, EditKind.Removed, EditState.Unnoticed),
                (ScopeKind.Function, "extra", 31, 31, EditKind.Removed, EditState.Unnoticed),
            ],
        )

    def test_a_removal_that_leaves_a_nonlocal_without_its_binding_is_not_reported_as_noticed(self):
        # Taking out line 6 leaves `nonlocal calls` with nothing to bind to, which Python refuses to compile, so the
        # sealed test fails to import calc for a reason no test of behaviour gave: the copy is not valid Python.
        changed = BASE_CALC + "\n\ndef counted():\n    calls = 0\n\n    def bump():\n        nonlocal calls\n        calls += 1\n\n    bump()\n    return 1\n"
        report = self.run_on({"calc.py": BASE_CALC}, {"calc.py": changed})
        self.assertEqual(report.state, EditsState.Ran)
        binding = [edit for edit in report.edits if edit.first_line == 6]
        self.assertTrue(binding, "the added statement on line 6 is neither edited nor named")
        for edit in binding:
            self.assertNotEqual(
                edit.state, EditState.Noticed,
                "no sealed test calls `counted`; this edit was Noticed only because the copy does not compile",
            )

    def test_two_statements_on_one_line_and_a_statement_over_several_lines_in_a_crlf_tab_file_with_non_ascii(self):
        changed = (
            "def double(n):\r\n\treturn n * 2\r\n\r\n\r\n"
            "def label(n):\r\n\tprefix = 'né'; suffix = 'è'\r\n\ttext = (prefix +\r\n\t\tsuffix)\r\n\treturn text\r\n"
        )
        report = self.run_on({"calc.py": BASE_CALC.replace("\n", "\r\n").replace("    ", "\t")}, {"calc.py": changed})
        self.assertEqual((report.state, report.verdict), (EditsState.Ran, VerdictState.Passed))
        self.assertEqual(
            [(edit.scope, edit.first_line, edit.last_line, edit.kind, edit.state) for edit in report.edits],
            [
                ("label", 6, 6, EditKind.Removed, EditState.Unnoticed),
                ("label", 6, 6, EditKind.Removed, EditState.Unnoticed),
                ("label", 7, 8, EditKind.Removed, EditState.Unnoticed),
                ("label", 9, 9, EditKind.Removed, EditState.Unnoticed),
            ],
        )

    def test_a_changed_line_is_edited_an_unchanged_one_is_not_and_a_change_that_only_removes_lines_has_nothing_to_edit(self):
        base = "def double(n):\n    if n > 100:\n        n = 100\n    print(n)\n    return n * 2\n"
        changed = "def double(n):\n    if n > 1000:\n        n = 100\n    print(n)\n    return n * 2\n"
        report = self.run_on({"calc.py": base}, {"calc.py": changed})
        self.assertEqual(
            [(edit.first_line, edit.kind, edit.state) for edit in report.edits],
            [(2, EditKind.Negated, EditState.Noticed)],
        )
        removed_only = "def double(n):\n    return n * 2\n"
        report = self.run_on({"calc.py": base}, {"calc.py": removed_only})
        self.assertEqual((report.state, report.verdict, report.edits), (EditsState.NothingToEdit, VerdictState.Passed, ()))

    def test_a_renamed_file_is_all_added_and_an_added_file_that_is_not_utf8_is_named(self):
        report = self.run_on(
            {"calc.py": BASE_CALC, "old/util.py": "def half(n):\n    return n // 2\n"},
            {
                "calc.py": BASE_CALC,
                "new/util.py": "def half(n):\n    return n // 2\n",
                "latin.py": "# -*- coding: latin-1 -*-\nNAME = 'caf\xe9'\n".encode("latin-1"),
                "new/test_util.py": "def test_half():\n    assert True\n",
            },
        )
        self.assertEqual(report.state, EditsState.Ran)
        self.assertEqual(
            [(edit.path, edit.scope, edit.first_line, edit.state) for edit in report.edits],
            [("new/util.py", "half", 2, EditState.Unnoticed)],
        )
        self.assertEqual(report.left_out, ("new/test_util.py",))
        self.assertIn("latin.py", report.not_edited, "an added Python file no edit was made in is not named")

    def test_the_limit_cuts_across_files_in_path_order_and_every_edit_past_it_is_named_not_run(self):
        changed = {
            "calc.py": "def double(n):\n    total = 0\n    for _ in range(2):\n        total += n\n    return total\n",
            "a/first.py": "X = 1\nY = 2\n",
            "z.py": "Z = 3\n",
        }
        first = self.run_on({"calc.py": BASE_CALC}, changed, max_edits=3)
        self.assertEqual(
            [(edit.path, edit.first_line, edit.state) for edit in first.edits],
            [
                ("a/first.py", 1, EditState.Unnoticed),
                ("a/first.py", 2, EditState.Unnoticed),
                ("calc.py", 2, EditState.Noticed),
                ("calc.py", 4, EditState.NotRun),
                ("calc.py", 5, EditState.NotRun),
                ("z.py", 1, EditState.NotRun),
            ],
        )
        record = edits_record_of(first)
        self.assertEqual((record.noticed, record.unnoticed, record.not_run), (1, 2, 3))

    def test_an_edit_after_which_the_sealed_run_times_out_is_noticed(self):
        changed = "def double(n):\n    total, step = 0, 0\n    while step < 2:\n        total += n\n        step += 1\n    return total\n"
        report = self.run_on({"calc.py": BASE_CALC}, {"calc.py": changed}, timeout_s=10.0)
        self.assertEqual(report.verdict, VerdictState.Passed)
        step = [edit for edit in report.edits if edit.first_line == 5]
        self.assertEqual([(edit.kind, edit.state) for edit in step], [(EditKind.Removed, EditState.Noticed)])


class CertificateRecordProbe(unittest.TestCase):
    def test_the_record_of_the_edits_and_the_strength_of_a_proof_are_inside_the_signature(self):
        private_pem, public_pem = generate_keys()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, source in (("base", BASE_CALC), ("changed", NESTED_CALC)):
                (root / name).mkdir()
                (root / name / "calc.py").write_text(source, encoding="utf-8")
            report = run_edits(DOUBLE_ONLY, root / "base", root / "changed", LocalRunner(), TIMEOUT_S, max_edits=3)
        record = edits_record_of(report)
        self.assertEqual((record.state, record.unnoticed, record.not_run, len(record.unnoticed_edits)), (EditsState.Ran, 3, 8, 3))
        strength = Strength(StrengthState.SaysSomething, 2, 4, 1, 0, StrengthOrigin.Measured)
        proof = ProofRecord("double_doubles", "f" * 64, ProofState.Proved, RuleLevel("Doubling doubles.", Level.Proved, strength))
        certificate = issue_bound(
            private_pem, suite_sha256="a" * 64, change_sha256="b" * 64, ticket_id="T-9", agent="made-up", model="made-up",
            answers=(Decision("rounding", "down"),), verdict=VerdictState.Passed, proofs=(proof,),
            issued_at="2026-11-22T10:00:00Z", repo="o/r", base_commit="c" * 40, head_commit="d" * 40,
            workspace_sha256="e" * 64, edits=record,
        )
        text = to_json(certificate)
        self.assertEqual(from_json(text), certificate)
        self.assertEqual(verify(from_json(text), public_pem), SignatureState.Valid)

        def tampered(change) -> SignatureState:
            stored = json.loads(text)
            change(stored)
            return verify(from_json(json.dumps(stored)), public_pem)

        attacks = {
            "drop the record": lambda s: s.pop("edits"),
            "drop one unnoticed edit": lambda s: s["edits"]["unnoticed_edits"].pop(),
            "move an unnoticed edit": lambda s: s["edits"]["unnoticed_edits"][0].update(first_line=99),
            "lower the count": lambda s: s["edits"].update(unnoticed=0),
            "drop the strength": lambda s: s["proofs"][0].pop("strength"),
            "raise the refusals": lambda s: s["proofs"][0]["strength"].update(refused=4),
        }
        for name, change in attacks.items():
            with self.subTest(attack=name):
                self.assertEqual(tampered(change), SignatureState.Invalid)

        stored = json.loads(text)
        stored.pop("edits")
        stored["proofs"][0].pop("strength")
        older = from_json(json.dumps(stored))
        self.assertEqual(older.edits, EDITS_ISSUED_BEFORE_THIS_CHECK)
        self.assertEqual(older.edits.state, EditsState.NotRunIssuedBeforeThisCheck)
        self.assertEqual(older.proofs[0].about.strength, STORED_BEFORE_THIS_CHECK)
        self.assertEqual(older.proofs[0].about.strength.state, StrengthState.NotMeasured)
        self.assertEqual(dataclasses.replace(certificate, edits=EDITS_ISSUED_BEFORE_THIS_CHECK).edits, older.edits)


if __name__ == "__main__":
    unittest.main()
