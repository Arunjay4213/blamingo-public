"""The seal on made-up suites in a temporary folder. Nothing here is a result."""

import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.vault import GENESIS_SHA256, ChainCheck, ChainState, SealBroken, SealedSuite, Vault


def made_up_suite(number: int) -> SealedSuite:
    return SealedSuite(
        ticket_id=f"T-{number}",
        files={"auditor_tests/test_sum.py": f'def test_sum():\n    """A sum is kept."""\n    assert {number} == {number}\n'},
        canary="blamingo-canary-" + f"{number:032x}",
    )


class VaultTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "vault"
        self.vault = Vault(self.path)
        self.records = [self.vault.seal(made_up_suite(n), f"2026-11-21T10:0{n}:00Z") for n in range(3)]

    def log_lines(self) -> list[str]:
        return (self.path / "log.jsonl").read_text(encoding="utf-8").splitlines()

    def write_log(self, lines: list[str]) -> None:
        (self.path / "log.jsonl").write_text("".join(line + "\n" for line in lines), encoding="utf-8")

    def test_a_sealed_suite_opens_unchanged_under_a_hash_of_its_content_and_the_log_is_a_chain(self):
        hashes = [record.suite_sha256 for record in self.records]
        self.assertEqual(len(set(hashes)), 3)
        for number, record in enumerate(self.records):
            self.assertEqual(self.vault.open(record.suite_sha256), made_up_suite(number))
            self.assertEqual(record.index, number)
            self.assertEqual(record.ticket_id, f"T-{number}")
            self.assertEqual(record.sealed_at, f"2026-11-21T10:0{number}:00Z")
        self.assertEqual(self.records[0].previous_sha256, GENESIS_SHA256)
        self.assertEqual(self.records[1].previous_sha256, self.records[0].entry_sha256)
        self.assertEqual(self.records[2].previous_sha256, self.records[1].entry_sha256)
        self.assertEqual(self.vault.check(), ChainCheck(ChainState.Intact, 3))

        reopened = Vault(self.path)
        self.assertEqual(reopened.open(hashes[1]), made_up_suite(1))
        again = reopened.seal(made_up_suite(1), "2026-11-21T11:00:00Z")
        self.assertEqual((again.index, again.suite_sha256), (3, hashes[1]))
        self.assertEqual(again.previous_sha256, self.records[2].entry_sha256)
        self.assertEqual(reopened.check(), ChainCheck(ChainState.Intact, 4))

    def test_an_edited_log_entry_is_found_at_its_index(self):
        lines = self.log_lines()
        entry = json.loads(lines[1])
        entry["sealed_at"] = "2026-11-20T00:00:00Z"
        lines[1] = json.dumps(entry)
        self.write_log(lines)
        self.assertEqual(self.vault.check(), ChainCheck(ChainState.EntryAltered, 1))

    def test_a_removed_log_entry_is_found_where_the_chain_breaks(self):
        lines = self.log_lines()
        self.write_log([lines[0], lines[2]])
        self.assertEqual(self.vault.check(), ChainCheck(ChainState.EntryMissing, 1))

    def test_a_blob_that_was_altered_or_removed_is_refused(self):
        sha256 = self.records[2].suite_sha256
        blob = self.path / "blobs" / f"{sha256}.json"
        sealed_text = blob.read_text(encoding="utf-8")
        self.assertIn("assert 2 == 2", sealed_text)
        blob.write_text(sealed_text.replace("assert 2 == 2", "assert 2 == 3"), encoding="utf-8")
        self.assertEqual(self.vault.check(), ChainCheck(ChainState.BlobAltered, 2))
        with self.assertRaises(SealBroken) as altered:
            self.vault.open(sha256)
        self.assertEqual(altered.exception.state, ChainState.BlobAltered)

        blob.unlink()
        self.assertEqual(self.vault.check(), ChainCheck(ChainState.BlobMissing, 2))
        with self.assertRaises(SealBroken) as missing:
            self.vault.open(sha256)
        self.assertEqual(missing.exception.state, ChainState.BlobMissing)
        self.assertEqual(self.vault.open(self.records[0].suite_sha256), made_up_suite(0))


if __name__ == "__main__":
    unittest.main()
