"""The signed record of one verdict.

A `BoundCertificate` names the repo, the base and head commits, and the hash of the workspace the verdict was about.
A `Certificate` is the form version 0.1 issued, which names none of them; it is kept so that such certificates can still
be read and verified, and `form_of` says which form a certificate is.
"""

import base64
import binascii
import json
from collections.abc import Sequence
from dataclasses import dataclass, fields, replace
from enum import StrEnum
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from blamingo_auditor.alterations import Edit, EditKind, EditsReport, EditsState, EditState, ScopeKind
from blamingo_auditor.lean import ProofState
from blamingo_auditor.prove import STORED_BEFORE_THIS_CHECK, Level, Strength, StrengthOrigin, StrengthState
from blamingo_auditor.questions import Decision
from blamingo_auditor.vault import ChosenFrom, canonical_json, tree_sha256
from blamingo_auditor.verdict import VerdictCause, VerdictState


class SignatureState(StrEnum):
    Valid = "Valid"
    Invalid = "Invalid"


class CertificateForm(StrEnum):
    """Bound: names the repo, the commits and the workspace's hash. IssuedByVersion0_1: names none of them, so it does
    not say which code the verdict was about."""

    Bound = "Bound"
    IssuedByVersion0_1 = "IssuedByVersion0_1"


class LeanCheck(StrEnum):
    """What Lean concluded about a proof record's file: Accepted, Rejected, CheckerMissing (Lean could not be run) or
    TimedOut (Lean was stopped at its time limit). It says nothing of the code; the record's level does."""

    Accepted = "Accepted"
    Rejected = "Rejected"
    CheckerMissing = "CheckerMissing"
    TimedOut = "TimedOut"


LEAN_CHECK_OF_PROOF_STATE = {
    ProofState.Proved: LeanCheck.Accepted,
    ProofState.Rejected: LeanCheck.Rejected,
    ProofState.CheckerMissing: LeanCheck.CheckerMissing,
    ProofState.TimedOut: LeanCheck.TimedOut,
}
PROOF_STATE_OF_LEAN_CHECK = {check: state for state, check in LEAN_CHECK_OF_PROOF_STATE.items()}


class ProofKey(StrEnum):
    """The key a proof record's LeanCheck is written under. LeanCheck: `lean_check`, by the LeanCheck's name, as every
    certificate since issue #600. State: `state`, by the name of its `lean.ProofState` (Accepted is `Proved`), as a
    certificate issued before it; such a record is written back so, so its signature still verifies."""

    LeanCheck = "LeanCheck"
    State = "State"


class NoRule(StrEnum):
    """Why a proof record names no rule: FileOnly, a Lean file given to `certify --proof` and checked alone, as version
    0.1 did, which is about no function of the repo."""

    FileOnly = "FileOnly"


class RuleOnInputs(StrEnum):
    """What the certificate records of a rule on the change's code at the generated inputs (review of 2026-12-12,
    A16). DidNotHold: the rule's predicate rejected an answer of the change's function (`prove.PropertyState.Broke`):
    in the file form the key `on_inputs`, `DidNotHold`. NotFoundBroken: nothing was found against it, written without
    the key, as every record was before the key existed. It is signed because it decides the conclusion of the check
    named Blamingo, as the verdict and its cause do."""

    DidNotHold = "DidNotHold"
    NotFoundBroken = "NotFoundBroken"


@dataclass(frozen=True)
class RuleLevel:
    """The rule a proof record is about, as its sentence, the level `prove.prove_rule` reached for it, and the strength
    of its proof as the stored entry records it.

    In the file form `strength` is the key `strength`, an object of `state`, `refused`, `counted`, `dropped` and
    `not_tried`, as in `proofs.json`. A strength whose origin is StoredBeforeThisCheck is written without the key, as
    version 0.2 wrote a record, and a record without the key reads with `prove.STORED_BEFORE_THIS_CHECK`.
    `chosen_from` says where the seal found the rule's function (issue #537): in the file form the key `chosen_from`,
    `AgreedShape`, for a function of the agreed shape, proved on the change's version; a record without the key is
    about a function of the base code, as every record was before the key existed.
    `on_inputs` is a RuleOnInputs.
    """

    rule: str
    level: Level
    strength: Strength = STORED_BEFORE_THIS_CHECK
    chosen_from: ChosenFrom = ChosenFrom.BaseCode
    on_inputs: RuleOnInputs = RuleOnInputs.NotFoundBroken


@dataclass(frozen=True)
class EditsRecord:
    """What the certificate records of the deliberate edits (`alterations.run_edits`): the report's state, the number
    of edits Noticed, Unnoticed, NotRun and NotValidPython, the number of test files left out, the number of changed
    paths no edit could be made in (the report's `not_edited`), and every Unnoticed edit, in the report's order.

    In the file form it is the key `edits`, an object of `state` (an EditsState by name), `noticed`, `unnoticed`,
    `not_run`, `not_valid_python`, `left_out`, `not_edited` and `unnoticed_edits`, a list of `path`, `scope_kind`,
    `scope`, `first_line`, `last_line` and `kind`. It is inside the signature.
    `not_reached` counts the NotReached edits and `timed_out` the TimedOut ones (issue #467); the file form has each key
    only when it is not 0, so a record of neither has the form it had before.
    A record whose state is NotRunIssuedBeforeThisCheck is written without the key, as version 0.2 wrote a
    certificate, and a bound certificate without the key reads with EDITS_ISSUED_BEFORE_THIS_CHECK.
    """

    state: EditsState
    noticed: int
    unnoticed: int
    not_run: int
    not_valid_python: int
    left_out: int
    not_edited: int
    unnoticed_edits: tuple[Edit, ...]
    not_reached: int = 0
    timed_out: int = 0


# Counts of EditsRecord whose key the file form has only when it is not 0 (issue #467).
OPTIONAL_EDIT_COUNTS = ("not_reached", "timed_out")
EDITS_ISSUED_BEFORE_THIS_CHECK = EditsRecord(EditsState.NotRunIssuedBeforeThisCheck, 0, 0, 0, 0, 0, 0, ())
EDITS_NO_BASE_WORKSPACE = EditsRecord(EditsState.NotRunNoBaseWorkspace, 0, 0, 0, 0, 0, 0, ())


def edits_record_of(report: EditsReport) -> EditsRecord:
    """The record of a report: its state, its counts, and its Unnoticed edits in order."""
    states = [edit.state for edit in report.edits]
    return EditsRecord(
        state=report.state,
        noticed=states.count(EditState.Noticed),
        unnoticed=states.count(EditState.Unnoticed),
        not_run=states.count(EditState.NotRun),
        not_valid_python=states.count(EditState.NotValidPython),
        left_out=len(report.left_out),
        not_edited=len(report.not_edited),
        unnoticed_edits=tuple(edit for edit in report.edits if edit.state is EditState.Unnoticed),
        not_reached=states.count(EditState.NotReached),
        timed_out=states.count(EditState.TimedOut),
    )


@dataclass(frozen=True)
class ProofRecord:
    """One proof Lean was asked to check: the theorem's name, the SHA-256 of the Lean file, what Lean concluded about
    the file, and the rule and the level it reached, or `NoRule.FileOnly` for a Lean file checked alone.

    In the file form `about` is the key `rule` (the sentence) and the key `level` (by name); a FileOnly record has
    neither, as version 0.1 wrote it, so a certificate of version 0.1 still verifies.
    `lean_check` is written under the key `written_as` names. A `lean.ProofState` given for it is taken as its
    LeanCheck (`LEAN_CHECK_OF_PROOF_STATE`).
    """

    theorem: str
    file_sha256: str
    lean_check: LeanCheck
    about: RuleLevel | NoRule = NoRule.FileOnly
    written_as: ProofKey = ProofKey.LeanCheck

    def __post_init__(self) -> None:
        if isinstance(self.lean_check, ProofState):
            object.__setattr__(self, "lean_check", LEAN_CHECK_OF_PROOF_STATE[self.lean_check])
        object.__setattr__(self, "lean_check", LeanCheck(self.lean_check))


@dataclass(frozen=True)
class Certificate:
    """What the auditor states about one change, and its signature.

    `signature` is the Ed25519 signature, in base64, over what `vault.canonical_json` gives for the object that
    `to_json` writes, without its `signature` key.
    """

    suite_sha256: str
    change_sha256: str
    ticket_id: str
    agent: str
    model: str
    answers: tuple[Decision, ...]
    verdict: VerdictState
    proofs: tuple[ProofRecord, ...]
    issued_at: str
    signature: str


@dataclass(frozen=True)
class BoundCertificate:
    """What the auditor states about one change of one repo, tied to the code it was about, and its signature.

    The fields of `Certificate`, and `repo` (as the caller names it, such as `owner/name`), `base_commit` and
    `head_commit` (the commits the change goes from and to) and `workspace_sha256` (`vault.tree_sha256` of the folder
    the sealed tests ran on). `answers` are the ones sealed with the suite. `edits` is the record of the deliberate
    edits. `cause` is the verdict's cause (issue #472): in the file form the key `cause`, by name, left out when it is
    NotGiven, so a certificate issued before the cause keeps its form and its signature, and reads as NotGiven.
    Every field but `signature` is signed.
    """

    suite_sha256: str
    change_sha256: str
    ticket_id: str
    agent: str
    model: str
    answers: tuple[Decision, ...]
    verdict: VerdictState
    proofs: tuple[ProofRecord, ...]
    issued_at: str
    repo: str
    base_commit: str
    head_commit: str
    workspace_sha256: str
    signature: str
    edits: EditsRecord = EDITS_ISSUED_BEFORE_THIS_CHECK
    cause: VerdictCause = VerdictCause.NotGiven


def generate_keys() -> tuple[str, str]:
    """Return a new Ed25519 key pair as two PEM texts: the private key (PKCS8, not encrypted), then the public key."""
    private_key = Ed25519PrivateKey.generate()
    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    public_pem = private_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return private_pem.decode("ascii"), public_pem.decode("ascii")


def issue(
    private_pem: str,
    *,
    suite_sha256: str,
    change_sha256: str,
    ticket_id: str,
    agent: str,
    model: str,
    answers: Sequence[Decision],
    verdict: VerdictState,
    proofs: Sequence[ProofRecord],
    issued_at: str,
) -> Certificate:
    """Return the certificate that holds these fields as given, signed with the private key.

    `issued_at` is the time as the caller gives it.
    A private key that cannot be read raises ValueError.
    """
    private_key = load_private_key(private_pem)
    unsigned = Certificate(
        suite_sha256=suite_sha256,
        change_sha256=change_sha256,
        ticket_id=ticket_id,
        agent=agent,
        model=model,
        answers=tuple(answers),
        verdict=VerdictState(verdict),
        proofs=tuple(proofs),
        issued_at=issued_at,
        signature="",
    )
    signature = private_key.sign(signed_bytes(unsigned))
    return replace(unsigned, signature=base64.b64encode(signature).decode("ascii"))


def issue_bound(
    private_pem: str,
    *,
    suite_sha256: str,
    change_sha256: str,
    ticket_id: str,
    agent: str,
    model: str,
    answers: Sequence[Decision],
    verdict: VerdictState,
    proofs: Sequence[ProofRecord],
    issued_at: str,
    repo: str,
    base_commit: str,
    head_commit: str,
    workspace_sha256: str,
    edits: EditsRecord = EDITS_ISSUED_BEFORE_THIS_CHECK,
    cause: VerdictCause = VerdictCause.NotGiven,
) -> BoundCertificate:
    """Return the bound certificate that holds these fields as given, signed with the private key.

    A private key that cannot be read raises ValueError.
    """
    private_key = load_private_key(private_pem)
    unsigned = BoundCertificate(
        suite_sha256=suite_sha256,
        change_sha256=change_sha256,
        ticket_id=ticket_id,
        agent=agent,
        model=model,
        answers=tuple(answers),
        verdict=VerdictState(verdict),
        proofs=tuple(proofs),
        issued_at=issued_at,
        repo=repo,
        base_commit=base_commit,
        head_commit=head_commit,
        workspace_sha256=workspace_sha256,
        signature="",
        edits=edits,
        cause=VerdictCause(cause),
    )
    signature = private_key.sign(signed_bytes(unsigned))
    return replace(unsigned, signature=base64.b64encode(signature).decode("ascii"))


def form_of(certificate: Certificate | BoundCertificate) -> CertificateForm:
    """Bound for a BoundCertificate, IssuedByVersion0_1 for a Certificate."""
    if isinstance(certificate, BoundCertificate):
        return CertificateForm.Bound
    return CertificateForm.IssuedByVersion0_1


def matches(certificate: Certificate | BoundCertificate, workspace: Path) -> bool:
    """Say whether `workspace` is the folder the verdict was about: its `vault.tree_sha256` is the certificate's
    `workspace_sha256`. A path that is not a folder is not that folder, and a certificate of version 0.1
    (`form_of` gives IssuedByVersion0_1) names no folder, so it matches none."""
    if form_of(certificate) is CertificateForm.IssuedByVersion0_1:
        return False
    if not Path(workspace).is_dir():
        return False
    return tree_sha256(workspace) == certificate.workspace_sha256


def verify(certificate: Certificate | BoundCertificate, public_pem: str) -> SignatureState:
    """Say whether the signature is the one the holder of the matching private key made over these exact fields.

    Invalid when any field differs from what was signed, when another key signed it, or when the signature is not
    base64 of a signature.
    A public key that cannot be read raises ValueError.
    """
    public_key = load_public_key(public_pem)
    try:
        signature = base64.b64decode(certificate.signature, validate=True)
        public_key.verify(signature, signed_bytes(certificate))
    except (binascii.Error, InvalidSignature, ValueError, TypeError, AttributeError):
        return SignatureState.Invalid
    return SignatureState.Valid


def to_json(certificate: Certificate | BoundCertificate) -> str:
    """Return the certificate as the text of one JSON object, the form it is stored and sent in.

    The keys are the field names, `edits` is left out when the record is EDITS_ISSUED_BEFORE_THIS_CHECK, and `cause`
    when it is NotGiven.
    `answers` is a list of `{"topic": ..., "choice": ...}`, `proofs` a list of
    `{"theorem": ..., "file_sha256": ..., "lean_check": ...}` (`state` for a record read with it, see ProofKey), and
    each state is written by its name.
    """
    return json.dumps(as_object(certificate), sort_keys=True, ensure_ascii=False)


def from_json(text: str) -> Certificate | BoundCertificate:
    """Return the certificate that `to_json` wrote as this text, equal to the one it was given: a BoundCertificate for
    the keys of one, and a Certificate for the keys version 0.1 wrote.

    Text that is not a certificate's JSON raises ValueError.
    """
    try:
        stored = json.loads(text)
        if not isinstance(stored, dict):
            raise ValueError("not a certificate: it is not a JSON object")
        optional = {}
        if set(stored) - OPTIONAL_BOUND_KEYS == BOUND_CERTIFICATE_KEYS:
            stored = dict(stored)
            if "edits" in stored:
                optional["edits"] = edits_record_from(stored.pop("edits"))
            if "cause" in stored:
                optional["cause"] = cause_from(stored.pop("cause"))
        if set(stored) not in (CERTIFICATE_KEYS, BOUND_CERTIFICATE_KEYS):
            raise ValueError("not a certificate: its keys are not the certificate's fields")
        texts = {key: stored[key] for key in set(stored) - {"answers", "proofs", "verdict"}}
        if not all(isinstance(value, str) for value in texts.values()):
            raise ValueError("not a certificate: a text field holds something else")
        if not isinstance(stored["answers"], list) or not isinstance(stored["proofs"], list):
            raise ValueError("not a certificate: `answers` or `proofs` is not a list")
        form = BoundCertificate if set(stored) == BOUND_CERTIFICATE_KEYS else Certificate
        return form(
            **texts,
            answers=tuple(Decision(**text_fields(answer, {"topic", "choice"})) for answer in stored["answers"]),
            verdict=VerdictState(stored["verdict"]),
            proofs=tuple(proof_record(proof) for proof in stored["proofs"]),
            **optional,
        )
    except (TypeError, KeyError, AttributeError, RecursionError) as error:
        raise ValueError(f"not a certificate: {error}") from error


CERTIFICATE_KEYS = frozenset(field.name for field in fields(Certificate))
# The keys a bound certificate has only when they say something: `edits` unless the record is
# EDITS_ISSUED_BEFORE_THIS_CHECK, and `cause` unless it is NotGiven.
OPTIONAL_BOUND_KEYS = frozenset({"edits", "cause"})
# The keys every bound certificate has.
BOUND_CERTIFICATE_KEYS = frozenset(field.name for field in fields(BoundCertificate)) - OPTIONAL_BOUND_KEYS
PROOF_KEYS = frozenset({"theorem", "file_sha256"})
RULE_KEYS = PROOF_KEYS | {"rule", "level"}
LEAN_CHECK_KEYS = {ProofKey.LeanCheck: "lean_check", ProofKey.State: "state"}


def as_object(certificate: Certificate | BoundCertificate) -> dict:
    stored = {
        field.name: getattr(certificate, field.name) for field in fields(certificate)
        if field.name not in OPTIONAL_BOUND_KEYS
    } | {
        "answers": [{"topic": answer.topic, "choice": answer.choice} for answer in certificate.answers],
        "verdict": str(certificate.verdict),
        "proofs": [proof_object(proof) for proof in certificate.proofs],
    }
    if isinstance(certificate, BoundCertificate) and certificate.edits != EDITS_ISSUED_BEFORE_THIS_CHECK:
        stored["edits"] = edits_object(certificate.edits)
    if isinstance(certificate, BoundCertificate) and certificate.cause != VerdictCause.NotGiven:
        stored["cause"] = str(certificate.cause)
    return stored


def cause_from(stored: object) -> VerdictCause:
    """The cause of its file form, a VerdictCause by name other than NotGiven; anything else raises ValueError."""
    if not isinstance(stored, str) or stored not in VerdictCause.__members__:
        raise ValueError("not a certificate: `cause` is not a cause by name")
    if stored == VerdictCause.NotGiven:
        raise ValueError("not a certificate: a written cause cannot be of a certificate without one")
    return VerdictCause(stored)


def edits_object(record: EditsRecord) -> dict:
    """The file form of a record, as EditsRecord describes it."""
    optional = {key: getattr(record, key) for key in OPTIONAL_EDIT_COUNTS if getattr(record, key)}
    return {
        "state": str(record.state),
        "noticed": record.noticed,
        "unnoticed": record.unnoticed,
        "not_run": record.not_run,
        "not_valid_python": record.not_valid_python,
        **optional,
        "left_out": record.left_out,
        "not_edited": record.not_edited,
        "unnoticed_edits": [
            {
                "path": edit.path, "scope_kind": str(edit.scope_kind), "scope": edit.scope,
                "first_line": edit.first_line, "last_line": edit.last_line, "kind": str(edit.kind),
            }
            for edit in record.unnoticed_edits
        ],
    }


def edits_record_from(stored: object) -> EditsRecord:
    """The record of its file form. Anything that is not that form raises ValueError."""
    # Each of OPTIONAL_EDIT_COUNTS is written only when it is not 0, so a record written before issue #467 keeps its form.
    optional = {key for key in OPTIONAL_EDIT_COUNTS if isinstance(stored, dict) and key in stored}
    record = checked_object(
        stored, {"state"}, {"noticed", "unnoticed", "not_run", "not_valid_python", "left_out", "not_edited", *optional},
        {"unnoticed_edits"},
    )
    if any(record[key] == 0 for key in optional):
        raise ValueError(f"not a certificate: each of {list(OPTIONAL_EDIT_COUNTS)} is written only when it is not 0")
    state = EditsState(record["state"])
    if state is EditsState.NotRunIssuedBeforeThisCheck:
        raise ValueError("not a certificate: a written record of the edits cannot be of a certificate without one")
    if not isinstance(record["unnoticed_edits"], list):
        raise ValueError("not a certificate: `unnoticed_edits` is not a list")
    unnoticed_edits = []
    for stored_edit in record["unnoticed_edits"]:
        edit = checked_object(stored_edit, {"path", "scope_kind", "scope", "kind"}, {"first_line", "last_line"})
        unnoticed_edits.append(Edit(
            path=edit["path"], scope_kind=ScopeKind(edit["scope_kind"]), scope=edit["scope"],
            first_line=edit["first_line"], last_line=edit["last_line"], kind=EditKind(edit["kind"]),
            state=EditState.Unnoticed,
        ))
    return EditsRecord(
        state=state,
        noticed=record["noticed"],
        unnoticed=record["unnoticed"],
        not_run=record["not_run"],
        not_valid_python=record["not_valid_python"],
        left_out=record["left_out"],
        not_edited=record["not_edited"],
        unnoticed_edits=tuple(unnoticed_edits),
        not_reached=record.get("not_reached", 0),
        timed_out=record.get("timed_out", 0),
    )


def strength_object(strength: Strength) -> dict:
    return {
        "state": str(strength.state), "refused": strength.refused, "counted": strength.counted,
        "dropped": strength.dropped, "not_tried": strength.not_tried,
    }


def strength_from(stored: object) -> Strength:
    strength = checked_object(stored, {"state"}, {"refused", "counted", "dropped", "not_tried"})
    return Strength(
        state=StrengthState(strength["state"]), refused=strength["refused"], counted=strength["counted"],
        dropped=strength["dropped"], not_tried=strength["not_tried"], origin=StrengthOrigin.Measured,
    )


def checked_object(stored: object, texts: set[str], counts: set[str], others: set[str] = frozenset()) -> dict:
    """An object of exactly these keys, whose texts are str and whose counts are whole numbers of 0 or more (never a
    bool); anything else raises ValueError."""
    if not isinstance(stored, dict) or set(stored) != texts | counts | others:
        raise ValueError(f"not a certificate: expected an object of the keys {sorted(texts | counts | others)}")
    if not all(isinstance(stored[key], str) for key in texts):
        raise ValueError(f"not a certificate: one of {sorted(texts)} is not a text")
    if not all(type(stored[key]) is int and stored[key] >= 0 for key in counts):
        raise ValueError(f"not a certificate: one of {sorted(counts)} is not a count")
    return stored


def proof_object(proof: ProofRecord) -> dict:
    stored = {"theorem": proof.theorem, "file_sha256": proof.file_sha256} | lean_check_object(proof)
    if isinstance(proof.about, RuleLevel):
        stored |= {"rule": proof.about.rule, "level": str(proof.about.level)}
        if proof.about.strength.origin is not StrengthOrigin.StoredBeforeThisCheck:
            stored["strength"] = strength_object(proof.about.strength)
        if proof.about.chosen_from is ChosenFrom.AgreedShape:
            stored["chosen_from"] = str(proof.about.chosen_from)
        if proof.about.on_inputs is RuleOnInputs.DidNotHold:
            stored["on_inputs"] = str(proof.about.on_inputs)
    return stored


def signed_bytes(certificate: Certificate | BoundCertificate) -> bytes:
    unsigned = as_object(certificate)
    del unsigned["signature"]
    return canonical_json(unsigned)


def text_fields(stored: object, keys: set[str]) -> dict[str, str]:
    if not isinstance(stored, dict) or set(stored) != keys or not all(isinstance(v, str) for v in stored.values()):
        raise ValueError(f"not a certificate: expected an object of the texts {sorted(keys)}")
    return stored


def lean_check_object(proof: ProofRecord) -> dict:
    if proof.written_as is ProofKey.State:
        return {LEAN_CHECK_KEYS[ProofKey.State]: str(PROOF_STATE_OF_LEAN_CHECK[proof.lean_check])}
    return {LEAN_CHECK_KEYS[ProofKey.LeanCheck]: str(proof.lean_check)}


def lean_check_from(stored: object) -> tuple[LeanCheck, ProofKey]:
    """The LeanCheck of a record and the key it was written under: exactly one of `lean_check`, by a LeanCheck's name,
    or `state`, by a `lean.ProofState`'s name. Anything else raises ValueError."""
    written = [key for key, name in LEAN_CHECK_KEYS.items() if isinstance(stored, dict) and name in stored]
    if len(written) != 1:
        raise ValueError("not a certificate: a proof record has neither or both of `lean_check` and `state`")
    [key] = written
    value = stored[LEAN_CHECK_KEYS[key]]
    names = LeanCheck.__members__ if key is ProofKey.LeanCheck else ProofState.__members__
    if not isinstance(value, str) or value not in names:
        raise ValueError(f"not a certificate: `{LEAN_CHECK_KEYS[key]}` is not one of {list(names)}")
    if key is ProofKey.State:
        return LEAN_CHECK_OF_PROOF_STATE[ProofState(value)], key
    return LeanCheck(value), key


def proof_record(stored: object) -> ProofRecord:
    lean_check, written_as = lean_check_from(stored)
    stored = {key: value for key, value in stored.items() if key != LEAN_CHECK_KEYS[written_as]}
    chosen_from = ChosenFrom.BaseCode
    if isinstance(stored, dict) and "chosen_from" in stored:
        if stored["chosen_from"] != ChosenFrom.AgreedShape:
            raise ValueError("not a certificate: `chosen_from` is not AgreedShape")
        stored = {key: value for key, value in stored.items() if key != "chosen_from"}
        chosen_from = ChosenFrom.AgreedShape
    on_inputs = RuleOnInputs.NotFoundBroken
    if isinstance(stored, dict) and "on_inputs" in stored:
        if stored["on_inputs"] != RuleOnInputs.DidNotHold:
            raise ValueError("not a certificate: `on_inputs` is not DidNotHold")
        stored = {key: value for key, value in stored.items() if key != "on_inputs"}
        on_inputs = RuleOnInputs.DidNotHold
    if isinstance(stored, dict) and set(stored) == RULE_KEYS | {"strength"}:
        proof = text_fields({key: stored[key] for key in RULE_KEYS}, RULE_KEYS)
        about = RuleLevel(rule=proof["rule"], level=Level(proof["level"]), strength=strength_from(stored["strength"]),
                          chosen_from=chosen_from, on_inputs=on_inputs)
    elif isinstance(stored, dict) and set(stored) == RULE_KEYS:
        proof = text_fields(stored, RULE_KEYS)
        about = RuleLevel(rule=proof["rule"], level=Level(proof["level"]), chosen_from=chosen_from,
                          on_inputs=on_inputs)
    elif chosen_from is ChosenFrom.AgreedShape or on_inputs is RuleOnInputs.DidNotHold:
        raise ValueError("not a certificate: `chosen_from` or `on_inputs` is in a record of no rule")
    else:
        proof = text_fields(stored, PROOF_KEYS)
        about = NoRule.FileOnly
    return ProofRecord(
        theorem=proof["theorem"], file_sha256=proof["file_sha256"], lean_check=lean_check, about=about,
        written_as=written_as,
    )


def load_private_key(private_pem: str) -> Ed25519PrivateKey:
    try:
        key = serialization.load_pem_private_key(private_pem.encode("ascii"), password=None)
    except (TypeError, UnicodeEncodeError, ValueError) as error:
        raise ValueError(f"the private key cannot be read: {error}") from error
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("the private key is not an Ed25519 key")
    return key


def load_public_key(public_pem: str) -> Ed25519PublicKey:
    try:
        key = serialization.load_pem_public_key(public_pem.encode("ascii"))
    except (TypeError, UnicodeEncodeError, ValueError) as error:
        raise ValueError(f"the public key cannot be read: {error}") from error
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("the public key is not an Ed25519 key")
    return key
