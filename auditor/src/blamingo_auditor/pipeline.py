"""From a ticket to a suite that passed the checks at the seal, by decision 210.

The steps, in order, for one ticket and the code before the change (the base workspace):

1. `ticketread.prepare`: a link the behaviour depends on (then the ticket is not auditable), the choices the ticket
   offers, and the files to read.
2. `ticketread.requirements`: the ticket's requirements, each a sentence of the ticket.
3. Three readings of the ticket on the notes (`questions.read_ticket`) and their matching by meaning
   (`questions.group_by_meaning`), only to find the points on which they chose differently.
4. `questions.questions_for`: a choice the ticket offers, then an example, then a point of difference, at most a
   limit; the points the readings agree on are assumptions and get no test. A requirement that overlaps a choice the
   ticket offers is left to that choice.
5. The answers: in `write_suite` from a callable the caller passes in, the stand-in of `standin.answers` in the replay;
   in use, a person's, read by `personanswers.parse` and given to `write_from`, which goes on from the stored result
   of `read_ticket` (steps 1 to 4) in another process.
   In the replay only, the stand-in is then asked whether the people of the change changed or dropped a requirement
   (`standin.requirement_changes`, issue #419).
6. `testwriter.writer_answers`: the requirements as R1, R2, ... and the settled questions as Q1, ...; the
   assumptions a requirement the people changed or dropped overrules are dropped (`overruled_assumptions`).
7. The writer (`testwriter.write_tests_for_requirements`), then the checks at the seal (`suitechecks.check_seal`).
   When the writer's own checks or the checks at the seal refuse the suite, it is written once more, told why; when a
   check at the seal could not be made, it is not.

Nothing here seals a suite or writes a file. Every model call is a ModelCall the caller passes in, one per kind of call,
so the caller can bind each to its schema (`CALL_SCHEMAS`).
"""

import collections.abc
import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, fields, is_dataclass
from enum import Enum, StrEnum
from pathlib import Path
from types import NoneType, UnionType
from typing import get_args, get_origin, get_type_hints

from blamingo_auditor import questions, standin, suitechecks, testwriter, ticketread
from blamingo_auditor.model import BudgetSpent, ModelReplyUnusable
from blamingo_auditor.questions import (
    EXACTLY_THIS_FORM, GROUPING_SCHEMA, READING_SCHEMA, GroupingRefused, ModelCall, OpenQuestion, Question,
    QuestionKind, Reading, ReadingRefused, group_by_meaning, questions_for,
)
from blamingo_auditor.runner import RunCause, Runner, no_progress
from blamingo_auditor.shape import ShapeEntry
from blamingo_auditor.testwriter import (
    FILES_SCHEMA, Refusal, SettledOtherwise, SettledQuestion, SuiteTest, TestsRefused, WriterAnswer,
)

READERS = ("reader-1", "reader-2", "reader-3")
DEFAULT_QUESTION_LIMIT = 3
DEFAULT_SEAL_RUNS = 2
DEFAULT_TIMEOUT_S = 1200.0

# The answers to the questions asked, one per question, in their order.
Answerer = Callable[[Sequence[Question]], Sequence[standin.Answer]]
# What the people of the change did with each requirement given, one per requirement, in their order (replay only).
RequirementReviewer = Callable[[Sequence[ticketread.Requirement]], Sequence[standin.RequirementChange]]


@dataclass(frozen=True)
class ModelCalls:
    """One ModelCall per kind of call. The writer's call returns the map form of `testwriter.parse_files`, so a
    call held to FILES_SCHEMA is wrapped in `testwriter.listed_files_call`."""

    prepare: ModelCall
    requirements: ModelCall
    reading: ModelCall
    grouping: ModelCall
    writing: ModelCall


# The schema each call of ModelCalls is held to, by the field's name.
CALL_SCHEMAS = {
    "prepare": ticketread.PREPARE_SCHEMA,
    "requirements": ticketread.REQUIREMENTS_SCHEMA,
    "reading": READING_SCHEMA,
    "grouping": GROUPING_SCHEMA,
    "writing": FILES_SCHEMA,
}
# How many times in a row each kind of call is asked with one prompt: every reader of READERS is given the same
# reading prompt, as samples, so a provider can send them together (`model.json_call`'s `repeats`).
CALL_REPEATS = {"reading": len(READERS)}


class Step(StrEnum):
    Prepare = "Prepare"
    Requirements = "Requirements"
    Reading = "Reading"
    Grouping = "Grouping"
    Answers = "Answers"
    RequirementChanges = "RequirementChanges"
    Writing = "Writing"


class StepState(StrEnum):
    """How one step ended.

    Done: it gave what it gives.
    ReplyRefused: the script's checks refused the reply, or the answers were not one per question.
    ReplyUnusable: the call raised `model.ModelReplyUnusable`.
    BudgetSpent: the call raised `model.BudgetSpent`.
    CallFailed: the call raised any other exception; the detail names its type and message.
    NotTried: the step had nothing to work on, such as a matching with no reading, or answers with no question.
    """

    Done = "Done"
    ReplyRefused = "ReplyRefused"
    ReplyUnusable = "ReplyUnusable"
    BudgetSpent = "BudgetSpent"
    CallFailed = "CallFailed"
    NotTried = "NotTried"


@dataclass(frozen=True)
class StepRecord:
    """One step as it ran. `reader` names the reading for the step Reading and is the empty text otherwise.
    `detail` says why a step did not end Done, for a person; it may quote the tests."""

    step: Step
    reader: str
    state: StepState
    detail: str


class SuiteEnding(StrEnum):
    """How `write_suite` ended.

    Sealable: the writer's first suite passed every check at the seal.
    SealableAfterRewrite: its one rewrite did.
    Refused: neither did.
    AlreadyHoldsOnTheBase: neither did, and the last suite the writer gave was refused at the seal only because it
    shows nothing missing on the base workspace (issue #506): every fault of its report is OnlyGuards or
    FailsOnlyAtNewNames, so every guard passed there and every test of new behaviour failed only at a New name of the
    agreed shape that neither the ticket nor an answer names. The ticket's behaviour already holds as far as the tests
    can tell, so, as for NothingToTest, no suite is sealed.
    ChecksCouldNotBeMade: a check at the seal could not be made, because the run on the base workspace could not run
    or timed out, or the base workspace is missing; the attempt's report says why, and no rewrite is asked for.
    NotAuditable: the ticket rests on a document outside the repo; `PreparedTicket.auditable` names why.
    NothingToTest: no requirement was given to the writer (the ticket gives none, or each was withheld) and no question
    was settled, so no suite was written.
    StepFailed: a step that the suite needs did not end Done: Prepare, Requirements, Answers or Writing. A reading or
    the matching that does not end Done does not stop the run; it only finds no point of difference.
    """

    Sealable = "Sealable"
    SealableAfterRewrite = "SealableAfterRewrite"
    Refused = "Refused"
    AlreadyHoldsOnTheBase = "AlreadyHoldsOnTheBase"
    ChecksCouldNotBeMade = "ChecksCouldNotBeMade"
    NotAuditable = "NotAuditable"
    NothingToTest = "NothingToTest"
    StepFailed = "StepFailed"


class Asked(StrEnum):
    """What became of a question.

    Settled: it was asked and the answer is AChoice or SomethingElse. NobodySettledIt: it was asked and the answer is
    Nothing. OverTheLimit: it was not asked.
    """

    Settled = "Settled"
    NobodySettledIt = "NobodySettledIt"
    OverTheLimit = "OverTheLimit"


@dataclass(frozen=True)
class QuestionRecord:
    """One question and what became of it. `answer` is the answer given, and Nothing for a question not asked.
    `name` is the Q name the writer was given for a Settled question, and the empty text otherwise."""

    question: OpenQuestion
    asked: Asked
    answer: standin.Answer
    name: str


@dataclass(frozen=True)
class WithheldRequirement:
    """A requirement not given to the writer because its sentence overlaps the quote of a choice the ticket offers
    (one holds the other, with white space squeezed) and that choice was not settled. `quote` is the choice's quote,
    squeezed, and `asked` is what became of its question: NobodySettledIt or OverTheLimit. A requirement that
    overlaps several such choices names the first."""

    requirement: ticketread.Requirement
    quote: str
    asked: Asked


class Attempt(StrEnum):
    First = "First"
    Rewrite = "Rewrite"


@dataclass(frozen=True)
class RefusedByTheWriter:
    """The writer's own checks refused the reply before anything ran (`TestsRefused`)."""

    refusal: TestsRefused


@dataclass(frozen=True)
class CheckedAtTheSeal:
    """The reply was accepted by the writer's own checks and went through the checks at the seal."""

    files: Mapping[str, str]
    report: suitechecks.SealReport


class AttemptState(StrEnum):
    """RefusedByTheWriter: the writer's own checks refused it. RefusedAtTheSeal: the checks at the seal were made and
    found faults. TestsCouldNotBeRun: the run on the base workspace could not run because of the suite itself, which
    pytest could not collect or whose path was refused; that is the writer's doing, and the suite is written once more.
    ChecksCouldNotBeMade: at least one check at the seal could not be made for another reason, and the report says why.
    HeldAtTheSeal: they all held."""

    RefusedByTheWriter = "RefusedByTheWriter"
    RefusedAtTheSeal = "RefusedAtTheSeal"
    TestsCouldNotBeRun = "TestsCouldNotBeRun"
    ChecksCouldNotBeMade = "ChecksCouldNotBeMade"
    HeldAtTheSeal = "HeldAtTheSeal"


# A run that could not run for one of these causes is the suite's own doing, which a rewrite can mend; any other cause
# is the place it ran in, which a rewrite cannot.
THE_SUITES_DOING = frozenset({RunCause.TestsNotCollected, RunCause.TestFilePathRefused})


def _is_the_suites_doing(report: suitechecks.SealReport) -> bool:
    return report.state is suitechecks.SuiteChecksState.CouldNotBeChecked and report.base_cause in THE_SUITES_DOING


NOTHING_MISSING_FAULTS = frozenset({suitechecks.SuiteFaultKind.OnlyGuards, suitechecks.SuiteFaultKind.FailsOnlyAtNewNames})


def _shows_nothing_missing(report: suitechecks.SealReport) -> bool:
    """Whether a refused suite's only faults say that nothing it tests is missing on the base (AlreadyHoldsOnTheBase).
    A suite with a test of new behaviour that passes there stays Refused: the test may be the writer's mistake."""
    faults = [fault for result in report.checks().values() for fault in result.faults]
    return (report.state is suitechecks.SuiteChecksState.FaultsFound
            and all(fault.kind in NOTHING_MISSING_FAULTS for fault in faults))


@dataclass(frozen=True)
class WriterAttempt:
    """One suite the writer gave, with its checks. `told` is what the writer was told about the attempt before it, and
    the empty text for the first."""

    attempt: Attempt
    outcome: RefusedByTheWriter | CheckedAtTheSeal
    told: str

    @property
    def state(self) -> AttemptState:
        """RefusedByTheWriter for a RefusedByTheWriter outcome; otherwise HeldAtTheSeal when the report's state is
        AllHeld, ChecksCouldNotBeMade when it is CouldNotBeChecked, and RefusedAtTheSeal when it is FaultsFound."""
        if isinstance(self.outcome, RefusedByTheWriter):
            return AttemptState.RefusedByTheWriter
        if _is_the_suites_doing(self.outcome.report):
            return AttemptState.TestsCouldNotBeRun
        return {
            suitechecks.SuiteChecksState.AllHeld: AttemptState.HeldAtTheSeal,
            suitechecks.SuiteChecksState.CouldNotBeChecked: AttemptState.ChecksCouldNotBeMade,
            suitechecks.SuiteChecksState.FaultsFound: AttemptState.RefusedAtTheSeal,
        }[self.outcome.report.state]


@dataclass(frozen=True)
class OverruledAssumption:
    """An assumption of the readings that a requirement the people changed or dropped overrules (issue #521): the
    requirement's sentence as `point`, and the name of code that the assumption's topic, that sentence and the
    people's words all hold."""

    assumption: Question
    point: str
    name: str


@dataclass(frozen=True)
class SuiteResult:
    """What `write_suite` gave, step by step.

    `steps` holds every step that ran, in the order run, three readings among them; when the ending is StepFailed the
    last one is the step that failed.
    `prepared` is None exactly when the step Prepare did not end Done, and `notes` is None exactly when no notes were
    built, which is when the ticket was not prepared or is not auditable.
    `outline` is how much of the repo's outline `prepare` and the writer were given (`ticketread.outline_within`).
    The tuples hold what each step gave and are empty for a step that did not run: `requirements`, `readings` (those
    that were read), `questions` (in the order of `questions_for`, over the limit last), `assumptions` (the points of
    the readings given no test), `answers` (what the writer was given), `attempts` (in order, at most two).
    `files` are the files of the last attempt that went through the checks at the seal, and empty when none did;
    `tests` are their tests with their basis.
    `withheld` holds the requirements not given to the writer, each with why, in the order of `requirements`.
    `requirement_changes` holds what the replay's stand-in found the people did with each requirement reviewed
    (`write_suite`'s `review_requirements`), in their order; the step RequirementChanges in `steps` says whether the
    review ran.
    `overruled_assumptions` holds the assumptions a changed or dropped requirement overrules (issue #521), in
    the order of `assumptions`: they stay in `assumptions` and the checks at the seal, and never reach the writer.
    """

    ending: SuiteEnding
    steps: tuple[StepRecord, ...]
    prepared: ticketread.PreparedTicket | None
    notes: ticketread.RepoNotes | None
    outline: ticketread.OutlineState
    requirements: tuple[ticketread.Requirement, ...]
    readings: tuple[Reading, ...]
    questions: tuple[QuestionRecord, ...]
    assumptions: tuple[Question, ...]
    answers: tuple[WriterAnswer, ...]
    attempts: tuple[WriterAttempt, ...]
    files: Mapping[str, str]
    tests: tuple[SuiteTest, ...]
    withheld: tuple[WithheldRequirement, ...] = ()
    requirement_changes: tuple[standin.RequirementChange, ...] = ()
    overruled_assumptions: tuple[OverruledAssumption, ...] = ()

    @property
    def unsettled_examples(self) -> tuple[str, ...]:
        """The sentences of the requirements of the kind Example whose question was not Settled, in their order."""
        return _examples_except(self.requirements, self.questions, lambda record: record.asked is Asked.Settled)

    @property
    def examples_not_exact(self) -> tuple[str, ...]:
        """The sentences of the requirements of the kind Example whose question was not settled as
        `questions.EXACTLY_THIS_FORM`, in their order: a test may hold the literal of no other example."""
        return _examples_except(self.requirements, self.questions, _settled_as_exact)


def _settled_as_exact(record: QuestionRecord) -> bool:
    return (
        record.asked is Asked.Settled and record.answer.said is standin.Said.AChoice
        and record.answer.choice == EXACTLY_THIS_FORM
    )


def _examples_except(
    requirements: Sequence[ticketread.Requirement], questions: Sequence[QuestionRecord],
    kept_out: Callable[[QuestionRecord], bool],
) -> tuple[str, ...]:
    """The sentences of the Example requirements, but those whose Example question's record is `kept_out`."""
    left_out = {
        record.question.source for record in questions
        if record.question.kind is QuestionKind.Example and kept_out(record)
    }
    return tuple(
        requirement.sentence for requirement in requirements
        if requirement.kind is ticketread.RequirementKind.Example and requirement.sentence not in left_out
    )


NOTHING_SAID = standin.Answer(standin.Said.Nothing, "", "", ())
WRITER_REFUSAL_HEAD = (
    "\n\nAn earlier set of tests you wrote for this ticket was refused before it was run, for these faults. Write the "
    "tests again without them.\n"
)
REPLY_UNREADABLE_TOLD = (
    "- ReplyUnreadable: the reply could not be read as the files asked for: one JSON object of files, each path "
    "relative, inside the repo, ending in .py and given once, each source Python that parses, with at least one test "
    "function between them."
)


def writer_refusal_text(refusal: TestsRefused) -> str:
    """What the writer is told when its own checks refused its suite: every fault, each with its kind, subject and
    detail, a behaviour fault with its kind, file, line and detail; for a reply that could not be read, that and the
    form asked for."""
    if refusal.reason is Refusal.ReplyUnreadable:
        lines = [REPLY_UNREADABLE_TOLD]
    else:
        lines = [
            f"- {fault.fault} in {path} at line {fault.line}: {fault.detail}"
            for path in sorted(refusal.faults) for fault in refusal.faults[path]
        ]
        lines += [
            f"- {fault.kind} on {fault.subject or 'the whole suite'}" + (f": {fault.detail}" if fault.detail else "")
            for fault in refusal.claim_faults
        ]
    return WRITER_REFUSAL_HEAD + "\n".join(lines) + "\n"


def _failure_state(error: Exception, refused: tuple[type[Exception], ...]) -> StepState:
    if isinstance(error, refused):
        return StepState.ReplyRefused
    if isinstance(error, ModelReplyUnusable):
        return StepState.ReplyUnusable
    if isinstance(error, BudgetSpent):
        return StepState.BudgetSpent
    return StepState.CallFailed


def _failed(step: Step, reader: str, error: Exception, refused: tuple[type[Exception], ...]) -> StepRecord:
    # A dataclass exception such as BudgetSpent has no message, so its fields are shown instead.
    detail = f"{type(error).__name__}: {error}" if str(error) else repr(error)
    return StepRecord(step, reader, _failure_state(error, refused), detail)


def _done(step: Step, reader: str = "") -> StepRecord:
    return StepRecord(step, reader, StepState.Done, "")


def _choices_overlapping(
    requirements: Sequence[ticketread.Requirement], alternatives: Sequence[ticketread.Alternative],
) -> dict[ticketread.Requirement, tuple[int, ...]]:
    """Each requirement whose sentence overlaps the quote of a choice the ticket offers (one holds the other, both
    squeezed), mapped to the positions of those choices among `alternatives`, in the order of `requirements`."""
    found = {}
    for requirement in requirements:
        sentence = ticketread.squeezed(requirement.sentence)
        offered = tuple(
            position for position, alternative in enumerate(alternatives)
            if (quote := ticketread.squeezed(alternative.quote)) in sentence or sentence in quote
        )
        if offered:
            found[requirement] = offered
    return found


def _withheld(
    overlapping: Mapping[ticketread.Requirement, tuple[int, ...]], alternatives: Sequence[ticketread.Alternative],
    records: Sequence[QuestionRecord],
) -> tuple[WithheldRequirement, ...]:
    """The requirements that overlap a choice whose question was not Settled, each with the first such choice. A
    requirement whose every overlapping choice was settled is not withheld: the writer has the settled answers."""
    # questions_for puts the choices the ticket offers first, in their order, so their records are in that order too.
    choice_records = [record for record in records if record.question.kind is QuestionKind.TicketOffersAChoice]
    withheld = []
    for requirement, offered in overlapping.items():
        open_choices = [position for position in offered if choice_records[position].asked is not Asked.Settled]
        if open_choices:
            first = open_choices[0]
            withheld.append(WithheldRequirement(
                requirement, ticketread.squeezed(alternatives[first].quote), choice_records[first].asked,
            ))
    return tuple(withheld)


_NAME_BREAKS = re.compile(r"[\s`\"'“”‘’()\[\]{},;:!?<>=]+")


def code_names(text: str) -> set[str]:
    """The names of code a text holds, in lower case: each piece between white space, quotes, backticks, brackets and
    `,;:!?<>=`, without a full stop at its end, that has a letter and either starts with `--` (an option) or holds `.`,
    `_` or `/` with a part of two characters or more around them (a file, a dotted name, an identifier, a path). So
    `conanfile.py`, `np.array`, `fill_value` and `--requires` are names, and "e.g.", "2.30.0" and "upgrade-config"
    are not. A name with none of those marks, such as `FsspecStore`, is not found."""
    names = set()
    for piece in _NAME_BREAKS.split(text):
        piece = piece.rstrip(".")
        if not re.search(r"[A-Za-z]", piece):
            continue
        marked = bool(re.search(r"[._/]", piece)) and any(len(part) >= 2 for part in re.split(r"[._/]+", piece))
        if marked or (piece.startswith("--") and len(piece) > 2):
            names.add(piece.lower())
    return names


def overruled_assumptions(
    assumptions: Sequence[Question], settled: Sequence[tuple[str, str]],
) -> tuple[OverruledAssumption, ...]:
    """The assumptions, in their order, that a settled point overrules. `settled` holds each settled point with the
    people's words it rests on, as (point, quote); `_write_from` gives the sentences of the requirements the people
    changed or dropped, which the readings read as the ticket wrote them.

    An assumption is overruled when its topic, the point and the quote hold one name of code (`code_names`): the
    readings assumed something about a case that the people's own words then settled otherwise. The first such point
    and the first such name, in sorted order, are given. A script cannot tell an answer that contradicts an
    assumption about another case, or a case named in words with no such name ("a recipe file"), so the writer is
    also told that an answer wins over an assumption (`testwriter.ANSWER_WINS_RULE`). The reader's choice is never
    read: what makes an assumption one about a case is its topic.
    """
    found = []
    for assumption in assumptions:
        topic_names = code_names(assumption.topic)
        for point, quote in settled:
            shared = topic_names & code_names(point) & code_names(quote)
            if shared:
                found.append(OverruledAssumption(assumption, point, min(shared)))
                break
    return tuple(found)


def _answers_faults(questions: Sequence[Question], given: Sequence[object], quote_from_needed: bool) -> list[str]:
    """Why the answers given are not one answer per question, each of one of the three forms of `standin.Answer`, at
    most one fault per answer. With `quote_from_needed`, an answer that is not Nothing must also say where its quote
    was found."""
    if len(given) != len(questions):
        return [f"{len(given)} answers were given to {len(questions)} questions"]
    faults = []
    for number, (question, answer) in enumerate(zip(questions, given, strict=True), start=1):
        if not isinstance(answer, standin.Answer):
            faults.append(f"answer {number} is not a standin.Answer")
        elif answer.said is standin.Said.Nothing:
            if answer.choice or answer.quote or answer.quote_from:
                faults.append(f"answer {number} settles nothing and still gives a choice or a quote")
        elif not answer.quote.strip() or (quote_from_needed and not answer.quote_from):
            faults.append(f"answer {number} rests on no quote of what people wrote")
        elif answer.said is standin.Said.AChoice and answer.choice not in question.choices:
            faults.append(f"answer {number} names {answer.choice!r}, which is not a choice on offer")
        elif answer.said is standin.Said.SomethingElse and not answer.choice.strip():
            faults.append(f"answer {number} says something else is chosen and does not say what")
    return faults


def write_suite(
    ticket: str, repo: str, base_workspace: Path, calls: ModelCalls, answer: Answerer, runner: Runner,
    timeout_s: float = DEFAULT_TIMEOUT_S, question_limit: int = DEFAULT_QUESTION_LIMIT,
    seal_runs: int = DEFAULT_SEAL_RUNS, max_files: int = ticketread.DEFAULT_MAX_FILES,
    max_source_chars: int = ticketread.DEFAULT_MAX_SOURCE_CHARS,
    agreed_shape_of: "Callable[[TicketRead], Sequence[ShapeEntry]]" = lambda read: (),
    review_requirements: RequirementReviewer | standin.NoRequirementReview = standin.NoRequirementReview.NotGiven,
    max_outline_chars: int = ticketread.DEFAULT_MAX_OUTLINE_CHARS,
    progress: Callable[[str], None] = no_progress,
) -> SuiteResult:
    """Go from a ticket, the repo's name (`owner/name`) and the base workspace to a suite that passed the checks at the
    seal, by the steps of this module's docstring.

    `progress` is given the seconds of the read and then the lines `write_from` gives it.

    The answers of `answer` are the replay's stand-in's (issue #418): a question it Settled as AChoice is given to the
    writer as a `testwriter.SettledInTheirWords` of its topic and the quote, never with the choice's text, which is a
    reader's wording; the choice stays in the question's record. This holds for a question of the kind
    ReadingsDiffer; the choices of TicketOffersAChoice and Example are the ticket's outcomes and the auditor's own
    wording, never a reader's, and such a question is given as a SettledQuestion, as `write_from` gives it. (`write_from` called by itself takes a person's
    answers, whose choice is their own, and gives a SettledQuestion as before.)
    The checks at the seal also run `suitechecks.check_literals` with the read's assumptions (issue #417), so a test
    that holds a literal of an assumption, or expects a text that neither the ticket nor the answers hold, refuses the
    suite as the other faults do.

    `review_requirements` is the replay's stand-in asked whether the people of the change changed or dropped a
    requirement (issue #419; `standin.requirement_changes` bound to the case's texts), and NotGiven by default, which
    reviews nothing and adds no step. When given, it is called once, after the step Answers, with the requirements of
    the kind Requirement in their order, and not at all when there is none; its result is the step
    `Step.RequirementChanges`, classed as the step Answers is (a StandInRefused, or a result that is not one
    RequirementChange per requirement given with its sentence, is ReplyRefused and ends the run StepFailed). Each
    RequirementChange is kept in `SuiteResult.requirement_changes`. An Unchanged requirement reaches the writer as
    before. A Changed one is not given as a Stated answer: it reaches the writer as a `testwriter.ChangedRequirement`
    of its sentence and the quote, named after the settled questions (`Q<n>`, in the requirements' order). A Dropped
    one reaches the writer not at all.

    It is `read_ticket` and then, when the read is ReadyForAnswers, `write_from` with the answers `answer` gives,
    after the check that each of them that is not Nothing rests on a quote of what people wrote (`quote_from`), and
    with the agreed shape `agreed_shape_of` gives for the read, called once before `answer` (decision 214).

    The outline and sources are `ticketread.outline_within` (of the ticket and `max_outline_chars`) and
    `ticketread.sources` of the base workspace, and the notes
    `ticketread.notes` of the files `prepare` chose and the ticket, `for_reading` for the readings and `for_writer` for
    the writer.
    The readers are READERS, each one call of `calls.reading`; the matching is one call of `calls.grouping` on the
    readings that were read, and is NotTried when none was.
    `answer` is called once with the questions asked, and not at all when none is, which makes the step Answers
    NotTried; a reply that is not one answer per question, or that raises `standin.StandInRefused`, makes the step
    Answers ReplyRefused, and any other exception it raises is classed as a call's is, by StepState.
    A requirement, of either kind, whose sentence overlaps the quote of a choice the ticket offers (one holds the other,
    with white space squeezed) is never given to the writer by itself and is no Example question: when every choice it
    overlaps was Settled the writer has their settled answers, and otherwise it is in `withheld` with the first of
    those choices whose question was NobodySettledIt or OverTheLimit.
    A question Settled as AChoice is given to the writer as a `testwriter.SettledQuestion` of its topic, the answer's
    choice and the answer's quote; one Settled as SomethingElse as a `testwriter.SettledOtherwise` of its topic,
    through `testwriter.topic_without_quoted` (`write_from` gives a person's whole, since they saw it), and the quote
    only, so the stand-in's own sentence of what was chosen stays in the record and reaches no prompt of the writer.
    Both are named Q1, Q2, ... in the order of the questions.
    The writer is called at most twice. Its first suite is checked by its own checks (those of
    `write_tests_for_requirements`) and then, when they accept it, by `suitechecks.check_seal` with the writer's
    answers, `SuiteResult.examples_not_exact` (a test may hold the literal of an example only when it was settled as
    `questions.EXACTLY_THIS_FORM`), `runner`, `timeout_s`, `seal_runs` and the default import roots. The writer is
    told the code runs WithTheTests (`testwriter.CodeRuns`), as it does under the replay's runners, and is given the
    read's assumptions with the rule that none gets a test or a guard of its opposite (issue #507), except those a
    requirement the people changed or dropped overrules (`overruled_assumptions`, issue #521),
    which are named in `SuiteResult.overruled_assumptions`; the checks at the seal still get every one. The writer is
    also given each question nobody settled (NobodySettledIt or OverTheLimit) with the rule that it gets no test
    (`testwriter.UNSETTLED_RULE`), its topic cut as an assumption's when it is ReadingsDiffer, and the checks at the
    seal read those questions' topics with the assumptions'. Each settled
    answer reaches it with the `subject` of its quote (`standin.Answer.subject`, issue #511). When the report
    is CouldNotBeChecked, as for a run on the base workspace that could not run or timed out, or a base workspace that
    is missing, the run ends ChecksCouldNotBeMade, with each reason in the attempt's report and no rewrite. When either
    refuses it the writer is called once more with the repo notes followed by what it is told: every fault of its own
    checks, each with its kind, subject and detail (for a behaviour fault, its kind, file, line and detail), or
    `suitechecks.refusal_text` of the report and its `base_output`. A writer's call that fails is not an attempt: the
    run ends StepFailed with the step Writing.
    The checks of every model reply named in the docstrings of `ticketread`, `questions`, `standin` and `testwriter`
    apply here; a reply they refuse is ReplyRefused and never used.
    The base workspace is never written to, nothing is sealed, and no file is written.
    """
    started = time.monotonic()
    read = read_ticket(
        ticket, repo, base_workspace, calls, question_limit, max_files, max_source_chars, max_outline_chars,
    )
    progress(f"read of the ticket: {read.ending}, {time.monotonic() - started:.1f} s")
    if read.ending is ReadEnding.NotAuditable:
        return _unwritten(read, SuiteEnding.NotAuditable, ())
    if read.ending is ReadEnding.StepFailed:
        return _unwritten(read, SuiteEnding.StepFailed, ())
    agreed_shape = tuple(agreed_shape_of(read))
    given: tuple[standin.Answer, ...] = ()
    if read.asked:
        asked = [item.question for item in read.asked]
        try:
            given = tuple(answer(asked))
        except Exception as error:
            failed = _failed(Step.Answers, "", error, (standin.StandInRefused,))
            return _unwritten(read, SuiteEnding.StepFailed, (failed,))
        faults = _answers_faults(asked, given, quote_from_needed=True)
        if faults:
            failed = StepRecord(Step.Answers, "", StepState.ReplyRefused, "; ".join(faults))
            return _unwritten(read, SuiteEnding.StepFailed, (failed,))
    return _write_from(
        read, given, base_workspace, calls, runner, timeout_s, seal_runs, agreed_shape, AnsweredBy.StandIn,
        review_requirements, suitechecks.DEFAULT_IMPORT_ROOTS, testwriter.CodeRuns.WithTheTests, progress,
    )


class AnsweredBy(StrEnum):
    """Whose answers `write_from` goes on from. Person: a person's, whose choice is their own words. StandIn: the
    replay's stand-in's, whose choice is a reader's wording that the quote it rests on may not support in every
    detail (issue #418)."""

    Person = "Person"
    StandIn = "StandIn"


def _review_faults(
    requirements: Sequence[ticketread.Requirement], changes: Sequence[object],
) -> list[str]:
    """Why `changes` is not one RequirementChange per requirement reviewed, in their order, each with the requirement's
    sentence, and with a quote and where it was found for a requirement Changed or Dropped."""
    if len(changes) != len(requirements):
        return [f"{len(changes)} results were given for {len(requirements)} requirements"]
    faults = []
    for number, (requirement, change) in enumerate(zip(requirements, changes, strict=True), start=1):
        if not isinstance(change, standin.RequirementChange) or not isinstance(change.fate, standin.RequirementFate):
            faults.append(f"result {number} is not a standin.RequirementChange")
        elif change.sentence != requirement.sentence:
            faults.append(f"result {number} is of another sentence than requirement {number}")
        elif change.fate is not standin.RequirementFate.Unchanged and not (change.quote.strip() and change.quote_from):
            faults.append(f"result {number} changes its requirement and rests on no quote of what people wrote")
    return faults


def _unwritten(read: "TicketRead", ending: SuiteEnding, more_steps: tuple[StepRecord, ...]) -> SuiteResult:
    """The SuiteResult of a run that stopped before the writer: what the read gave, and no question record."""
    return SuiteResult(
        ending=ending, steps=read.steps + more_steps, prepared=read.prepared, notes=read.notes, outline=read.outline,
        requirements=read.requirements, readings=read.readings, questions=(), assumptions=read.assumptions,
        answers=(), attempts=(), files={}, tests=(), withheld=(),
    )


class ReadEnding(StrEnum):
    """How `read_ticket` ended.

    ReadyForAnswers: the ticket was prepared and is auditable, its requirements were listed, and the questions are
    known; `write_from` can go on from it once the answers arrive.
    NotAuditable: the ticket rests on a document outside the repo; `TicketRead.prepared.auditable` names why and
    `prepared.outside_documents` the links.
    StepFailed: Prepare or Requirements did not end Done; the last of `TicketRead.steps` says which and why. A reading
    or the matching that does not end Done does not stop the read; it only finds no point of difference.
    """

    ReadyForAnswers = "ReadyForAnswers"
    NotAuditable = "NotAuditable"
    StepFailed = "StepFailed"


@dataclass(frozen=True)
class TicketRead:
    """What `read_ticket` gave: the first half of `write_suite`, up to the questions, as plain data.

    `ticket` and `repo` are as the caller gave them. `steps` holds every step that ran, in the order run, three
    readings among them; when the ending is StepFailed the last one is the step that failed.
    `prepared` is None exactly when the step Prepare did not end Done, and `notes` is None exactly when no notes were
    built, which is when the ticket was not prepared or is not auditable, as in `SuiteResult`; `outline` too is as in
    `SuiteResult`.
    The tuples are empty for a step that did not run: `requirements`, `readings` (those that were read), `asked` (the
    questions to ask, at most the limit), `over_the_limit` (those left out because of it), both in the order of
    `questions.questions_for`, `assumptions` (the points of the readings given no test, decision 210), and
    `overlapping_a_choice`: the requirements, in their order, whose sentence overlaps the quote of a choice the ticket
    offers (one holds the other, with white space squeezed), which are never given to the writer by themselves and are
    withheld unless every choice they overlap is settled (`WithheldRequirement`).

    `to_json` gives the result as one JSON text and `TicketRead.from_json` gives it back equal, so it can be stored
    and read in another process.
    """

    ending: ReadEnding
    ticket: str
    repo: str
    steps: tuple[StepRecord, ...]
    prepared: ticketread.PreparedTicket | None
    notes: ticketread.RepoNotes | None
    outline: ticketread.OutlineState
    requirements: tuple[ticketread.Requirement, ...]
    readings: tuple[Reading, ...]
    asked: tuple[OpenQuestion, ...]
    over_the_limit: tuple[OpenQuestion, ...]
    assumptions: tuple[Question, ...]
    overlapping_a_choice: tuple[ticketread.Requirement, ...]

    def to_json(self) -> str:
        """The result as one JSON object, UTF-8 text: a key `form` with the text `blamingo-ticket-read-3`, and one key
        per field, each enum by its member's name and each dataclass as an object of its fields. Equal results give
        the same text."""
        return json.dumps({"form": TICKET_READ_FORM} | _as_json(self), sort_keys=True, ensure_ascii=False)

    @classmethod
    def from_json(cls, text: str) -> "TicketRead":
        """The result `to_json` gave as `text`, equal to the one written.

        Raises NotATicketRead for anything else: a text that is not JSON, is nested too deep or gives a key twice in
        one object, an object whose `form` is not `blamingo-ticket-read-3`, a key missing or one more, a value of
        another type, a name that is no member of its enum, and a result that `read_ticket` cannot give
        (`TicketRead.fault`).
        A read of the form `blamingo-ticket-read-1`, stored before the key `outline` (issue #480), has every key but
        that one and is read with the outline Whole, which every prompt before #480 was given.
        A read of the form `blamingo-ticket-read-2`, or of the form 1, stored before a file could be shown in part
        (issue #483), is read with no file shown in part when its notes have no key `shown_in_part`, since none was.
        """
        try:
            stored = json_with_each_key_once(text)
        except (ValueError, RecursionError) as error:
            raise NotATicketRead(f"not JSON: {type(error).__name__}") from error
        if not isinstance(stored, dict):
            raise NotATicketRead("not a JSON object")
        if stored.get("form") == TICKET_READ_FORM_BEFORE_THE_OUTLINE and "outline" not in stored:
            stored = stored | {"form": TICKET_READ_FORM_BEFORE_PARTS, "outline": ticketread.OutlineState.Whole.name}
        if stored.get("form") == TICKET_READ_FORM_BEFORE_PARTS:
            stored = stored | {"form": TICKET_READ_FORM}
            if isinstance(stored.get("notes"), dict):
                stored["notes"] = {"shown_in_part": []} | stored["notes"]
        if stored.get("form") != TICKET_READ_FORM:
            raise NotATicketRead(f"its form is not {TICKET_READ_FORM}")
        read = _from_json(cls, {key: value for key, value in stored.items() if key != "form"}, "the read")
        fault = read.fault()
        if fault:
            raise NotATicketRead(fault)
        return read

    def fault(self) -> str:
        """Why `read_ticket` cannot have given this read, or the empty text when it can.

        Its parts must fit its ending: ReadyForAnswers with `prepared` and `notes` and an auditable ticket;
        NotAuditable with `prepared`, a ticket that is not auditable, and no notes; StepFailed with a step that did not
        end Done. A read that is not ReadyForAnswers has no requirement, reading, question, assumption or requirement
        overlapping a choice.
        A ReadyForAnswers read must also hold what `read_ticket` derives from the ticket and the prepared ticket:
        each alternative's quote and each requirement's sentence squeezed and whole sentences or a whole line of the
        ticket, the outcomes at least two different texts that are not empty, no sentence listed twice;
        `overlapping_a_choice` exactly the requirements that overlap a choice; the questions, asked then over the
        limit, starting with exactly those `questions.questions_for` makes of the alternatives and of the Example
        requirements that overlap no choice, and the rest points the readings disagree on, as the assumptions are
        points they do not. What the readings and the matching gave cannot be checked without the model.
        """
        if self.notes is not None and self.prepared is None:
            return "it has notes and no prepared ticket"
        if self.ending is not ReadEnding.ReadyForAnswers:
            if self.requirements or self.readings or self.asked or self.over_the_limit or self.assumptions \
                    or self.overlapping_a_choice:
                return f"it is {self.ending.name} and still holds requirements, readings, questions or assumptions"
        if self.ending is ReadEnding.ReadyForAnswers:
            if self.prepared is None or self.notes is None or self.prepared.auditable is not ticketread.Auditable.Yes:
                return "it is ReadyForAnswers with no prepared ticket, no notes, or a ticket that is not auditable"
            return self._derived_fault(self.prepared)
        if self.ending is ReadEnding.NotAuditable:
            if self.prepared is None or self.prepared.auditable is ticketread.Auditable.Yes or self.notes is not None:
                return "it is NotAuditable with no prepared ticket, an auditable one, or notes"
            return ""
        if self.first_failed_step() is None:
            return "it is StepFailed and no step failed"
        return ""

    def first_failed_step(self) -> StepRecord | None:
        """The first step that did not end Done, which says why a StepFailed read failed: after a failed reading the
        other readings are still asked, so it need not be the last."""
        return next((step for step in self.steps if step.state is not StepState.Done), None)

    def _derived_fault(self, prepared: ticketread.PreparedTicket) -> str:
        """Why the parts `read_ticket` derives from the ticket and the prepared ticket are not what it derives."""
        for position, alternative in enumerate(prepared.alternatives):
            if not self._in_the_ticket(alternative.quote):
                return f"the quote of alternative {position} is not a sentence of the ticket"
            outcomes = alternative.outcomes
            if any(not outcome.strip() for outcome in outcomes) or len({ticketread.squeezed(o) for o in outcomes}) < 2:
                return f"alternative {position} does not hold two different outcomes that are not empty"
        for position, requirement in enumerate(self.requirements):
            if not self._in_the_ticket(requirement.sentence):
                return f"requirement {position} is not a sentence of the ticket"
        if len({requirement.sentence for requirement in self.requirements}) != len(self.requirements):
            return "a requirement is listed twice"
        overlapping = _choices_overlapping(self.requirements, prepared.alternatives)
        if self.overlapping_a_choice != tuple(overlapping):
            return "its requirements overlapping a choice are not those that overlap one"
        given_alone = [requirement for requirement in self.requirements if requirement not in overlapping]
        derived = questions_for(prepared.alternatives, given_alone, (), 0).over_the_limit
        every = (*self.asked, *self.over_the_limit)
        if every[:len(derived)] != derived:
            return "its questions do not start with one per choice the ticket offers and one per Example requirement"
        if any(
            item.kind is not QuestionKind.ReadingsDiffer or item.source != item.question.topic
            or questions.kind_of(item.question) is not questions.PointKind.Disagreed
            for item in every[len(derived):]
        ):
            return "a question after the choices and the examples is not a point the readings disagree on"
        if any(questions.kind_of(topic) is questions.PointKind.Disagreed for topic in self.assumptions):
            return "an assumption is a point the readings disagree on"
        return ""

    def _in_the_ticket(self, sentence: str) -> bool:
        return bool(sentence) and sentence == ticketread.squeezed(sentence) \
            and ticketread.is_a_sentence_of(sentence, self.ticket)


TICKET_READ_FORM = "blamingo-ticket-read-3"
TICKET_READ_FORM_BEFORE_PARTS = "blamingo-ticket-read-2"
TICKET_READ_FORM_BEFORE_THE_OUTLINE = "blamingo-ticket-read-1"


class KeyGivenTwice(ValueError):
    """A JSON object gives one key twice, which `json.loads` would read as its last value."""


def _each_key_once(pairs: list[tuple[str, object]]) -> dict[str, object]:
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise KeyGivenTwice("a JSON object gives one key twice")
    return dict(pairs)


def json_with_each_key_once(text: str) -> object:
    """`json.loads` of the text, raising KeyGivenTwice for an object that gives one key twice."""
    return json.loads(text, object_pairs_hook=_each_key_once)


def _as_json(value: object) -> object:
    if isinstance(value, Enum):
        return value.name
    if is_dataclass(value):
        return {field.name: _as_json(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, tuple):
        return [_as_json(item) for item in value]
    if isinstance(value, Mapping):
        return {key: _as_json(item) for key, item in value.items()}
    return value


def _from_json(kind: object, stored: object, where: str) -> object:
    """The value of type `kind` that `_as_json` gave as `stored`. Raises NotATicketRead, naming `where`, for any other.
    Only the types a TicketRead holds are known."""
    origin, args = get_origin(kind), get_args(kind)
    if origin is UnionType and NoneType in args:
        if stored is None:
            return None
        (inner,) = (arg for arg in args if arg is not NoneType)
        return _from_json(inner, stored, where)
    if isinstance(kind, type) and issubclass(kind, Enum):
        if not isinstance(stored, str) or stored not in kind.__members__:
            raise NotATicketRead(f"{where} is no member of {kind.__name__}")
        return kind[stored]
    if isinstance(kind, type) and is_dataclass(kind):
        names = [field.name for field in fields(kind)]
        if not isinstance(stored, dict) or set(stored) != set(names):
            raise NotATicketRead(f"{where} is not an object of exactly the fields of {kind.__name__}")
        hints = get_type_hints(kind)
        return kind(**{name: _from_json(hints[name], stored[name], f"{where}.{name}") for name in names})
    if origin is tuple and len(args) == 2 and args[1] is Ellipsis:
        if not isinstance(stored, list):
            raise NotATicketRead(f"{where} is not a list")
        return tuple(_from_json(args[0], item, f"{where}[{position}]") for position, item in enumerate(stored))
    if origin is collections.abc.Mapping and args[0] is str:
        if not isinstance(stored, dict):
            raise NotATicketRead(f"{where} is not an object")
        return {key: _from_json(args[1], item, f"{where} under a key") for key, item in stored.items()}
    if kind is str:
        if not isinstance(stored, str):
            raise NotATicketRead(f"{where} is not a text")
        return stored
    raise TypeError(f"a TicketRead holds no {kind}")


class NotATicketRead(ValueError):
    """`TicketRead.from_json` was given a text that is not a result of `TicketRead.to_json`. The message says what is
    wrong with it."""


@dataclass(eq=False)
class NotReadyForAnswers(Exception):
    """`write_from` was given a TicketRead whose ending is not ReadyForAnswers, so there is nothing to write from."""

    ending: ReadEnding


def read_ticket(
    ticket: str, repo: str, base_workspace: Path, calls: ModelCalls,
    question_limit: int = DEFAULT_QUESTION_LIMIT, max_files: int = ticketread.DEFAULT_MAX_FILES,
    max_source_chars: int = ticketread.DEFAULT_MAX_SOURCE_CHARS,
    max_outline_chars: int = ticketread.DEFAULT_MAX_OUTLINE_CHARS,
) -> TicketRead:
    """The first half of `write_suite`: steps 1 to 4 of this module's docstring, with the same calls, prompts, checks
    and step records as `write_suite` makes them, up to the questions.
    The outline `prepare` and the notes get is `ticketread.outline_within` of the base workspace, the ticket and
    `max_outline_chars`, and `TicketRead.outline` names its state.

    `calls.prepare`, `calls.requirements`, `calls.reading` (once per reader of READERS) and `calls.grouping` are the
    only calls made; `calls.writing` is never called. The questions are `questions.questions_for` of the ticket's
    alternatives, the requirements that overlap no choice, the readings' topics and `question_limit`.
    It ends NotAuditable when the ticket rests on a document outside the repo, with no call after Prepare; StepFailed
    when Prepare, Requirements, a reading or the matching did not end Done, since then the questions are not known
    (review of 2026-12-12, A8): every reading is still asked, the matching is not, and the first step that did not end
    Done says which; ReadyForAnswers otherwise, also when no question is asked.
    The base workspace is never written to, and no file is written.
    """
    steps: list[StepRecord] = []
    readings: list[Reading] = []

    def ended(
        ending: ReadEnding, prepared: ticketread.PreparedTicket | None = None,
        notes: ticketread.RepoNotes | None = None, requirements: tuple[ticketread.Requirement, ...] = (),
        plan: questions.QuestionPlan = questions.QuestionPlan((), (), ()),
        overlapping: tuple[ticketread.Requirement, ...] = (), read: tuple[Reading, ...] = (),
    ) -> TicketRead:
        return TicketRead(
            ending=ending, ticket=ticket, repo=repo, steps=tuple(steps), prepared=prepared, notes=notes,
            outline=outline.state, requirements=requirements, readings=read, asked=plan.asked,
            over_the_limit=plan.over_the_limit, assumptions=plan.assumptions, overlapping_a_choice=overlapping,
        )

    outline = ticketread.outline_within(base_workspace, ticket, max_outline_chars)
    sources = ticketread.sources(base_workspace)
    try:
        prepared = ticketread.prepare(ticket, repo, outline.text, sources.keys(), calls.prepare, max_files)
    except Exception as error:
        steps.append(_failed(Step.Prepare, "", error, (ticketread.PrepareRefused,)))
        return ended(ReadEnding.StepFailed)
    steps.append(_done(Step.Prepare))
    if prepared.auditable is not ticketread.Auditable.Yes:
        return ended(ReadEnding.NotAuditable, prepared)
    notes = ticketread.notes(repo, outline.text, sources, prepared.files, max_source_chars, ticket)

    try:
        requirements = ticketread.requirements(ticket, calls.requirements)
    except Exception as error:
        steps.append(_failed(Step.Requirements, "", error, (ticketread.RequirementsRefused,)))
        return ended(ReadEnding.StepFailed, prepared, notes)
    steps.append(_done(Step.Requirements))

    # Every reading is asked even after one fails: on Foundry the three requests go to the provider together, and a
    # copy that is never asked for is never counted in the job's ledger.
    for reader in READERS:
        try:
            readings.append(questions.read_ticket(ticket, notes.for_reading, calls.reading, reader))
        except Exception as error:
            steps.append(_failed(Step.Reading, reader, error, (ReadingRefused,)))
            continue
        steps.append(_done(Step.Reading, reader))
    if len(readings) < len(READERS):
        return ended(ReadEnding.StepFailed, prepared, notes)
    try:
        topics = group_by_meaning(readings, calls.grouping)
    except Exception as error:
        steps.append(_failed(Step.Grouping, "", error, (GroupingRefused,)))
        return ended(ReadEnding.StepFailed, prepared, notes)
    steps.append(_done(Step.Grouping))

    overlapping = _choices_overlapping(requirements, prepared.alternatives)
    given_alone = [requirement for requirement in requirements if requirement not in overlapping]
    plan = questions_for(prepared.alternatives, given_alone, topics, question_limit)
    return ended(ReadEnding.ReadyForAnswers, prepared, notes, requirements, plan, tuple(overlapping), tuple(readings))


def write_from(
    read: TicketRead, answers: Sequence[standin.Answer], base_workspace: Path, calls: ModelCalls, runner: Runner,
    timeout_s: float = DEFAULT_TIMEOUT_S, seal_runs: int = DEFAULT_SEAL_RUNS, agreed_shape: Sequence[ShapeEntry] = (),
    import_roots: Sequence[str] = suitechecks.DEFAULT_IMPORT_ROOTS,
    code_runs: testwriter.CodeRuns = testwriter.CodeRuns.WithTheTests,
    progress: Callable[[str], None] = no_progress,
) -> SuiteResult:
    """The second half of `write_suite`, from a stored TicketRead and the answers to its asked questions: steps 5 to 7
    of this module's docstring, giving the SuiteResult `write_suite` gives for the same replies and answers.

    `progress` is given, for each attempt, the seconds of the writer's call with its own checks, then the lines of
    `suitechecks.check_seal` and the seconds of all the checks at the seal: states, counts and seconds only, never a
    test's name or text.

    `import_roots` are the folders the `names` check at the seal reads the repo's modules from
    (`suitechecks.check_names`); a job under the split runner adds the import paths of the repo's settings.
    `code_runs` says where `runner` runs the code under test, and the writer is given it
    (`testwriter.requirements_writing_prompt`): Apart for `split_runner.SplitRunner`, WithTheTests otherwise.

    `agreed_shape` is the shape the person agreed (decision 214), empty when none was: the writer is held to it
    (`testwriter.requirements_writing_prompt`), and the checks at the seal take its New names as named
    (`suitechecks.check_seal`'s `agreed_names`).

    Raises NotReadyForAnswers when the read's ending is not ReadyForAnswers, and NotATicketRead when `read_ticket`
    cannot have given it (`TicketRead.fault`).
    The requirements overlapping a choice are found again from the requirements and the alternatives.
    `answers` holds one answer per question of `read.asked`, in their order. When no question was asked it must be
    empty, and the step Answers is NotTried. They are checked before anything is written: one answer per question,
    each of the three forms of `standin.Answer`, a choice on offer for AChoice, a choice that is not empty for
    SomethingElse, and a quote that is not empty for every answer that is not Nothing; any other answers make the step
    Answers ReplyRefused and the ending StepFailed, with no call made. Where the quote was found (`quote_from`) is not
    checked here: `write_suite` checks it of the stand-in's answers, and a person's answers are their own words.
    Only `calls.writing` is called, at most twice, as `write_suite` calls it; the notes for the writer are
    `read.notes.for_writer`. The SuiteResult's `steps` are the read's steps, then Answers, then the writer's.
    The base workspace is never written to, nothing is sealed, and no file is written.
    """
    return _write_from(
        read, answers, base_workspace, calls, runner, timeout_s, seal_runs, agreed_shape, AnsweredBy.Person,
        standin.NoRequirementReview.NotGiven, import_roots, code_runs, progress,
    )


def _write_from(
    read: TicketRead, answers: Sequence[standin.Answer], base_workspace: Path, calls: ModelCalls, runner: Runner,
    timeout_s: float, seal_runs: int, agreed_shape: Sequence[ShapeEntry], answered_by: AnsweredBy,
    review_requirements: RequirementReviewer | standin.NoRequirementReview, import_roots: Sequence[str],
    code_runs: testwriter.CodeRuns, progress: Callable[[str], None],
) -> SuiteResult:
    """`write_from`, for the answers of `answered_by`, with the review of the requirements of `write_suite`."""
    if read.ending is not ReadEnding.ReadyForAnswers:
        raise NotReadyForAnswers(read.ending)
    fault = read.fault()
    if fault:
        raise NotATicketRead(fault)
    given = tuple(answers)
    prepared, notes, requirements = read.prepared, read.notes, read.requirements
    steps = list(read.steps)
    records: list[QuestionRecord] = []
    to_writer: tuple[WriterAnswer, ...] = ()
    attempts: list[WriterAttempt] = []
    files: dict[str, str] = {}
    tests: tuple[SuiteTest, ...] = ()
    withheld: tuple[WithheldRequirement, ...] = ()
    changes: tuple[standin.RequirementChange, ...] = ()
    overruled: tuple[OverruledAssumption, ...] = ()

    def ended(ending: SuiteEnding) -> SuiteResult:
        return SuiteResult(
            ending=ending, steps=tuple(steps), prepared=prepared, notes=notes, outline=read.outline,
            requirements=requirements, readings=read.readings, questions=tuple(records), assumptions=read.assumptions,
            answers=to_writer, attempts=tuple(attempts), files=dict(files), tests=tests, withheld=withheld,
            requirement_changes=changes, overruled_assumptions=overruled,
        )

    if not read.asked and not given:
        steps.append(StepRecord(Step.Answers, "", StepState.NotTried, "No question was asked."))
    else:
        faults = _answers_faults([item.question for item in read.asked], given, quote_from_needed=False)
        if faults:
            steps.append(StepRecord(Step.Answers, "", StepState.ReplyRefused, "; ".join(faults)))
            return ended(SuiteEnding.StepFailed)
        steps.append(_done(Step.Answers))

    if review_requirements is not standin.NoRequirementReview.NotGiven:
        reviewed = [item for item in requirements if item.kind is ticketread.RequirementKind.Requirement]
        if not reviewed:
            steps.append(StepRecord(Step.RequirementChanges, "", StepState.NotTried, "No requirement was listed."))
        else:
            try:
                found = tuple(review_requirements(reviewed))
            except Exception as error:
                steps.append(_failed(Step.RequirementChanges, "", error, (standin.StandInRefused,)))
                return ended(SuiteEnding.StepFailed)
            faults = _review_faults(reviewed, found)
            if faults:
                steps.append(StepRecord(Step.RequirementChanges, "", StepState.ReplyRefused, "; ".join(faults)))
                return ended(SuiteEnding.StepFailed)
            steps.append(_done(Step.RequirementChanges))
            changes = found
    not_as_written = {
        change.sentence for change in changes if change.fate is not standin.RequirementFate.Unchanged
    }

    settled: list[testwriter.SettledAnswer] = []
    for item, said in zip(read.asked, given, strict=True):
        if said.said is standin.Said.Nothing:
            records.append(QuestionRecord(item, Asked.NobodySettledIt, said, ""))
            continue
        if said.said is standin.Said.SomethingElse:
            # The stand-in's topic is a reader's wording the people of the change never saw (issue #418); a person was
            # shown the topic whole and answered it, so it is given whole (review of 2026-12-12, A7).
            topic = item.question.topic if answered_by is AnsweredBy.Person \
                else testwriter.topic_without_quoted(item.question.topic)
            settled.append(SettledOtherwise(topic, said.quote, said.subject))
        elif answered_by is AnsweredBy.StandIn and item.kind is QuestionKind.ReadingsDiffer:
            settled.append(testwriter.SettledInTheirWords(item.question.topic, said.quote, said.subject))
        else:
            settled.append(SettledQuestion(item.question.topic, said.choice, said.quote, said.subject))
        records.append(QuestionRecord(item, Asked.Settled, said, f"Q{len(settled)}"))
    records.extend(QuestionRecord(item, Asked.OverTheLimit, NOTHING_SAID, "") for item in read.over_the_limit)
    settled.extend(
        testwriter.ChangedRequirement(change.sentence, change.quote, change.subject)
        for change in changes if change.fate is standin.RequirementFate.Changed
    )
    overlapping = _choices_overlapping(requirements, prepared.alternatives)
    withheld = _withheld(overlapping, prepared.alternatives, records)

    given_alone = [
        requirement for requirement in requirements
        if requirement not in overlapping and requirement.sentence not in not_as_written
    ]
    to_writer = testwriter.writer_answers(given_alone, settled)
    if not to_writer:
        return ended(SuiteEnding.NothingToTest)
    # A settled question is not a point here: the grouping already put each assumption apart from it, so a name they
    # share is only the same parameter (zarr-python 4288's `fill_value`, six assumptions about other cases).
    overruled = overruled_assumptions(read.assumptions, [
        (change.sentence, change.quote) for change in changes if change.fate is not standin.RequirementFate.Unchanged
    ])
    to_the_writer = tuple(
        assumption for assumption in read.assumptions if all(assumption != item.assumption for item in overruled)
    )
    # Review of 2026-12-12, A9: a question nobody settled gets no test, as an assumption gets none. Only a point the
    # readings disagree on has a reader's wording to cut; the others are the ticket's own words.
    unsettled = [record.question for record in records if record.asked is not Asked.Settled]
    unsettled_points = tuple(
        testwriter.topic_without_quoted(item.question.topic) if item.kind is QuestionKind.ReadingsDiffer
        else item.question.topic
        for item in unsettled
    )
    kept_from_the_tests = (*read.assumptions, *(item.question for item in unsettled))
    decisions = [writer_answer.decision for writer_answer in to_writer]
    given_sentences = [
        *(requirement.sentence for requirement in given_alone
          if requirement.kind is ticketread.RequirementKind.Requirement),
        *(change.sentence for change in changes if change.fate is standin.RequirementFate.Changed),
    ]
    examples_not_exact = _examples_except(requirements, records, _settled_as_exact)

    told = ""
    for attempt in Attempt:
        started = time.monotonic()
        try:
            written = testwriter.write_tests_for_requirements(
                read.ticket, to_writer, notes.for_writer + told, calls.writing, agreed_shape, code_runs, to_the_writer,
                unsettled_points,
            )
        except TestsRefused as refusal:
            progress(f"writer, attempt {attempt}: {StepState.ReplyRefused}, {time.monotonic() - started:.1f} s")
            attempts.append(WriterAttempt(attempt, RefusedByTheWriter(refusal), told))
            told = writer_refusal_text(refusal)
            steps.append(StepRecord(Step.Writing, "", StepState.ReplyRefused, told.strip()))
            continue
        except Exception as error:
            steps.append(_failed(Step.Writing, "", error, ()))
            progress(f"writer, attempt {attempt}: {steps[-1].state}, {time.monotonic() - started:.1f} s")
            return ended(SuiteEnding.StepFailed)
        steps.append(_done(Step.Writing))
        progress(f"writer, attempt {attempt}: {StepState.Done}, {time.monotonic() - started:.1f} s")
        started = time.monotonic()
        report = suitechecks.check_seal(
            written.files, read.ticket, decisions, examples_not_exact, base_workspace, runner, timeout_s, seal_runs,
            agreed_shape=agreed_shape,
            assumptions=kept_from_the_tests, import_roots=import_roots, requirements=given_sentences, progress=progress,
        )
        progress(f"checks at the seal, attempt {attempt}: {report.state}, {time.monotonic() - started:.1f} s")
        files = dict(written.files)
        attempts.append(WriterAttempt(attempt, CheckedAtTheSeal(dict(files), report), told))
        tests = testwriter.tests_of(files, to_writer)
        if report.state is suitechecks.SuiteChecksState.AllHeld:
            return ended(SuiteEnding.Sealable if attempt is Attempt.First else SuiteEnding.SealableAfterRewrite)
        if report.state is suitechecks.SuiteChecksState.CouldNotBeChecked and not _is_the_suites_doing(report):
            return ended(SuiteEnding.ChecksCouldNotBeMade)
        told = suitechecks.refusal_text(report, report.base_output)
    last = attempts[-1].outcome
    if isinstance(last, CheckedAtTheSeal) and _shows_nothing_missing(last.report):
        return ended(SuiteEnding.AlreadyHoldsOnTheBase)
    return ended(SuiteEnding.Refused)
