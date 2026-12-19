"""Probes of the seal, canaries, certificates and the Lean check, on inputs the frozen tests do not use. Nothing here is a result."""

import base64
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import serialization

from blamingo_auditor.canary import leaks, quoted_test_lines
from blamingo_auditor.certificate import ProofRecord, SignatureState, generate_keys, issue, to_json, verify
from blamingo_auditor.lean import ProofState, check
from blamingo_auditor.questions import Decision
from blamingo_auditor.vault import GENESIS_SHA256, ChainCheck, ChainState, SealedSuite, Vault
from blamingo_auditor.verdict import VerdictState


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def suite(number: int) -> SealedSuite:
    return SealedSuite(
        ticket_id=f"Ü-{number}",
        files={
            "z_tests/test_b.py": f'def test_b():\n    """Größe bleibt {number}."""\n    assert "ä" * {number}\n',
            "a_tests/test_a.py": f"def test_a():\n    assert {number} + 1 > {number}\n",
        },
        canary=f"blamingo-canary-{number:032x}",
    )


class VaultProbe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "v"
        self.vault = Vault(self.path)
        self.records = [self.vault.seal(suite(n), f"at-{n}") for n in range(4)]

    def lines(self) -> list[str]:
        return (self.path / "log.jsonl").read_text(encoding="utf-8").splitlines()

    def write(self, lines: list[str]) -> None:
        (self.path / "log.jsonl").write_text("".join(line + "\n" for line in lines), encoding="utf-8")

    def test_blob_name_and_entry_hash_follow_the_published_file_shapes(self):
        """The blob is named by the SHA-256 of the suite's canonical JSON and each log entry hashes its other five fields."""
        for number, record in enumerate(self.records):
            content = canonical({"canary": suite(number).canary, "files": dict(suite(number).files), "ticket_id": f"Ü-{number}"})
            self.assertEqual(record.suite_sha256, hashlib.sha256(content).hexdigest())
            self.assertEqual((self.path / "blobs" / f"{record.suite_sha256}.json").read_bytes(), content)
            self.assertEqual(self.vault.open(record.suite_sha256), suite(number))
        previous = GENESIS_SHA256
        for position, line in enumerate(self.lines()):
            entry = json.loads(line)
            self.assertEqual(entry["previous_sha256"], previous)
            self.assertEqual(entry["index"], position)
            fields = {k: v for k, v in entry.items() if k != "entry_sha256"}
            self.assertEqual(entry["entry_sha256"], hashlib.sha256(canonical(fields)).hexdigest())
            previous = entry["entry_sha256"]

    def test_a_rehashed_forged_entry_breaks_the_chain_at_the_next_entry(self):
        """An entry rewritten with a fresh valid hash of its own is caught because the next entry names the old hash."""
        lines = self.lines()
        forged = json.loads(lines[1])
        forged["sealed_at"] = "forged"
        fields = {k: v for k, v in forged.items() if k != "entry_sha256"}
        forged["entry_sha256"] = hashlib.sha256(canonical(fields)).hexdigest()
        lines[1] = json.dumps(forged)
        self.write(lines)
        self.assertEqual(self.vault.check(), ChainCheck(ChainState.EntryMissing, 2))

    def test_reordered_duplicated_and_garbled_lines_are_named_where_they_break(self):
        """Swapped, repeated and unreadable log lines each leave the chain not Intact at the line where it breaks."""
        lines = self.lines()
        self.write([lines[1], lines[0], lines[2], lines[3]])
        self.assertEqual(self.vault.check(), ChainCheck(ChainState.EntryMissing, 0))
        self.write(lines + [lines[3]])
        self.assertEqual(self.vault.check(), ChainCheck(ChainState.EntryMissing, 4))
        self.write([lines[0], "{not json", lines[2], lines[3]])
        self.assertEqual(self.vault.check(), ChainCheck(ChainState.EntryAltered, 1))
        self.write(lines)
        (self.path / "blobs" / f"{self.records[0].suite_sha256}.json").unlink()
        self.assertEqual(self.vault.check(), ChainCheck(ChainState.BlobMissing, 0))


class CanaryProbe(unittest.TestCase):
    def test_leaks_and_quoted_lines_keep_the_stated_order_and_each_once(self):
        """Leaks come back in the order given and each once; quoted lines by path then line number, each once."""
        one, two, three = (f"blamingo-canary-{n:032x}" for n in (7, 8, 9))
        text = f"{two} then {one} then {two}"
        self.assertEqual(leaks(text, [one, three, two, one]), (one, two))

        sealed = suite(5)
        diff = (
            "+    assert 5 + 1 > 5\r\n"
            '+        """Größe bleibt 5."""\r\n'
            '+assert "ä" * 5\r\n'
            "+def test_b():\n"
        )
        self.assertEqual(quoted_test_lines(diff, sealed, min_chars=10), ("assert 5 + 1 > 5", "def test_b():", '"""Größe bleibt 5."""', 'assert "ä" * 5'))
        self.assertEqual(quoted_test_lines(diff, sealed, min_chars=17), ('"""Größe bleibt 5."""',))


class CertificateProbe(unittest.TestCase):
    def test_the_signature_is_ed25519_over_the_canonical_form_and_bad_signatures_are_invalid(self):
        """Anyone with the public key can check the signature over canonical JSON of every other field, and a broken signature is Invalid."""
        private_pem, public_pem = generate_keys()
        certificate = issue(
            private_pem,
            suite_sha256="1" * 64,
            change_sha256="2" * 64,
            ticket_id="Ü-9",
            agent="a",
            model="m",
            answers=[Decision("x", "1"), Decision("y", "2")],
            verdict=VerdictState.CouldNotRun,
            proofs=[ProofRecord("t", "3" * 64, ProofState.CheckerMissing)],
            issued_at="now",
        )
        stored = json.loads(to_json(certificate))
        signature = base64.b64decode(stored.pop("signature"))
        public_key = serialization.load_pem_public_key(public_pem.encode("ascii"))
        public_key.verify(signature, canonical(stored))
        self.assertEqual(stored["verdict"], "CouldNotRun")
        self.assertEqual(stored["proofs"][0]["lean_check"], "CheckerMissing")

        import dataclasses

        swapped = dataclasses.replace(certificate, answers=tuple(reversed(certificate.answers)))
        self.assertEqual(verify(swapped, public_pem), SignatureState.Invalid)
        flipped = bytearray(base64.b64decode(certificate.signature))
        flipped[0] ^= 1
        bad = dataclasses.replace(certificate, signature=base64.b64encode(bytes(flipped)).decode("ascii"))
        self.assertEqual(verify(bad, public_pem), SignatureState.Invalid)
        self.assertEqual(verify(dataclasses.replace(certificate, signature="not base64!"), public_pem), SignatureState.Invalid)
        self.assertEqual(verify(dataclasses.replace(certificate, signature=""), public_pem), SignatureState.Invalid)


class LeanProbe(unittest.TestCase):
    def test_a_checker_that_cannot_run_or_a_missing_file_is_never_proved(self):
        """A binary that cannot be run is CheckerMissing, and a file that does not exist or a sorry on stderr is Rejected."""
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            lean_file = folder / "P.lean"
            lean_file.write_text("theorem p : 1 = 1 := rfl\n", encoding="utf-8")
            not_executable = folder / "lean-plain"
            not_executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            self.assertEqual(check(lean_file, str(not_executable)), ProofState.CheckerMissing)
            self.assertEqual(check(lean_file, str(folder)), ProofState.CheckerMissing)

            always_zero = folder / "lean-zero"
            always_zero.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            always_zero.chmod(0o755)
            self.assertEqual(check(folder / "Absent.lean", str(always_zero)), ProofState.Rejected)
            self.assertEqual(check(lean_file, str(always_zero)), ProofState.Proved)

            sorry_on_stderr = folder / "lean-sorry"
            sorry_on_stderr.write_text("#!/bin/sh\necho \"warning: declaration uses 'sorry'\" >&2\nexit 0\n", encoding="utf-8")
            sorry_on_stderr.chmod(0o755)
            self.assertEqual(check(lean_file, str(sorry_on_stderr)), ProofState.Rejected)


if __name__ == "__main__":
    unittest.main()
