"""The three jobs a CI run of the vault repo does for one task (decision 206, C7): start, seal and judge.

What a job gives back is its open result, a JSON object: the command prints it and writes it to its one result file
outside the vault folder, and a coding agent reads it. Everything else stays in the vault folder, encrypted
(`sealedvault`). No open result holds a test's name, a line of a test outside its docstring, the canary, pytest's
output, a key, or the `detail` of a step or a verdict, which may quote the tests.

The task's private record is `sealedvault.put` under the task id, as `vault.canonical_json` of one of:
- `{"stage": "WaitingForAnswers", "read": <the object of TicketRead.to_json>, "shape": {"state": <a shape.ShapeState>,
  "proposal": [<shape.ShapeEntry.to_json>], "faults": [{"name", "fault", "detail"}]}}`, put by `start_job`; a record
  put before decision 214 has no `shape` and is read as ShapeState.NotGiven, and a read that is not ReadyForAnswers
  takes no proposal, so its `shape` is NotGiven too;
- `{"stage": "Sealed", "suite_sha256": ..., "answered_by": ..., "attempts_used": <int>, "authentication": ...}`, put
  by `seal_job` when the suite is sealed, and put again by `judge_job` with one more attempt before each run.
  `authentication` is HMAC-SHA256, in hex, of `vault.canonical_json` of the other four keys, keyed by
  `sealedvault.authentication_key` of the vault's private key. `put` needs only the public key, so without it anyone
  who holds the public key could put a record that names a suite of their own or sets the attempts back to 0.
  A record of a waiting task is put by `start_job`, which holds only the public key, so it has no authentication.

The private record of the proofs of one attempt is `sealedvault.put_proofs` under the task id and the attempt's
number, put by `judge_job` when a rule was tried (issue #544): the model's texts and Lean's output of every step, which
hold the change's code, so they are never open. The open result has only each step's state and the number of tries.

The log is the lasting fact of which tasks have a suite: a task id the log names is never started or sealed again,
even when its record is gone. Each job holds `sealedvault.record_locked` of its task while it takes and puts the
record: `start_job` and `seal_job` for the whole job, `judge_job` until the attempt is counted, so two jobs of one task
at once run one after the other and one attempt is never counted twice.

A task id is a name of `sealedvault.NAME_FORM`; any other raises TaskIdRefused before anything is read or written.
Keys are PEM texts the caller read from the environment; none is ever part of an open result or an error's text.
"""

import ast
import contextlib
import dataclasses
import errno
import hashlib
import hmac
import importlib.util
import json
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath

from blamingo_auditor import (
    alterations, certificate, personanswers, pipeline, prove, sealedvault, shape, standin, suitechecks,
)
from blamingo_auditor.inputs import OutsideScope, signature_of
from blamingo_auditor.lean_container import LeanNotIsolated
from blamingo_auditor.model import BudgetSpent, ModelReplyUnusable, ModelUnreachable, Spend
from blamingo_auditor.questions import Decision, ModelCall, OpenQuestion
from blamingo_auditor.runner import Runner
from blamingo_auditor.split_runner import SplitRunner, Transport
from blamingo_auditor.testwriter import CodeRuns, Refusal, writer_answers
from blamingo_auditor.vault import (
    SHA256_FORM, ChosenFrom, RuleToProve, SealedSuite, Specification, canonical_json, frozen_copy, listing_sha256,
    sha256_hex, tree_listing,
)
from blamingo_auditor.verdict import FeedbackLeak, VerdictState, decide, feedback, gives_the_attempt_back, seal_faults
from blamingo_auditor.workspacefiles import FileOutsideWorkspace, read_inside


class TaskIdRefused(ValueError):
    """A task id is not a name of `sealedvault.NAME_FORM`, so it could name a path outside the vault folder."""


class WorkspaceUnusable(ValueError):
    """A workspace given to `judge_job` cannot be copied to be tested. Nothing was counted or run."""


class TaskStage(StrEnum):
    """Where a task stands in its private record. WaitingForAnswers: read, not yet sealed. Sealed: its suite is
    sealed."""

    WaitingForAnswers = "WaitingForAnswers"
    Sealed = "Sealed"


@dataclass(frozen=True)
class WaitingTask:
    """The private record of a task that was read and waits for a person's answers, with what became of the proposed
    shape."""

    read: pipeline.TicketRead
    proposed: shape.ProposedShape


@dataclass(frozen=True)
class SealedTask:
    """The private record of a task whose suite is sealed: the suite's hash, who answered, and the attempts judged."""

    suite_sha256: str
    answered_by: str
    attempts_used: int


class StartState(StrEnum):
    """How `start_job` ended. ReadyForAnswers, NotAuditable and StepFailed are the `pipeline.ReadEnding` of the read.
    TaskAlreadyStarted: the vault holds a record for the task id, so nothing was read and nothing written.
    TaskAlreadyInTheLog: the vault's log names a suite sealed for the task id, so the task was started and sealed
    before, though its record is gone; nothing was read and nothing written.
    VaultLogBroken: the vault's log does not chain (`sealedvault.check`), so whether it names the task cannot be told;
    nothing was read and nothing written.
    VaultUnusable: a file or folder of the vault cannot be read or written (`sealedvault.VaultUnusable`).
    """

    ReadyForAnswers = "ReadyForAnswers"
    NotAuditable = "NotAuditable"
    StepFailed = "StepFailed"
    TaskAlreadyStarted = "TaskAlreadyStarted"
    TaskAlreadyInTheLog = "TaskAlreadyInTheLog"
    VaultLogBroken = "VaultLogBroken"
    VaultUnusable = "VaultUnusable"


class SealJobState(StrEnum):
    """How `seal_job` ended.

    Sealed: the suite was sealable and is sealed. Refused, AlreadyHoldsOnTheBase, ChecksCouldNotBeMade, NothingToTest
    and StepFailed: the `pipeline.SuiteEnding` of `write_from`, nothing sealed. WouldLeak: the suite's behaviour sentences would show part
    of the seal (`verdict.seal_faults`), nothing sealed. AnswersRefused: `personanswers.parse` refused the answers.
    TaskNotStarted: the vault holds no record for the task. TaskAlreadySealed: its record is Sealed.
    TaskNotReadyForAnswers: its record is a read whose ending is not ReadyForAnswers, so there is nothing to answer.
    TaskCannotBeRead: its record does not decrypt with the private key given, or is not a record of this module.
    KeysDoNotMatch: the record decrypts with the private key and the public key given is not its public key, so a
    suite sealed to it could not be opened with that private key; no model call was made.
    VaultLogBroken: the vault's log does not chain (`sealedvault.check`), so nothing could be sealed onto it; no
    model call was made.
    TaskAlreadyInTheLog: the log already names a suite sealed for the task id, so a second is never sealed; no model
    call was made.
    VaultUnusable: a file or folder of the vault cannot be read or written (`sealedvault.VaultUnusable`).
    Only Sealed changes the vault.
    """

    Sealed = "Sealed"
    Refused = "Refused"
    AlreadyHoldsOnTheBase = "AlreadyHoldsOnTheBase"
    ChecksCouldNotBeMade = "ChecksCouldNotBeMade"
    NothingToTest = "NothingToTest"
    StepFailed = "StepFailed"
    WouldLeak = "WouldLeak"
    AnswersRefused = "AnswersRefused"
    TaskNotStarted = "TaskNotStarted"
    TaskAlreadySealed = "TaskAlreadySealed"
    TaskNotReadyForAnswers = "TaskNotReadyForAnswers"
    TaskCannotBeRead = "TaskCannotBeRead"
    KeysDoNotMatch = "KeysDoNotMatch"
    VaultLogBroken = "VaultLogBroken"
    TaskAlreadyInTheLog = "TaskAlreadyInTheLog"
    VaultUnusable = "VaultUnusable"


class JudgeState(StrEnum):
    """How `judge_job` ended.

    Passed, Failed, CouldNotRun and TimedOut: the verdict of the sealed suite on the change. FeedbackWithheld: there is
    a verdict and `verdict.feedback` raised FeedbackLeak, so no feedback is given.
    NoAttemptLeft: the task has used the most attempts, so nothing ran.
    TaskNotStarted: no record for the task. TaskNotSealed: its record is WaitingForAnswers. TaskCannotBeRead: its
    record does not decrypt with the private key given, or is not a record of this module, which includes a Sealed
    record whose authentication does not hold for the private key. VaultUnusable: a file or folder of the vault cannot
    be read or written (`sealedvault.VaultUnusable`); nothing ran, and the attempt is counted only when the record was
    put before. SuiteCannotBeOpened:
    `sealedvault.open` refused the suite. SuiteOfAnotherTask: the suite the record names was sealed for another
    ticket id, so it is not this task's; nothing ran and nothing was counted.
    WorkspaceChangedDuringRun: a private copy of the workspace or the base workspace no longer had its hash after the
    run, as `certify` finds it, or could no longer be read to be hashed; no certificate.
    AgreedShapeMissing (decision 214): the suite holds an agreed shape and `shape.check_change` found the change
    without at least one agreed name as agreed; no sealed test ran, no attempt was counted, and there is no
    certificate.
    """

    Passed = "Passed"
    AgreedShapeMissing = "AgreedShapeMissing"
    Failed = "Failed"
    CouldNotRun = "CouldNotRun"
    TimedOut = "TimedOut"
    FeedbackWithheld = "FeedbackWithheld"
    NoAttemptLeft = "NoAttemptLeft"
    TaskNotStarted = "TaskNotStarted"
    TaskNotSealed = "TaskNotSealed"
    TaskCannotBeRead = "TaskCannotBeRead"
    SuiteCannotBeOpened = "SuiteCannotBeOpened"
    SuiteOfAnotherTask = "SuiteOfAnotherTask"
    WorkspaceChangedDuringRun = "WorkspaceChangedDuringRun"
    VaultUnusable = "VaultUnusable"


# The open result's `attempt` when the judge gave the attempt back (`verdict.gives_the_attempt_back`, issue #670); a
# result without the key counted its attempt, or, for AgreedShapeMissing and the states that run nothing, none.
ATTEMPT_GIVEN_BACK = "GivenBack"


RULES_SCHEMA = {
    "type": "object",
    "properties": {
        "rules": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"behaviour": {"type": "string"}, "function": {"type": "string"}},
                "required": ["behaviour", "function"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["rules"],
    "additionalProperties": False,
}


class NoRulesCall(StrEnum):
    """Why `seal_job` was given no call to choose the rules to prove. NotGiven: the caller has none, such as `job-seal`
    with a replies file without the key `rules`; no rule is chosen and the state is NotAsked."""

    NotGiven = "NotGiven"


class NoProving(StrEnum):
    """Why `judge_job` was given nothing to prove with. NotGiven: the caller has none; a suite with rules to prove then
    ends its proofs in ProofsState.ProvingNotGiven."""

    NotGiven = "NotGiven"


class RulesState(StrEnum):
    """How the choice of the rules to prove ended at `job-seal`.

    Chosen: the call answered, and the rules it chose that passed the checks of `rules_to_prove` are recorded; that
    may be none.
    NotAsked: no requirement of the read, or no simple function of the base code or of the agreed shape, or `seal_job`
    was given `NoRulesCall.NotGiven`, so no call was made.
    CapReached: the call was refused with `model.BudgetSpent`, since the job's `--cap-usd` was reached; no rule is
    recorded.
    ReplyUnusable: the reply is not of RULES_SCHEMA, or the call raised `model.ModelReplyUnusable`; no rule is recorded.
    ModelFailed: the call could not be made, `model.ModelUnreachable`; no rule is recorded.
    The suite is sealed in every state: a rule to prove adds to the sealed tests and never replaces them.
    """

    Chosen = "Chosen"
    NotAsked = "NotAsked"
    CapReached = "CapReached"
    ReplyUnusable = "ReplyUnusable"
    ModelFailed = "ModelFailed"


@dataclass(frozen=True)
class RulesChoice:
    """The rules to prove `rules_to_prove` chose, in the order of the read's requirements, and how the choice ended."""

    state: RulesState
    rules: tuple[RuleToProve, ...]


class ProofsState(StrEnum):
    """How the proofs of a `judge_job` ended.

    NoRuleToProve: the sealed suite holds no rule to prove, so nothing was tried and no call was made.
    VerdictNotPassed: the verdict is not Passed, so nothing was tried and no call was made.
    Tried: every rule of the suite was tried to its end; each has its level.
    CapReached: a call was refused with `model.BudgetSpent`, since the job's `--cap-usd` was reached; the rules tried
    to their end before it have their levels, and the rest have none.
    LeanMissing: `prove.find_lean` found no Lean program, so nothing was tried and no call was made.
    LeanNotIsolated: the change's code runs in containers and Lean could not be run in one (issue #636): there is no
    docker, the image is missing, or Lean does not run on it. Lean is then never run on a model's text, and no call is
    made. Should a container fail to start once the rules are being tried, as for CapReached, the rules tried to their
    end before it have their levels, and the rest have none.
    ProvingNotGiven: the suite holds rules to prove and `judge_job` was given `NoProving.NotGiven`, so nothing was
    tried.
    ModelFailed: a call raised `model.ModelReplyUnusable` or `model.ModelUnreachable`; as for CapReached, the rules
    tried to their end before it have their levels, and the rest have none.
    TimeBudgetReached: the judge's time budget ended before a rule was started; as for CapReached, the rules tried
    to their end before it have their levels, and the rest have none.
    """

    NoRuleToProve = "NoRuleToProve"
    VerdictNotPassed = "VerdictNotPassed"
    Tried = "Tried"
    CapReached = "CapReached"
    LeanMissing = "LeanMissing"
    LeanNotIsolated = "LeanNotIsolated"
    ProvingNotGiven = "ProvingNotGiven"
    ModelFailed = "ModelFailed"
    TimeBudgetReached = "TimeBudgetReached"


# Issue #467. Each edit's run is stopped after this many times what the sealed run on the change took, plus the margin,
# and never later than the judge's --timeout, so an edit that makes the code hang costs minutes, not the whole run.
EDIT_TIMEOUT_FACTOR = 3
EDIT_TIMEOUT_MARGIN_S = 30.0
# Kept for the proofs out of the judge's time budget when the suite has rules to prove: no edit starts in it.
PROOFS_RESERVE_S = 600.0


@dataclass(frozen=True)
class JudgeBudget:
    """How long a `judge_job` may take and how it spends that time (issue #467).

    `whole_s`: seconds from the start of `judge_job`, or None for no limit. No deliberate edit starts after `whole_s`
    less PROOFS_RESERVE_S when the suite has rules to prove (else after `whole_s`), and no proof starts after `whole_s`.
    The sealed run on the change is bounded by the job's `timeout_s` alone, so its verdict always comes.
    `edit_workers`: how many deliberate edits run at once.
    `clock`: seconds that only go forward, `time.monotonic` unless a test gives its own.
    """

    whole_s: float | None = None
    edit_workers: int = 1
    clock: Callable[[], float] = time.monotonic


RAN_EDIT_STATES = (alterations.EditState.Noticed, alterations.EditState.Unnoticed)


def edit_timeout(timeout_s: float, sealed_run_s: float) -> float:
    """The time each edit's run is stopped after: EDIT_TIMEOUT_FACTOR times the sealed run on the change, plus
    EDIT_TIMEOUT_MARGIN_S, and never more than `timeout_s`."""
    return min(timeout_s, EDIT_TIMEOUT_FACTOR * sealed_run_s + EDIT_TIMEOUT_MARGIN_S)


@dataclass(frozen=True)
class Proving:
    """What the proofs of a `judge_job` use.

    `model` answers every prompt of `prove.prove_rule`; a model call of `model.messages_call` raises
    `model.BudgetSpent` once the job's `--cap-usd` is reached. `spend` is the ledger that call records in, so the
    proofs' spend can be told. `transport` starts the subjects of `prove.compare` and of the strength and property
    checks: the transport of the job's split runner, so the change's function never runs in the job's process.
    `lean_image` is the image, named by digest, that Lean runs in under `docker_transport` (`prove.lean_for`).
    """

    model: ModelCall
    spend: Spend
    transport: Transport
    lean_image: str | None = None


class FunctionState(StrEnum):
    """What `prove_rules` found of a rule's function in the change's code before it tried the rule (issue #537).

    Tried: the function is in the change's code and within what can be proved, and `prove.prove_rule` ran on it.
    NotInTheChange: the change's code has no such function at the top level of the module (`prove.FunctionNotFound`).
    OutsideTheWorkspace: the module, or a module it reads, is a link to a file outside the workspace
    (`prove.ModuleOutsideWorkspace`).
    NotAsAgreed: a rule ChosenFrom.AgreedShape whose function the change did not make as agreed: no entry of the
    suite's agreed shape names it, or `shape.check_change` finds the entry not met. `judge_job` ends
    AgreedShapeMissing before any run when the change lacks the agreed shape, so it meets this only when the change
    meets the shape and a rule names a function the shape does not give.
    NotSimple: the change's function is outside what can be proved (`prove.signature_in_scope`): a parameter or the
    result of a type `inputs.type_of` refuses, or the code declares `global` or `nonlocal`, which a signature alone
    could not show at the seal.
    Each state but Tried gives the rule the level BehaviourTested with no model call. None is ever a verdict.
    """

    Tried = "Tried"
    NotInTheChange = "NotInTheChange"
    OutsideTheWorkspace = "OutsideTheWorkspace"
    NotAsAgreed = "NotAsAgreed"
    NotSimple = "NotSimple"


class RulesOnInputs(StrEnum):
    """What the proofs of a `judge_job` found of the ticket's rules on the change's code at the generated inputs
    (review of 2026-12-12, A16).

    RuleDidNotHold: for at least one rule, the property check ran the change's function on the generated inputs and
    the rule's predicate rejected an answer (`prove.PropertyState.Broke`). It is evidence, not proof, that the change
    breaks a rule of the ticket: the predicate is a model's reading of the rule's sentence. The verdict stays the
    sealed tests' own; the certificate records the rule as `certificate.RuleOnInputs.DidNotHold`, and the server
    posts the check named Blamingo `action_required`, so a person looks before the change merges.
    NoneDidNotHold: no rule's predicate rejected an answer: each rule tried is Proved, PropertyTested, or was not
    checked on inputs (its translation differing from the code, `prove.CompareState.Differs`, is not evidence that the
    code breaks the rule), or no rule was tried.
    """

    RuleDidNotHold = "RuleDidNotHold"
    NoneDidNotHold = "NoneDidNotHold"


@dataclass(frozen=True)
class RuleProved:
    """One rule to prove of the sealed suite, what was found of its function in the change's code, and the attempt at
    it: `prove.prove_rule`'s when the function is Tried, `prove.not_tried` with the reason otherwise."""

    rule: RuleToProve
    attempt: prove.ProofAttempt
    function_state: FunctionState


@dataclass(frozen=True)
class ProofsRun:
    """The proofs of a `judge_job`: how they ended, each rule tried to its end in the suite's order, the spend in
    US dollars the proofs' calls recorded in `Proving.spend`, and `prove.lean_version` of the Lean they ran, empty when
    no rule was Tried, since the version is read before the first."""

    state: ProofsState
    proved: tuple[RuleProved, ...]
    spend_usd: float
    lean_version: str = ""
    # Why, for a LeanNotIsolated: the setup's fault, with nothing of a model's text, so it may go to the job's log.
    detail: str = ""


class ProofsRecordState(StrEnum):
    """Whether `judge_job` kept the private record of its proofs (issue #544): the model's texts and Lean's output of
    every step, which hold the change's code, so they go to the vault, encrypted, and never to the open result.

    Kept: put with `sealedvault.put_proofs` under the task and the attempt.
    NothingTried: no rule was tried, so there is nothing to keep.
    VaultUnusable: the vault could not be written; the verdict, the certificate and the open proofs stand.
    """

    Kept = "Kept"
    NothingTried = "NothingTried"
    VaultUnusable = "VaultUnusable"


def rules_to_prove(
    read: pipeline.TicketRead, base_workspace: Path, call: ModelCall, roots: Sequence[str],
    agreed_shape: Sequence[shape.ShapeEntry],
) -> RulesChoice:
    """Choose, with one model call held to RULES_SCHEMA, the requirements of the read that are exact rules about one
    simple function of the base code or of the agreed shape.

    A function of the agreed shape is offered by its name and signature alone, since the change that adds or changes
    it does not exist yet (issue #537): every entry of the kind function whose signature `inputs.signature_of`
    accepts as the signature of a def (every parameter and the result annotated with a type it handles, and no
    `*args`, `**kwargs` or keyword-only parameter). Whether its code declares `global` or `nonlocal` can only be read
    from the change, so the judge checks that (`prove_rules`). Its rules are ChosenFrom.AgreedShape, and a function of
    the base code the agreed shape names is offered by its agreed signature only, since the change alters it.
    A function of the base code is offered when it is defined at the top level of a module of the read's files in
    `base_workspace`, a
    module whose file, and the files of the modules it reads, are inside it once links are resolved, and
    `prove.prove_rule` would try it: `inputs.signature_of` accepts its source, and neither it nor a function it calls
    declares `global` or `nonlocal`. `roots` are the import roots of `import_roots`, as the checks at the seal read
    them: a module is named by its dotted name under the deepest root that holds it (`prove.module_name`), so a file
    `server/src/blamingo_server/github.py` under the root `server/src` is `blamingo_server.github`, and it and the
    modules it imports are read through the roots (issue #459). A requirement is offered when its kind is Requirement. With nothing to offer on
    either side no call is made, and the state is NotAsked.
    The prompt holds the offered requirements, by behaviour name and sentence, the offered functions' sources, and the
    offered functions of the agreed shape by their names and signatures. The reply is
    `{"rules": [{"behaviour": <name>, "function": "<dotted module>.<name>"}]}`.
    A rule whose behaviour or function was not offered is dropped, and so is a second rule of the same behaviour; each
    rule kept is a `RuleToProve` with the requirement's sentence as `rule` and where its function was offered from.
    The behaviour names are those `job-seal` gives in `behaviours`: `R1`, `R2` and on for the requirements in order.
    Never raises for the call: `model.BudgetSpent` is CapReached, `model.ModelReplyUnusable` or an unreadable reply
    is ReplyUnusable, and `model.ModelUnreachable` is ModelFailed, each with no rule.
    """
    given_alone = [requirement for requirement in read.requirements if requirement not in read.overlapping_a_choice]
    sentences = {answer.name: answer.text for answer in writer_answers(given_alone, ())}
    files = read.prepared.files if read.prepared is not None else ()
    agreed = _simple_agreed_functions(agreed_shape)
    functions = {
        dotted: source for dotted, source in _simple_functions(base_workspace, files, roots).items()
        if dotted not in agreed
    }
    if not sentences or not (functions or agreed):
        return RulesChoice(RulesState.NotAsked, ())
    offered = []
    if functions:
        offered.append("The functions of the code before the change:\n" + "\n".join(
            f"`{dotted}`:\n```python\n{source}```" for dotted, source in functions.items()
        ))
    if agreed:
        offered.append(
            "The functions the change will add or change, as the person agreed them; their code does not exist yet, "
            "so each is given by its name and signature:\n"
            + "\n".join(f"`{dotted}{entry.signature}` ({entry.change.value})" for dotted, entry in agreed.items())
        )
    prompt = "\n\n".join([
        "Below are requirements of a ticket, each a sentence of the ticket, and functions. Choose each requirement "
        "that is an exact rule about one of these functions: a statement about the function's arguments and its "
        "result, or the exception it raises, that holds for every call and could be proved as a theorem. Leave out a "
        "requirement about anything else, such as other code, files, output, messages or how the work is done. Name "
        "at most one function per requirement.",
        "The requirements:\n" + "\n".join(f"{name}: {sentence}" for name, sentence in sentences.items()),
        *offered,
        'Reply with JSON only: {"rules": [{"behaviour": "<requirement name such as R1>", "function": '
        '"<dotted module>.<function name>"}]}, and an empty list when no requirement is such a rule.',
    ])
    try:
        reply = call(prompt)
    except BudgetSpent:
        return RulesChoice(RulesState.CapReached, ())
    except ModelReplyUnusable:
        return RulesChoice(RulesState.ReplyUnusable, ())
    except ModelUnreachable:
        return RulesChoice(RulesState.ModelFailed, ())
    try:
        chosen = _chosen_rules(reply)
    except (ValueError, RecursionError):
        return RulesChoice(RulesState.ReplyUnusable, ())
    kept: dict[str, RuleToProve] = {}
    for behaviour, dotted in chosen:
        if behaviour in sentences and (dotted in functions or dotted in agreed) and behaviour not in kept:
            module, _, name = dotted.rpartition(".")
            chosen_from = ChosenFrom.AgreedShape if dotted in agreed else ChosenFrom.BaseCode
            kept[behaviour] = RuleToProve(behaviour, sentences[behaviour], module, name, chosen_from)
    return RulesChoice(RulesState.Chosen, tuple(kept[name] for name in sentences if name in kept))


def _simple_agreed_functions(agreed_shape: Sequence[shape.ShapeEntry]) -> dict[str, shape.ShapeEntry]:
    """`<dotted module>.<name>` to each entry of the agreed shape of the kind function whose signature
    `inputs.signature_of` accepts, in the order agreed."""
    found = {}
    for entry in agreed_shape:
        if entry.kind is not shape.ShapeKind.Function:
            continue
        _, name = entry.module_and_qualified()
        try:
            signature_of(f"def {name}{entry.signature}:\n    pass\n")
        except OutsideScope:
            continue
        found[entry.name] = entry
    return found


def _simple_functions(base_workspace: Path, files: Sequence[str], roots: Sequence[str]) -> dict[str, str]:
    """`<dotted module>.<name>` to the source of each top-level function of the files' Python modules that
    `prove.prove_rule` would try, in the order of the files and of the functions in each. A module is named and read
    through the import roots (`prove.module_name`)."""
    found = {}
    for path in files:
        relative = PurePosixPath(path)
        if relative.suffix != ".py" or not (base_workspace / relative).is_file():
            continue
        module = prove.module_name(base_workspace, path, roots)
        if module is None:
            continue
        try:
            tree = ast.parse(importlib.util.decode_source(read_inside(base_workspace, base_workspace / relative)))
        except (OSError, SyntaxError, ValueError, FileOutsideWorkspace):
            continue
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            try:
                sources = prove.read_function(prove.RepoFunction(base_workspace, module, node.name, tuple(roots)))
                prove.signature_in_scope(sources)
            except (prove.FunctionNotFound, OutsideScope):
                continue
            found[f"{module}.{node.name}"] = sources.source
    return found


def _chosen_rules(reply: str) -> list[tuple[str, str]]:
    """The behaviour and the function of each rule of a reply of RULES_SCHEMA. Raises ValueError for any other reply."""
    stored = pipeline.json_with_each_key_once(reply)
    if not isinstance(stored, dict) or set(stored) != {"rules"} or not isinstance(stored["rules"], list):
        raise ValueError("not a reply of RULES_SCHEMA")
    chosen = []
    for rule in stored["rules"]:
        if not isinstance(rule, dict) or set(rule) != {"behaviour", "function"} \
                or not all(isinstance(text, str) for text in rule.values()):
            raise ValueError("not a reply of RULES_SCHEMA")
        chosen.append((rule["behaviour"], rule["function"]))
    return chosen


def prove_rules(
    suite: SealedSuite, tested: Path, verdict: VerdictState, proving: Proving | NoProving, roots: Sequence[str],
    deadline: float | None = None, clock: Callable[[], float] = time.monotonic,
) -> ProofsRun:
    """Prove each rule of the suite's `rules_to_prove` on the change's version of its function, after a Passed verdict.

    `tested` is the private copy of the workspace the verdict was reached on, and `roots` the import roots of
    `import_roots`, as `rules_to_prove` named the rule's module by. In the suite's order, each rule's function is
    first read from `tested` through `prove.read_function`, which refuses a file outside the workspace, and given a
    FunctionState (`_function_state`): a rule ChosenFrom.AgreedShape is about a function whose code did not exist at
    the seal, so this is where its code is first read and checked. A Tried function runs
    `prove.prove_rule(proving.model, RepoFunction(tested, rule.module, rule.function, roots), rule.rule, lean=...,
    transport=proving.transport, deadline=deadline, clock=clock)` with the Lean program of `prove.find_lean`, so no
    later try of a step starts once the deadline has passed; any other state is not an error, and gives the rule
    `prove.not_tried` with the reason as the translation's detail, the level BehaviourTested.
    The state is NoRuleToProve, VerdictNotPassed, ProvingNotGiven (for `NoProving.NotGiven`) or LeanMissing (no Lean
    found) before anything is tried, in that order of checks; LeanMissing too when `lean --version`, read before the
    first Tried rule for the private record, cannot be run, the rules before it keeping their levels; LeanNotIsolated
    when `prove.lean_for` raised it there, or `prove.prove_rule` later; CapReached when a
    call raised `model.BudgetSpent`, and ModelFailed when one raised `model.ModelReplyUnusable` or
    `model.ModelUnreachable`, the rule being tried then left out; TimeBudgetReached when `clock` had passed `deadline`
    (None for none) before a rule was started; and Tried otherwise.
    `spend_usd` is what `proving.spend` recorded during this call.
    No process the proofs start holds a key of the job: `prove` gives every process it starts only the variables of
    `runner.PLAIN_VARIABLES`, so a subject started through `local_transport` gets no more, and one started through
    `docker_transport` gets no variable of the host. Under `docker_transport` Lean runs on a model's text only in
    containers too, of `proving.lean_image` (`lean_container`, issue #636), since the processes above the auditor
    hold the keys.
    """
    if not suite.rules_to_prove:
        return ProofsRun(ProofsState.NoRuleToProve, (), 0.0)
    if verdict is not VerdictState.Passed:
        return ProofsRun(ProofsState.VerdictNotPassed, (), 0.0)
    if proving is NoProving.NotGiven:
        return ProofsRun(ProofsState.ProvingNotGiven, (), 0.0)
    try:
        program = prove.find_lean()
    except prove.LeanMissing:
        return ProofsRun(ProofsState.LeanMissing, (), 0.0)
    spent_before = proving.spend.total_usd
    proved: list[RuleProved] = []
    state = ProofsState.Tried
    version = detail = ""
    for rule in suite.rules_to_prove:
        if deadline is not None and clock() >= deadline:
            state = ProofsState.TimeBudgetReached
            break
        function = prove.RepoFunction(tested, rule.module, rule.function, tuple(roots))
        function_state, why = _function_state(suite, rule, function)
        if function_state is not FunctionState.Tried:
            proved.append(RuleProved(rule, prove.not_tried(function, rule.rule, why), function_state))
            continue
        if not version:
            try:
                version = prove.lean_version(program)
                lean = prove.lean_for(proving.transport, program, version, proving.lean_image)
            except prove.LeanMissing:
                state = ProofsState.LeanMissing
                break
            except LeanNotIsolated as why_not:
                state, detail = ProofsState.LeanNotIsolated, str(why_not)
                break
        try:
            attempt = prove.prove_rule(
                proving.model, function, rule.rule, lean=lean, transport=proving.transport, deadline=deadline,
                clock=clock,
            )
        except BudgetSpent:
            state = ProofsState.CapReached
            break
        except (ModelReplyUnusable, ModelUnreachable):
            state = ProofsState.ModelFailed
            break
        except LeanNotIsolated as why_not:
            state, detail = ProofsState.LeanNotIsolated, str(why_not)
            break
        proved.append(RuleProved(rule, attempt, function_state))
    return ProofsRun(state, tuple(proved), proving.spend.total_usd - spent_before, version, detail)


def _function_state(suite: SealedSuite, rule: RuleToProve, function: prove.RepoFunction) -> tuple[FunctionState, str]:
    """The FunctionState of a rule's function in the change's code, and the reason for any state but Tried."""
    if rule.chosen_from is ChosenFrom.AgreedShape:
        named = f"{rule.module}.{rule.function}"
        agreed = [
            entry for entry in suite.agreed_shape if entry.name == named and entry.kind is shape.ShapeKind.Function
        ]
        if not agreed:
            return FunctionState.NotAsAgreed, f"The suite's agreed shape gives no function {named}."
        differences = shape.check_change(agreed, function.workspace, function.import_roots)
        if differences:
            return FunctionState.NotAsAgreed, differences[0].detail
    try:
        prove.signature_in_scope(prove.read_function(function))
    except prove.ModuleOutsideWorkspace as outside:
        return FunctionState.OutsideTheWorkspace, str(outside)
    except prove.FunctionNotFound as missing:
        return FunctionState.NotInTheChange, str(missing)
    except OutsideScope as outside:
        return FunctionState.NotSimple, outside.detail
    return FunctionState.Tried, ""


LEAN_CHECK_OF_SEARCH = {
    prove.SearchState.Found: certificate.LeanCheck.Accepted,
    prove.SearchState.NoneFound: certificate.LeanCheck.Rejected,
    prove.SearchState.NotReached: certificate.LeanCheck.Rejected,
    prove.SearchState.CheckerMissing: certificate.LeanCheck.CheckerMissing,
}


def _proof_record(proved: RuleProved) -> certificate.ProofRecord:
    """The certificate's record of one rule tried: `prove.THEOREM`, the SHA-256 of the attempt's `lean_file`, the
    LeanCheck of its search, and the rule's sentence, level, strength and where its function was chosen from. A rule
    not tried, or whose statement Lean did not accept, is Rejected: its level, BehaviourTested, says that no proof was
    checked. A rule whose predicate rejected an answer of the change's function is `certificate.RuleOnInputs.DidNotHold`."""
    attempt = proved.attempt
    on_inputs = (certificate.RuleOnInputs.DidNotHold if _did_not_hold(proved)
                 else certificate.RuleOnInputs.NotFoundBroken)
    return certificate.ProofRecord(
        prove.THEOREM,
        sha256_hex(attempt.lean_file.encode("utf-8")),
        LEAN_CHECK_OF_SEARCH[attempt.search.state],
        certificate.RuleLevel(proved.rule.rule, attempt.level, attempt.strength, proved.rule.chosen_from, on_inputs),
    )


def _did_not_hold(proved: RuleProved) -> bool:
    return proved.attempt.property_check.state is prove.PropertyState.Broke


def rules_on_inputs(proofs: ProofsRun) -> RulesOnInputs:
    return RulesOnInputs.RuleDidNotHold if any(map(_did_not_hold, proofs.proved)) else RulesOnInputs.NoneDidNotHold


def _rules_not_held(proofs: ProofsRun) -> list[dict]:
    """Each rule whose predicate rejected an answer of the change's function, for the open result: its behaviour
    sentence, the rule, the function, and the inputs it was rejected on with the function's answer to each. The inputs
    are generated from the change's code, never a sealed test's."""
    return [
        {
            "behaviour": proved.rule.behaviour, "rule": proved.rule.rule,
            "function": f"{proved.rule.module}.{proved.rule.function}",
            "inputs": [{"arguments": list(broken.arguments), "answer": prove.answer_fields(broken.answer)}
                       for broken in proved.attempt.property_check.broken],
        }
        for proved in proofs.proved if _did_not_hold(proved)
    ]


def _steps_of(attempt: prove.ProofAttempt) -> dict:
    """Each step's state by name, for the open result: states only, never a text of the model or Lean's output."""
    return {
        "translation": attempt.translation.state, "statement": attempt.statement.state,
        "search": attempt.search.state, "comparison": attempt.comparison.state,
        "property_check": attempt.property_check.state, "strength": attempt.strength.state,
    }


def _tries_of(attempt: prove.ProofAttempt) -> dict:
    """How many times each Lean step asked the model, for the open result."""
    return {
        "translation": len(attempt.translation.tries), "statement": len(attempt.statement.tries),
        "proof": attempt.search.attempts_made,
    }


def _private_proof(proved: RuleProved) -> dict:
    """One rule tried, as the private record of the proofs keeps it: every text of the model and Lean's output about
    each, which hold the change's code, and the Lean file whose SHA-256 the certificate's proof record holds."""
    rule, attempt = proved.rule, proved.attempt
    comparison, property_check, strength = attempt.comparison, attempt.property_check, attempt.strength

    def tried(tries: Sequence[prove.StepTry]) -> list[dict]:
        return [{"text": one.text, "detail": one.detail} for one in tries]

    return {
        "behaviour": rule.behaviour, "rule": rule.rule, "function": f"{rule.module}.{rule.function}",
        "function_state": proved.function_state, "level": attempt.level,
        "translation": {"state": attempt.translation.state, "detail": attempt.translation.detail,
                        "tries": tried(attempt.translation.tries)},
        "statement": {"state": attempt.statement.state, "detail": attempt.statement.detail,
                      "tries": tried(attempt.statement.tries)},
        "search": {"state": attempt.search.state, "tries": [
            {"text": proof, "detail": output}
            for proof, output in zip(attempt.search.proofs, attempt.search.lean_outputs, strict=True)
        ]},
        "comparison": {"state": comparison.state, "inputs_compared": comparison.inputs_compared,
                       "detail": comparison.detail, "differences": [
                           {"arguments": list(difference.arguments), "real": prove.answer_fields(difference.real),
                            "translation": prove.answer_fields(difference.translation)}
                           for difference in comparison.differences
                       ]},
        "property_check": {"state": property_check.state, "predicate": property_check.predicate,
                           "inputs_checked": property_check.inputs_checked, "detail": property_check.detail,
                           "broken": [{"arguments": list(broken.arguments), "answer": prove.answer_fields(broken.answer)}
                                      for broken in property_check.broken]},
        "strength": {"state": strength.state, "refused": strength.refused, "counted": strength.counted,
                     "dropped": strength.dropped, "not_tried": strength.not_tried},
        "lean_file": attempt.lean_file,
        "lean_file_sha256": sha256_hex(attempt.lean_file.encode("utf-8")),
    }


def _proofs_kept(
    vault: Path, task_id: str, attempt: int, head_commit: str, proofs: ProofsRun, private_key: str,
) -> ProofsRecordState:
    """Put the private record of the proofs of one attempt with `sealedvault.put_proofs`, encrypted to the vault's
    public key: `vault.canonical_json` of `task`, `attempt`, `head_commit`, `lean_version`, `proofs_state` and
    `proofs`, each rule tried as `_private_proof` gives it."""
    if not proofs.proved:
        return ProofsRecordState.NothingTried
    record = {
        "task": task_id, "attempt": attempt, "head_commit": head_commit, "lean_version": proofs.lean_version,
        "proofs_state": proofs.state, "proofs": [_private_proof(proved) for proved in proofs.proved],
    }
    try:
        sealedvault.put_proofs(vault, task_id, attempt, canonical_json(record), sealedvault.public_key_of(private_key))
    except sealedvault.VaultUnusable:
        return ProofsRecordState.VaultUnusable
    return ProofsRecordState.Kept


def _chosen_from_key(rule: RuleToProve) -> dict:
    """The key `chosen_from` of an open result's rule: present only for ChosenFrom.AgreedShape, as in the suite's blob
    and the certificate, so the open result of a rule about the base code keeps the form it had before issue #537."""
    return {"chosen_from": rule.chosen_from} if rule.chosen_from is ChosenFrom.AgreedShape else {}


NOT_TRIED_BECAUSE = {
    FunctionState.NotInTheChange: "the change's code has no such function",
    FunctionState.OutsideTheWorkspace: "its module is a file outside the workspace",
    FunctionState.NotAsAgreed: "the change did not make it as the agreed shape gives it",
    FunctionState.NotSimple: "the change's code of it is outside what can be proved",
}


def _judge_side_keys(runner: Runner) -> dict:
    """Under the split runner, where its judges run (`split_runner.JudgeSide`, issue #570); nothing under any other
    runner. Under docker_transport a judge that would share the host never runs, and its run is JudgeSideNotIsolated."""
    if not isinstance(runner, SplitRunner):
        return {}
    return {"judge_side": runner.judge_side}


def _proof_detail(proved: RuleProved) -> str:
    """One sentence for a coding agent on how far the rule was checked on the change's function. It names the level
    and the function and holds nothing of a test, and no input or value."""
    attempt, rule = proved.attempt, proved.rule
    named = f"{rule.module}.{rule.function}"
    if attempt.level is prove.Level.Proved:
        return (f"{named} is at Proved: Lean accepted a proof of the rule about a translation of it that answered as "
                f"the change's code on every generated input.")
    if attempt.level is prove.Level.PropertyTested:
        return (f"{named} is at PropertyTested: no proof held, and the rule held on the change's code for every "
                f"generated input.")
    if proved.function_state is not FunctionState.Tried:
        return (f"{named} is at BehaviourTested: it was not tried, as {NOT_TRIED_BECAUSE[proved.function_state]}, so "
                f"only the sealed tests check the rule.")
    if attempt.property_check.state is prove.PropertyState.Broke:
        return (f"{named} is at BehaviourTested: no proof held, and the rule, as the auditor's model wrote it in Python, "
                f"did not hold on the change's code for some generated inputs, so a person must look before this change "
                f"merges.")
    return (f"{named} is at BehaviourTested: no proof held and the rule could not be checked on generated inputs, so "
            f"only the sealed tests check it.")


def checked_task_id(task_id: str) -> str:
    """The task id when it is a name of `sealedvault.NAME_FORM`; otherwise raises TaskIdRefused."""
    if not isinstance(task_id, str) or not sealedvault.NAME_FORM.fullmatch(task_id):
        raise TaskIdRefused(f"a task id must be a name of the form {sealedvault.NAME_FORM.pattern}: {task_id!r}")
    return task_id


def start_job(
    task_id: str, ticket: str, repo: str, base_workspace: Path, vault: Path, public_key: str,
    calls: pipeline.ModelCalls, question_limit: int = pipeline.DEFAULT_QUESTION_LIMIT,
    shape_text: str | shape.ShapeState = shape.ShapeState.NotGiven, *, import_paths: tuple[str, ...] = (),
) -> dict:
    """Read the ticket with `pipeline.read_ticket`, put the read in the vault as the task's private record, and give the
    open result.

    The agreed shape (decision 214): `shape_text` is the coding agent's proposal, the JSON text of `shape.py`'s
    docstring, or ShapeState.NotGiven. When the read is ReadyForAnswers the proposal is read with
    `shape.parse_proposal` (a refusal is the one fault NotTheForm) and checked with `shape.check_proposal` against the
    base workspace and the files the read names, reading the repo's modules from `import_roots(import_paths)`, as the
    seal and the judge do (issue #451). A proposal with no fault that is not empty becomes
    `shape.shape_question`, asked after the read's questions with the next id, and the record keeps the proposal, so
    `personanswers.parse` of the stored read takes its answer like any other and `seal_job` finds what was proposed.
    The ReadyForAnswers result then also has `shape_state` (a ShapeState) and `shape_faults` (each `name`, `fault`, a
    ShapeFaultKind, and `detail`; empty unless HasFaults). Every other state has neither key.
    The record keeps `shape_faults` too, so the seal can show them again.

    Every open result has `state` (a StartState) and `task`, the task id. Then by state:
    ReadyForAnswers: `questions`, `personanswers.questions_for_a_person` of the read, each `id`, `kind`, `topic` and
    `choices` (each `id` and `text`), `requirements`, each requirement of the read with its `sentence`, the
    ticket's own words, and its `kind` (decision 206, C4: the requirements are open, the tests are sealed), and
    `over_the_limit`, each `kind` and `topic` of a question the limit left unasked, so the person knows of every open
    point found, which gets no test (review of 2026-12-12, A9).
    NotAuditable: `auditable` (a `ticketread.Auditable`) and `outside_documents`.
    StepFailed: `step` and `step_state` of the first step that did not end Done (`TicketRead.first_failed_step`), and
    its `detail`, since no test exists yet; a failed reading or matching is such a step, so a ticket whose open
    points could not be found is never reported as one with nothing to ask.
    VaultLogBroken: `chain_state` (a `sealedvault.ChainState`).
    TaskAlreadyStarted, TaskAlreadyInTheLog and VaultUnusable: nothing more, and no call is made, except for a vault
    that could not be written once the read was made.
    The record is put for every ending of the read, so a task is started once.
    Raises `sealedvault.KeyUnusable` for a public key that is not an X25519 public key, before any call.
    """
    checked_task_id(task_id)
    sealedvault.public_key_read(public_key)
    try:
        with sealedvault.record_locked(vault, task_id):
            if sealedvault.has_record(vault, task_id):
                return {"state": StartState.TaskAlreadyStarted, "task": task_id}
            chain = sealedvault.check(vault)
            if chain.state is not sealedvault.ChainState.Intact:
                return {"state": StartState.VaultLogBroken, "task": task_id, "chain_state": chain.state}
            if _in_the_log(vault, task_id):
                return {"state": StartState.TaskAlreadyInTheLog, "task": task_id}
            read = pipeline.read_ticket(ticket, repo, base_workspace, calls, question_limit)
            proposed = shape.NO_PROPOSAL
            if read.ending is pipeline.ReadEnding.ReadyForAnswers:
                proposed = _proposed(shape_text, base_workspace, read.prepared.files, import_roots(import_paths))
            _put_waiting(vault, task_id, read, proposed, public_key)
    except sealedvault.VaultUnusable:
        return {"state": StartState.VaultUnusable, "task": task_id}
    opened = {"state": StartState(read.ending.value), "task": task_id}
    if read.ending is pipeline.ReadEnding.ReadyForAnswers:
        return opened | {
            "questions": [
                {
                    "id": question.id, "kind": question.kind, "topic": question.topic,
                    "choices": [{"id": choice.id, "text": choice.text} for choice in question.choices],
                }
                for question in personanswers.questions_for_a_person(
                    read, _shape_questions(proposed, base_workspace, import_roots(import_paths)))
            ],
            "requirements": [
                {"sentence": requirement.sentence, "kind": requirement.kind} for requirement in read.requirements
            ],
            "over_the_limit": [{"kind": item.kind, "topic": item.question.topic} for item in read.over_the_limit],
            "shape_state": proposed.state,
            "shape_faults": proposed.fault_objects(),
        }
    if read.ending is pipeline.ReadEnding.NotAuditable:
        return opened | {
            "auditable": read.prepared.auditable, "outside_documents": list(read.prepared.outside_documents),
        }
    failed = read.first_failed_step()
    return opened | {"step": failed.step, "step_state": failed.state, "detail": failed.detail}


def import_roots(import_paths: Sequence[str]) -> tuple[str, ...]:
    """The folders the checks by script read a repo's modules from: the default roots, then the repo's import paths."""
    defaults = suitechecks.DEFAULT_IMPORT_ROOTS
    return (*defaults, *(path for path in import_paths if path not in defaults))


def no_import_paths(repo: str) -> tuple[str, ...]:
    return ()


def seal_job(
    task_id: str, answers_text: str, base_workspace: Path, vault: Path, public_key: str, private_key: str,
    calls: pipeline.ModelCalls, runner_for: Callable[[str], Runner], at: str, canary: str,
    timeout_s: float = pipeline.DEFAULT_TIMEOUT_S, seal_runs: int = pipeline.DEFAULT_SEAL_RUNS,
    *, rules_call: ModelCall | NoRulesCall = NoRulesCall.NotGiven,
    import_paths_for: Callable[[str], tuple[str, ...]] = no_import_paths,
    code_runs: CodeRuns = CodeRuns.WithTheTests,
    progress: Callable[[str], None] = alterations.no_progress,
) -> dict:
    """Take the task's record, parse the person's answers, write the suite with `pipeline.write_from`, and seal it when
    it is sealable.

    `progress` is given one line per phase, states, counts and seconds only, never a test's name or text: the lines of
    `pipeline.write_from` (each attempt's writer, each run on the base workspace, the checks that run no code, all the
    checks at the seal), then the rules call and the sealing when they happen. The phases' seconds are in no result.

    `code_runs` says where the runners of `runner_for` run the code under test (Apart for `split_runner.SplitRunner`),
    and is given to the writer through `pipeline.write_from`.

    Once the suite is sealable and holds no fault of `verdict.seal_faults`, `rules_to_prove` runs with `rules_call` on
    the read and `base_workspace` (no call for `NoRulesCall.NotGiven`), and its rules are sealed in the suite's
    `rules_to_prove`. The Sealed open result also has `rules_state` (a RulesState) and `rules_to_prove`, each
    `behaviour` and `function` (`<dotted module>.<name>`) of a rule sealed; the rule's sentence is the requirement's
    and already open.

    `runner_for` gives the runner for a repo, and is called once with the repo the read names, after the record is
    taken and before the checks at the seal run. `import_paths_for` gives the import paths of that repo's packages
    (`split_runner.SplitRunner`), which the `names` check at the seal reads after `suitechecks.DEFAULT_IMPORT_ROOTS`.
    The sealed suite is a `vault.SealedSuite` of the task id as `ticket_id`, the suite's files, `canary`, and a
    `vault.Specification` of the read's ticket, `answered_by`, and one `questions.Decision` per settled question: its
    topic and the choice's text, or the person's words. It is sealed with `sealedvault.seal` at `at`, and the record is
    then put as Sealed with its hash, who answered and 0 attempts used.
    Every open result has `state` (a SealJobState) and `task`. Then by state:
    Sealed: `suite_sha256`, `answered_by`, `behaviours` (each answer the writer was given: `name`, `basis` and `text`,
    the requirements as the ticket's sentences and the settled answers, never a test) and `unanswered` (each question
    left with no answer: `id` and `topic`).
    The agreed shape (decision 214): the answer to the Shape question, when one was asked, decides a
    `shape.AgreedShapeState`; only an Agreed shape is given to the writer (`testwriter.requirements_writing_prompt`)
    and to the checks at the seal, which then take its New names as names of the change, and is sealed in the suite's
    `agreed_shape`. The Shape question is never a behaviour and never in `unanswered`. The Sealed result also has
    `shape_state` (an AgreedShapeState), `agreed_shape` (the agreed entries' objects, empty unless Agreed),
    `shape_reason` (the person's own words on the Shape question when they answered it in words, which never agree,
    and the empty text otherwise), `shape_detail` (one sentence to the coding agent of what became of its proposal
    and what the judge checks, holding `shape_reason` in quotes when it is not empty) and `shape_faults`, the same
    list as the start's open result gave (empty when it gave none), so the agent sees them at Sealed (issue #352,
    section 7). A proposal NotAgreed is sealed in the suite's `shape_not_agreed` with `shape_reason` (issue #606);
    no test is written from the reason, and the judge checks no shape.
    A test Skipped on the base workspace is the suite fault NeverRunsHere, and the suite is rewritten once, as for any
    other fault of the checks at the seal.
    Refused: `fault_kinds`, the distinct kinds of fault of every attempt, sorted, by name only: never a test's name,
    source or output. A kind is a `testwriter.Fault`, a `suitechecks.SuiteFaultKind`, `testwriter.Refusal`'s
    ReplyUnreadable, or for a suite pytest could not run the `runner.RunCause`.
    StepFailed: `step` and `step_state`, without the detail.
    AnswersRefused: `refusal` (a `personanswers.RefusalKind`) and `detail`, which names the question or key at fault.
    VaultLogBroken: `chain_state` (a `sealedvault.ChainState`).
    The other states: nothing more.
    Raises `sealedvault.KeyUnusable` for a key that is not of its kind, before anything is read.
    """
    checked_task_id(task_id)
    sealedvault.public_key_read(public_key)
    sealedvault.public_key_of(private_key)
    # Told before the lock, whose file would otherwise be made in a vault that holds nothing of the task.
    if not sealedvault.has_record(vault, task_id):
        return {"state": SealJobState.TaskNotStarted, "task": task_id}
    try:
        with sealedvault.record_locked(vault, task_id):
            return _sealed(task_id, answers_text, base_workspace, vault, public_key, private_key, calls, runner_for, at,
                           canary, timeout_s, seal_runs, rules_call, import_paths_for, code_runs, progress)
    except sealedvault.VaultUnusable:
        return {"state": SealJobState.VaultUnusable, "task": task_id}


def _sealed(
    task_id: str, answers_text: str, base_workspace: Path, vault: Path, public_key: str, private_key: str,
    calls: pipeline.ModelCalls, runner_for: Callable[[str], Runner], at: str, canary: str, timeout_s: float,
    seal_runs: int, rules_call: ModelCall | NoRulesCall, import_paths_for: Callable[[str], tuple[str, ...]],
    code_runs: CodeRuns, progress: Callable[[str], None],
) -> dict:
    """`seal_job` once the task's lock is held."""
    opened = {"task": task_id}
    task = _taken(vault, task_id, private_key)
    if task is sealedvault.TakeFailure.NoRecord:
        return {"state": SealJobState.TaskNotStarted} | opened
    if task is sealedvault.TakeFailure.WrongKeyOrDamaged:
        return {"state": SealJobState.TaskCannotBeRead} | opened
    if isinstance(task, SealedTask):
        return {"state": SealJobState.TaskAlreadySealed} | opened
    # A suite sealed to another key than the one that opens the record could never be opened by the judge.
    if sealedvault.public_key_read(public_key) != sealedvault.public_key_of(private_key):
        return {"state": SealJobState.KeysDoNotMatch} | opened
    read = task.read
    if read.ending is not pipeline.ReadEnding.ReadyForAnswers:
        return {"state": SealJobState.TaskNotReadyForAnswers} | opened
    roots = import_roots(import_paths_for(read.repo))
    shape_questions = _shape_questions(task.proposed, base_workspace, roots)
    try:
        person = personanswers.parse(answers_text, read, shape_questions)
    except personanswers.AnswersRefused as refused:
        return {"state": SealJobState.AnswersRefused} | opened | {"refusal": refused.kind, "detail": refused.detail}
    chain = sealedvault.check(vault)
    if chain.state is not sealedvault.ChainState.Intact:
        return {"state": SealJobState.VaultLogBroken} | opened | {"chain_state": chain.state}
    if _in_the_log(vault, task_id):
        return {"state": SealJobState.TaskAlreadyInTheLog} | opened

    to_the_read = person.answers[:len(read.asked)]
    agreement = shape.AgreedShapeState.NotProposed
    reason = ""
    if shape_questions:
        (said,) = person.answers[len(read.asked):]
        agreed_to = said.said is standin.Said.AChoice and said.choice == shape.AGREE
        agreement = shape.AgreedShapeState.Agreed if agreed_to else shape.AgreedShapeState.NotAgreed
        if said.said is standin.Said.SomethingElse:
            reason = said.choice
    agreed_shape = task.proposed.entries if agreement is shape.AgreedShapeState.Agreed else ()
    not_agreed = task.proposed.entries if agreement is shape.AgreedShapeState.NotAgreed else ()
    result = pipeline.write_from(read, to_the_read, base_workspace, calls, runner_for(read.repo), timeout_s, seal_runs,
                                 agreed_shape, roots, code_runs, progress)
    if result.ending is pipeline.SuiteEnding.Refused:
        return {"state": SealJobState.Refused} | opened | {"fault_kinds": _fault_kinds(result.attempts)}
    if result.ending is pipeline.SuiteEnding.StepFailed:
        failed = result.steps[-1]
        return {"state": SealJobState.StepFailed} | opened | {"step": failed.step, "step_state": failed.state}
    if result.ending not in (pipeline.SuiteEnding.Sealable, pipeline.SuiteEnding.SealableAfterRewrite):
        return {"state": SealJobState(result.ending.value)} | opened

    decisions = tuple(
        Decision(record.question.question.topic, record.answer.choice)
        for record in result.questions if record.asked is pipeline.Asked.Settled
    )
    suite = SealedSuite(task_id, dict(result.files), canary, Specification(read.ticket, decisions, person.answered_by))
    # The parts leaked are parts of the tests, so only the state is open.
    if seal_faults(suite):
        return {"state": SealJobState.WouldLeak} | opened
    if rules_call is NoRulesCall.NotGiven:
        choice = RulesChoice(RulesState.NotAsked, ())
    else:
        started = time.monotonic()
        choice = rules_to_prove(read, base_workspace, rules_call, roots, agreed_shape)
        progress(f"rules to prove: {choice.state}, {len(choice.rules)} rules, {time.monotonic() - started:.1f} s")
    suite = dataclasses.replace(suite, rules_to_prove=choice.rules, agreed_shape=agreed_shape,
                                shape_not_agreed=not_agreed, shape_reason=reason)
    started = time.monotonic()
    outcome = sealedvault.seal(vault, suite, public_key, at)
    _put_sealed(vault, task_id, SealedTask(outcome.entry.suite_sha256, person.answered_by, 0), private_key)
    progress(f"sealed and the record put: {time.monotonic() - started:.1f} s")
    # Only the read's own questions: the Shape question is never a behaviour and never unanswered.
    topics = {question.id: question.topic for question in personanswers.questions_for_a_person(read)}
    return {"state": SealJobState.Sealed} | opened | {
        "suite_sha256": outcome.entry.suite_sha256,
        "answered_by": person.answered_by,
        "behaviours": [{"name": answer.name, "basis": answer.basis, "text": answer.text} for answer in result.answers],
        "unanswered": [
            {"id": question_id, "topic": topics[question_id]} for question_id in person.unanswered if question_id in topics
        ],
        "rules_state": choice.state,
        "rules_to_prove": [
            {"behaviour": rule.behaviour, "function": f"{rule.module}.{rule.function}"} | _chosen_from_key(rule)
            for rule in choice.rules
        ],
        "shape_state": agreement,
        "agreed_shape": [entry.to_json() for entry in agreed_shape],
        "shape_reason": reason,
        "shape_detail": _shape_detail(task.proposed.state, agreement, reason),
        "shape_faults": task.proposed.fault_objects(),
    }


def judge_job(
    task_id: str, workspace: Path, base_workspace: Path, repo: str, base_commit: str, head_commit: str,
    change: bytes, agent: str, model: str, vault: Path, private_key: str, signing_key: str, runner: Runner,
    max_attempts: int, at: str, timeout_s: float = 600.0, max_edits: int = 200,
    *, proving: Proving | NoProving = NoProving.NotGiven, import_paths: tuple[str, ...] = (),
    budget: JudgeBudget = JudgeBudget(), progress: Callable[[str], None] = alterations.no_progress,
) -> dict:
    """Judge one change of the task with its sealed suite, count the attempt, and give the open result.

    Time (issue #467): the sealed run on the change is stopped after `timeout_s`; each deliberate edit's run after
    `edit_timeout(timeout_s, <seconds the sealed run on the change took>)`, and an edit so stopped is TimedOut;
    `budget` bounds the edits and the proofs (JudgeBudget), and the edits run `budget.edit_workers` at once, at most
    one per processor. A budget that ends is never a verdict: the
    verdict, its state and the exit status stand, and the edits end `alterations.EditsState.TimeBudgetReached` or the
    proofs `ProofsState.TimeBudgetReached`. `progress` is given one line per phase (the sealed run on the change, the
    edits, the proofs): states, counts and seconds, never a test's name or text and never a key.

    `import_paths` are those of the repo's packages (`split_runner.SplitRunner`): the agreed shape is looked for in
    the modules under `shape.DEFAULT_IMPORT_ROOTS` and then under them, and the proofs read the rules' modules through
    `import_roots(import_paths)`.

    Proofs (issue #352, section 5): after the deliberate edits, `prove_rules` runs with the suite, the private copy of
    the workspace, the verdict, `proving` and `import_roots(import_paths)`, before the certificate is issued and before the copies' hashes are
    checked again. Each rule tried gives one proof record of the certificate: `THEOREM`, the SHA-256 of the attempt's
    `lean_file`, the state Proved when the search was Found and Rejected otherwise, and a `certificate.RuleLevel` of
    the rule's sentence, the attempt's level and its strength. Every open result that has `verdict` also has `proofs`,
    each rule tried as `{"behaviour", "level" (a prove.Level), "detail", "steps", "tries"}` (`detail` one sentence that
    names the level and the function and holds nothing of a test; `steps` each step's state by name: `translation`,
    `statement`, `search`, `comparison`, `property_check` and `strength`; `tries` how many times `translation`,
    `statement` and `proof` asked the model), empty when no rule was tried, `proofs_state` (a ProofsState),
    `proofs_record` (a ProofsRecordState: the private record of the proofs, put after `prove_rules` with
    `_proofs_kept`) and `proofs_spend_usd`, the run's `spend_usd`. A spent cap is never a verdict: the verdict and its
    state stand. It also has `rules_on_inputs` (a RulesOnInputs) and `rules_not_held` (`_rules_not_held`, empty
    unless RuleDidNotHold); a rule that did not hold leaves the verdict and its state as they are.

    In this order: the record is taken; a task that has used `max_attempts` ends NoAttemptLeft with nothing run; the
    suite is opened with `sealedvault.open`; the workspace and the base workspace are copied into private folders;
    the record is put again with one more attempt used, encrypted to `sealedvault.public_key_of(private_key)`, before
    anything runs, so a run that is stopped still used its attempt; then `verdict.decide` decides on the private copy
    of the workspace, and `alterations.run_edits_after` runs the deliberate edits against the private copy of the base
    workspace when the verdict is Passed, as `certify --base-workspace` does. A CouldNotRun whose run ended for a fault
    of the setup the change cannot bring about (`verdict.gives_the_attempt_back`) then gives the attempt back: the
    record is put again with one attempt fewer, and the result has `attempt` ATTEMPT_GIVEN_BACK and the attempts used
    and left after it (issue #670). Nothing is ever run in `workspace` or
    `base_workspace` themselves, and no file is written outside the vault folder.
    The certificate is `certificate.issue_bound` with the suite's hash, the change's SHA-256, the task id as the
    ticket id, the agent, the model, the answers of the sealed suite's specification, the verdict, the proof records,
    `at`, the repo, the two commits, `vault.tree_sha256` of the private copy of the workspace (the workspace's own
    hash) and the record of the edits, signed with `signing_key` (Ed25519).
    Every open result has `state` (a JudgeState), `task` and `head_commit`, the head commit it was given, so a reader
    can tell which change a result is for when it holds no certificate. Then by state:
    Passed, Failed, CouldNotRun, TimedOut: `verdict`, `cause` (the `verdict.VerdictCause` of the verdict, which the
    certificate binds too), `feedback` (the text of `verdict.feedback`: the behaviours that
    failed and nothing of the tests), `failed_behaviours`, `edits_state` (an `alterations.EditsState`), `edits_run`
    (the edits Noticed or Unnoticed), `edits_not_run` (the edits NotRun, past the limit or the time budget),
    `edits_not_reached` (the edits NotReached: in files the sealed run on the change never opened, so not run),
    `edits_timed_out` (the edits TimedOut: stopped by `edit_timeout`, neither caught nor missed),
    `unnoticed_edits` (each edit no sealed test noticed: `path`, `scope_kind`, `scope`, `first_line`, `last_line`,
    `kind`), `attempts_used`, `attempts_left` and `certificate`, the object of `certificate.to_json`.
    Those four states also have `skipped_behaviours` (`Verdict.skipped_behaviours`); the verdict is never Passed while
    a sealed test was skipped (decision 214).
    FeedbackWithheld: the same without `feedback`, `failed_behaviours` and `skipped_behaviours`.
    NoAttemptLeft: `attempts_used` and `attempts_left` (0).
    SuiteCannotBeOpened: `open_failure` (a `sealedvault.OpenFailure`).
    WorkspaceChangedDuringRun: `attempts_used` and `attempts_left`.
    AgreedShapeMissing: once the suite is opened and is the task's, and before the attempt is counted or anything
    runs, `shape.check_change` of the suite's `agreed_shape` on the workspace found a difference. The result has
    `shape_missing` (each `name`, `difference`, a `shape.DifferenceKind`, and `detail`; the key is never another name,
    issue #352 section 7), and `attempts_used` and `attempts_left` as they were before this call: no attempt is
    counted, no test runs, no certificate is issued, and there is no `verdict`, `feedback` or `failed_behaviours`.
    The other states: nothing more.
    Raises `sealedvault.KeyUnusable` or ValueError for a key that is not of its kind, before anything is read, and
    WorkspaceUnusable for a workspace that cannot be copied, before the attempt is counted.
    """
    checked_task_id(task_id)
    sealedvault.public_key_of(private_key)
    certificate.load_private_key(signing_key)
    started = budget.clock()
    opened = {"task": task_id, "head_commit": head_commit}
    # Told before the lock, whose file would otherwise be made in a vault that holds nothing of the task.
    if not sealedvault.has_record(vault, task_id):
        return {"state": JudgeState.TaskNotStarted} | opened
    with tempfile.TemporaryDirectory(prefix="blamingo-judged-", ignore_cleanup_errors=True) as scratch, \
            contextlib.ExitStack() as lock:
        try:
            lock.enter_context(sealedvault.record_locked(vault, task_id))
            task = _taken(vault, task_id, private_key)
            if task is sealedvault.TakeFailure.NoRecord:
                return {"state": JudgeState.TaskNotStarted} | opened
            if task is sealedvault.TakeFailure.WrongKeyOrDamaged:
                return {"state": JudgeState.TaskCannotBeRead} | opened
            if isinstance(task, WaitingTask):
                return {"state": JudgeState.TaskNotSealed} | opened
            if task.attempts_used >= max_attempts:
                return {"state": JudgeState.NoAttemptLeft} | opened | {"attempts_used": task.attempts_used,
                                                                       "attempts_left": 0}
            try:
                suite = sealedvault.open(vault, task.suite_sha256, private_key)
            except sealedvault.OpenRefused as refused:
                return {"state": JudgeState.SuiteCannotBeOpened} | opened | {"open_failure": refused.failure}
            if suite.ticket_id != task_id:
                return {"state": JudgeState.SuiteOfAnotherTask} | opened
            missing = shape.check_change(suite.agreed_shape, workspace, import_roots(import_paths))
            if missing:
                return {"state": JudgeState.AgreedShapeMissing} | opened | {
                    "shape_missing": [
                        {"name": difference.name, "difference": difference.kind, "detail": difference.detail}
                        for difference in missing
                    ],
                    "attempts_used": task.attempts_used,
                    "attempts_left": max_attempts - task.attempts_used,
                }

            used = task.attempts_used + 1
            attempts = {"attempts_used": used, "attempts_left": max_attempts - used}
            tested = _copied(workspace, Path(scratch) / "workspace")
            base = _copied(base_workspace, Path(scratch) / "base")
            listing_tested, listing_base = tree_listing(tested), tree_listing(base)
            _put_sealed(vault, task_id, SealedTask(task.suite_sha256, task.answered_by, used), private_key)
        except sealedvault.VaultUnusable:
            return {"state": JudgeState.VaultUnusable} | opened
        # The attempt is counted, so another judge of the task may take the record while this one runs.
        lock.close()
        verdict_started = budget.clock()
        verdict = decide(suite, tested, runner, timeout_s)
        sealed_run_s = budget.clock() - verdict_started
        progress(f"sealed tests on the change: {verdict.state}, {len(verdict.outcomes)} tests, {sealed_run_s:.0f} s")
        end = None if budget.whole_s is None else started + budget.whole_s
        edits_end = None if end is None else end - (PROOFS_RESERVE_S if suite.rules_to_prove else 0.0)
        report = alterations.run_edits_after(
            suite, base, tested, runner, timeout_s, verdict.state,
            alterations.EditsBudget(max_edits, edits_end, budget.edit_workers, budget.clock,
                                    edit_timeout(timeout_s, sealed_run_s)),
            verdict.files_opened, progress,
        )
        if report.state in (alterations.EditsState.NothingToEdit, alterations.EditsState.NotRunVerdictNotPassed):
            progress(f"edits: {report.state}")
        proofs_started = budget.clock()
        proofs = prove_rules(suite, tested, verdict.state, proving, import_roots(import_paths), end, budget.clock)
        why = f" ({proofs.detail})" if proofs.detail else ""
        progress(f"proofs: {proofs.state}{why}, {len(proofs.proved)} tried, {budget.clock() - proofs_started:.0f} s")
        proofs_record = _proofs_kept(vault, task_id, used, head_commit, proofs, private_key)
        # The runner copies the tested folder again for every run, so a change that rewrote it during a run may have
        # been tested as other code than the hash names.
        differences = {"change": how_copy_differs(tested, listing_tested), "base": how_copy_differs(base, listing_base)}
        for name, kinds in differences.items():
            if kinds:
                progress(f"the copy of the {name} differs after the run: {', '.join(kinds)}")
        if any(differences.values()):
            return {"state": JudgeState.WorkspaceChangedDuringRun} | opened | attempts
        if gives_the_attempt_back(verdict):
            given_back = _attempt_given_back(vault, task_id, task.suite_sha256, private_key)
            if given_back is not None:
                progress(f"the attempt is given back: {verdict.run_cause}")
                attempts = {"attempts_used": given_back, "attempts_left": max_attempts - given_back,
                            "attempt": ATTEMPT_GIVEN_BACK}

    issued = certificate.issue_bound(
        signing_key,
        suite_sha256=task.suite_sha256,
        change_sha256=sha256_hex(change),
        ticket_id=task_id,
        agent=agent,
        model=model,
        answers=suite.specification.answers,
        verdict=verdict.state,
        proofs=tuple(_proof_record(proved) for proved in proofs.proved),
        issued_at=at,
        repo=repo,
        base_commit=base_commit,
        head_commit=head_commit,
        workspace_sha256=listing_sha256(listing_tested),
        edits=certificate.edits_record_of(report),
        cause=verdict.cause,
    )
    judged = {
        "verdict": verdict.state,
        "cause": verdict.cause,
        "edits_state": report.state,
        "edits_run": sum(edit.state in RAN_EDIT_STATES for edit in report.edits),
        "edits_not_run": sum(edit.state is alterations.EditState.NotRun for edit in report.edits),
        "edits_not_reached": sum(edit.state is alterations.EditState.NotReached for edit in report.edits),
        "edits_timed_out": sum(edit.state is alterations.EditState.TimedOut for edit in report.edits),
        "unnoticed_edits": [
            {
                "path": edit.path, "scope_kind": edit.scope_kind, "scope": edit.scope, "first_line": edit.first_line,
                "last_line": edit.last_line, "kind": edit.kind,
            }
            for edit in report.edits if edit.state is alterations.EditState.Unnoticed
        ],
        **attempts,
        "certificate": json.loads(certificate.to_json(issued)),
        "proofs": [
            {
                "behaviour": proved.rule.behaviour, "function": f"{proved.rule.module}.{proved.rule.function}",
                "function_state": proved.function_state, "level": proved.attempt.level, "detail": _proof_detail(proved),
                "steps": _steps_of(proved.attempt), "tries": _tries_of(proved.attempt),
            } | _chosen_from_key(proved.rule)
            for proved in proofs.proved
        ],
        "proofs_state": proofs.state,
        "rules_on_inputs": rules_on_inputs(proofs),
        "rules_not_held": _rules_not_held(proofs),
        "proofs_record": proofs_record,
        "proofs_spend_usd": proofs.spend_usd,
        **_judge_side_keys(runner),
    }
    try:
        told = feedback(verdict, suite)
    except FeedbackLeak:
        return {"state": JudgeState.FeedbackWithheld} | opened | judged
    state = {
        VerdictState.Passed: JudgeState.Passed, VerdictState.Failed: JudgeState.Failed,
        VerdictState.CouldNotRun: JudgeState.CouldNotRun, VerdictState.TimedOut: JudgeState.TimedOut,
    }[verdict.state]
    return {"state": state} | opened | {
        "feedback": told, "failed_behaviours": list(verdict.failed_behaviours),
        "skipped_behaviours": list(verdict.skipped_behaviours),
    } | judged


def _copied(workspace: Path, copy: Path) -> Path:
    try:
        return frozen_copy(workspace, copy)
    except OSError as error:
        raise WorkspaceUnusable(f"the workspace {workspace} cannot be copied to be tested: {error}") from error


def how_copy_differs(copy: Path, before: list[list[str]]) -> list[str]:
    """Each kind of difference between a private copy now and `before`, the `vault.tree_listing` of it taken before
    anything ran; empty when its hash is the same. For the job's log, so it names no path and shows no content."""
    try:
        now = {path: what for path, *what in tree_listing(copy)}
    except OSError as error:
        # Under --runner local the change's code can reach the copy and make a file of it unreadable.
        name = errno.errorcode.get(error.errno, type(error).__name__)
        return [f"it could not be read ({name}, errno {error.errno})"]
    then = {path: what for path, *what in before}
    kinds = {
        "a file was added": now.keys() - then.keys(),
        "a file was removed": then.keys() - now.keys(),
        "a file was changed": {path for path in now.keys() & then.keys() if now[path] != then[path]},
    }
    return [kind for kind, paths in kinds.items() if paths]


def _fault_kinds(attempts: Sequence[pipeline.WriterAttempt]) -> list[str]:
    kinds = set()
    for attempt in attempts:
        if isinstance(attempt.outcome, pipeline.RefusedByTheWriter):
            refusal = attempt.outcome.refusal
            if refusal.reason is Refusal.ReplyUnreadable:
                kinds.add(refusal.reason.value)
            kinds.update(fault.fault.value for found in refusal.faults.values() for fault in found)
            kinds.update(fault.kind.value for fault in refusal.claim_faults)
            continue
        report = attempt.outcome.report
        for result in report.checks().values():
            kinds.update(fault.kind.value for fault in result.faults)
        if attempt.state is pipeline.AttemptState.TestsCouldNotBeRun:
            kinds.add(report.base_cause.value)
    return sorted(kinds)


def _in_the_log(vault: Path, task_id: str) -> bool:
    return any(entry.ticket_id == task_id for entry in sealedvault.sealed_entries(vault))


def _proposed(
    shape_text: str | shape.ShapeState, base_workspace: Path, read_files: Sequence[str], roots: Sequence[str],
) -> shape.ProposedShape:
    if shape_text is shape.ShapeState.NotGiven:
        return shape.NO_PROPOSAL
    try:
        entries = shape.parse_proposal(shape_text)
    except shape.ProposalNotTheForm as refused:
        not_the_form = shape.ShapeFault(shape.ShapeFaultKind.NotTheForm, "", f"The proposal is not the form: {refused}.")
        return shape.ProposedShape(shape.ShapeState.HasFaults, (), (not_the_form,))
    return shape.proposed(entries, base_workspace, read_files, roots)


def _shape_questions(
    proposed: shape.ProposedShape, base_workspace: Path, roots: Sequence[str],
) -> tuple[OpenQuestion, ...]:
    """The Shape question asked after the read's own, or none when the proposal is not Offered."""
    if proposed.state is not shape.ShapeState.Offered:
        return ()
    return (shape.shape_question(proposed.entries, base_workspace, roots),)


def _shape_detail(proposed: shape.ShapeState, agreement: shape.AgreedShapeState, reason: str) -> str:
    """The Sealed open result's `shape_detail`: one sentence that tells the coding agent what became of the shape it
    proposed and what the judge checks of it, with the person's reason in their words when they gave one (issue
    #606)."""
    match agreement:
        case shape.AgreedShapeState.Agreed:
            return ("The person agreed to the shape you proposed, so the change must add or change each of its names "
                    "with exactly the proposed kind and signature; the judge checks that before any sealed test runs.")
        case shape.AgreedShapeState.NotAgreed if reason:
            return ("The person did not agree to the shape you proposed, so no shape is agreed and the judge checks no "
                    f'shape; give the change the shape their reason asks for, in their words: "{reason}"')
        case shape.AgreedShapeState.NotAgreed:
            return ("The person did not agree to the shape you proposed and gave no reason, so no shape is agreed and "
                    "the judge checks no shape.")
    return {
        shape.ShapeState.NothingProposed: "You proposed that the change adds or changes no outside name, so the "
                                          "judge checks no shape.",
        shape.ShapeState.HasFaults: "The shape you proposed has faults, named in shape_faults, so it was not offered "
                                    "to the person and the judge checks no shape.",
    }.get(proposed, "You proposed no shape, so no shape is agreed and the judge checks no shape.")


def _put_waiting(
    vault: Path, task_id: str, read: pipeline.TicketRead, proposed: shape.ProposedShape, public_key: str,
) -> None:
    record = {
        "stage": TaskStage.WaitingForAnswers, "read": json.loads(read.to_json()),
        "shape": {
            "state": proposed.state, "proposal": [entry.to_json() for entry in proposed.entries],
            "faults": proposed.fault_objects(),
        },
    }
    sealedvault.put(vault, task_id, canonical_json(record), public_key)


SHAPE_RECORD_KEYS = frozenset({"state", "proposal", "faults"})
SHAPE_FAULT_KEYS = frozenset({"name", "fault", "detail"})


def _proposed_of_record(stored: object) -> shape.ProposedShape:
    """The ProposedShape of a waiting record's `shape`. Raises ValueError for anything `_put_waiting` cannot have put."""
    if not isinstance(stored, dict) or set(stored) != SHAPE_RECORD_KEYS or not isinstance(stored["faults"], list):
        raise ValueError("not the shape of a waiting task")
    state = shape.ShapeState(stored["state"])
    entries = shape.entries_of(stored["proposal"])
    faults = []
    for fault in stored["faults"]:
        if not isinstance(fault, dict) or set(fault) != SHAPE_FAULT_KEYS \
                or not all(isinstance(text, str) for text in fault.values()):
            raise ValueError("not a fault of a proposed shape")
        faults.append(shape.ShapeFault(shape.ShapeFaultKind(fault["fault"]), fault["name"], fault["detail"]))
    fits = {
        shape.ShapeState.NotGiven: not entries and not faults,
        shape.ShapeState.NothingProposed: not entries and not faults,
        shape.ShapeState.HasFaults: bool(faults),
        shape.ShapeState.Offered: bool(entries) and not faults,
    }[state]
    if not fits:
        raise ValueError("a proposed shape whose entries and faults do not fit its state")
    return shape.ProposedShape(state, entries, tuple(faults))


def _attempt_given_back(vault: Path, task_id: str, suite_sha256: str, private_key: str) -> int | None:
    """Put the task's record back with one attempt fewer used, under the record's lock, and give the attempts used then;
    None, with the record as it was, when it cannot be taken again or is not the Sealed record of that suite with an
    attempt used. Another judge of the task may have counted its own attempt since, so one is taken off what the record
    holds now."""
    try:
        with sealedvault.record_locked(vault, task_id):
            task = _taken(vault, task_id, private_key)
            if not isinstance(task, SealedTask) or task.suite_sha256 != suite_sha256 or task.attempts_used < 1:
                return None
            used = task.attempts_used - 1
            _put_sealed(vault, task_id, dataclasses.replace(task, attempts_used=used), private_key)
            return used
    except sealedvault.VaultUnusable:
        return None


def _put_sealed(vault: Path, task_id: str, task: SealedTask, private_key: str) -> None:
    fields = {
        "stage": TaskStage.Sealed, "suite_sha256": task.suite_sha256, "answered_by": task.answered_by,
        "attempts_used": task.attempts_used,
    }
    record = fields | {"authentication": _authentication(fields, private_key)}
    sealedvault.put(vault, task_id, canonical_json(record), sealedvault.public_key_of(private_key))


def _authentication(fields: dict, private_key: str) -> str:
    key = sealedvault.authentication_key(private_key)
    return hmac.new(key, canonical_json(fields), hashlib.sha256).hexdigest()


SEALED_RECORD_KEYS = frozenset({"stage", "suite_sha256", "answered_by", "attempts_used", "authentication"})


def _taken(vault: Path, task_id: str, private_key: str) -> WaitingTask | SealedTask | sealedvault.TakeFailure:
    """The task's record, or why there is none: a record that decrypts and is not of this module's forms, or a Sealed
    one whose authentication does not hold for this private key, is WrongKeyOrDamaged, as one that does not decrypt
    is."""
    try:
        content = sealedvault.take(vault, task_id, private_key)
    except sealedvault.TakeRefused as refused:
        return refused.failure
    try:
        stored = pipeline.json_with_each_key_once(content.decode("utf-8"))
        if not isinstance(stored, dict):
            raise ValueError("not an object")
        stage = TaskStage(stored.get("stage"))
        if stage is TaskStage.WaitingForAnswers:
            if set(stored) - {"shape"} != {"stage", "read"}:
                raise ValueError("not a record of a waiting task")
            read = pipeline.TicketRead.from_json(json.dumps(stored["read"]))
            # A record put before decision 214 holds no shape.
            proposed = _proposed_of_record(stored["shape"]) if "shape" in stored else shape.NO_PROPOSAL
            return WaitingTask(read, proposed)
        used = stored.get("attempts_used")
        if set(stored) != SEALED_RECORD_KEYS or not isinstance(stored["suite_sha256"], str) \
                or not SHA256_FORM.fullmatch(stored["suite_sha256"]) or not isinstance(stored["answered_by"], str) \
                or type(used) is not int or used < 0 or not isinstance(stored["authentication"], str):
            raise ValueError("not a record of a sealed task")
        fields = {key: value for key, value in stored.items() if key != "authentication"}
        # Compared as bytes, since compare_digest refuses a text outside ASCII.
        if not hmac.compare_digest(stored["authentication"].encode("utf-8"),
                                   _authentication(fields, private_key).encode("ascii")):
            raise ValueError("a record of a sealed task not put by a holder of the private key")
        return SealedTask(stored["suite_sha256"], stored["answered_by"], used)
    except (ValueError, RecursionError):
        return sealedvault.TakeFailure.WrongKeyOrDamaged
