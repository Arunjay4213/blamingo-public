"""Probes of the encrypted vault by a reviewer who did not write it: attempts to read or change it without the private
key, or to make open give what was not sealed. Made-up suites only; nothing here is a result.
"""

import base64
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from blamingo_auditor import certificate, sealedvault
from blamingo_auditor.canary import new_canary
from blamingo_auditor.questions import Decision
from blamingo_auditor.sealedvault import ChainState, OpenFailure, SealState, TakeFailure
from blamingo_auditor.vault import HeadState, SealedSuite, Specification, canonical_json, specified_suite_bytes

TICKET = "Rename the field colour to color in paint.py.\nKeep reading colour for one release, with a warning: déjà vu."
ANSWER = "Reading colour logs DeprecationWarning once per process."
CHECKER = '''\
import warnings


def test_the_old_field_still_reads_with_one_warning():
    import paint

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert paint.Brush(colour="red").color == "red"
    assert len(caught) == 1
'''
HELPER = "SHADES = ['red', 'blue', 'ochre-yellow']\nexpected_warning_text = 'colour is deprecated'\n"


def a_suite(checker: str = CHECKER, ticket_id: str = "PAINT-7") -> SealedSuite:
    return SealedSuite(
        ticket_id=ticket_id,
        files={"tests/test_paint.py": checker, "tests/shades.py": HELPER},
        canary=new_canary(hashlib.sha256(checker.encode()).digest()),
        specification=Specification(
            ticket=TICKET, answers=(Decision("old field", ANSWER), Decision("ünïcode topic", "Choice ü")),
            answered_by="probe-person",
        ),
    )


def log_entries(folder: Path) -> list[dict]:
    return [json.loads(line) for line in (folder / "log.jsonl").read_bytes().splitlines() if line]


def write_log(folder: Path, entries: list[dict]) -> None:
    (folder / "log.jsonl").write_bytes(b"".join(canonical_json(entry) + b"\n" for entry in entries))


def rechained(entries: list[dict]) -> list[dict]:
    """The entries with index, previous_sha256 and entry_sha256 recomputed, as anyone without a key can do."""
    out, previous = [], "0" * 64
    for position, entry in enumerate(entries):
        fields = {key: value for key, value in entry.items() if key != "entry_sha256"}
        fields.update(index=position, previous_sha256=previous)
        previous = hashlib.sha256(canonical_json(fields)).hexdigest()
        out.append({**fields, "entry_sha256": previous})
    return out


class SealedVaultProbe(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.folder = self.root / "vault"
        self.private, self.public = sealedvault.new_keys()

    def refused(self, suite_sha256: str, key: str) -> OpenFailure:
        with self.assertRaises(sealedvault.OpenRefused) as caught:
            sealedvault.open(self.folder, suite_sha256, key)
        return caught.exception.failure

    def test_the_encrypted_file_is_the_documented_form_and_decrypts_by_that_form_alone(self):
        suite = a_suite()
        entry = sealedvault.seal(self.folder, suite, self.public, "t0").entry
        stored = json.loads((self.folder / "sealed" / f"{entry.suite_sha256}.json").read_bytes())
        self.assertEqual(stored["form"], sealedvault.FORM)
        private = serialization.load_pem_private_key(self.private.encode(), password=None)
        ephemeral_raw = base64.b64decode(stored["ephemeral_public_key"])
        recipient_raw = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        shared = private.exchange(X25519PublicKey.from_public_bytes(ephemeral_raw))
        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                   info=sealedvault.FORM.encode() + ephemeral_raw + recipient_raw).derive(shared)
        plain = ChaCha20Poly1305(key).decrypt(base64.b64decode(stored["nonce"]),
                                              base64.b64decode(stored["ciphertext"]), None)
        self.assertEqual(plain, specified_suite_bytes(suite))
        self.assertEqual(hashlib.sha256(plain).hexdigest(), entry.suite_sha256)
        self.assertEqual(hashlib.sha256((self.folder / "sealed" / f"{entry.suite_sha256}.json").read_bytes())
                         .hexdigest(), entry.sealed_sha256)

    def test_no_file_holds_a_secret_in_plain_base64_or_hex_and_no_name_says_anything(self):
        suite = a_suite()
        one_char_off = a_suite(CHECKER.replace('"red"', '"rad"', 1))
        self.assertEqual(sealedvault.seal(self.folder, suite, self.public, "t0").state, SealState.Sealed)
        self.assertEqual(sealedvault.seal(self.folder, one_char_off, self.public, "t1").state, SealState.Sealed)
        self.assertEqual(sealedvault.seal(self.folder, suite, self.public, "t2").state, SealState.AlreadySealed)
        sealedvault.put(self.folder, "task-9", (TICKET + ANSWER).encode(), self.public)
        sealedvault.sign_head(self.folder, certificate.generate_keys()[0], "t3")
        secrets = [line.strip() for text in (CHECKER, HELPER) for line in text.splitlines() if len(line.strip()) >= 10]
        secrets += [suite.canary, one_char_off.canary, ANSWER, "Choice ü", "probe-person", *TICKET.splitlines()]
        files = sorted(path for path in self.folder.rglob("*") if path.is_file())
        self.assertEqual(len(files), 5)
        for path in files:
            content = path.read_bytes()
            texts = [content, content.lower()]
            for run in content.split(b'"'):
                try:
                    texts.append(base64.b64decode(run, validate=True))
                except ValueError:
                    pass
            for secret in secrets:
                for form in (secret.encode(), secret.encode().hex().encode()):
                    for text in texts:
                        self.assertNotIn(form, text, f"{path} holds {secret!r}")
            name = str(path.relative_to(self.folder))
            for word in ("paint", "colour", "shades", "test_", suite.canary, one_char_off.canary):
                self.assertNotIn(word, name)
        self.assertEqual(len(log_entries(self.folder)), 2)

    def test_truncated_swapped_and_forged_files_are_refused_and_found_without_a_key(self):
        first = sealedvault.seal(self.folder, a_suite(), self.public, "t0").entry
        second = sealedvault.seal(self.folder, a_suite(ticket_id="PAINT-8"), self.public, "t1").entry
        path_one = self.folder / "sealed" / f"{first.suite_sha256}.json"
        path_two = self.folder / "sealed" / f"{second.suite_sha256}.json"
        one, two = path_one.read_bytes(), path_two.read_bytes()

        path_one.write_bytes(one[:-1])
        self.assertEqual(sealedvault.check(self.folder), sealedvault.ChainCheck(ChainState.FileAltered, 0))
        self.assertEqual(self.refused(first.suite_sha256, self.private), OpenFailure.FileAltered)

        path_one.write_bytes(two)
        path_two.write_bytes(one)
        self.assertEqual(sealedvault.check(self.folder).state, ChainState.FileAltered)
        self.assertEqual(self.refused(first.suite_sha256, self.private), OpenFailure.FileAltered)
        self.assertEqual(self.refused(second.suite_sha256, self.private), OpenFailure.FileAltered)

        # A forger with the public key alone re-encrypts other plain bytes and fixes the log to name the new file.
        path_two.write_bytes(two)
        forged = sealedvault.encrypt(specified_suite_bytes(a_suite(CHECKER + "\n# weaker\n")),
                                     serialization.load_pem_public_key(self.public.encode()))
        path_one.write_bytes(forged)
        entries = log_entries(self.folder)
        entries[0]["sealed_sha256"] = hashlib.sha256(forged).hexdigest()
        write_log(self.folder, rechained(entries))
        self.assertEqual(sealedvault.check(self.folder), sealedvault.ChainCheck(ChainState.Intact, 2))
        self.assertEqual(self.refused(first.suite_sha256, self.private), OpenFailure.PlainBytesDiffer)

        # Damaged bytes that the log was fixed to name: unaltered as the log sees it, and not decryptable.
        path_one.write_bytes(b'{"form":"something else"}')
        entries = log_entries(self.folder)
        entries[0]["sealed_sha256"] = hashlib.sha256(b'{"form":"something else"}').hexdigest()
        write_log(self.folder, rechained(entries))
        self.assertEqual(self.refused(first.suite_sha256, self.private), OpenFailure.WrongKeyOrDamaged)

    def test_an_entry_and_file_copied_from_another_vault_do_not_open_with_this_key(self):
        other_folder = self.root / "other"
        other_private, other_public = sealedvault.new_keys()
        foreign = sealedvault.seal(other_folder, a_suite(ticket_id="FOREIGN"), other_public, "t0").entry
        sealedvault.seal(self.folder, a_suite(), self.public, "t0")
        shutil.copy(other_folder / "sealed" / f"{foreign.suite_sha256}.json", self.folder / "sealed")

        with (self.folder / "log.jsonl").open("ab") as log:
            log.write((other_folder / "log.jsonl").read_bytes())
        self.assertEqual(sealedvault.check(self.folder), sealedvault.ChainCheck(ChainState.EntryMissing, 1))
        self.assertEqual(self.refused(foreign.suite_sha256, self.private), OpenFailure.NotInTheLog)

        write_log(self.folder, rechained(log_entries(self.folder)))
        self.assertEqual(sealedvault.check(self.folder), sealedvault.ChainCheck(ChainState.Intact, 2))
        self.assertEqual(self.refused(foreign.suite_sha256, self.private), OpenFailure.WrongKeyOrDamaged)
        self.assertEqual(sealedvault.open(other_folder, foreign.suite_sha256, other_private).ticket_id, "FOREIGN")

    def test_a_last_entry_removed_under_an_old_head_is_rewritten_and_a_seal_after_a_break_adds_nothing(self):
        signing_key, signing_public = certificate.generate_keys()
        sealedvault.seal(self.folder, a_suite(), self.public, "t0")
        removed = sealedvault.seal(self.folder, a_suite(ticket_id="PAINT-8"), self.public, "t1").entry
        sealedvault.sign_head(self.folder, signing_key, "t2")
        log = self.folder / "log.jsonl"
        log.write_bytes(log.read_bytes().splitlines(keepends=True)[0])
        self.assertEqual(sealedvault.check_head(self.folder, signing_public), HeadState.LogRewritten)
        self.assertEqual(self.refused(removed.suite_sha256, self.private), OpenFailure.NotInTheLog)

        entries = log_entries(self.folder)
        entries[0]["ticket_id"] = "EDITED"
        write_log(self.folder, entries)
        self.assertEqual(sealedvault.check(self.folder), sealedvault.ChainCheck(ChainState.EntryAltered, 0))
        before = log.read_bytes()
        with self.assertRaises(Exception):
            sealedvault.seal(self.folder, a_suite(ticket_id="PAINT-9"), self.public, "t3")
        self.assertEqual(log.read_bytes(), before)

    def test_keys_that_are_not_keys_raise_key_unusable_with_no_key_in_the_text_or_the_chain(self):
        signing_key, signing_public = certificate.generate_keys()
        secret_like = "-----BEGIN PRIVATE KEY-----\nTOPSECRETMATERIALxyz==\n-----END PRIVATE KEY-----\n"
        sealed = sealedvault.seal(self.folder, a_suite(), self.public, "t0").entry
        calls = {
            "open with a garbled key": lambda: sealedvault.open(self.folder, sealed.suite_sha256, secret_like),
            "open with an Ed25519 key": lambda: sealedvault.open(self.folder, sealed.suite_sha256, signing_key),
            "open with bytes": lambda: sealedvault.open(self.folder, sealed.suite_sha256, self.private.encode()),
            "seal with an Ed25519 public key": lambda: sealedvault.seal(self.folder, a_suite("x"), signing_public, "t"),
            "seal with text outside ASCII": lambda: sealedvault.seal(self.folder, a_suite("x"), "clé " + secret_like, "t"),
            "put with the private key": lambda: sealedvault.put(self.folder, "r", b"x", self.private),
            "take with the public key": lambda: sealedvault.take(self.folder, "r", self.public),
            "sign_head with an X25519 key": lambda: sealedvault.sign_head(self.folder, self.private, "t"),
            "check_head with a signing key": lambda: sealedvault.check_head(self.folder, signing_key),
            "public_key_of a public key": lambda: sealedvault.public_key_of(self.public),
        }
        for name, call in calls.items():
            with self.subTest(name):
                with self.assertRaises(sealedvault.KeyUnusable) as caught:
                    call()
                error, chain = caught.exception, []
                while error is not None:
                    chain.append(error)
                    error = error.__cause__ or error.__context__
                for link in chain:
                    for secret in ("TOPSECRETMATERIAL", self.private.splitlines()[1], signing_key.splitlines()[1],
                                   self.public.splitlines()[1], signing_public.splitlines()[1]):
                        self.assertNotIn(secret, str(link) + repr(link))
        self.assertEqual(sealedvault.check(self.folder), sealedvault.ChainCheck(ChainState.Intact, 1))
        self.assertEqual(sealedvault.public_key_of(self.private), self.public)

    def test_a_record_name_that_could_leave_the_folder_is_refused_and_a_damaged_record_is_named(self):
        sealedvault.put(self.folder, "T.1_a-b", b"kept", self.public)
        for name in ("..", ".", "a/b", "a\\b", "T-1\n", "T-1/", "\x00T", "x" * 129, "~", "T 1", None, 7):
            with self.subTest(repr(name)):
                with self.assertRaises(sealedvault.NameRefused):
                    sealedvault.put(self.folder, name, b"x", self.public)
                with self.assertRaises(sealedvault.NameRefused):
                    sealedvault.take(self.folder, name, self.private)
        self.assertEqual(sorted(p.name for p in self.root.rglob("*") if p.is_file()), ["T.1_a-b.json"])

        record = self.folder / "records" / "T.1_a-b.json"
        record.write_bytes(record.read_bytes()[:-2])
        with self.assertRaises(sealedvault.TakeRefused) as caught:
            sealedvault.take(self.folder, "T.1_a-b", self.private)
        self.assertEqual(caught.exception.failure, TakeFailure.WrongKeyOrDamaged)
        self.assertNotIn(self.private.splitlines()[1], str(caught.exception))

    def test_open_with_a_hash_of_another_form_is_not_in_the_log_and_never_reads_outside(self):
        sealed = sealedvault.seal(self.folder, a_suite(), self.public, "t0").entry
        for suite_sha256 in (sealed.suite_sha256.upper(), sealed.suite_sha256 + "\n", sealed.sealed_sha256,
                             sealed.entry_sha256, "", None):
            with self.subTest(repr(suite_sha256)):
                self.assertEqual(self.refused(suite_sha256, self.private), OpenFailure.NotInTheLog)


if __name__ == "__main__":
    unittest.main()
