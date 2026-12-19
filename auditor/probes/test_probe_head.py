"""Probes of the vault's signed head, on inputs the frozen tests do not use. Nothing here is a result."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.certificate import generate_keys
from blamingo_auditor.vault import HeadState, SealedSuite, Vault, canonical_json, sha256_hex


def suite(number: int) -> SealedSuite:
    return SealedSuite(
        ticket_id=f"Ä-{number}",
        files={"checks/test_ledger.py": f"def test_ledger():\n    assert {number} * 2 == {number * 2}\n"},
        canary=f"probe-canary-{number:040d}",
    )


class SignedHeadProbe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.vault = Vault(self.root / "vault")
        self.private_pem, self.public_pem = generate_keys()
        for number in (11, 12):
            self.vault.seal(suite(number), f"2027-01-0{number - 10}T08:00:00Z")
        self.vault.sign_head(self.private_pem, "2027-01-03T08:00:00Z")
        self.head_file = self.vault.path / "head.json"
        self.stored = json.loads(self.head_file.read_text(encoding="utf-8"))

    def test_a_head_whose_signature_is_not_base64_text_is_altered(self):
        for name, signature in (("non-ASCII", "ünsigned"), ("too short", "AAAA"), ("empty", "")):
            with self.subTest(signature=name):
                self.head_file.write_text(json.dumps({**self.stored, "signature": signature}), encoding="utf-8")
                self.assertEqual(self.vault.check_head(self.public_pem), HeadState.Altered)

    def test_a_head_file_that_cannot_be_read_as_text_or_a_file_is_altered(self):
        self.head_file.write_bytes(b"\xff\xfe\x00{")
        self.assertEqual(self.vault.check_head(self.public_pem), HeadState.Altered)

        self.head_file.unlink()
        self.head_file.mkdir()
        self.assertEqual(self.vault.check_head(self.public_pem), HeadState.Altered)

    def test_a_head_with_a_field_of_the_wrong_type_or_an_extra_key_is_altered(self):
        for name, head in (
            ("entries as text", {**self.stored, "entries": "2"}),
            ("entries as true", {**self.stored, "entries": True}),
            ("an extra key", {**self.stored, "note": "x"}),
            ("signature missing", {k: v for k, v in self.stored.items() if k != "signature"}),
        ):
            with self.subTest(head=name):
                self.head_file.write_text(json.dumps(head), encoding="utf-8")
                self.assertEqual(self.vault.check_head(self.public_pem), HeadState.Altered)

    def test_a_longer_new_log_that_does_not_hold_the_heads_entry_is_rewritten_not_behind(self):
        other = Vault(self.root / "other")
        for number in (21, 22, 23):
            other.seal(suite(number), f"2027-02-0{number - 20}T08:00:00Z")
        shutil.copy(other.log, self.vault.log)
        shutil.copytree(other.blobs, self.vault.blobs, dirs_exist_ok=True)
        self.assertEqual(self.vault.check_head(self.public_pem), HeadState.LogRewritten)

    def test_a_log_grown_by_an_entry_that_does_not_chain_from_the_head_is_not_behind(self):
        fields = {
            "index": 2,
            "suite_sha256": sha256_hex(b"elsewhere"),
            "previous_sha256": "f" * 64,
            "ticket_id": "Ä-99",
            "sealed_at": "2027-01-04T08:00:00Z",
        }
        entry = {**fields, "entry_sha256": sha256_hex(canonical_json(fields))}
        with self.vault.log.open("ab") as log:
            log.write(canonical_json(entry) + b"\n")
        self.assertNotIn(self.vault.check_head(self.public_pem), (HeadState.Behind, HeadState.Current))

    def test_a_head_signed_on_one_vault_and_copied_to_a_vault_with_another_log_is_rewritten(self):
        other = Vault(self.root / "other")
        for number in (31, 32):
            other.seal(suite(number), f"2027-03-0{number - 30}T08:00:00Z")
        other.path.joinpath("head.json").write_bytes(self.head_file.read_bytes())
        self.assertEqual(other.check_head(self.public_pem), HeadState.LogRewritten)
        self.assertEqual(self.vault.check_head(self.public_pem), HeadState.Current)


if __name__ == "__main__":
    unittest.main()
