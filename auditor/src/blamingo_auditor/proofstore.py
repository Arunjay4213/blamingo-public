"""The proofs kept in the vault's folder, and whether each still holds for the code as it is now.

The file is `proofs.json` in the vault's folder: the bytes of `vault.canonical_json` for `{"entries": [...]}`, one
entry per function and rule, sorted by module, function and rule. Each entry has the keys `module`, `function`, `rule`,
`key`, `lean_file`, `level`, `steps` (an object of `translation`, `statement`, `search`, `comparison` and
`property_check`, each a state by name) and `lean_version`; an entry stored after the strength step also has the key
`strength`, an object of `state` (a StrengthState by name), `refused`, `counted`, `dropped` and `not_tried`. An entry
without `strength`, as version 0.2 stored it, keeps its level and reads with `prove.STORED_BEFORE_THIS_CHECK`, and an
entry whose strength has that origin is written without the key.
A status is worked out from an entry and the current key, and is never stored.
"""

import hashlib
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from blamingo_auditor.prove import (
    STORED_BEFORE_THIS_CHECK, CompareState, LeanVerdict, Level, ProofAttempt, PropertyState, RepoFunction, SearchState,
    StatementState, Strength, StrengthOrigin, StrengthState, TranslationState, check_lean,
)
from blamingo_auditor.vault import canonical_json

PROOFS_FILE = "proofs.json"
ENTRY_KEYS = frozenset({"module", "function", "rule", "key", "lean_file", "level", "steps", "lean_version"})
STEP_KEYS = frozenset({"translation", "statement", "search", "comparison", "property_check"})
STRENGTH_KEY = "strength"
STRENGTH_KEYS = frozenset({"state", "refused", "counted", "dropped", "not_tried"})


class ProofStatus(StrEnum):
    """NeverChecked: no entry, or an entry made for other code that never reached Proved.
    Proved: an entry at Proved whose key equals the current key.
    NeedsUpdating: an entry at Proved whose key differs, because the function, something it calls, the rule or the Lean
    version changed.
    NotProved: an entry at the current key that is not Proved and whose comparison did not differ: no proof was found,
    the statement was refused, or the function was not tried.
    TranslationDiffers: an entry at the current key whose comparison was Differs."""

    NeverChecked = "NeverChecked"
    Proved = "Proved"
    NeedsUpdating = "NeedsUpdating"
    NotProved = "NotProved"
    TranslationDiffers = "TranslationDiffers"


@dataclass(frozen=True)
class StepStates:
    """The state each step of an attempt ended in."""

    translation: TranslationState
    statement: StatementState
    search: SearchState
    comparison: CompareState
    property_check: PropertyState


@dataclass(frozen=True)
class StoredProof:
    """One entry of `proofs.json`. `function` is the function's name in `module`; `key` is `key_of` the code and rule
    the attempt was made for; `lean_file` is the attempt's `lean_file`; `strength` is the attempt's `strength`, or
    `prove.STORED_BEFORE_THIS_CHECK` for an entry version 0.2 stored."""

    module: str
    function: str
    rule: str
    key: str
    lean_file: str
    level: Level
    steps: StepStates
    lean_version: str
    strength: Strength = STORED_BEFORE_THIS_CHECK


class NoEntry(LookupError):
    """The store holds no entry for that function and rule."""


def key_of(function_source: str, callee_sources: Mapping[str, str], rule: str, lean_version: str) -> str:
    """Return the SHA-256, in hex, of `vault.canonical_json` of
    `{"function": function_source, "callees": {name: source}, "rule": rule, "lean_version": lean_version}`.

    The order in which the callees are given does not change it; any change to a text does.
    """
    return hashlib.sha256(canonical_json({
        "function": function_source,
        "callees": dict(callee_sources),
        "rule": rule,
        "lean_version": lean_version,
    })).hexdigest()


def stored_of(attempt: ProofAttempt, key: str, lean_version: str) -> StoredProof:
    """Return the entry that records this attempt, made for this key with this Lean version."""
    return StoredProof(
        module=attempt.function.module,
        function=attempt.function.name,
        rule=attempt.rule,
        key=key,
        lean_file=attempt.lean_file,
        level=attempt.level,
        steps=StepStates(
            attempt.translation.state, attempt.statement.state, attempt.search.state, attempt.comparison.state,
            attempt.property_check.state,
        ),
        lean_version=lean_version,
        strength=attempt.strength,
    )


class ProofStore:
    """The proofs of one vault: the file `proofs.json` in the vault's folder."""

    def __init__(self, vault_folder: Path) -> None:
        """Name the vault's folder. A folder without `proofs.json` is a store with no entry, and nothing is written."""
        self._file = vault_folder / PROOFS_FILE

    def entries(self) -> tuple[StoredProof, ...]:
        """Every entry, as `proofs.json` holds them now, sorted by module, function and rule.

        A `proofs.json` that is not in the form above raises ValueError.
        """
        if not self._file.is_file():
            return ()
        try:
            document = json.loads(self._file.read_text(encoding="utf-8"))
            if set(document) != {"entries"} or type(document["entries"]) is not list:
                raise ValueError("the top level is not one object with the key entries")
            read = [_entry_of(fields) for fields in document["entries"]]
        except (ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError, RecursionError) as error:
            raise ValueError(f"{self._file} is not a proofs file: {error}") from None
        return tuple(sorted(read, key=_place))

    def entry(self, function: RepoFunction, rule: str) -> StoredProof:
        """The entry for the function (by module and name) and the rule. Raises NoEntry when there is none."""
        for stored in self.entries():
            if (stored.module, stored.function, stored.rule) == (function.module, function.name, rule):
                return stored
        raise NoEntry(f"No proof is stored for {function.module}.{function.name} and the rule {rule!r}.")

    def put(self, stored: StoredProof) -> None:
        """Write the entry into `proofs.json`, replacing the one for the same module, function and rule.

        The file is written beside and then renamed, so a reader never finds half of it.
        """
        kept = [entry for entry in self.entries() if _place(entry) != _place(stored)]
        entries = sorted([*kept, stored], key=_place)
        self._file.parent.mkdir(parents=True, exist_ok=True)
        beside = self._file.with_name(f".{PROOFS_FILE}.{os.getpid()}.writing")
        beside.write_bytes(canonical_json({"entries": [_fields_of(entry) for entry in entries]}))
        os.replace(beside, self._file)


def status(store: ProofStore, function: RepoFunction, rule: str, current_key: str) -> ProofStatus:
    """Work out the ProofStatus of the function and rule for the code as it is now, whose key is `current_key`."""
    try:
        stored = store.entry(function, rule)
    except NoEntry:
        return ProofStatus.NeverChecked
    if stored.key != current_key:
        return ProofStatus.NeedsUpdating if stored.level is Level.Proved else ProofStatus.NeverChecked
    if stored.level is Level.Proved:
        return ProofStatus.Proved
    if stored.steps.comparison is CompareState.Differs:
        return ProofStatus.TranslationDiffers
    return ProofStatus.NotProved


def recheck(store: ProofStore, function: RepoFunction, rule: str, lean: str) -> LeanVerdict:
    """Run Lean on the stored Lean file of the function and rule, with `prove.check_lean`, and say what it found.

    No model is asked. Raises NoEntry when the store holds no entry for them.
    """
    return check_lean(store.entry(function, rule).lean_file, lean).verdict


def _place(stored: StoredProof) -> tuple[str, str, str]:
    return stored.module, stored.function, stored.rule


def _fields_of(stored: StoredProof) -> dict:
    fields = {
        "module": stored.module,
        "function": stored.function,
        "rule": stored.rule,
        "key": stored.key,
        "lean_file": stored.lean_file,
        "level": stored.level.value,
        "steps": {
            "translation": stored.steps.translation.value,
            "statement": stored.steps.statement.value,
            "search": stored.steps.search.value,
            "comparison": stored.steps.comparison.value,
            "property_check": stored.steps.property_check.value,
        },
        "lean_version": stored.lean_version,
    }
    if stored.strength.origin is StrengthOrigin.Measured:
        fields[STRENGTH_KEY] = {
            "state": stored.strength.state.value,
            "refused": stored.strength.refused,
            "counted": stored.strength.counted,
            "dropped": stored.strength.dropped,
            "not_tried": stored.strength.not_tried,
        }
    return fields


def _entry_of(fields: dict) -> StoredProof:
    if set(fields) - {STRENGTH_KEY} != ENTRY_KEYS or set(fields["steps"]) != STEP_KEYS:
        raise ValueError(
            f"an entry does not have exactly the keys {sorted(ENTRY_KEYS)}, and {STRENGTH_KEY} or not, and steps "
            f"{sorted(STEP_KEYS)}"
        )
    texts = [fields[name] for name in ("module", "function", "rule", "key", "lean_file", "lean_version")]
    if any(type(text) is not str for text in texts):
        raise ValueError("a text of an entry is not a text")
    steps = fields["steps"]
    level = Level(fields["level"])
    return StoredProof(
        module=fields["module"],
        function=fields["function"],
        rule=fields["rule"],
        key=fields["key"],
        lean_file=fields["lean_file"],
        level=level,
        steps=StepStates(
            TranslationState(steps["translation"]),
            StatementState(steps["statement"]),
            SearchState(steps["search"]),
            CompareState(steps["comparison"]),
            PropertyState(steps["property_check"]),
        ),
        lean_version=fields["lean_version"],
        strength=_strength_of(fields[STRENGTH_KEY], level) if STRENGTH_KEY in fields else STORED_BEFORE_THIS_CHECK,
    )


def _strength_of(fields: dict, level: Level) -> Strength:
    if set(fields) != STRENGTH_KEYS:
        raise ValueError(f"a strength does not have exactly the keys {sorted(STRENGTH_KEYS)}")
    counts = [fields[name] for name in ("refused", "counted", "dropped", "not_tried")]
    if any(type(count) is not int or count < 0 for count in counts):
        raise ValueError("a count of a strength is not a whole number of at least 0")
    strength = Strength(StrengthState(fields["state"]), *counts, StrengthOrigin.Measured)
    consistent = {
        StrengthState.SaysSomething: 0 < strength.refused <= strength.counted,
        StrengthState.SaysNothing: strength.refused == 0 < strength.counted,
        StrengthState.NotMeasured: strength.refused == strength.counted == 0,
        StrengthState.TimedOut: strength.refused == 0,
        StrengthState.NotReached: not any(counts),
    }[strength.state]
    if not consistent:
        raise ValueError(f"a strength {strength.state} does not fit its counts {counts}")
    if level is Level.Proved and strength.state is not StrengthState.SaysSomething:
        raise ValueError(f"an entry at Proved has the strength {strength.state}, and Proved needs SaysSomething")
    return strength
