"""Certificates over made-up verdicts, signed with keys made in the test. Nothing here is a result."""

import dataclasses
import json
import unittest

from blamingo_auditor.certificate import (
    Certificate,
    ProofRecord,
    SignatureState,
    from_json,
    generate_keys,
    issue,
    to_json,
    verify,
)
from blamingo_auditor.lean import ProofState
from blamingo_auditor.questions import Decision
from blamingo_auditor.verdict import VerdictState

FIELDS = {
    "suite_sha256": "a" * 64,
    "change_sha256": "b" * 64,
    "ticket_id": "T-1",
    "agent": "made-up-agent",
    "model": "made-up-model",
    "answers": (Decision("overdraft", "refuse"),),
    "verdict": VerdictState.Failed,
    "proofs": (ProofRecord("transfer_conserves", "c" * 64, ProofState.Proved),),
    "issued_at": "2026-11-21T10:00:00Z",
}

OTHER_VALUES = {
    "suite_sha256": "d" * 64,
    "change_sha256": "e" * 64,
    "ticket_id": "T-2",
    "agent": "another-agent",
    "model": "another-model",
    "answers": (Decision("overdraft", "allow"),),
    "verdict": VerdictState.Passed,
    "proofs": (),
    "issued_at": "2026-11-22T10:00:00Z",
}


class CertificateTest(unittest.TestCase):
    def setUp(self):
        self.private_pem, self.public_pem = generate_keys()
        self.certificate = issue(self.private_pem, **FIELDS)

    def test_a_certificate_holds_what_was_stated_and_verifies_with_its_own_key_only(self):
        for field, value in FIELDS.items():
            self.assertEqual(getattr(self.certificate, field), value)
        self.assertEqual(verify(self.certificate, self.public_pem), SignatureState.Valid)
        another_public_pem = generate_keys()[1]
        self.assertEqual(verify(self.certificate, another_public_pem), SignatureState.Invalid)

    def test_a_change_to_any_field_makes_the_certificate_invalid(self):
        signed_fields = {field.name for field in dataclasses.fields(Certificate)} - {"signature"}
        self.assertEqual(set(OTHER_VALUES), signed_fields)
        for field, value in OTHER_VALUES.items():
            with self.subTest(field=field):
                changed = dataclasses.replace(self.certificate, **{field: value})
                self.assertEqual(verify(changed, self.public_pem), SignatureState.Invalid)

    def test_a_certificate_survives_its_file_form_and_an_edit_of_the_file_does_not(self):
        text = to_json(self.certificate)
        self.assertEqual(from_json(text), self.certificate)
        self.assertEqual(verify(from_json(text), self.public_pem), SignatureState.Valid)

        edited = json.loads(text)
        self.assertEqual(edited["verdict"], "Failed")
        edited["verdict"] = "Passed"
        self.assertEqual(verify(from_json(json.dumps(edited)), self.public_pem), SignatureState.Invalid)


if __name__ == "__main__":
    unittest.main()
