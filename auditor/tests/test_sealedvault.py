"""The encrypted vault on a made-up suite in a temporary folder: sealed with the public key alone, opened only with the
private key, and an edit that shows without any key. Nothing here is a result.
"""

import base64
import binascii
import hashlib
import re
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import certificate, sealedvault
from blamingo_auditor.canary import new_canary
from blamingo_auditor.questions import Decision
from blamingo_auditor.sealedvault import ChainState, OpenFailure, SealState, TakeFailure
from blamingo_auditor.vault import HeadState, SealedSuite, Specification

TICKET = (
    "Add transfer(amount) to bank.py, which returns the amount moved.\n"
    "A negative amount is refused with ValueError.\n"
    "The balance stays as it is."
)
ANSWER = "A transfer of zero moves nothing and returns 0."
SOURCE = '''\
import pytest


def test_transfer_returns_the_amount_moved():
    """A transfer returns the amount moved.

    Checks the answer on: R1
    """
    import bank

    assert bank.transfer(5) == 5


def test_a_negative_amount_is_refused():
    """A negative amount raises ValueError.

    Checks the answer on: R2
    """
    import bank

    with pytest.raises(ValueError):
        bank.transfer(-1)
'''
WAITING = "The record of a ticket that waits for answers: " + TICKET
BASE64_RUN = re.compile(rb"[A-Za-z0-9+/=_-]{16,}")


def a_suite(source: str = SOURCE, ticket_id: str = "T-1") -> SealedSuite:
    return SealedSuite(
        ticket_id=ticket_id,
        files={"tests/test_bank.py": source},
        canary=new_canary(hashlib.sha256(source.encode()).digest()),
        specification=Specification(ticket=TICKET, answers=(Decision("zero amount", ANSWER),), answered_by="made-up-person"),
    )


def decoded_runs(content: bytes) -> list[bytes]:
    """Every run of base64 in the content, read back, so a plain text written in base64 is found as well."""
    decoded = []
    for run in BASE64_RUN.findall(content):
        try:
            decoded.append(base64.b64decode(run, altchars=b"-_" if b"-" in run or b"_" in run else None))
        except binascii.Error:
            continue
    return decoded


def every_file(folder: Path) -> list[Path]:
    return sorted(path for path in folder.rglob("*") if path.is_file())


def file_of_hash(folder: Path, sha256: str) -> Path:
    found = [path for path in every_file(folder) if hashlib.sha256(path.read_bytes()).hexdigest() == sha256]
    if len(found) != 1:
        raise AssertionError(f"{len(found)} files of the vault have the hash {sha256}")
    return found[0]


class SealedVaultTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name) / "vault"
        self.private, self.public = sealedvault.new_keys()

    def test_a_suite_sealed_with_the_public_key_alone_opens_with_the_private_key_as_it_was_sealed_and_once(self):
        suite = a_suite()
        first = sealedvault.seal(self.folder, suite, self.public, "2026-11-24T10:00:00Z")
        self.assertEqual(first.state, SealState.Sealed)
        self.assertEqual((first.entry.index, first.entry.ticket_id, first.entry.sealed_at),
                         (0, "T-1", "2026-11-24T10:00:00Z"))
        self.assertEqual(first.entry.previous_sha256, "0" * 64)

        self.assertEqual(sealedvault.open(self.folder, first.entry.suite_sha256, self.private), suite)

        again = sealedvault.seal(self.folder, suite, self.public, "2026-11-24T11:00:00Z")
        self.assertEqual((again.state, again.entry), (SealState.AlreadySealed, first.entry))
        other = a_suite(SOURCE.replace("== 5", "== 5 "))
        second = sealedvault.seal(self.folder, other, self.public, "2026-11-24T12:00:00Z")
        self.assertEqual((second.state, second.entry.index), (SealState.Sealed, 1))
        self.assertEqual(second.entry.previous_sha256, first.entry.entry_sha256)
        self.assertNotEqual(second.entry.suite_sha256, first.entry.suite_sha256)
        self.assertEqual(sealedvault.check(self.folder), sealedvault.ChainCheck(ChainState.Intact, 2))
        self.assertEqual(sealedvault.open(self.folder, second.entry.suite_sha256, self.private), other)

    def test_no_file_of_the_vault_holds_a_line_of_a_test_the_canary_the_ticket_or_an_answer(self):
        suite = a_suite()
        sealedvault.seal(self.folder, suite, self.public, "2026-11-24T10:00:00Z")
        sealedvault.put(self.folder, "T-1", WAITING.encode(), self.public)
        signing_key, _ = certificate.generate_keys()
        sealedvault.sign_head(self.folder, signing_key, "2026-11-24T10:01:00Z")

        secrets = [line.strip() for line in SOURCE.splitlines() if len(line.strip()) >= 8]
        secrets += [suite.canary, ANSWER, *TICKET.splitlines()]
        names = ["test_transfer_returns_the_amount_moved", "test_a_negative_amount_is_refused", suite.canary]
        files = every_file(self.folder)
        self.assertGreaterEqual(len(files), 3)
        for path in files:
            content = path.read_bytes()
            for secret in secrets:
                for haystack in (content, *decoded_runs(content)):
                    self.assertNotIn(secret.encode(), haystack, f"{path.name} holds {secret!r}")
            for name in names:
                self.assertNotIn(name, str(path.relative_to(self.folder)))

    def test_one_byte_changed_in_the_encrypted_file_is_found_without_a_key_and_refused_by_open(self):
        sealed = sealedvault.seal(self.folder, a_suite(), self.public, "2026-11-24T10:00:00Z").entry
        encrypted = file_of_hash(self.folder, sealed.sealed_sha256)
        content = bytearray(encrypted.read_bytes())
        content[len(content) // 2] ^= 0x01
        encrypted.write_bytes(bytes(content))

        self.assertEqual(sealedvault.check(self.folder), sealedvault.ChainCheck(ChainState.FileAltered, 0))
        with self.assertRaises(sealedvault.OpenRefused) as caught:
            sealedvault.open(self.folder, sealed.suite_sha256, self.private)
        self.assertEqual(caught.exception.failure, OpenFailure.FileAltered)

        encrypted.unlink()
        self.assertEqual(sealedvault.check(self.folder), sealedvault.ChainCheck(ChainState.FileMissing, 0))
        with self.assertRaises(sealedvault.OpenRefused) as caught:
            sealedvault.open(self.folder, sealed.suite_sha256, self.private)
        self.assertEqual(caught.exception.failure, OpenFailure.FileMissing)

    def test_open_refuses_another_private_key_and_a_suite_not_in_the_log_and_no_error_holds_a_key(self):
        sealed = sealedvault.seal(self.folder, a_suite(), self.public, "2026-11-24T10:00:00Z").entry
        another_private, _ = sealedvault.new_keys()
        refusals = {
            "another private key": (sealed.suite_sha256, another_private, OpenFailure.WrongKeyOrDamaged),
            "a suite never sealed": (hashlib.sha256(b"never sealed").hexdigest(), self.private, OpenFailure.NotInTheLog),
            "a name that is not a hash": ("../log", self.private, OpenFailure.NotInTheLog),
        }
        for name, (suite_sha256, key, failure) in refusals.items():
            with self.subTest(name):
                with self.assertRaises(sealedvault.OpenRefused) as caught:
                    sealedvault.open(self.folder, suite_sha256, key)
                self.assertEqual(caught.exception.failure, failure)
                for text in (str(caught.exception), repr(caught.exception)):
                    for secret in (key, self.private, SOURCE.splitlines()[3]):
                        self.assertNotIn(secret, text)

        with self.assertRaises(sealedvault.KeyUnusable) as caught:
            sealedvault.open(self.folder, sealed.suite_sha256, self.public)
        self.assertNotIn(self.public, str(caught.exception))
        with self.assertRaises(sealedvault.KeyUnusable) as caught:
            sealedvault.seal(self.folder, a_suite(ticket_id="T-2"), self.private, "2026-11-24T10:00:00Z")
        self.assertNotIn(self.private, str(caught.exception))
        self.assertEqual(sealedvault.check(self.folder), sealedvault.ChainCheck(ChainState.Intact, 1))

        # The encrypted file is still there and unaltered, but no log names it any more.
        (self.folder / "log.jsonl").write_bytes(b"")
        with self.assertRaises(sealedvault.OpenRefused) as caught:
            sealedvault.open(self.folder, sealed.suite_sha256, self.private)
        self.assertEqual(caught.exception.failure, OpenFailure.NotInTheLog)

    def test_the_signed_head_shows_a_log_grown_and_a_log_rewritten(self):
        signing_key, signing_public = certificate.generate_keys()
        _, another_public = certificate.generate_keys()
        self.assertEqual(sealedvault.check_head(self.folder, signing_public), HeadState.Missing)
        sealedvault.seal(self.folder, a_suite(), self.public, "2026-11-24T10:00:00Z")
        head = sealedvault.sign_head(self.folder, signing_key, "2026-11-24T10:01:00Z")
        self.assertEqual(head.entries, 1)
        self.assertEqual(sealedvault.check_head(self.folder, signing_public), HeadState.Current)
        self.assertEqual(sealedvault.check_head(self.folder, another_public), HeadState.Altered)

        sealedvault.seal(self.folder, a_suite(ticket_id="T-2"), self.public, "2026-11-24T10:02:00Z")
        self.assertEqual(sealedvault.check_head(self.folder, signing_public), HeadState.Behind)
        sealedvault.sign_head(self.folder, signing_key, "2026-11-24T10:03:00Z")
        log = self.folder / "log.jsonl"
        log.write_bytes(log.read_bytes().splitlines(keepends=True)[0])
        self.assertEqual(sealedvault.check_head(self.folder, signing_public), HeadState.LogRewritten)

    def test_a_private_record_is_taken_back_only_with_the_private_key_and_only_under_a_name(self):
        sealedvault.put(self.folder, "T-1", b"first", self.public)
        sealedvault.put(self.folder, "T-1", WAITING.encode(), self.public)
        self.assertEqual(sealedvault.take(self.folder, "T-1", self.private), WAITING.encode())
        self.assertEqual(sealedvault.check(self.folder), sealedvault.ChainCheck(ChainState.Intact, 0))

        another_private, _ = sealedvault.new_keys()
        for name, (record, key, failure) in {
            "another private key": ("T-1", another_private, TakeFailure.WrongKeyOrDamaged),
            "a record never put": ("T-2", self.private, TakeFailure.NoRecord),
        }.items():
            with self.subTest(name):
                with self.assertRaises(sealedvault.TakeRefused) as caught:
                    sealedvault.take(self.folder, record, key)
                self.assertEqual(caught.exception.failure, failure)
                self.assertNotIn(key, str(caught.exception))

        for name in ("../T-1", "records/T-1", "", ".hidden", "/tmp/T-1"):
            with self.subTest(name):
                with self.assertRaises(sealedvault.NameRefused):
                    sealedvault.put(self.folder, name, b"x", self.public)
                with self.assertRaises(sealedvault.NameRefused):
                    sealedvault.take(self.folder, name, self.private)
        self.assertEqual(sorted(path.name for path in self.folder.parent.iterdir()), ["vault"])


if __name__ == "__main__":
    unittest.main()
