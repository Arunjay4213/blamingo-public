"""The vault, encrypted: a sealed suite can be read only with the private key, and an edit shows without any key.

Files of a vault folder:

- `sealed/<suite_sha256>.json`: one sealed suite, encrypted to the vault's public key. `suite_sha256` is the SHA-256 of
  the suite's plain bytes, `vault.specified_suite_bytes` of a suite with a specification.
- `records/<name>.json`: one private record, encrypted the same way, under the name the caller gives. Records are
  outside the log.
- `proofs/<task id>/<attempt>.json`: the private record of the proofs of one attempt of a task, encrypted the same
  way (`put_proofs`, `take_proofs`). Outside the log.
- `log.jsonl`: one JSON object per line, in the order sealed, with the keys `index`, `suite_sha256`, `sealed_sha256`
  (the SHA-256 of the encrypted file's bytes), `previous_sha256`, `entry_sha256`, `ticket_id` and `sealed_at`, chained
  as the log of `vault.py` is: `entry_sha256` is the SHA-256 of `vault.canonical_json` of the object without that key,
  and `previous_sha256` is the `entry_sha256` of the line before, `vault.GENESIS_SHA256` on the first.
- `head.json`: the signed head, of the same form as that of `vault.py`.
- `records/.<name>.lock`: an empty file that `record_locked` holds a lock on, so jobs of one task never interleave.

Each file is written whole beside its place under a name of its own and then renamed, the log too, so a reader never
finds half a file, and two writers never share an unfinished file. `seal` holds a lock on the vault folder itself while
it reads the log and adds its entry, so two seals never chain onto the same entry. The locks are `flock` locks: they
hold between processes that share one vault folder on one machine, and are let go when a process ends.
A file or folder of the vault that the operating system cannot read or write raises VaultUnusable, whose text names
the path and the system's reason and nothing read.

An encrypted file is `vault.canonical_json` of `{"form": FORM, "ephemeral_public_key": ..., "nonce": ...,
"ciphertext": ...}`, the last three in base64: a fresh X25519 key is made for each file, its exchange with the
recipient's public key goes through HKDF-SHA256 (no salt, the info `FORM` as UTF-8 followed by the raw bytes of the
ephemeral and the recipient's public keys) to a 32-byte key, and ChaCha20-Poly1305 seals the plain bytes with a random
12-byte nonce and no associated data.
No file holds, in plain bytes, any part of a test's source, the canary, the ticket or an answer; the names of files
are hashes or the names the caller gives. The log names each suite's ticket id and time of seal in plain text.

Keys are PEM texts. The vault's keys are X25519: the private key PKCS8 without a password, the public key
SubjectPublicKeyInfo. The head is signed with an Ed25519 key as `certificate.generate_keys` gives it. No error's text
holds a key or plain bytes of what is sealed.
"""

import base64
import binascii
import fcntl
import json
import os
import re
import secrets
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from cryptography.exceptions import InvalidTag, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from blamingo_auditor.vault import (
    GENESIS_SHA256,
    OPTIONAL_SUITE_KEYS,
    SHA256_FORM,
    SPECIFIED_SUITE_KEYS,
    HeadState,
    SealedSuite,
    SignedHead,
    Specification,
    agreed_shape_of,
    canonical_json,
    read_head,
    rules_to_prove_of,
    sha256_hex,
    shape_not_agreed_of,
    specification_of,
    specified_suite_bytes,
)

FORM = "blamingo-sealed-x25519-hkdf-sha256-chacha20poly1305-1"
AUTHENTICATION_FORM = "blamingo-record-authentication-hkdf-sha256-1"
ENCRYPTED_KEYS = frozenset({"form", "ephemeral_public_key", "nonce", "ciphertext"})
LOG_KEYS = frozenset(
    {"index", "suite_sha256", "sealed_sha256", "previous_sha256", "entry_sha256", "ticket_id", "sealed_at"}
)
HASH_KEYS = ("suite_sha256", "sealed_sha256", "previous_sha256", "entry_sha256")
# A name of a record: never a path, never `.` or `..`, never a hidden file.
NAME_FORM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
PROOFS_FILE_FORM = re.compile(r"[1-9][0-9]*\.json")


class KeyUnusable(ValueError):
    """A key given cannot be read as a key of the kind needed. The message names the kind and never holds the key."""


class VaultUnusable(Exception):
    """A file or folder of the vault folder cannot be read or written, by the operating system's error: a log that is
    a folder, a folder that is a file, a file that may not be read. The text names the path and the system's reason."""


class NameRefused(ValueError):
    """A record's name is not of NAME_FORM, so it could name a path outside the records folder."""


class SuiteNotSpecified(ValueError):
    """The suite to seal holds no specification (`vault.NoSpecification`), so its ticket, answers and who answered
    would not be sealed with its tests."""


class SealState(StrEnum):
    """Sealed: the suite was written and one entry added to the log. AlreadySealed: the log already holds an entry for
    the suite's hash, so nothing was written and that entry is given."""

    Sealed = "Sealed"
    AlreadySealed = "AlreadySealed"


@dataclass(frozen=True)
class SealedEntry:
    """One entry of the log, with the same seven fields as its line in `log.jsonl`."""

    index: int
    suite_sha256: str
    sealed_sha256: str
    previous_sha256: str
    entry_sha256: str
    ticket_id: str
    sealed_at: str


@dataclass(frozen=True)
class SealOutcome:
    state: SealState
    entry: SealedEntry


class OpenFailure(StrEnum):
    """Why `open` gave no suite.

    NotInTheLog: no sound entry of the log names this suite's hash, or the log does not chain up to it.
    FileMissing: the log names it and its encrypted file is not there.
    FileAltered: the encrypted file's SHA-256 is not the `sealed_sha256` its entry holds.
    WrongKeyOrDamaged: the file is unaltered and cannot be decrypted with this key, or is not of the form FORM.
    PlainBytesDiffer: it decrypts, and the plain bytes do not hash to the suite's hash or are not a specified suite.
    """

    NotInTheLog = "NotInTheLog"
    FileMissing = "FileMissing"
    FileAltered = "FileAltered"
    WrongKeyOrDamaged = "WrongKeyOrDamaged"
    PlainBytesDiffer = "PlainBytesDiffer"


@dataclass(eq=False)
class OpenRefused(Exception):
    """The vault refused to open a suite, for the reason `failure` names."""

    suite_sha256: str
    failure: OpenFailure


class ChainState(StrEnum):
    """What `check` found, as `vault.ChainState` names it for the plain vault, of the first entry that does not hold.

    Intact: every entry holds, and an empty vault is Intact.
    EntryAltered: a line is not an entry, or its `entry_sha256` is not the hash of its other fields.
    EntryMissing: an entry's `index` is not its position, or its `previous_sha256` is not the hash of the entry before.
    FileMissing: the encrypted file an entry names is not there.
    FileAltered: that file's SHA-256 is not the entry's `sealed_sha256`.
    """

    Intact = "Intact"
    EntryAltered = "EntryAltered"
    EntryMissing = "EntryMissing"
    FileMissing = "FileMissing"
    FileAltered = "FileAltered"


@dataclass(frozen=True)
class ChainCheck:
    """`sound_entries` is the number of entries from the start of the log that hold: when the state is not Intact, the
    index of the entry where the log broke."""

    state: ChainState
    sound_entries: int


class TakeFailure(StrEnum):
    """Why `take` gave no record. NoRecord: there is no record of that name. WrongKeyOrDamaged: there is one, and it
    cannot be decrypted with this key or is not of the form FORM."""

    NoRecord = "NoRecord"
    WrongKeyOrDamaged = "WrongKeyOrDamaged"


@dataclass(eq=False)
class TakeRefused(Exception):
    """No record could be taken under `name`, for the reason `failure` names."""

    name: str
    failure: TakeFailure


def new_keys() -> tuple[str, str]:
    """A new X25519 key pair as two PEM texts: the private key (PKCS8, not encrypted), then the public key
    (SubjectPublicKeyInfo)."""
    key = X25519PrivateKey.generate()
    private_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    return private_pem.decode("ascii"), public_pem_of(key)


def public_key_of(private_key: str) -> str:
    """The public key, as `new_keys` gives it, of an X25519 private key, so a holder of the private key alone can put a
    record again. Raises KeyUnusable for a key that is not an X25519 private key."""
    return public_pem_of(load_key(private_key, X25519PrivateKey))


def public_key_read(public_key: str) -> str:
    """The X25519 public key a PEM text holds, written again as `new_keys` writes it, so two texts of one key compare
    equal. Raises KeyUnusable for a text that is not an X25519 public key."""
    key = load_key(public_key, X25519PublicKey)
    return key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode("ascii")


def seal(folder: Path, suite: SealedSuite, public_key: str, at: str) -> SealOutcome:
    """Seal a specified suite with the vault's public key alone, as this module's docstring says.

    The plain bytes are `vault.specified_suite_bytes(suite)`, and `suite_sha256` their SHA-256. When the log holds no
    entry of that hash, the encrypted file is written and one entry added, with `at` as `sealed_at` as given, and the
    state is Sealed. When it holds one, nothing is written and the state is AlreadySealed with that entry.
    The folder is made when it does not exist.
    Raises SuiteNotSpecified for a suite without a specification, and KeyUnusable for a public key that is not an
    X25519 public key.
    """
    if not isinstance(suite.specification, Specification):
        raise SuiteNotSpecified(f"the suite of {suite.ticket_id} holds no specification: {suite.specification}")
    recipient = load_key(public_key, X25519PublicKey)
    folder = Path(folder)
    plain = specified_suite_bytes(suite)
    suite_sha256 = sha256_hex(plain)

    made(folder)
    with locked(folder, os.O_RDONLY):
        written = log_bytes(folder)
        entries, state = chained_entries(lines_of(written))
        # On a log that does not chain, an entry of this suite past the break could not be seen, and a new entry would
        # chain onto an entry that is not sound.
        if state is not ChainState.Intact:
            raise ValueError(f"the vault's log does not chain at entry {len(entries)} ({state}), so nothing is sealed")
        for entry in entries:
            if entry["suite_sha256"] == suite_sha256:
                return SealOutcome(SealState.AlreadySealed, SealedEntry(**entry))

        encrypted = encrypt(plain, recipient)
        write_whole(sealed_path(folder, suite_sha256), encrypted)
        fields = {
            "index": len(entries),
            "suite_sha256": suite_sha256,
            "sealed_sha256": sha256_hex(encrypted),
            "previous_sha256": entries[-1]["entry_sha256"] if entries else GENESIS_SHA256,
            "ticket_id": suite.ticket_id,
            "sealed_at": at,
        }
        entry = {**fields, "entry_sha256": sha256_hex(canonical_json(fields))}
        if written and not written.endswith(b"\n"):
            written += b"\n"
        write_whole(folder / "log.jsonl", written + canonical_json(entry) + b"\n")
    return SealOutcome(SealState.Sealed, SealedEntry(**entry))


def open(folder: Path, suite_sha256: str, private_key: str) -> SealedSuite:
    """Give back the suite sealed under this hash, with its specification, equal to the one sealed.

    Only when the log, read from its start, chains up to a sound entry with this `suite_sha256`, the encrypted file
    is present and its SHA-256 is that entry's `sealed_sha256`, it decrypts with this private key, and the plain bytes
    hash to `suite_sha256` and are a specified suite. Otherwise raises OpenRefused with the first OpenFailure, in the
    order of the enum's members.
    Raises KeyUnusable for a private key that is not an X25519 private key.
    """
    key = load_key(private_key, X25519PrivateKey)
    folder = Path(folder)
    entries, _ = chained_entries(log_lines(folder))
    found = [entry for entry in entries if entry["suite_sha256"] == suite_sha256]
    if not found:
        raise OpenRefused(suite_sha256, OpenFailure.NotInTheLog)
    path = sealed_path(folder, found[0]["suite_sha256"])
    if not path.is_file():
        raise OpenRefused(suite_sha256, OpenFailure.FileMissing)
    encrypted = read_bytes(path)
    if sha256_hex(encrypted) != found[0]["sealed_sha256"]:
        raise OpenRefused(suite_sha256, OpenFailure.FileAltered)
    try:
        plain = decrypt(encrypted, key)
    except ValueError:
        raise OpenRefused(suite_sha256, OpenFailure.WrongKeyOrDamaged) from None
    if sha256_hex(plain) != suite_sha256:
        raise OpenRefused(suite_sha256, OpenFailure.PlainBytesDiffer)
    try:
        stored = json.loads(plain)
        if not isinstance(stored, dict) or set(stored) - OPTIONAL_SUITE_KEYS != SPECIFIED_SUITE_KEYS:
            raise ValueError("not a specified suite")
        files = stored["files"]
        if not (isinstance(stored["ticket_id"], str) and isinstance(stored["canary"], str) and isinstance(files, dict)
                and all(isinstance(text, str) for text in files.values())):
            raise ValueError("not a specified suite")
        not_agreed, reason = shape_not_agreed_of(stored)
        suite = SealedSuite(
            stored["ticket_id"], files, stored["canary"], specification_of(stored), rules_to_prove_of(stored),
            agreed_shape_of(stored), not_agreed, reason,
        )
    except (ValueError, RecursionError):
        raise OpenRefused(suite_sha256, OpenFailure.PlainBytesDiffer) from None
    # The suite read back must give the very bytes sealed, or it is not the suite whose hash the log holds.
    if specified_suite_bytes(suite) != plain:
        raise OpenRefused(suite_sha256, OpenFailure.PlainBytesDiffer)
    return suite


def check(folder: Path) -> ChainCheck:
    """Read the log from its start with no key at all and give the first entry that does not hold, as ChainState
    names it, checking per entry in the order of its members. A folder with no log is Intact with 0 entries."""
    folder = Path(folder)
    entries, state = chained_entries(log_lines(folder))
    # An entry's file is checked before the next entry is read, so a file fault of a sound entry comes first.
    for position, entry in enumerate(entries):
        path = sealed_path(folder, entry["suite_sha256"])
        if not path.is_file():
            return ChainCheck(ChainState.FileMissing, position)
        if sha256_hex(read_bytes(path)) != entry["sealed_sha256"]:
            return ChainCheck(ChainState.FileAltered, position)
    return ChainCheck(state, len(entries))


def sealed_entries(folder: Path) -> tuple[SealedEntry, ...]:
    """The entries of the log from its start that are sound and chain, read with no key, so a caller can see which
    ticket ids have a suite sealed. `check` says whether that is the whole log."""
    entries, _ = chained_entries(log_lines(Path(folder)))
    return tuple(SealedEntry(**entry) for entry in entries)


def sign_head(folder: Path, signing_key: str, signed_at: str) -> SignedHead:
    """Sign this vault's log as it is now with an Ed25519 private key and write `head.json`, as `vault.Vault.sign_head`
    does, replacing any head before, and return it. `signed_at` is stored as given.
    Raises KeyUnusable for a key that is not an Ed25519 private key."""
    key = load_key(signing_key, Ed25519PrivateKey)
    folder = Path(folder)
    lines = log_lines(folder)
    # As in `vault.py`, the log is not checked for soundness here, but a last line that is not an entry names no hash.
    last_entry_sha256 = parse_entry(lines[-1])["entry_sha256"] if lines else GENESIS_SHA256
    fields = {"entries": len(lines), "last_entry_sha256": last_entry_sha256, "signed_at": signed_at}
    head = {**fields, "signature": base64.b64encode(key.sign(canonical_json(fields))).decode("ascii")}
    write_whole(folder / "head.json", canonical_json(head))
    return SignedHead(**head)


def check_head(folder: Path, public_key: str) -> HeadState:
    """Say whether this vault's log still holds what its signed head names, with the states and the rules of
    `vault.Vault.check_head`. Raises KeyUnusable for a key that is not an Ed25519 public key."""
    key = load_key(public_key, Ed25519PublicKey)
    folder = Path(folder)
    head_path = folder / "head.json"
    if not head_path.exists():
        return HeadState.Missing
    try:
        head = read_head(head_path.read_bytes(), key)
    except OSError:
        return HeadState.Altered
    if head is None:
        return HeadState.Altered
    try:
        lines = log_lines(folder)
    except VaultUnusable:
        return HeadState.LogRewritten
    entries, state = chained_entries(lines)
    if state is not ChainState.Intact:
        return HeadState.LogRewritten
    chain = [GENESIS_SHA256, *(entry["entry_sha256"] for entry in entries)]
    if len(entries) < head.entries or chain[head.entries] != head.last_entry_sha256:
        return HeadState.LogRewritten
    if len(entries) == head.entries:
        return HeadState.Current
    return HeadState.Behind


def put(folder: Path, name: str, record: bytes, public_key: str) -> None:
    """Write a private record under `name`, encrypted to the public key as a sealed suite is, replacing any record of
    that name. The log is not changed. The folder is made when it does not exist.
    Raises NameRefused for a name not of NAME_FORM, and KeyUnusable for a public key that is not an X25519 public key.
    """
    path = record_path(Path(folder), name)
    write_whole(path, encrypt(record, load_key(public_key, X25519PublicKey)))


def has_record(folder: Path, name: str) -> bool:
    """Whether anything is under the name of a private record, told with no key: a record, or something in its place
    that `take` cannot read. Raises NameRefused for a name not of NAME_FORM."""
    return os.path.lexists(record_path(Path(folder), name))


def take(folder: Path, name: str, private_key: str) -> bytes:
    """Give back the bytes of the private record put under `name`, decrypted with the private key.

    Raises TakeRefused with NoRecord when nothing is under that name, and with WrongKeyOrDamaged when it does not
    decrypt with this key or is not of the form FORM. Raises VaultUnusable when what is there cannot be read, such as
    a folder. Raises NameRefused for a name not of NAME_FORM, and KeyUnusable for a private key that is not an X25519
    private key.
    """
    path = record_path(Path(folder), name)
    key = load_key(private_key, X25519PrivateKey)
    if not os.path.lexists(path):
        raise TakeRefused(name, TakeFailure.NoRecord)
    try:
        return decrypt(read_bytes(path), key)
    except ValueError:
        raise TakeRefused(name, TakeFailure.WrongKeyOrDamaged) from None


def put_proofs(folder: Path, task_id: str, attempt: int, record: bytes, public_key: str) -> None:
    """Write the private record of the proofs of one attempt of a task, encrypted to the public key as a sealed suite
    is, at `proofs/<task id>/<attempt>.json`, apart from the tasks' records so no task id can name it (issue #544).
    Raises NameRefused for a task id not of NAME_FORM, ValueError for an attempt below 1, and KeyUnusable for a public
    key that is not an X25519 public key."""
    write_whole(proofs_path(Path(folder), task_id, attempt), encrypt(record, load_key(public_key, X25519PublicKey)))


def take_proofs(folder: Path, task_id: str, private_key: str) -> tuple[tuple[int, bytes], ...]:
    """Give back every private record of the proofs of a task, decrypted with the private key, as (attempt, bytes) in
    the order of the attempts.

    Raises TakeRefused, named by the task id, with NoRecord when the task has none, and with WrongKeyOrDamaged when one
    does not decrypt with this key or is not of the form FORM. Raises VaultUnusable when one cannot be read, NameRefused
    for a task id not of NAME_FORM, and KeyUnusable for a private key that is not an X25519 private key.
    """
    task_folder = proofs_path(Path(folder), task_id, 1).parent
    key = load_key(private_key, X25519PrivateKey)
    try:
        attempts = sorted(int(path.stem) for path in task_folder.iterdir() if PROOFS_FILE_FORM.fullmatch(path.name))
    except FileNotFoundError:
        attempts = []
    except OSError as error:
        raise VaultUnusable(f"{task_folder} cannot be read: {error.strerror}") from None
    if not attempts:
        raise TakeRefused(task_id, TakeFailure.NoRecord)
    taken = []
    for attempt in attempts:
        try:
            taken.append((attempt, decrypt(read_bytes(proofs_path(Path(folder), task_id, attempt)), key)))
        except ValueError:
            raise TakeRefused(task_id, TakeFailure.WrongKeyOrDamaged) from None
    return tuple(taken)


@contextmanager
def record_locked(folder: Path, name: str) -> Iterator[None]:
    """Hold the lock of the record `name` for the block, waiting while another process holds it, so what one process
    takes and puts again under that name is never interleaved with another's. Makes the records folder and the empty
    lock file when they do not exist. Raises NameRefused for a name not of NAME_FORM."""
    path = record_path(Path(folder), name)
    made(path.parent)
    with locked(path.with_name(f".{name}.lock"), os.O_RDWR | os.O_CREAT):
        yield


def authentication_key(private_key: str) -> bytes:
    """A 32-byte key that only a holder of the private key can make, HKDF-SHA256 of the raw private key with the info
    AUTHENTICATION_FORM, so a record can be shown to have been put by a holder of the private key, since `put` needs
    only the public key. Raises KeyUnusable for a key that is not an X25519 private key."""
    key = load_key(private_key, X25519PrivateKey)
    raw_private = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                    serialization.NoEncryption())
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                info=AUTHENTICATION_FORM.encode("utf-8")).derive(raw_private)


def load_key(pem: str, kind: type):
    """The key a PEM text holds when it is a key of `kind`, else KeyUnusable, whose text never holds the key."""
    private = kind in (X25519PrivateKey, Ed25519PrivateKey)
    try:
        data = pem.encode("ascii")
        if private:
            key = serialization.load_pem_private_key(data, password=None)
        else:
            key = serialization.load_pem_public_key(data)
    except (AttributeError, TypeError, ValueError, UnsupportedAlgorithm):
        key = None
    if not isinstance(key, kind):
        algorithm = "X25519" if kind in (X25519PrivateKey, X25519PublicKey) else "Ed25519"
        # Raised outside the `except`, so no error of the parser, which could quote the key, is chained to it.
        raise KeyUnusable(f"the key given is not an {algorithm} {'private' if private else 'public'} key in PEM")
    return key


def public_pem_of(key: X25519PrivateKey) -> str:
    public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return public.decode("ascii")


def derived_key(shared: bytes, ephemeral: bytes, recipient: bytes) -> bytes:
    info = FORM.encode("utf-8") + ephemeral + recipient
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(shared)


def raw(key: X25519PublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def encrypt(plain: bytes, recipient: X25519PublicKey) -> bytes:
    """The encrypted file of the plain bytes, of the form this module's docstring gives."""
    ephemeral = X25519PrivateKey.generate()
    ephemeral_raw = raw(ephemeral.public_key())
    key = derived_key(ephemeral.exchange(recipient), ephemeral_raw, raw(recipient))
    nonce = secrets.token_bytes(12)
    ciphertext = ChaCha20Poly1305(key).encrypt(nonce, plain, None)
    return canonical_json({
        "form": FORM,
        "ephemeral_public_key": base64.b64encode(ephemeral_raw).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
    })


def decrypt(content: bytes, private: X25519PrivateKey) -> bytes:
    """The plain bytes of an encrypted file. Raises ValueError when it is not of the form FORM or does not decrypt with
    this key, which the authentication tag cannot tell apart."""
    try:
        stored = json.loads(content)
        if not isinstance(stored, dict) or set(stored) != ENCRYPTED_KEYS or stored["form"] != FORM:
            raise ValueError("not of the form FORM")
        ephemeral_raw, nonce, ciphertext = (
            base64.b64decode(stored[name], validate=True) for name in ("ephemeral_public_key", "nonce", "ciphertext")
        )
        if len(nonce) != 12:
            raise ValueError("not of the form FORM")
        ephemeral = X25519PublicKey.from_public_bytes(ephemeral_raw)
        key = derived_key(private.exchange(ephemeral), ephemeral_raw, raw(private.public_key()))
        return ChaCha20Poly1305(key).decrypt(nonce, ciphertext, None)
    except (ValueError, TypeError, RecursionError, binascii.Error, InvalidTag):
        raise ValueError("the file is not of the form FORM or does not decrypt with this key") from None


def write_whole(path: Path, content: bytes) -> None:
    """Write beside under a name no other writer has and rename, so a reader never finds half a file and takes it for
    an altered one, and two writers at once never write one unfinished file."""
    made(path.parent)
    unfinished = None
    try:
        # A leading dot is outside NAME_FORM and a hash, so the unfinished file is never taken for a record or a suite.
        descriptor, unfinished = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".partial")
        with os.fdopen(descriptor, "wb") as file:
            file.write(content)
        os.replace(unfinished, path)
    except OSError as error:
        if unfinished is not None:
            with suppress(OSError):
                os.unlink(unfinished)
        raise VaultUnusable(f"{path} cannot be written: {error.strerror}") from None


def made(folder: Path) -> None:
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise VaultUnusable(f"the folder {folder} cannot be made: {error.strerror}") from None


def read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as error:
        raise VaultUnusable(f"{path} cannot be read: {error.strerror}") from None


@contextmanager
def locked(path: Path, flags: int) -> Iterator[None]:
    """Hold an exclusive `flock` on the file or folder at `path`, opened with `flags`, for the block."""
    try:
        descriptor = os.open(path, flags, 0o600)
    except OSError as error:
        raise VaultUnusable(f"{path} cannot be locked: {error.strerror}") from None
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def sealed_path(folder: Path, suite_sha256: str) -> Path:
    return folder / "sealed" / f"{suite_sha256}.json"


def record_path(folder: Path, name: str) -> Path:
    if not isinstance(name, str) or not NAME_FORM.fullmatch(name):
        raise NameRefused(f"a record's name must be of the form {NAME_FORM.pattern}: {name!r}")
    return folder / "records" / f"{name}.json"


def proofs_path(folder: Path, task_id: str, attempt: int) -> Path:
    if not isinstance(task_id, str) or not NAME_FORM.fullmatch(task_id):
        raise NameRefused(f"a task id must be of the form {NAME_FORM.pattern}: {task_id!r}")
    if not isinstance(attempt, int) or attempt < 1:
        raise ValueError(f"an attempt is a whole number from 1: {attempt!r}")
    return folder / "proofs" / task_id / f"{attempt}.json"


def log_bytes(folder: Path) -> bytes:
    log = folder / "log.jsonl"
    if not os.path.lexists(log):
        return b""
    return read_bytes(log)


def lines_of(log: bytes) -> list[bytes]:
    return [line for line in log.split(b"\n") if line != b""]


def log_lines(folder: Path) -> list[bytes]:
    return lines_of(log_bytes(folder))


def parse_entry(line: bytes) -> dict:
    """The entry a log line holds. Raises ValueError when the line is not an entry or its `entry_sha256` does not
    match."""
    try:
        entry = json.loads(line)
    except (ValueError, RecursionError):
        raise ValueError("a line of the log is not JSON") from None
    if not isinstance(entry, dict) or set(entry) != LOG_KEYS or type(entry["index"]) is not int:
        raise ValueError("a line of the log is not an entry")
    if not all(isinstance(entry[key], str) for key in LOG_KEYS - {"index"}):
        raise ValueError("a line of the log is not an entry")
    # A hash names a file, so one that is not a hash could name a path outside the vault folder.
    if not all(SHA256_FORM.fullmatch(entry[key]) for key in HASH_KEYS):
        raise ValueError("a line of the log is not an entry")
    fields = {key: value for key, value in entry.items() if key != "entry_sha256"}
    if sha256_hex(canonical_json(fields)) != entry["entry_sha256"]:
        raise ValueError("a line of the log is not an entry")
    return entry


def chained_entries(lines: list[bytes]) -> tuple[list[dict], ChainState]:
    """The entries from the start of the log that are sound and chain, and Intact when that is every line, else the
    state of the first line that does not hold: EntryAltered or EntryMissing as ChainState names them."""
    entries = []
    previous_sha256 = GENESIS_SHA256
    for position, line in enumerate(lines):
        try:
            entry = parse_entry(line)
        except ValueError:
            return entries, ChainState.EntryAltered
        if entry["index"] != position or entry["previous_sha256"] != previous_sha256:
            return entries, ChainState.EntryMissing
        entries.append(entry)
        previous_sha256 = entry["entry_sha256"]
    return entries, ChainState.Intact
