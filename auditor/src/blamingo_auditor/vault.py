"""The seal: each sealed suite is a blob named by its SHA-256, and every seal is one entry of a hash-chained log.

Files of a vault at `path`, which other programs may read:

- `blobs/<suite_sha256>.json`: the bytes `canonical_json` gives for
  `{"answered_by": ..., "answers": [{"topic": ..., "choice": ...}], "canary": ..., "files": {path: source},
  "ticket": ..., "ticket_id": ...}`, with the key `rules_to_prove` as well for a suite that holds a rule to prove
  (`RuleToProve`), the key `agreed_shape` for a suite that holds an agreed shape and the key `shape_not_agreed` for
  one sealed after the person did not agree to a proposed shape (`SealedSuite`), and for `{"canary": ..., "files": {path: source}, "ticket_id": ...}` for a suite
  sealed as version 0.1 sealed it, without the ticket's text and the answers. The file's name is the SHA-256 of those
  bytes.
- `log.jsonl`: one JSON object per line, in the order sealed, with the keys `index`, `suite_sha256`, `previous_sha256`,
  `entry_sha256`, `ticket_id` and `sealed_at`. `entry_sha256` is the SHA-256 of what `canonical_json` gives for the
  object without that key. `previous_sha256` is the `entry_sha256` of the line before, and `GENESIS_SHA256` on the
  first line.
- `head.json`: the signed head, the keys `entries`, `last_entry_sha256`, `signed_at` and `signature`. `signature` is the
  Ed25519 signature, in base64, over what `canonical_json` gives for the object without that key. `last_entry_sha256`
  is the `entry_sha256` of the log's last line when signed, and `GENESIS_SHA256` for an empty log.
"""

import base64
import hashlib
import json
import os
import re
import shutil
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from blamingo_auditor.questions import Decision
from blamingo_auditor.shape import ProposalNotTheForm, ShapeEntry, entries_of

GENESIS_SHA256 = "0" * 64
LOG_KEYS = frozenset({"index", "suite_sha256", "previous_sha256", "entry_sha256", "ticket_id", "sealed_at"})
HEAD_KEYS = frozenset({"entries", "last_entry_sha256", "signed_at", "signature"})
SPECIFIED_SUITE_KEYS = frozenset({"answered_by", "answers", "canary", "files", "ticket", "ticket_id"})
# The keys a specified suite's blob holds only when they are not empty, so a suite sealed without them keeps its hash.
OPTIONAL_SUITE_KEYS = frozenset({"rules_to_prove", "agreed_shape", "shape_not_agreed"})
SHA256_FORM = re.compile(r"[0-9a-f]{64}")


class HeadState(StrEnum):
    Current = "Current"
    Behind = "Behind"
    Missing = "Missing"
    Altered = "Altered"
    LogRewritten = "LogRewritten"


class ChainState(StrEnum):
    Intact = "Intact"
    EntryAltered = "EntryAltered"
    EntryMissing = "EntryMissing"
    BlobAltered = "BlobAltered"
    BlobMissing = "BlobMissing"


class NoSpecification(StrEnum):
    """Why a sealed suite holds no specification: SealedByVersion0_1, which sealed the tests without the ticket's text
    and the answers."""

    SealedByVersion0_1 = "SealedByVersion0_1"


@dataclass(frozen=True)
class Specification:
    """What the tests were written from: the ticket's text, the answers to its open questions, and who gave them."""

    ticket: str
    answers: tuple[Decision, ...]
    answered_by: str


class ChosenFrom(StrEnum):
    """Where the rule chooser at the seal found a rule's function.

    BaseCode: a simple function of the base code, offered with its source.
    AgreedShape: a function of the agreed shape (decision 214), offered by its name and signature alone, since the
    change that adds or changes it does not exist yet; the judge reads its code from the change (issue #537).
    """

    BaseCode = "BaseCode"
    AgreedShape = "AgreedShape"


@dataclass(frozen=True)
class RuleToProve:
    """A requirement of the ticket that is an exact rule about one simple function, to be proved in the judge on the
    change's version of that function after a Passed verdict (issue #352, section 5, and issue #537).

    `behaviour` is the requirement's name as `job-seal` gives it in `behaviours` (such as `R2`), `rule` its sentence,
    the ticket's own words, `module` and `function` the dotted module and the function's name at its top level, as
    `prove.RepoFunction` takes them, and `chosen_from` where the function was found.
    In a suite's blob the rules are the key `rules_to_prove`, a list of `{"behaviour", "rule", "module", "function"}`
    in the order sealed, with the key `chosen_from` as well, `AgreedShape`, for a rule about a function of the agreed
    shape. A suite with no rule to prove has no such key, so the blob and the hash of every suite sealed before this key
    existed are unchanged, and so are those of a suite whose rules are all about functions of the base code.
    """

    behaviour: str
    rule: str
    module: str
    function: str
    chosen_from: ChosenFrom = ChosenFrom.BaseCode


@dataclass(frozen=True)
class SealedSuite:
    """The tests of one ticket as they are sealed.

    `files` maps each test file's path, relative to the root of the repo the tests run in, to its source text.
    `canary` is a text that occurs nowhere else, so its presence in what an agent wrote shows the agent read the seal.
    `specification` is inside the suite's hash, so a ticket edited after sealing or answers swapped afterwards no longer
    match the seal. A suite sealed by version 0.1 has none, and says so with `NoSpecification.SealedByVersion0_1`.
    `rules_to_prove` is inside the suite's hash too, so a rule cannot be added or dropped after the seal.
    `agreed_shape` is the shape the person agreed (decision 214), empty when none was agreed. In a suite's blob it is
    the key `agreed_shape`, a list of the entries' objects (`ShapeEntry.to_json`) in the order agreed, present only when
    the list is not empty, so it is inside the suite's hash and a suite sealed without one keeps its hash.
    `shape_not_agreed` is the shape the coding agent proposed and the person did not agree to, empty unless one was
    offered and not agreed, and `shape_reason` the person's own words on it, the empty text when they gave none
    (issue #606). In a suite's blob they are the key `shape_not_agreed`, `{"proposed": [entries], "reason": text}`,
    present only when the proposal is not empty, so a suite sealed without one keeps its hash.
    """

    ticket_id: str
    files: Mapping[str, str]
    canary: str
    specification: Specification | NoSpecification = NoSpecification.SealedByVersion0_1
    rules_to_prove: tuple[RuleToProve, ...] = ()
    agreed_shape: tuple[ShapeEntry, ...] = ()
    shape_not_agreed: tuple[ShapeEntry, ...] = ()
    shape_reason: str = ""


@dataclass(frozen=True)
class SealRecord:
    """One entry of the log, with the same six fields as its line in `log.jsonl`."""

    index: int
    suite_sha256: str
    previous_sha256: str
    entry_sha256: str
    ticket_id: str
    sealed_at: str


@dataclass(frozen=True)
class SignedHead:
    """The log's length and last entry at one time, signed: the same four fields as `head.json`."""

    entries: int
    last_entry_sha256: str
    signed_at: str
    signature: str


@dataclass(frozen=True)
class ChainCheck:
    """What `Vault.check` found.

    `sound_entries` is the number of entries from the start of the log that hold.
    When the state is not Intact it is the index of the entry where the log broke.
    """

    state: ChainState
    sound_entries: int


@dataclass(eq=False)
class SealBroken(Exception):
    """The vault refused to open a suite. `state` is BlobMissing or BlobAltered."""

    suite_sha256: str
    state: ChainState


def canonical_json(value: object) -> bytes:
    """Return the one byte form of a JSON value that every hash and signature of the auditor is taken over.

    Keys are sorted, no space follows a comma or a colon, text outside ASCII is written as itself, and the result is
    UTF-8.
    Two equal values give the same bytes.
    """
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def suite_bytes(suite: SealedSuite) -> bytes:
    if isinstance(suite.specification, Specification):
        return specified_suite_bytes(suite)
    return canonical_json({"canary": suite.canary, "files": dict(suite.files), "ticket_id": suite.ticket_id})


def specified_suite_bytes(suite: SealedSuite) -> bytes:
    """The blob of a suite with a specification: `canonical_json` of its six keys, as the module's docstring gives them,
    the answers in the order the suite holds them, the key `rules_to_prove` when the suite holds a rule to prove
    (`RuleToProve`), and the key `agreed_shape` when it holds an agreed shape."""
    specification = suite.specification
    stored = {
        "answered_by": specification.answered_by,
        "answers": [{"topic": answer.topic, "choice": answer.choice} for answer in specification.answers],
        "canary": suite.canary,
        "files": dict(suite.files),
        "ticket": specification.ticket,
        "ticket_id": suite.ticket_id,
    }
    if suite.rules_to_prove:
        stored["rules_to_prove"] = [rule_to_prove_object(rule) for rule in suite.rules_to_prove]
    if suite.agreed_shape:
        stored["agreed_shape"] = [entry.to_json() for entry in suite.agreed_shape]
    if suite.shape_not_agreed:
        stored["shape_not_agreed"] = {
            "proposed": [entry.to_json() for entry in suite.shape_not_agreed], "reason": suite.shape_reason,
        }
    return canonical_json(stored)


def agreed_shape_of(stored: dict) -> tuple[ShapeEntry, ...]:
    """The agreed shape a specified blob holds: none without the key `agreed_shape`. Raises ValueError when the key
    holds anything but a list, not empty, of entries of `shape.ShapeEntry.to_json`."""
    if "agreed_shape" not in stored:
        return ()
    try:
        entries = entries_of(stored["agreed_shape"])
    except ProposalNotTheForm as refused:
        raise ValueError(f"not a sealed suite: `agreed_shape` is not a list of entries: {refused}") from refused
    if not entries:
        raise ValueError("not a sealed suite: `agreed_shape` is an empty list")
    return entries


def shape_not_agreed_of(stored: dict) -> tuple[tuple[ShapeEntry, ...], str]:
    """The proposal not agreed and the person's reason a specified blob holds: none and the empty text without the key
    `shape_not_agreed`. Raises ValueError when the key holds anything but `{"proposed", "reason"}` with a list, not
    empty, of entries of `shape.ShapeEntry.to_json` and a text."""
    if "shape_not_agreed" not in stored:
        return (), ""
    held = stored["shape_not_agreed"]
    if not isinstance(held, dict) or set(held) != {"proposed", "reason"} or not isinstance(held["reason"], str):
        raise ValueError("not a sealed suite: `shape_not_agreed` is not an object of `proposed` and `reason`")
    try:
        entries = entries_of(held["proposed"])
    except ProposalNotTheForm as refused:
        raise ValueError(f"not a sealed suite: `shape_not_agreed` holds no list of entries: {refused}") from refused
    if not entries:
        raise ValueError("not a sealed suite: `shape_not_agreed` proposes nothing")
    return entries, held["reason"]


RULE_TO_PROVE_KEYS = frozenset({"behaviour", "rule", "module", "function"})


def rule_to_prove_object(rule: RuleToProve) -> dict:
    """A rule's object in a suite's blob, as `RuleToProve` gives it: `chosen_from` only for AgreedShape."""
    stored = {"behaviour": rule.behaviour, "rule": rule.rule, "module": rule.module, "function": rule.function}
    if rule.chosen_from is ChosenFrom.AgreedShape:
        stored["chosen_from"] = str(rule.chosen_from)
    return stored


def rules_to_prove_of(stored: dict) -> tuple[RuleToProve, ...]:
    """The rules to prove a specified blob holds: none without the key `rules_to_prove`. Raises ValueError when the
    key holds anything but a list, not empty, of objects of `rule_to_prove_object`: the four texts of `RuleToProve`,
    and `chosen_from` only as `AgreedShape`."""
    if "rules_to_prove" not in stored:
        return ()
    rules = stored["rules_to_prove"]
    if not isinstance(rules, list) or not rules or not all(
        isinstance(rule, dict) and set(rule) - {"chosen_from"} == RULE_TO_PROVE_KEYS
        and all(isinstance(text, str) for text in rule.values())
        and rule.get("chosen_from", ChosenFrom.AgreedShape) == ChosenFrom.AgreedShape
        for rule in rules
    ):
        raise ValueError("not a sealed suite: `rules_to_prove` is not a list of rules to prove")
    return tuple(
        RuleToProve(rule["behaviour"], rule["rule"], rule["module"], rule["function"],
                    ChosenFrom.AgreedShape if "chosen_from" in rule else ChosenFrom.BaseCode)
        for rule in rules
    )


def specification_of(stored: dict) -> Specification:
    """The specification a blob of six keys, or of those and OPTIONAL_SUITE_KEYS, holds. Raises ValueError when its
    fields are not of the form above."""
    if set(stored) - OPTIONAL_SUITE_KEYS != SPECIFIED_SUITE_KEYS:
        raise ValueError(f"not a sealed suite: its keys are {sorted(stored)}")
    if not isinstance(stored["ticket"], str) or not isinstance(stored["answered_by"], str):
        raise ValueError("not a sealed suite: `ticket` or `answered_by` is not a text")
    answers = stored["answers"]
    if not isinstance(answers, list) or not all(
        isinstance(answer, dict) and set(answer) == {"topic", "choice"}
        and all(isinstance(text, str) for text in answer.values())
        for answer in answers
    ):
        raise ValueError("not a sealed suite: `answers` is not a list of texts `topic` and `choice`")
    return Specification(
        ticket=stored["ticket"],
        answers=tuple(Decision(answer["topic"], answer["choice"]) for answer in answers),
        answered_by=stored["answered_by"],
    )


def tree_sha256(folder: Path) -> str:
    """Return the SHA-256, in hex, of the files of a folder, so a verdict can be tied to the folder it was about.

    It is the SHA-256 of `canonical_json` of a list with one item per file and per symbolic link under the folder,
    sorted by path: `[path, "file", the SHA-256 in hex of the file's bytes]` or `[path, "link", the link's target]`.
    A path is relative to the folder, with `/` between its parts. A path and a link's target are each written as the hex
    of their bytes as the operating system holds them, so a name that is not UTF-8 is hashed too, and sorting by that
    hex is sorting by those bytes. A symbolic link is never followed, so what it points to is not hashed, only where it
    points. Anything whose path has a part named `.git` is left out, and so are empty folders.
    A path that is not a folder raises NotADirectoryError; a socket, a pipe or a device under it is neither a file nor
    a link, holds no content to hash, and is left out.
    """
    return listing_sha256(tree_listing(folder))


def listing_sha256(listing: list[list[str]]) -> str:
    """The `tree_sha256` of the folder whose `tree_listing` this is."""
    return sha256_hex(canonical_json(listing))


def tree_listing(folder: Path) -> list[list[str]]:
    """The list `tree_sha256` hashes."""
    folder = Path(folder)
    if not folder.is_dir():
        raise NotADirectoryError(f"{folder} is not a folder")
    items = []
    pending = [folder]
    while pending:
        with os.scandir(pending.pop()) as found:
            for entry in found:
                if entry.name == ".git":
                    continue
                path = os.fsencode(Path(entry.path).relative_to(folder).as_posix()).hex()
                if entry.is_symlink():
                    items.append([path, "link", os.fsencode(os.readlink(entry.path)).hex()])
                elif entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    with open(entry.path, "rb") as content:
                        items.append([path, "file", hashlib.file_digest(content, "sha256").hexdigest()])
    return sorted(items)


def frozen_copy(workspace: Path, copy: Path) -> Path:
    """Copy the workspace into `copy`, links as links, and return `copy`: the one folder that is then hashed and tested.

    What `tree_sha256` leaves out is not copied: `.git`, and anything that is neither a file, a folder nor a link, since
    opening a pipe would block the copy. Raises OSError or `shutil.Error` when the copy cannot be made.
    """

    def left_out(folder: str, names: list[str]) -> set[str]:
        kept = (stat.S_ISREG, stat.S_ISDIR, stat.S_ISLNK)
        return {
            name for name in names
            if name == ".git" or not any(is_kind(os.lstat(os.path.join(folder, name)).st_mode) for is_kind in kept)
        }

    shutil.copytree(workspace, copy, symlinks=True, ignore=left_out)
    return copy


class Vault:
    """A folder of sealed suites and the log of their seals."""

    def __init__(self, path: Path) -> None:
        """Name the vault's folder. A folder that does not exist yet is an empty vault, and nothing is written here."""
        self.path = Path(path)
        self.blobs = self.path / "blobs"
        self.log = self.path / "log.jsonl"
        self.head = self.path / "head.json"

    def seal(self, suite: SealedSuite, at: str) -> SealRecord:
        """Store the suite as a blob and append one entry to the log, then return that entry.

        The entry's index is its position in the log, counted from 0.
        `at` is the time of the seal as the caller gives it, and it is stored as given.
        Sealing a suite equal to one already sealed appends a new entry with the same `suite_sha256`.
        """
        content = suite_bytes(suite)
        suite_sha256 = sha256_hex(content)
        self.blobs.mkdir(parents=True, exist_ok=True)
        blob = self.blob_path(suite_sha256)
        # An existing blob is never rewritten, so a blob altered since its first seal stays visible to `check`.
        if not blob.exists():
            blob.write_bytes(content)

        lines = self.log_lines()
        previous_sha256 = GENESIS_SHA256
        if lines:
            previous_sha256 = json.loads(lines[-1])["entry_sha256"]
        fields = {
            "index": len(lines),
            "suite_sha256": suite_sha256,
            "previous_sha256": previous_sha256,
            "ticket_id": suite.ticket_id,
            "sealed_at": at,
        }
        entry = {**fields, "entry_sha256": sha256_hex(canonical_json(fields))}
        with self.log.open("ab") as log:
            log.write(canonical_json(entry) + b"\n")
        return SealRecord(**entry)

    def open(self, suite_sha256: str) -> SealedSuite:
        """Return the suite stored under this hash, with its specification, or with
        `NoSpecification.SealedByVersion0_1` for a blob of the three keys version 0.1 wrote.

        Raises SealBroken with BlobMissing when the vault holds no blob of that name, and with BlobAltered when the
        blob's content no longer has that hash.
        Raises ValueError when the blob has that hash and is not a suite in either form, which `seal` never writes.
        """
        state = self.blob_state(suite_sha256)
        if state is not ChainState.Intact:
            raise SealBroken(suite_sha256, state)
        stored = json.loads(self.blob_path(suite_sha256).read_bytes())
        if not isinstance(stored, dict):
            raise ValueError("not a sealed suite: the blob is not a JSON object")
        if set(stored) != {"canary", "files", "ticket_id"}:
            not_agreed, reason = shape_not_agreed_of(stored)
            return SealedSuite(
                ticket_id=stored["ticket_id"], files=stored["files"], canary=stored["canary"],
                specification=specification_of(stored), rules_to_prove=rules_to_prove_of(stored),
                agreed_shape=agreed_shape_of(stored), shape_not_agreed=not_agreed, shape_reason=reason,
            )
        return SealedSuite(ticket_id=stored["ticket_id"], files=stored["files"], canary=stored["canary"])

    def check(self) -> ChainCheck:
        """Read the log from its start and report the first entry that does not hold.

        Per entry, in this order:
        EntryAltered when the line is not an entry or its `entry_sha256` is not the hash of its other fields;
        EntryMissing when its `index` is not its position or its `previous_sha256` is not the hash of the entry before;
        BlobMissing when the vault holds no blob for its `suite_sha256`;
        BlobAltered when that blob's content does not have that hash.
        A log in which every entry holds is Intact, and so is an empty vault.
        """
        lines = self.log_lines()
        previous_sha256 = GENESIS_SHA256
        for position, line in enumerate(lines):
            entry = parse_entry(line)
            if entry is None:
                return ChainCheck(ChainState.EntryAltered, position)
            if entry["index"] != position or entry["previous_sha256"] != previous_sha256:
                return ChainCheck(ChainState.EntryMissing, position)
            blob_state = self.blob_state(entry["suite_sha256"])
            if blob_state is not ChainState.Intact:
                return ChainCheck(blob_state, position)
            previous_sha256 = entry["entry_sha256"]
        return ChainCheck(ChainState.Intact, len(lines))

    def sign_head(self, private_pem: str, signed_at: str) -> SignedHead:
        """Sign the log as it is now and write it as `head.json`, replacing any head before, then return it.

        `private_pem` is an Ed25519 private key as `certificate.generate_keys` gives it.
        `signed_at` is the time as the caller gives it, and it is stored as given.
        The log itself is not read for soundness here; `check` does that.
        """
        # Imported here because certificate imports this module.
        from blamingo_auditor.certificate import load_private_key

        key = load_private_key(private_pem)
        lines = self.log_lines()
        last_entry_sha256 = json.loads(lines[-1])["entry_sha256"] if lines else GENESIS_SHA256
        fields = {"entries": len(lines), "last_entry_sha256": last_entry_sha256, "signed_at": signed_at}
        signature = base64.b64encode(key.sign(canonical_json(fields))).decode("ascii")
        head = {**fields, "signature": signature}
        self.path.mkdir(parents=True, exist_ok=True)
        # Written beside and then renamed, so a reader never finds half a head and takes it for an altered one.
        unfinished = self.head.with_name("head.json.partial")
        unfinished.write_bytes(canonical_json(head))
        os.replace(unfinished, self.head)
        return SignedHead(**head)

    def check_head(self, public_pem: str) -> HeadState:
        """Say whether the log still holds what its signed head names.

        Missing: there is no `head.json`.
        Altered: `head.json` cannot be read as a head, or its signature does not verify with the public key.
        Current: validly signed, and the log's length and last entry are the head's.
        Behind: validly signed, and the log holds the head's entry at the head's position and has grown since, its later
        entries each naming the one before as `previous_sha256`.
        LogRewritten: validly signed, and the log no longer holds the head's entry at the head's position, because
        entries were removed or replaced.
        A log whose entries do not chain from the start, before or after the head's position, is LogRewritten too, since
        it is no longer the log the head named grown by later seals; so is a `log.jsonl` that cannot be read as text.
        A key that is not an Ed25519 public key raises ValueError.
        """
        from blamingo_auditor.certificate import load_public_key

        key = load_public_key(public_pem)
        if not self.head.exists():
            return HeadState.Missing
        try:
            content = self.head.read_bytes()
        except OSError:
            return HeadState.Altered
        head = read_head(content, key)
        if head is None:
            return HeadState.Altered

        try:
            lines = self.log_lines()
        except (OSError, UnicodeDecodeError):
            return HeadState.LogRewritten
        chain = [GENESIS_SHA256]
        for position, line in enumerate(lines):
            entry = parse_entry(line)
            if entry is None or entry["index"] != position or entry["previous_sha256"] != chain[-1]:
                return HeadState.LogRewritten
            chain.append(entry["entry_sha256"])
        if len(lines) < head.entries or chain[head.entries] != head.last_entry_sha256:
            return HeadState.LogRewritten
        if len(lines) == head.entries:
            return HeadState.Current
        return HeadState.Behind

    def blob_path(self, suite_sha256: str) -> Path:
        return self.blobs / f"{suite_sha256}.json"

    def blob_state(self, suite_sha256: str) -> ChainState:
        """Intact when the blob exists and its content has its name as hash, else BlobMissing or BlobAltered."""
        # A name that is not a hash could reach outside the blobs folder, so it names no blob.
        if not isinstance(suite_sha256, str) or not SHA256_FORM.fullmatch(suite_sha256):
            return ChainState.BlobMissing
        blob = self.blob_path(suite_sha256)
        if not blob.is_file():
            return ChainState.BlobMissing
        if sha256_hex(blob.read_bytes()) != suite_sha256:
            return ChainState.BlobAltered
        return ChainState.Intact

    def log_lines(self) -> list[str]:
        if not self.log.exists():
            return []
        return [line for line in self.log.read_text(encoding="utf-8").split("\n") if line != ""]


def read_head(content: bytes, key: Ed25519PublicKey) -> SignedHead | None:
    """The head `head.json` holds, or None when it is not a head or its signature does not verify with the key."""
    try:
        stored = json.loads(content)
    except (ValueError, RecursionError):
        return None
    if not isinstance(stored, dict) or set(stored) != HEAD_KEYS:
        return None
    if type(stored["entries"]) is not int or stored["entries"] < 0:
        return None
    if not all(isinstance(stored[key_name], str) for key_name in HEAD_KEYS - {"entries"}):
        return None
    fields = {name: value for name, value in stored.items() if name != "signature"}
    # b64decode raises binascii.Error for bad base64 but a plain ValueError for text that is not ASCII.
    try:
        key.verify(base64.b64decode(stored["signature"], validate=True), canonical_json(fields))
    except (ValueError, InvalidSignature):
        return None
    return SignedHead(**stored)


def parse_entry(line: str) -> dict | None:
    """The entry a log line holds, or None when the line is not an entry or its `entry_sha256` does not match."""
    try:
        entry = json.loads(line)
    except (json.JSONDecodeError, RecursionError):
        return None
    if not isinstance(entry, dict) or set(entry) != LOG_KEYS:
        return None
    if type(entry["index"]) is not int or not all(isinstance(entry[key], str) for key in LOG_KEYS - {"index"}):
        return None
    fields = {key: value for key, value in entry.items() if key != "entry_sha256"}
    if sha256_hex(canonical_json(fields)) != entry["entry_sha256"]:
        return None
    return entry
