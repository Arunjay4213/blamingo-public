"""The vault's signed head, on made-up suites in a temporary folder with keys made in the test. Nothing here is a result."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.certificate import generate_keys
from blamingo_auditor.vault import GENESIS_SHA256, ChainState, HeadState, SealedSuite, Vault


def suite(number: int) -> SealedSuite:
    return SealedSuite(
        ticket_id=f"T-{number}",
        files={"auditor_tests/test_transfer.py": f"def test_transfer():\n    assert {number} == {number}\n"},
        canary=f"blamingo-canary-{number:032d}",
    )


class SignedHeadTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.vault = Vault(self.root / "vault")
        self.private_pem, self.public_pem = generate_keys()

    def test_a_head_is_current_until_the_log_grows_and_then_behind(self):
        self.assertEqual(self.vault.check_head(self.public_pem), HeadState.Missing)

        empty = self.vault.sign_head(self.private_pem, "2026-11-21T09:00:00Z")
        self.assertEqual((empty.entries, empty.last_entry_sha256), (0, GENESIS_SHA256))
        self.assertEqual(self.vault.check_head(self.public_pem), HeadState.Current)

        self.vault.seal(suite(1), "2026-11-21T10:00:00Z")
        self.assertEqual(self.vault.check_head(self.public_pem), HeadState.Behind)
        second = self.vault.seal(suite(2), "2026-11-21T10:01:00Z")
        head = self.vault.sign_head(self.private_pem, "2026-11-21T10:02:00Z")
        self.assertEqual((head.entries, head.last_entry_sha256, head.signed_at), (2, second.entry_sha256, "2026-11-21T10:02:00Z"))
        stored = json.loads((self.vault.path / "head.json").read_text(encoding="utf-8"))
        self.assertEqual(
            stored,
            {"entries": 2, "last_entry_sha256": second.entry_sha256, "signed_at": "2026-11-21T10:02:00Z", "signature": head.signature},
        )
        self.assertEqual(self.vault.check_head(self.public_pem), HeadState.Current)

        self.vault.seal(suite(3), "2026-11-21T10:03:00Z")
        self.vault.seal(suite(4), "2026-11-21T10:04:00Z")
        self.assertEqual(self.vault.check_head(self.public_pem), HeadState.Behind)

    def test_a_head_that_was_edited_or_signed_by_another_key_is_altered(self):
        self.vault.seal(suite(1), "2026-11-21T10:00:00Z")
        self.vault.sign_head(self.private_pem, "2026-11-21T10:01:00Z")
        head_file = self.vault.path / "head.json"
        signed = head_file.read_text(encoding="utf-8")

        _, another_public_pem = generate_keys()
        self.assertEqual(self.vault.check_head(another_public_pem), HeadState.Altered)

        edited = json.loads(signed)
        edited["signed_at"] = "2026-11-22T10:01:00Z"
        for name, text in (("an edited time", json.dumps(edited)), ("not JSON", "{"), ("a list", "[]"), ("empty", "")):
            with self.subTest(head=name):
                head_file.write_text(text, encoding="utf-8")
                self.assertEqual(self.vault.check_head(self.public_pem), HeadState.Altered)

        head_file.write_text(signed, encoding="utf-8")
        self.assertEqual(self.vault.check_head(self.public_pem), HeadState.Current)

    def test_a_log_whose_last_entries_were_removed_is_intact_but_rewritten(self):
        for number in (1, 2, 3):
            self.vault.seal(suite(number), f"2026-11-21T10:0{number}:00Z")
        self.vault.sign_head(self.private_pem, "2026-11-21T10:05:00Z")
        lines = self.vault.log.read_text(encoding="utf-8").splitlines(keepends=True)

        self.vault.log.write_text("".join(lines[:2]), encoding="utf-8")
        self.assertEqual(self.vault.check().state, ChainState.Intact)
        self.assertEqual(self.vault.check_head(self.public_pem), HeadState.LogRewritten)

        self.vault.log.write_text("", encoding="utf-8")
        self.assertEqual(self.vault.check_head(self.public_pem), HeadState.LogRewritten)

        self.vault.log.write_text("".join(lines[:2]), encoding="utf-8")
        self.vault.seal(suite(4), "2026-11-21T10:06:00Z")
        self.vault.seal(suite(5), "2026-11-21T10:07:00Z")
        self.assertEqual(self.vault.check().state, ChainState.Intact)
        self.assertEqual(self.vault.check_head(self.public_pem), HeadState.LogRewritten)

    def test_a_whole_new_log_of_the_same_length_is_rewritten(self):
        for number in (1, 2):
            self.vault.seal(suite(number), f"2026-11-21T10:0{number}:00Z")
        self.vault.sign_head(self.private_pem, "2026-11-21T10:05:00Z")

        other = Vault(self.root / "other")
        for number in (7, 8):
            other.seal(suite(number), f"2026-11-21T10:0{number}:00Z")
        shutil.copy(other.log, self.vault.log)
        shutil.copytree(other.blobs, self.vault.blobs, dirs_exist_ok=True)

        self.assertEqual(self.vault.check().state, ChainState.Intact)
        self.assertEqual(self.vault.check_head(self.public_pem), HeadState.LogRewritten)


if __name__ == "__main__":
    unittest.main()
