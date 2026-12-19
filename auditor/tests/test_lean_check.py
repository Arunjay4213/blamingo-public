"""Issue #600. A proof record names what Lean concluded about its file as `lean_check` (Accepted, Rejected,
CheckerMissing or TimedOut), no longer as `state`, which read like a contradiction beside `level`.

A certificate issued with `state` still reads and verifies. The two real ones are the paid Lean check of PR #461
(`experiments/lean-check-461-2026-12-08`): its first judge's record is `state` Rejected and its judge-again's is
`state` Proved. Their signing keys were made for the run and not kept, so each test shows that reading and writing
such a certificate gives back the very object that was signed, and checks a signature by signing that same object
again with a key made here, as the judge signed it then.
"""

import base64
import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import serialization

from blamingo_auditor import cli
from blamingo_auditor.certificate import (
    LeanCheck,
    ProofKey,
    ProofRecord,
    RuleLevel,
    SignatureState,
    from_json,
    generate_keys,
    issue_bound,
    to_json,
    verify,
)
from blamingo_auditor.lean import ProofState
from blamingo_auditor.prove import Level
from blamingo_auditor.vault import canonical_json
from blamingo_auditor.verdict import VerdictState

EXPERIMENT = Path(__file__).resolve().parents[2] / "experiments" / "lean-check-461-2026-12-08"
OLD_CERTIFICATES = {
    "Rejected": EXPERIMENT / "paid" / "judge-paid-judge.json",
    "Accepted": EXPERIMENT / "judge-again" / "judge-again-judge.json",
}
OLD_STATE = {"Rejected": "Rejected", "Accepted": "Proved"}


def old_certificate(lean_check: str) -> dict:
    return json.loads(OLD_CERTIFICATES[lean_check].read_text(encoding="utf-8"))["certificate"]


def signed_as_issued(stored: dict, private_pem: str) -> dict:
    """The object with its signature replaced by one over every other key, as `certificate.signed_bytes` signs."""
    unsigned = {key: value for key, value in stored.items() if key != "signature"}
    key = serialization.load_pem_private_key(private_pem.encode("ascii"), password=None)
    return unsigned | {"signature": base64.b64encode(key.sign(canonical_json(unsigned))).decode("ascii")}


def bound_with(*proofs: ProofRecord) -> str:
    private_pem, _ = generate_keys()
    return to_json(issue_bound(
        private_pem, suite_sha256="1" * 64, change_sha256="2" * 64, ticket_id="T-600", agent="a", model="m",
        answers=(), verdict=VerdictState.Passed, proofs=proofs, issued_at="2026-12-09T10:00:00Z", repo="made/up",
        base_commit="b" * 40, head_commit="c" * 40, workspace_sha256="3" * 64,
    ))


class NewCertificates(unittest.TestCase):
    def test_a_new_record_writes_lean_check_and_never_state_for_each_outcome_lean_can_give(self):
        given = {
            ProofState.Proved: "Accepted", ProofState.Rejected: "Rejected",
            ProofState.CheckerMissing: "CheckerMissing", ProofState.TimedOut: "TimedOut",
        }
        for state, name in given.items():
            with self.subTest(state=state):
                record = ProofRecord("blamingo_rule", "4" * 64, state, RuleLevel("A rule.", Level.PropertyTested))
                [written] = json.loads(bound_with(record))["proofs"]
                self.assertEqual(written["lean_check"], name)
                self.assertNotIn("state", written)
                self.assertEqual(record.lean_check, LeanCheck(name))
                self.assertEqual(from_json(bound_with(record)).proofs, (record,))

    def test_the_lean_check_of_a_new_record_is_signed(self):
        private_pem, public_pem = generate_keys()
        record = ProofRecord("blamingo_rule", "4" * 64, LeanCheck.Rejected, RuleLevel("A rule.", Level.PropertyTested))
        stored = json.loads(to_json(issue_bound(
            private_pem, suite_sha256="1" * 64, change_sha256="2" * 64, ticket_id="T-600", agent="a", model="m",
            answers=(), verdict=VerdictState.Passed, proofs=(record,), issued_at="t", repo="made/up",
            base_commit="b" * 40, head_commit="c" * 40, workspace_sha256="3" * 64,
        )))
        stored["proofs"][0]["lean_check"] = "Accepted"
        self.assertEqual(verify(from_json(json.dumps(stored)), public_pem), SignatureState.Invalid)


class CertificatesIssuedWithState(unittest.TestCase):
    def test_a_real_certificate_issued_with_state_reads_as_its_lean_check_and_writes_back_the_object_signed(self):
        for lean_check in OLD_CERTIFICATES:
            with self.subTest(lean_check=lean_check):
                stored = old_certificate(lean_check)
                self.assertEqual(stored["proofs"][0]["state"], OLD_STATE[lean_check])
                read = from_json(json.dumps(stored))
                [record] = read.proofs
                self.assertEqual((record.lean_check, record.written_as), (LeanCheck(lean_check), ProofKey.State))
                self.assertEqual(json.loads(to_json(read)), stored)

    def test_verify_accepts_a_certificate_issued_with_state_and_prints_its_lean_check(self):
        private_pem, public_pem = generate_keys()
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "signing.public.pem").write_text(public_pem, encoding="utf-8")
            for lean_check in OLD_CERTIFICATES:
                with self.subTest(lean_check=lean_check):
                    certificate_file = Path(folder, f"{lean_check}.certificate.json")
                    certificate_file.write_text(json.dumps(signed_as_issued(old_certificate(lean_check), private_pem)),
                                                encoding="utf-8")
                    printed = io.StringIO()
                    with contextlib.redirect_stdout(printed):
                        status = cli.main(["verify", "--certificate", str(certificate_file),
                                           "--public-key", str(Path(folder, "signing.public.pem"))])
                    verified = json.loads(printed.getvalue())
                    self.assertEqual((status, verified["state"], verified["form"]), (0, "Valid", "Bound"))
                    [proof] = verified["proofs"]
                    self.assertEqual(proof["lean_check"], lean_check)
                    self.assertNotIn("state", proof)

    def test_a_certificate_issued_with_state_whose_key_is_renamed_to_lean_check_is_invalid(self):
        private_pem, public_pem = generate_keys()
        stored = signed_as_issued(old_certificate("Accepted"), private_pem)
        self.assertEqual(verify(from_json(json.dumps(stored)), public_pem), SignatureState.Valid)
        renamed = copy.deepcopy(stored)
        renamed["proofs"][0]["lean_check"] = "Accepted"
        del renamed["proofs"][0]["state"]
        self.assertEqual(verify(from_json(json.dumps(renamed)), public_pem), SignatureState.Invalid)


class RecordsThatCannotBeRead(unittest.TestCase):
    def test_a_record_with_both_keys_neither_key_or_a_value_of_the_other_keys_set_cannot_be_read(self):
        stored = old_certificate("Accepted")
        cases = {
            "both keys": lambda record: record.update(lean_check="Accepted"),
            "neither key": lambda record: record.pop("state"),
            "state Accepted": lambda record: record.update(state="Accepted"),
            "lean_check Proved": lambda record: (record.pop("state"), record.update(lean_check="Proved")),
            "lean_check not a text": lambda record: (record.pop("state"), record.update(lean_check=["Accepted"])),
            "state not a text": lambda record: record.update(state={"Proved": 1}),
        }
        for name, edit in cases.items():
            with self.subTest(name=name):
                edited = copy.deepcopy(stored)
                edit(edited["proofs"][0])
                with self.assertRaises(ValueError):
                    from_json(json.dumps(edited))


if __name__ == "__main__":
    unittest.main()
