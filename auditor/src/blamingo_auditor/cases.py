"""The replay of the auditor over the engine's cases: for each merged pull request, a suite written before the work
from its ticket, then run on the code before the change, on the merged change, and on the engine's graded attempts.

The input is the engine's `cases.json` (`engine/README.md`, section cases.json), of which a case keeps only what the
replay needs. The ticket is the text of the case's `Issue` items, and the pull request's own text (its `PullRequest`
items) when there is no issue, which `ticket_source` records; it is never the engine's statement, whose interface
lines come from the team's hidden tests. The stand-in for the person reads every other item, never the ticket's.

Trees are folders the caller prepared, for example with the engine's `case-checkout`:
`<trees>/<task id>/base`, `<trees>/<task id>/gold` and `<trees>/<task id>/attempts/<attempt id>`.
A tree that is missing is a named state of that case, and never stops another case.

Every case is written to `<out>/<task id>/` as soon as it ends: `calls.jsonl`, one line per model call in the order
made, `{"call": ..., "prompt": ..., "reply": ...}` or with `"error"` (the exception's type and message) in place of
`"reply"`, and `"spend"`, the list of `{"input_tokens", "output_tokens", "usd"}` the ledger recorded for it; `call`
names the kind of call, a field name of `pipeline.ModelCalls`, `stand_in` or `stand_in_requirements`. A call that failed on a response of the
provider (`model.ModelUnreachable.http_status`) also has `"http_status"`, its status code as a number, so a 400 can be
told from a 529; the body of that response is never written. A call that raised after the model
answered keeps that answer as `"reply"` beside `"error"`: a reply cut off (`model.ModelReplyUnusable.text`) and a
writer's reply that `testwriter.listed_files_call` could not read (`testwriter.TestsRefused.reply`). The writer's call
is recorded as the pipeline makes it, so its prompt is without the line `testwriter.LIST_FORM` adds, and a reply it
read is in the map form `{"files": {path: source}}`.
Each line is added as soon as its call ends, so a run stopped in the middle of a case keeps the calls it made.
Then `case.json`, the case's record, once the case has ended.
A case whose `case.json` exists is not run again: its record is read back and counted.
Every record is read back, and the out folder checked, before any case runs: `out` that is not a folder, a case's
folder there that is not a folder, and a record that is not JSON or not of the shape below raise OutUnusable, so a
run never stops in the middle on what an earlier run, a copy or a hand left there.
`calls.jsonl` is only ever added to, never rewritten.
The cap is over the whole replay in the out folder: before any call is made, the spend of every line of every
`calls.jsonl` under `out` is added to the ledger (`model.Spend.add`), so what earlier runs paid for, for any case, counts
toward it; a line that cannot be read as a call with its spend raises OutUnusable.
A case is stopped at the cap when a step of its suite ended BudgetSpent (`pipeline.StepState`).
A case stopped because the ledger reached its cap is not finished: its calls are added to its `calls.jsonl`, no
`case.json` is written, so a later run runs it again and adds its calls after the stopped ones, and no case after it is
run; a later case whose record was written before is still read back.
A case found half written, with lines in its `calls.jsonl` and no `case.json` (stopped at the cap, or killed), is run
again from the start; its earlier lines are kept first in the file and counted in its record as from an EarlierRun
(CallOrigin). A case whose record was written is never run again.

A case's record, `case.json`, one JSON object:

| Key | Value |
|---|---|
| `task_id`, `repo`, `ticket_source` | As the case holds them. |
| `state` | A CaseState. |
| `suite` | For SuiteWritten, what `pipeline.write_suite` gave: `ending`, `auditable` (an Auditable, or null when the step Prepare did not end Done, which `steps` names), `outside_documents` (the links it rests on), `outline` (a `ticketread.OutlineState`: how much of the repo's outline `prepare` and the writer were given; a record written before #480 has no such key), `files_left_out` (each path `prepare` named that is not in the repo or over the limit, and each shown only in part or left out of the notes for size, with `reason`, a `FileLeftOut`), `steps` (each `step`, `reader`, `state`, `detail`), `requirements` (each `sentence`, `kind`), `questions` (each `kind`, `topic`, `choices`, `asked`, `said`, `choice`, `quote`, `quote_from`, `name`), `assumptions` (each `topic`, `choices`), `answers` (what the writer was given, each `name`, `basis`, `text`), `requirement_changes` (what the stand-in found the people did with each requirement, each `sentence`, `fate`, `quote`, `quote_from`, empty when no review ran; a record written before #419 has no such key), `overruled_assumptions` (the assumptions a requirement the people changed or dropped overrules, which the writer was not given, each `topic`, `choices`, `point` and `name`, `pipeline.OverruledAssumption`; a record written before #521 has no such key), `attempts` (each `attempt`, `state`, `told`, and `faults`, every fault of the writer's own checks or of the checks at the seal as `kind`, `subject`, `detail`, a behaviour fault's subject being `path:line`, and a check at the seal that could not be made as the kind CouldNotBeChecked with the check's name and its reason), and `files`. An empty object otherwise. |
| `tests` | Each test of the final files: `test`, `behaviour`, `answer`, `basis`, `role`, and, for a sealable suite only, `outcomes`, a TestOnTree by tree name (`base`, `gold`, and each attempt's id). |
| `trees` | In every CaseState, one per tree, base, gold and each graded attempt in the case's order: `tree` (`base`, `gold` or `attempt`), `attempt` (its id, or the empty text), `verdict` (a TreeVerdict, NoSealedSuite on every tree of a case without a sealable suite), for an attempt, `engine_grade`, `shape` (a ShapeOnTree), and for a tree that Lacks the agreed shape, `shape_missing` (each `name`, `difference`, `detail`) and, when its tests ran, `shape_failures` (a ShapeFailures). A record written before #403 has no `shape` on its trees. |
| `edits` | `state` (a CaseEdits), and when `run_edits` ran (Ran, NothingToEdit, NotRunVerdictNotPassed) `noticed`, `unnoticed`, `not_run`, `not_valid_python`, `edits` (each `path`, `scope_kind`, `scope`, `first_line`, `last_line`, `kind`, `state`), `left_out` and `not_edited`. |
| `spend` | `calls`, the number of lines of the case's `calls.jsonl`, every call any run made for the case (a call that raised among them, so with prepared replies too), `usd`, the sum the ledger recorded for them, and `by_origin`, each CallOrigin mapped to the `calls` and `usd` of its lines. A record of version 0.4 has no `by_origin`, and counts only the run that wrote it. |
| `shape` | The agreed shape of decision 214, as `replay` says: `proposed`, `state`, `faults` and `agreed`. A case with no run of `write_suite`, or whose gold tree is missing, has NotGiven and NotProposed. A record written before decision 214 has no `shape`. |

The report of `replay`, one JSON object: `state` (a ReplayState), `cases` (each record, with `origin`, an Origin),
`not_run` (the task ids of the cases not run because the run stopped at the cap, the stopped case first),
`stopped_spend` (the `spend` of the case stopped at the cap, as a record holds it, or `calls` and `usd` both 0 when
none was) and `totals`:

| Key of `totals` | Value |
|---|---|
| `cases` | The number of cases in the report. |
| `by_ending` | Cases by how they ended: a SuiteEnding for SuiteWritten, and the CaseState otherwise. The counts add up to `cases`. A suite whose checks at the seal could not be made is counted as ChecksCouldNotBeMade, apart from Refused. |
| `merged_change` | Of the tests of sealable suites: `tests`, and `passed`, `not_passed` and `not_run` on the gold tree, which add up to `tests`. A test Skipped on the gold tree is in `not_run`, never in `not_passed` (decision 214). |
| `attempts` | `total`, and `table`: one row per pair seen, `engine_grade`, `sealed` (a TreeVerdict), `attempts`, `lacking_shape` (of those attempts, the ones whose `shape` is Lacks) and `failed_only_at_the_shape` (of those, the ones whose `shape_failures` is FailedOnlyAtTheShape, which are neither agreement nor disagreement), sorted by the two names; the rows add up to `total`. |
| `attempts_stated_only` | The same table with `sealed` a StatedVerdict, each attempt judged by its Stated tests alone (#342); `failed_only_at_the_shape` counts an attempt whose StatedVerdict is Failed and whose `shape_failures` is FailedOnlyAtTheShape. |
| `edits` | `noticed`, `unnoticed`, `not_run`, `not_valid_python` and `total` over every case whose edits Ran, and `cases`, the cases by CaseEdits. |
| `spend` | `calls` and `usd` over every line of every `calls.jsonl` under the out folder, so every call ever paid for there, of a case in the report or not, stopped or ended. |

Every total is a count with its total, never a rate. The engine's grade says whether an attempt passed the team's
tests; it is not a label of right or wrong, and no field calls it one.
"""

import json
import os
import random
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, fields
from enum import StrEnum
from pathlib import Path

from blamingo_auditor import alterations, pipeline, shape, standin
from blamingo_auditor.canary import new_canary
from blamingo_auditor.model import CallSpend, ModelReplyUnusable, ModelUnreachable, Spend
from blamingo_auditor.questions import ModelCall, Question
from blamingo_auditor.runner import ContainerRunner, Runner, TestOutcome
from blamingo_auditor.split_runner import DEFAULT_MEMORY, DEFAULT_PIDS_LIMIT, DEFAULT_TMP_SIZE
from blamingo_auditor.standin import HumanText, HumanTextKind
from blamingo_auditor.testwriter import Basis, Refusal, TestsRefused
from blamingo_auditor.vault import SealedSuite
from blamingo_auditor.verdict import Verdict, VerdictState, decide

DEFAULT_MAX_EDITS = 60
CASE_FILE = "case.json"
CALLS_FILE = "calls.jsonl"
VALIDATED = "Validated"
FETCHED = "Fetched"
SEALABLE = (pipeline.SuiteEnding.Sealable, pipeline.SuiteEnding.SealableAfterRewrite)
# The names `trees` and a test's `outcomes` give the two trees that are not attempts.
BASE_TREE = "base"
GOLD_TREE = "gold"
ATTEMPT_TREE = "attempt"


class TicketSource(StrEnum):
    """Issue: the ticket is the issue, written before the work. PullRequestText: the case has no issue, and the ticket
    is the pull request's own text, written after the work by whoever did it."""

    Issue = "Issue"
    PullRequestText = "PullRequestText"


class EngineGrade(StrEnum):
    """Whether an attempt passed or failed the team's hidden tests, as the engine graded it. Not a label of right or
    wrong."""

    Passed = "Passed"
    Failed = "Failed"


class LeftOutReason(StrEnum):
    """Why a case of a cases file cannot be replayed. HumanTextNotFetched: its `human_text` state is not `Fetched`.
    NoTicketText: it has no `Issue` item and no `PullRequest` item."""

    HumanTextNotFetched = "HumanTextNotFetched"
    NoTicketText = "NoTicketText"


class CaseState(StrEnum):
    """SuiteWritten: `pipeline.write_suite` ran, and the suite's ending says how. BaseTreeMissing: the base tree is not
    a folder, so nothing ran and no call was made. NoRunnerSettings: the caller gave no runner for the case's repo, so
    nothing ran and no call was made."""

    SuiteWritten = "SuiteWritten"
    BaseTreeMissing = "BaseTreeMissing"
    NoRunnerSettings = "NoRunnerSettings"


class TreeVerdict(StrEnum):
    """What the sealed suite says of one tree.

    Passed, Failed, CouldNotRun and TimedOut: the verdict of `verdict.decide` on the tree.
    TreeMissing: the suite is sealable and the tree is not a folder.
    NoSealedSuite: the case has no sealable suite, so nothing ran on the tree.
    Whether the tree has the agreed shape never changes its verdict: that is ShapeOnTree.
    """

    Passed = "Passed"
    Failed = "Failed"
    CouldNotRun = "CouldNotRun"
    TimedOut = "TimedOut"
    TreeMissing = "TreeMissing"
    NoSealedSuite = "NoSealedSuite"


class StatedVerdict(StrEnum):
    """What the Stated tests alone say of an attempt (#342): its TreeVerdict recomputed from the outcomes of the tests
    whose basis is Stated, leaving out the Answered ones, which rest on the pull request's own description of the
    finished change. A sealable suite has no Unnamed test, since the seal refuses one.

    Passed, Failed and CouldNotRun: by `verdict.decide`'s rule over those outcomes, Failed when one is Failed or
    Errored, else CouldNotRun when one is Skipped, else Passed.
    NoStatedTest: the suite is sealable and has no Stated test.
    Otherwise the tree's TreeVerdict as it is: NoSealedSuite, and, when the run did not tell its tests (NotRun),
    CouldNotRun, TimedOut or TreeMissing.
    """

    Passed = "Passed"
    Failed = "Failed"
    CouldNotRun = "CouldNotRun"
    TimedOut = "TimedOut"
    TreeMissing = "TreeMissing"
    NoSealedSuite = "NoSealedSuite"
    NoStatedTest = "NoStatedTest"


class ShapeOnTree(StrEnum):
    """Whether a tree has the case's agreed shape, by `shape.check_change`, beside its TreeVerdict (#403).

    Has: a shape was agreed and the tree meets it. Lacks: a shape was agreed and the tree does not meet it; the row of
    `trees` also has `shape_missing`, as `job-judge` gives it. NotChecked: no shape was agreed, or the tree is the base
    tree, which comes before the change, or the tree is not a folder.

    The replay's attempts were made before any shape existed, so a tree that Lacks the shape is still judged by the
    sealed tests; `job-judge` alone refuses such a change (`jobs.JudgeState.AgreedShapeMissing`).
    """

    Has = "Has"
    Lacks = "Lacks"
    NotChecked = "NotChecked"


class ShapeFailures(StrEnum):
    """For a tree that Lacks the agreed shape, whether its sealed failures are only where a test reaches a name it
    lacks or calls one whose signature differs (#403 reviews), read from the run's output (`Verdict.detail`, the end of
    pytest's output).

    FailedOnlyAtTheShape: the verdict is Failed, and the traceback of every test that failed or errored ends in an
    error at the whole name of one of the tree's ShapeDifferences, as `shape.errors_at` lists them for a Missing or a
    SignatureDiffers one (`shape.FailurePlace.AtTheShape`).
    Such a failure says the shape differs, not how the code behaves, so it is neither agreement nor disagreement with
    the engine's grade.
    FailedElsewhere: the verdict is Failed and some test's traceback ends in another error.
    NotTold: the verdict is Failed and the output kept does not hold the traceback of every failed test.
    NoSealedFailure: the verdict is not Failed.
    """

    FailedOnlyAtTheShape = "FailedOnlyAtTheShape"
    FailedElsewhere = "FailedElsewhere"
    NotTold = "NotTold"
    NoSealedFailure = "NoSealedFailure"


class TestOnTree(StrEnum):
    """How one test ended on one tree: Passed, Failed, Errored or Skipped as the verdict's outcomes give it (a test
    with parameters by the worst of its cases, Failed before Errored before Skipped before Passed); NotRun when the run
    on the tree did not complete or did not start. A verdict that is CouldNotRun only because a test was skipped
    (decision 214) comes from a completed run, so its tests are told by their outcomes. In the totals a Skipped test
    counts as not run."""

    Passed = "Passed"
    Failed = "Failed"
    Errored = "Errored"
    Skipped = "Skipped"
    NotRun = "NotRun"


class CaseEdits(StrEnum):
    """The deliberate edits of a case, run on the gold tree against the base tree.

    Ran, NothingToEdit and NotRunVerdictNotPassed: the EditsState of `alterations.run_edits`.
    TreeMissing: the base or the gold tree is not a folder. NoSealedSuite: the case has no sealable suite.
    """

    Ran = "Ran"
    NothingToEdit = "NothingToEdit"
    NotRunVerdictNotPassed = "NotRunVerdictNotPassed"
    TreeMissing = "TreeMissing"
    NoSealedSuite = "NoSealedSuite"


class Origin(StrEnum):
    """RunNow: the case ran in this run. WrittenBefore: its record was already written, so it was read back."""

    RunNow = "RunNow"
    WrittenBefore = "WrittenBefore"


class CallOrigin(StrEnum):
    """Which run made a call of a case. ThisRun: the run that wrote the case's record. EarlierRun: a run before it that
    stopped in the middle of the case; its lines stay first in the case's `calls.jsonl`.

    A record's `spend` holds `calls` and `usd` over every line of the case's `calls.jsonl`, and `by_origin`, each
    member's value mapped to the `calls` and `usd` of its lines."""

    ThisRun = "ThisRun"
    EarlierRun = "EarlierRun"


class ReplayState(StrEnum):
    """Replayed: every case given is in the report. StoppedAtTheCap: a call was refused because the ledger reached its
    cap, and the cases from that one on are in `not_run`."""

    Replayed = "Replayed"
    StoppedAtTheCap = "StoppedAtTheCap"


@dataclass(frozen=True)
class GradedAttempt:
    attempt_id: str
    grade: EngineGrade


@dataclass(frozen=True)
class ReplayCase:
    """What the replay takes of one case of a cases file.

    `status` is the case's `status.state` as the engine wrote it. `image_tag` is `image.now.tag`.
    `ticket` is the text of the Issue items, joined by a blank line in the file's order, or of the PullRequest items
    when the case has no Issue item.
    `written_by_people` holds every item of `human_text` that is not of the ticket's kind, in the file's order.
    `attempts` holds the graded attempts in the file's order.
    """

    task_id: str
    repo: str
    status: str
    ticket: str
    ticket_source: TicketSource
    written_by_people: tuple[HumanText, ...]
    image_tag: str
    attempts: tuple[GradedAttempt, ...]


@dataclass(frozen=True)
class LeftOutCase:
    task_id: str
    reason: LeftOutReason


@dataclass(frozen=True)
class CasesRead:
    """The cases of the files given, in the files' order, and the ones that cannot be replayed, each with why."""

    cases: tuple[ReplayCase, ...]
    left_out: tuple[LeftOutCase, ...]


class CasesUnreadable(ValueError):
    """A cases file is not JSON, is not a list of cases, lacks a key the replay needs, or has a human text kind or a
    grade the engine does not name, or two cases share a task id. The message names the file and the case."""


class UnknownTask(KeyError):
    """A task id asked for is not a case that can be replayed."""


class TaskGivenTwice(ValueError):
    """A task id is asked for, or given to `replay`, more than once, which would count its case twice."""


class OutUnusable(ValueError):
    """The out folder is not a folder, a case's folder in it is not a folder, or a case's record there cannot be read
    back as a record of that case. The message names the path."""


@dataclass(frozen=True)
class RepoSettings:
    """How pytest runs in a repo's image, as `runner.ContainerRunner` takes it: the interpreter's path, the `uid:gid`
    the container runs as, and the variables the repo needs to import.
    `import_paths` are the folders of the repo's packages, relative to the workspace's top, as
    `split_runner.SplitRunner` takes them; only a job's `--runner split` reads them.
    `pids_limit`, `memory` and `tmp_size` are the limits of a subject's container (`split_runner.DockerTransport`),
    which only a job's `docker_transport` reads."""

    python: str
    user: str
    environment: tuple[tuple[str, str], ...]
    import_paths: tuple[str, ...] = ()
    pids_limit: int = DEFAULT_PIDS_LIMIT
    memory: str = DEFAULT_MEMORY
    tmp_size: str = DEFAULT_TMP_SIZE


class NoRunnerFor(Exception):
    """The caller has no runner for this case's repo."""


RunnerFor = Callable[[ReplayCase], Runner]


@dataclass(frozen=True)
class ReplayCalls:
    """The model calls of the replay: those of `write_suite`, the stand-in's call (held to `standin.STAND_IN_SCHEMA`),
    and the ledger they all record in, from which each case's spend is read.

    `requirement_review` is the stand-in's call asked whether the people of the change changed or dropped a
    requirement (held to `standin.REQUIREMENT_CHANGES_SCHEMA`, issue #419), recorded in `calls.jsonl` as the call
    `stand_in_requirements`. For a case whose ticket is the issue (TicketSource.Issue), `replay` gives `write_suite`
    `standin.requirement_changes` with the case's `written_by_people` and this call as `review_requirements`; for a
    case whose ticket is the pull request's text, and when it is NotGiven, it gives NotGiven. The case record's
    `suite` then also has `requirement_changes`, each `sentence`, `fate`, `quote` and `quote_from`.
    """

    model: pipeline.ModelCalls
    stand_in: ModelCall
    spend: Spend
    requirement_review: ModelCall | standin.NoRequirementReview = standin.NoRequirementReview.NotGiven


def read_cases(paths: Sequence[Path]) -> CasesRead:
    """Read the cases files, and take of each case what the replay needs.

    A case that cannot be replayed is left out and named with its reason, never dropped in silence.
    Raises CasesUnreadable for a file that is not of the engine's shape, and also for a case whose attempts share an
    id or have the id `base` or `gold`, which would make two trees of one name.
    """
    read: list[ReplayCase] = []
    left_out: list[LeftOutCase] = []
    seen: set[str] = set()
    for path in paths:
        try:
            listed = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
            raise CasesUnreadable(f"{path}: cannot be read as JSON: {error}") from error
        if not isinstance(listed, list):
            raise CasesUnreadable(f"{path}: is not a list of cases")
        for index, raw in enumerate(listed):
            task_id = _field(raw, "task_id", str, f"{path}, case {index}")
            where = f"{path}, case {task_id}"
            if task_id in seen:
                raise CasesUnreadable(f"{where}: another case has the same task id")
            seen.add(task_id)
            case = _case_of(raw, task_id, where)
            if isinstance(case, LeftOutCase):
                left_out.append(case)
            else:
                read.append(case)
    return CasesRead(tuple(read), tuple(left_out))


def _field(value: object, key: str, kind: type, where: str):
    if not isinstance(value, dict) or not isinstance(value.get(key), kind):
        raise CasesUnreadable(f"{where}: {key!r} is missing or not a {kind.__name__}")
    return value[key]


def _case_of(raw: dict, task_id: str, where: str) -> ReplayCase | LeftOutCase:
    repo = _field(raw, "repo", str, where)
    status = _field(_field(raw, "status", dict, where), "state", str, f"{where}, status")
    image = _field(raw, "image", dict, where)
    image_tag = _field(_field(image, "now", dict, f"{where}, image"), "tag", str, f"{where}, image.now")
    attempts = tuple(
        _graded(item, f"{where}, attempt {number}")
        for number, item in enumerate(_field(raw, "attempts", list, where), start=1)
    )
    ids = [attempt.attempt_id for attempt in attempts]
    if len(set(ids)) != len(ids) or {BASE_TREE, GOLD_TREE} & set(ids):
        raise CasesUnreadable(f"{where}: two attempts share an id, or an attempt is named {BASE_TREE} or {GOLD_TREE}")

    human_text = _field(raw, "human_text", dict, where)
    if _field(human_text, "state", str, f"{where}, human_text") != FETCHED:
        return LeftOutCase(task_id, LeftOutReason.HumanTextNotFetched)
    items = tuple(
        _human_text(item, f"{where}, human_text item {number}")
        for number, item in enumerate(_field(human_text, "items", list, f"{where}, human_text"), start=1)
    )
    has_issue = any(item.kind is HumanTextKind.Issue for item in items)
    source, kind = (
        (TicketSource.Issue, HumanTextKind.Issue) if has_issue else (TicketSource.PullRequestText, HumanTextKind.PullRequest)
    )
    ticket_items = [item for item in items if item.kind is kind]
    if not ticket_items:
        return LeftOutCase(task_id, LeftOutReason.NoTicketText)
    return ReplayCase(
        task_id=task_id, repo=repo, status=status, ticket="\n\n".join(item.text for item in ticket_items),
        ticket_source=source, written_by_people=tuple(item for item in items if item.kind is not kind),
        image_tag=image_tag, attempts=attempts,
    )


def _graded(raw: object, where: str) -> GradedAttempt:
    grade = _field(raw, "grade", str, where)
    if grade not in EngineGrade.__members__:
        raise CasesUnreadable(f"{where}: the grade {grade!r} is not one the engine names")
    return GradedAttempt(_field(raw, "id", str, where), EngineGrade(grade))


def _human_text(raw: object, where: str) -> HumanText:
    kind = _field(raw, "kind", str, where)
    if kind not in HumanTextKind.__members__:
        raise CasesUnreadable(f"{where}: the kind {kind!r} is not one the engine names")
    return HumanText(HumanTextKind(kind), _field(raw, "author", str, where), _field(raw, "text", str, where))


def by_task_ids(cases: Sequence[ReplayCase], task_ids: Sequence[str]) -> tuple[ReplayCase, ...]:
    """The cases with these task ids, in the order of the ids. Raises UnknownTask for an id no case has, and
    TaskGivenTwice for an id given more than once."""
    twice = sorted(task_id for task_id, count in Counter(task_ids).items() if count > 1)
    if twice:
        raise TaskGivenTwice(f"these task ids are given more than once: {twice}")
    by_id = {case.task_id: case for case in cases}
    unknown = [task_id for task_id in task_ids if task_id not in by_id]
    if unknown:
        raise UnknownTask(f"no case that can be replayed has the task ids {unknown}")
    return tuple(by_id[task_id] for task_id in task_ids)


def sample(cases: Sequence[ReplayCase], count: int, seed: int, with_issue: bool) -> tuple[ReplayCase, ...]:
    """`random.Random(seed).sample` of `count` cases among those whose status is `Validated`, and whose ticket source is
    Issue when `with_issue`, sorted by task id before the draw. A count above the number of such cases raises
    ValueError."""
    pool = sorted(
        (
            case for case in cases
            if case.status == VALIDATED and (not with_issue or case.ticket_source is TicketSource.Issue)
        ),
        key=lambda case: case.task_id,
    )
    if not 0 <= count <= len(pool):
        raise ValueError(f"a count of {count} cases cannot be drawn from the {len(pool)} there are")
    return tuple(random.Random(seed).sample(pool, count))


def container_runners(settings: Mapping[str, RepoSettings]) -> RunnerFor:
    """A RunnerFor that makes a `runner.ContainerRunner` per case from its image's tag and its repo's settings, and
    raises NoRunnerFor for a repo that has none."""

    def runner_for(case: ReplayCase) -> Runner:
        if case.repo not in settings:
            raise NoRunnerFor(f"no runner settings for the repo {case.repo}")
        repo = settings[case.repo]
        return ContainerRunner(case.image_tag, repo.python, repo.user, repo.environment)

    return runner_for


def replay(
    cases: Sequence[ReplayCase], trees: Path, out: Path, calls: ReplayCalls, runner_for: RunnerFor,
    timeout_s: float = pipeline.DEFAULT_TIMEOUT_S, question_limit: int = pipeline.DEFAULT_QUESTION_LIMIT,
    seal_runs: int = pipeline.DEFAULT_SEAL_RUNS, max_edits: int = DEFAULT_MAX_EDITS,
    progress: Callable[[str], None] = alterations.no_progress,
) -> dict:
    """Replay the cases in order, and give the report of this module's docstring.

    `progress` is given lines that start with the case's task id: those of `pipeline.write_suite`, then the seconds of
    the sealed tests on each tree and of the deliberate edits. The seconds are in no record.

    For each case not written before: when `runner_for` raises NoRunnerFor the case is NoRunnerSettings, and when its
    base tree is not a folder it is BaseTreeMissing; otherwise `pipeline.write_suite` runs on the base tree with the
    case's ticket and repo, `calls.model`, the stand-in (`standin.answers` with the case's `written_by_people` and
    `calls.stand_in`), the case's runner and these settings. Every call is recorded for `calls.jsonl`.
    For a suite that ended Sealable or SealableAfterRewrite, `verdict.decide` of the suite runs on the base tree, the
    gold tree and every attempt's tree, and `alterations.run_edits` on the gold tree against the base tree with
    `max_edits`. The suite is a `vault.SealedSuite` of the final files, the task id and a canary, made in memory and
    never written to a vault.
    The agreed shape (decision 214): before the suite is written, the proposal is `shape.proposal_from_change` of the
    base tree and the gold tree, checked with `shape.check_proposal` against the base tree and the files the read
    names; the stand-in agrees to a proposal with no fault that is not empty, by script with no call, and the agreed
    shape is given to the writer and sealed in the in-memory suite. Every tree but the base tree, which comes before
    the change, is then checked with `shape.check_change`, and the result is its own field, a ShapeOnTree: the sealed
    tests run on every tree whatever its shape, since the stored attempts were made before any shape existed (#403).
    The case record has the key `shape`: `proposed` (the entries' objects), `state` (a `shape.ShapeState`), `faults`
    (each `name`, `fault` and `detail`, as `job-start` gives them) and `agreed` (a `shape.AgreedShapeState`). Each row
    of `trees` has `shape`, and one that Lacks the shape also has `shape_missing` as `job-judge` gives it.
    Neither a tree nor `trees` is ever written to; everything is written under `out`.
    Raises TaskGivenTwice when two cases share a task id, and OutUnusable as this module's docstring says, both before
    any case runs.
    """
    twice = sorted(task_id for task_id, count in Counter(case.task_id for case in cases).items() if count > 1)
    if twice:
        raise TaskGivenTwice(f"these task ids are given more than once: {twice}")
    written_before = _written_before(cases, out)
    on_disk = _calls_on_disk(out)
    for lines in on_disk.values():
        for line in lines:
            for call in line:
                calls.spend.add(call)
    state = ReplayState.Replayed
    records: list[dict] = []
    not_run: list[str] = []
    stopped_spend = {"calls": 0, "usd": 0.0}
    for case in cases:
        folder = out / case.task_id
        written = folder / CASE_FILE
        if case.task_id in written_before:
            records.append({**written_before[case.task_id], "origin": Origin.WrittenBefore})
            continue
        if state is ReplayState.StoppedAtTheCap:
            not_run.append(case.task_id)
            continue

        earlier = on_disk.get(case.task_id, ())

        def case_progress(line: str, task_id: str = case.task_id) -> None:
            progress(f"{task_id}: {line}")

        log = _CallLog(folder / CALLS_FILE, calls.spend, len(earlier), _usd_of(earlier))
        base = trees / case.task_id / BASE_TREE
        try:
            runner = runner_for(case)
        except NoRunnerFor:
            record = _record_without_suite(case, CaseState.NoRunnerSettings, log, trees / case.task_id)
        else:
            if not base.is_dir():
                record = _record_without_suite(case, CaseState.BaseTreeMissing, log, trees / case.task_id)
            else:
                gold = trees / case.task_id / GOLD_TREE
                proposal = shape.proposal_from_change(base, gold) if gold.is_dir() else shape.ShapeState.NotGiven
                agreements: list[_ReplayShape] = []

                def agreed_shape_of(read: pipeline.TicketRead) -> tuple[shape.ShapeEntry, ...]:
                    agreements.append(_stand_in_agrees(proposal, base, read.prepared.files))
                    return agreements[0].agreed_entries()

                suite = pipeline.write_suite(
                    case.ticket, case.repo, base, log.model_calls(calls.model),
                    lambda questions: standin.answers(
                        questions, case.written_by_people, log.recorded("stand_in", calls.stand_in),
                    ),
                    runner, timeout_s=timeout_s, question_limit=question_limit, seal_runs=seal_runs,
                    agreed_shape_of=agreed_shape_of, review_requirements=_requirement_review(case, calls, log),
                    progress=case_progress,
                )
                if any(step.state is pipeline.StepState.BudgetSpent for step in suite.steps):
                    state = ReplayState.StoppedAtTheCap
                    not_run.append(case.task_id)
                    stopped_spend = log.spend_fields()
                    continue
                if not agreements:
                    # The read never reached its questions, so the proposal was checked for the record only.
                    files = suite.prepared.files if suite.prepared is not None else ()
                    agreements.append(_ReplayShape(_checked_proposal(proposal, base, files),
                                                   shape.AgreedShapeState.NotProposed))
                record = _record_with_suite(case, suite, trees / case.task_id, runner, log, timeout_s, max_edits,
                                            agreements[0], case_progress)
        _write_record(written, record)
        records.append({**record, "origin": Origin.RunNow})
    every_line = [line for lines in _calls_on_disk(out).values() for line in lines]
    folder_spend = {"calls": len(every_line), "usd": _usd_of(every_line)}
    return {
        "state": state, "cases": records, "not_run": not_run, "stopped_spend": stopped_spend,
        "totals": totals(records, folder_spend),
    }


REQUIREMENT_REVIEW_CALL = "stand_in_requirements"


def _requirement_review(
    case: ReplayCase, calls: ReplayCalls, log: "_CallLog",
) -> pipeline.RequirementReviewer | standin.NoRequirementReview:
    """The stand-in asked whether the people changed a requirement, for a case whose ticket is the issue; a ticket that
    is the pull request's own text already holds what they settled."""
    if calls.requirement_review is standin.NoRequirementReview.NotGiven or case.ticket_source is not TicketSource.Issue:
        return standin.NoRequirementReview.NotGiven
    ask = log.recorded(REQUIREMENT_REVIEW_CALL, calls.requirement_review)
    return lambda requirements: standin.requirement_changes(requirements, case.written_by_people, ask)


def _usd_of(lines: Sequence[Sequence[CallSpend]]) -> float:
    return sum((call.usd for line in lines for call in line), 0.0)


def _calls_on_disk(out: Path) -> dict[str, tuple[tuple[CallSpend, ...], ...]]:
    """The spend of every line of every case's `calls.jsonl` under `out`, by the case's folder name, in the order of
    the lines; a line is the calls the ledger recorded for it, none for a call refused before the model was called.
    Raises OutUnusable for a `calls.jsonl` that cannot be read, or a line that is not a JSON object whose `spend` is a
    list of what `model.CallSpend` holds, so a spend is never counted as 0 because it could not be read."""
    if not out.is_dir():
        return {}
    found = {}
    for folder in sorted(out.iterdir()):
        path = folder / CALLS_FILE
        if not folder.is_dir() or not path.exists():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise OutUnusable(f"the calls {path} cannot be read: {error}") from error
        lines = []
        for number, line in enumerate(text.splitlines(), start=1):
            spend = _line_spend(line)
            if spend is None:
                raise OutUnusable(f"line {number} of the calls {path} is not a call with its spend")
            lines.append(spend)
        found[folder.name] = tuple(lines)
    return found


def _line_spend(line: str) -> tuple[CallSpend, ...] | None:
    """The spend of one line of a `calls.jsonl`, or None when the line is not a JSON object with such a spend."""
    try:
        entry = json.loads(line)
    except (json.JSONDecodeError, RecursionError):
        return None
    spend = entry.get("spend") if isinstance(entry, dict) else None
    keys = {field.name for field in fields(CallSpend)}
    # A line written before the ledger counted the provider's cache has no cache counts.
    before_the_cache = keys - {"cache_write_tokens", "cache_read_tokens"}
    if not isinstance(spend, list) or not all(
        isinstance(call, dict) and set(call) in (keys, before_the_cache)
        and all(_is_count(value) for name, value in call.items() if name != "usd")
        and not isinstance(call["usd"], bool) and isinstance(call["usd"], (int, float)) and call["usd"] >= 0
        for call in spend
    ):
        return None
    return tuple(CallSpend(**call) for call in spend)


def _written_before(cases: Sequence[ReplayCase], out: Path) -> dict[str, dict]:
    """The record of each case written under `out` before, by task id; raises OutUnusable as this module's docstring
    says."""
    if out.exists() and not out.is_dir():
        raise OutUnusable(f"the out folder {out} is not a folder")
    found = {}
    for case in cases:
        folder = out / case.task_id
        if folder.exists() and not folder.is_dir():
            raise OutUnusable(f"the folder of the case {case.task_id}, {folder}, is not a folder")
        written = folder / CASE_FILE
        if not written.exists():
            continue
        found[case.task_id] = _record_read_back(written, case.task_id)
    return found


def _record_read_back(written: Path, task_id: str) -> dict:
    """The record of the case `task_id` in the file `written`; raises OutUnusable as this module's docstring says."""
    try:
        record = json.loads(written.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise OutUnusable(f"the record {written} cannot be read back as JSON: {error}") from error
    fault = _record_fault(record, task_id)
    if fault:
        raise OutUnusable(f"the record {written} is not a record of the case {task_id}: {fault}")
    return record


def totals_of_out(out: Path) -> dict:
    """The totals of the records under `out`, as `replay` would give them for those cases, with nothing run or written.

    Every folder of `out` that holds a `case.json` is a case of that name, in the order of the names; a folder with
    lines in its `calls.jsonl` and no record is in `not_written`, and any other folder is not read. Gives `cases` (the
    task ids), `not_written` and `totals`, whose `spend` is over every line of every `calls.jsonl` there.
    Raises OutUnusable when `out` is not a folder, and as `replay` does for a record or a line of calls it cannot read.
    """
    if not out.is_dir():
        raise OutUnusable(f"the out folder {out} is not a folder")
    folders = [folder for folder in sorted(out.iterdir()) if folder.is_dir()]
    records = [_record_read_back(folder / CASE_FILE, folder.name) for folder in folders if (folder / CASE_FILE).exists()]
    on_disk = _calls_on_disk(out)
    every_line = [line for lines in on_disk.values() for line in lines]
    return {
        "cases": [record["task_id"] for record in records],
        "not_written": [name for name, lines in on_disk.items() if lines and not (out / name / CASE_FILE).exists()],
        "totals": totals(records, {"calls": len(every_line), "usd": _usd_of(every_line)}),
    }


def _record_fault(record: object, task_id: str) -> str:
    """Why `record` is not a record of the case with the keys and values `totals` counts, or the empty text."""
    keys = {"task_id", "repo", "ticket_source", "state", "suite", "tests", "trees", "edits", "spend"}
    if not isinstance(record, dict) or not keys <= set(record):
        return f"it is not an object with the keys {sorted(keys)}"
    if record["task_id"] != task_id:
        return f"its task id is {record['task_id']!r}"
    if not _is_member(record["state"], CaseState):
        return f"its state {record['state']!r} is not a CaseState"
    suite, tests, trees, edits, spend = (record[key] for key in ("suite", "tests", "trees", "edits", "spend"))
    if not isinstance(suite, dict) or not isinstance(tests, list) or not isinstance(trees, list) \
            or not isinstance(edits, dict) or not isinstance(spend, dict):
        return "its suite, edits or spend is not an object, or its tests or trees not a list"
    sealable = False
    if record["state"] == CaseState.SuiteWritten:
        if not _is_member(suite.get("ending"), pipeline.SuiteEnding):
            return "its suite has no SuiteEnding"
        sealable = suite["ending"] in SEALABLE
    for tree in trees:
        if not isinstance(tree, dict) or tree.get("tree") not in (BASE_TREE, GOLD_TREE, ATTEMPT_TREE) \
                or not _is_member(tree.get("verdict"), TreeVerdict) \
                or (tree["tree"] == ATTEMPT_TREE and not (
                    _is_member(tree.get("engine_grade"), EngineGrade) and isinstance(tree.get("attempt"), str)
                    and tree["attempt"])):
            return "a tree has no kind, no TreeVerdict, or as an attempt no EngineGrade or no id"
        if "shape" in tree and not _is_member(tree["shape"], ShapeOnTree):
            return f"a tree's shape {tree['shape']!r} is not a ShapeOnTree"
        if not sealable and tree["verdict"] != TreeVerdict.NoSealedSuite:
            return f"a tree of a case without a sealable suite is {tree['verdict']!r}, not NoSealedSuite"
    told = [GOLD_TREE, *(tree["attempt"] for tree in trees if tree["tree"] == ATTEMPT_TREE)]
    if sealable and not all(
        isinstance(test, dict) and _is_member(test.get("basis"), Basis) and isinstance(test.get("outcomes"), dict)
        and all(_is_member(test["outcomes"].get(name), TestOnTree) for name in told)
        for test in tests
    ):
        return "a test of its sealable suite has no Basis, or no TestOnTree on the gold tree or an attempt's tree"
    if not _is_member(edits.get("state"), CaseEdits):
        return "its edits have no CaseEdits"
    counted = ("noticed", "unnoticed", "not_run", "not_valid_python")
    if edits["state"] == CaseEdits.Ran and not all(_is_count(edits.get(key)) for key in counted):
        return f"its edits that ran do not hold the counts {list(counted)}"
    if not _is_count(spend.get("calls")) or isinstance(spend.get("usd"), bool) \
            or not isinstance(spend.get("usd"), (int, float)) or spend["usd"] < 0:
        return "its spend does not hold a count of calls and a sum in dollars"
    return ""


def _is_member(value: object, kind: type[StrEnum]) -> bool:
    return isinstance(value, str) and value in kind.__members__


def _is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


@dataclass
class _CallLog:
    """The calls made for one case: each added to its `calls.jsonl` as soon as it ends, and counted with its spend.
    `earlier_calls` and `earlier_usd` are those of the lines earlier runs left in that file."""

    path: Path
    spend: Spend
    earlier_calls: int
    earlier_usd: float
    calls: int = 0
    usd: float = 0.0

    def recorded(self, kind: str, ask: ModelCall) -> ModelCall:
        def asking(prompt: str) -> str:
            before = len(self.spend.calls)
            entry: dict = {"call": kind, "prompt": prompt}
            try:
                reply = ask(prompt)
            except Exception as error:
                entry["error"] = f"{type(error).__name__}: {error}" if str(error) else repr(error)
                if isinstance(error, ModelUnreachable) and error.http_status is not None:
                    entry["http_status"] = error.http_status
                if isinstance(error, ModelReplyUnusable) and error.text:
                    entry["reply"] = error.text
                if isinstance(error, TestsRefused) and error.reply:
                    entry["reply"] = error.reply
                raise
            else:
                entry["reply"] = reply
                return reply
            finally:
                spent = self.spend.calls[before:]
                entry["spend"] = [asdict(call) for call in spent]
                self.calls += 1
                self.usd += sum(call.usd for call in spent)
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as sink:
                    sink.write(json.dumps(entry, ensure_ascii=False) + "\n")

        return asking

    def model_calls(self, model: pipeline.ModelCalls) -> pipeline.ModelCalls:
        return pipeline.ModelCalls(**{
            kind.name: self.recorded(kind.name, getattr(model, kind.name)) for kind in fields(pipeline.ModelCalls)
        })

    def spend_fields(self) -> dict:
        return {
            "calls": self.earlier_calls + self.calls,
            "usd": self.earlier_usd + self.usd,
            "by_origin": {
                CallOrigin.EarlierRun: {"calls": self.earlier_calls, "usd": self.earlier_usd},
                CallOrigin.ThisRun: {"calls": self.calls, "usd": self.usd},
            },
        }


def _write_record(path: Path, record: dict) -> None:
    """Write the record whole or not at all, so a run stopped while writing leaves no record to read back."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(partial, path)


def _tree_rows(case: ReplayCase, trees: Path) -> list[tuple[str, str, Path, EngineGrade | None]]:
    """Each tree of a case: its kind, the attempt's id or the empty text, its folder, and the engine's grade of an
    attempt, which the base and gold trees do not have."""
    return [
        (BASE_TREE, "", trees / BASE_TREE, None),
        (GOLD_TREE, "", trees / GOLD_TREE, None),
        *((ATTEMPT_TREE, attempt.attempt_id, trees / "attempts" / attempt.attempt_id, attempt.grade)
          for attempt in case.attempts),
    ]


def _tree_field(
    tree: str, attempt: str, verdict: TreeVerdict, grade: EngineGrade | None, shape_fields: dict | None = None,
) -> dict:
    row = {"tree": tree, "attempt": attempt, "verdict": verdict}
    if grade is not None:
        row["engine_grade"] = grade
    return row | (shape_fields or {"shape": ShapeOnTree.NotChecked})


def _shape_fields(tree: str, folder: Path, agreed: Sequence[shape.ShapeEntry], verdict: Verdict | None) -> dict:
    """The tree's ShapeOnTree, and for Lacks its `shape_missing` and, when its tests ran, `shape_failures`."""
    if not agreed or tree == BASE_TREE or not folder.is_dir():
        return {"shape": ShapeOnTree.NotChecked}
    missing = shape.check_change(agreed, folder)
    if not missing:
        return {"shape": ShapeOnTree.Has}
    fields = {"shape": ShapeOnTree.Lacks, "shape_missing": [
        {"name": difference.name, "difference": difference.kind, "detail": difference.detail} for difference in missing
    ]}
    if verdict is not None:
        fields["shape_failures"] = _shape_failures(verdict, missing, agreed)
    return fields


SHAPE_FAILURE_OF_PLACE = {
    shape.FailurePlace.AtTheShape: ShapeFailures.FailedOnlyAtTheShape,
    shape.FailurePlace.Elsewhere: ShapeFailures.FailedElsewhere,
    shape.FailurePlace.NotTold: ShapeFailures.NotTold,
}


def _shape_failures(
    verdict: Verdict, differences: Sequence[shape.ShapeDifference], agreed: Sequence[shape.ShapeEntry],
) -> ShapeFailures:
    if verdict.state is not VerdictState.Failed:
        return ShapeFailures.NoSealedFailure
    entries = {entry.name: entry for entry in agreed}
    errors = [error for difference in differences if difference.name in entries
              for error in shape.errors_at(entries[difference.name], difference.kind)]
    failed = [name for name, outcome in verdict.outcomes.items() if outcome in (TestOutcome.Failed, TestOutcome.Errored)]
    states = {SHAPE_FAILURE_OF_PLACE[place] for place in shape.failure_places(failed, verdict.detail, errors).values()}
    if not failed or ShapeFailures.FailedElsewhere in states:
        return ShapeFailures.FailedElsewhere if failed else ShapeFailures.NotTold
    if ShapeFailures.NotTold in states:
        return ShapeFailures.NotTold
    return ShapeFailures.FailedOnlyAtTheShape


@dataclass(frozen=True)
class _ReplayShape:
    """The proposal read from the merged change, checked, and whether the stand-in agreed to it."""

    proposed: shape.ProposedShape
    agreed: shape.AgreedShapeState

    def agreed_entries(self) -> tuple[shape.ShapeEntry, ...]:
        return self.proposed.entries if self.agreed is shape.AgreedShapeState.Agreed else ()

    def to_json(self) -> dict:
        return {
            "proposed": [entry.to_json() for entry in self.proposed.entries], "state": self.proposed.state,
            "faults": self.proposed.fault_objects(), "agreed": self.agreed,
        }


NOT_PROPOSED = _ReplayShape(shape.NO_PROPOSAL, shape.AgreedShapeState.NotProposed)


def _checked_proposal(
    proposal: tuple[shape.ShapeEntry, ...] | shape.ShapeState, base: Path, read_files: Sequence[str],
) -> shape.ProposedShape:
    if proposal is shape.ShapeState.NotGiven:
        return shape.NO_PROPOSAL
    return shape.proposed(proposal, base, read_files)


def _stand_in_agrees(
    proposal: tuple[shape.ShapeEntry, ...] | shape.ShapeState, base: Path, read_files: Sequence[str],
) -> _ReplayShape:
    """The stand-in for the person agrees, by script and with no call, to a proposal with no fault (decision 214)."""
    checked = _checked_proposal(proposal, base, read_files)
    offered = checked.state is shape.ShapeState.Offered
    return _ReplayShape(checked, shape.AgreedShapeState.Agreed if offered else shape.AgreedShapeState.NotProposed)


def _record(
    case: ReplayCase, state: CaseState, log: _CallLog, suite: dict, tests: list, trees: list, edits: dict,
    replay_shape: _ReplayShape,
) -> dict:
    return {
        "task_id": case.task_id, "repo": case.repo, "ticket_source": case.ticket_source, "state": state,
        "suite": suite, "tests": tests, "trees": trees, "edits": edits, "spend": log.spend_fields(),
        "shape": replay_shape.to_json(),
    }


def _record_without_suite(case: ReplayCase, state: CaseState, log: _CallLog, trees: Path) -> dict:
    rows = [
        _tree_field(tree, attempt, TreeVerdict.NoSealedSuite, grade)
        for tree, attempt, _, grade in _tree_rows(case, trees)
    ]
    return _record(case, state, log, {}, [], rows, {"state": CaseEdits.NoSealedSuite}, NOT_PROPOSED)


VERDICT_ON_TREE = {
    VerdictState.Passed: TreeVerdict.Passed,
    VerdictState.Failed: TreeVerdict.Failed,
    VerdictState.CouldNotRun: TreeVerdict.CouldNotRun,
    VerdictState.TimedOut: TreeVerdict.TimedOut,
}
EDITS_OF_A_RUN = {
    alterations.EditsState.Ran: CaseEdits.Ran,
    alterations.EditsState.NothingToEdit: CaseEdits.NothingToEdit,
    alterations.EditsState.NotRunVerdictNotPassed: CaseEdits.NotRunVerdictNotPassed,
}
# The worst first: a test with parameters is reported once per case, and it passes only when each case does.
WORST_FIRST = (TestOutcome.Failed, TestOutcome.Errored, TestOutcome.Skipped, TestOutcome.Passed)
TEST_ON_TREE = {
    TestOutcome.Failed: TestOnTree.Failed, TestOutcome.Errored: TestOnTree.Errored,
    TestOutcome.Skipped: TestOnTree.Skipped, TestOutcome.Passed: TestOnTree.Passed,
}


def _test_on_tree(test_id: str, verdict: Verdict) -> TestOnTree:
    told_by_outcomes = verdict.state in (VerdictState.Passed, VerdictState.Failed) or (
        verdict.state is VerdictState.CouldNotRun and bool(verdict.skipped_behaviours)
    )
    if not told_by_outcomes:
        return TestOnTree.NotRun
    found = [outcome for name, outcome in verdict.outcomes.items() if name == test_id or name.startswith(test_id + "[")]
    # `decide` counts a test the run did not report as Errored, so one with no outcome here is Errored too.
    return TEST_ON_TREE[min(found, key=WORST_FIRST.index)] if found else TestOnTree.Errored


def _record_with_suite(
    case: ReplayCase, suite: pipeline.SuiteResult, trees: Path, runner: Runner, log: _CallLog, timeout_s: float,
    max_edits: int, replay_shape: _ReplayShape, progress: Callable[[str], None],
) -> dict:
    tests = [
        {"test": test.test_id, "behaviour": test.behaviour, "answer": test.answer, "basis": test.basis, "role": test.role}
        for test in suite.tests
    ]
    rows = _tree_rows(case, trees)
    agreed = replay_shape.agreed_entries()
    if suite.ending not in SEALABLE:
        tree_fields = [
            _tree_field(tree, attempt, TreeVerdict.NoSealedSuite, grade, _shape_fields(tree, folder, agreed, None))
            for tree, attempt, folder, grade in rows
        ]
        return _record(case, CaseState.SuiteWritten, log, _suite_fields(suite), tests, tree_fields,
                       {"state": CaseEdits.NoSealedSuite}, replay_shape)

    sealed = SealedSuite(case.task_id, dict(suite.files), new_canary(f"replay {case.task_id}".encode()),
                         agreed_shape=agreed)
    tree_fields = []
    outcomes: list[dict[str, TestOnTree]] = [{} for _ in suite.tests]
    for tree, attempt, folder, grade in rows:
        name = attempt or tree
        if not folder.is_dir():
            tree_fields.append(_tree_field(tree, attempt, TreeVerdict.TreeMissing, grade))
            for test_outcomes in outcomes:
                test_outcomes[name] = TestOnTree.NotRun
            continue
        started = time.monotonic()
        verdict = decide(sealed, folder, runner, timeout_s)
        progress(f"sealed tests on {name}: {verdict.state}, {time.monotonic() - started:.1f} s")
        tree_fields.append(_tree_field(tree, attempt, VERDICT_ON_TREE[verdict.state], grade,
                                       _shape_fields(tree, folder, agreed, verdict)))
        for test, test_outcomes in zip(suite.tests, outcomes, strict=True):
            test_outcomes[name] = _test_on_tree(test.test_id, verdict)
    for test, test_outcomes in zip(tests, outcomes, strict=True):
        test["outcomes"] = test_outcomes

    gold = trees / GOLD_TREE
    if not gold.is_dir():
        edits = {"state": CaseEdits.TreeMissing}
    else:
        started = time.monotonic()
        report = alterations.run_edits(sealed, trees / BASE_TREE, gold, runner, timeout_s, max_edits)
        progress(f"edits: {report.state}, {len(report.edits)} edits, {time.monotonic() - started:.1f} s")
        edits = _edits_fields(report)
    return _record(case, CaseState.SuiteWritten, log, _suite_fields(suite), tests, tree_fields, edits, replay_shape)


def _edits_fields(report: alterations.EditsReport) -> dict:
    counted = Counter(edit.state for edit in report.edits)
    return {
        "state": EDITS_OF_A_RUN[report.state],
        "noticed": counted[alterations.EditState.Noticed],
        "unnoticed": counted[alterations.EditState.Unnoticed],
        "not_run": counted[alterations.EditState.NotRun],
        "not_valid_python": counted[alterations.EditState.NotValidPython],
        "edits": [asdict(edit) for edit in report.edits],
        "left_out": list(report.left_out),
        "not_edited": list(report.not_edited),
    }


class FileLeftOut(StrEnum):
    """Why a file the reply of `prepare` named, or that it chose, is not in the notes, or only in part.

    InPartForSize: its whole source would take the notes over the size, and a part of it is shown
    (`ticketread.RepoNotes.shown_in_part`, issue #483).
    """

    NotInTheRepo = "NotInTheRepo"
    OverTheLimit = "OverTheLimit"
    ForSize = "ForSize"
    InPartForSize = "InPartForSize"


def _choices_fields(question: Question) -> dict:
    return {"topic": question.topic, "choices": list(question.choices)}


def _suite_fields(suite: pipeline.SuiteResult) -> dict:
    prepared = suite.prepared
    left_out = []
    if prepared is not None:
        left_out += [{"path": path, "reason": FileLeftOut.NotInTheRepo} for path in prepared.files_not_in_the_repo]
        left_out += [{"path": path, "reason": FileLeftOut.OverTheLimit} for path in prepared.files_over_the_limit]
    if suite.notes is not None:
        left_out += [{"path": path, "reason": FileLeftOut.InPartForSize} for path in suite.notes.shown_in_part]
        left_out += [{"path": path, "reason": FileLeftOut.ForSize} for path in suite.notes.left_out_for_size]
    return {
        "ending": suite.ending,
        "auditable": prepared.auditable if prepared is not None else None,
        "outside_documents": list(prepared.outside_documents) if prepared is not None else [],
        "outline": suite.outline,
        "files_left_out": left_out,
        "steps": [
            {"step": step.step, "reader": step.reader, "state": step.state, "detail": step.detail} for step in suite.steps
        ],
        "requirements": [{"sentence": item.sentence, "kind": item.kind} for item in suite.requirements],
        "questions": [
            {
                "kind": record.question.kind, **_choices_fields(record.question.question), "asked": record.asked,
                "said": record.answer.said, "choice": record.answer.choice, "quote": record.answer.quote,
                "quote_from": list(record.answer.quote_from), "name": record.name,
            }
            for record in suite.questions
        ],
        "assumptions": [_choices_fields(question) for question in suite.assumptions],
        "answers": [{"name": answer.name, "basis": answer.basis, "text": answer.text} for answer in suite.answers],
        "requirement_changes": [
            {"sentence": change.sentence, "fate": change.fate, "quote": change.quote,
             "quote_from": list(change.quote_from)}
            for change in suite.requirement_changes
        ],
        "overruled_assumptions": [
            {**_choices_fields(item.assumption), "point": item.point, "name": item.name}
            for item in suite.overruled_assumptions
        ],
        "attempts": [
            {"attempt": attempt.attempt, "state": attempt.state, "told": attempt.told, "faults": _attempt_faults(attempt)}
            for attempt in suite.attempts
        ],
        "files": dict(suite.files),
    }


def _attempt_faults(attempt: pipeline.WriterAttempt) -> list[dict]:
    outcome = attempt.outcome
    if isinstance(outcome, pipeline.RefusedByTheWriter):
        refusal = outcome.refusal
        if refusal.reason is Refusal.ReplyUnreadable:
            return [{"kind": Refusal.ReplyUnreadable, "subject": "", "detail": ""}]
        return [
            *({"kind": fault.fault, "subject": f"{path}:{fault.line}", "detail": fault.detail}
              for path in sorted(refusal.faults) for fault in refusal.faults[path]),
            *({"kind": fault.kind, "subject": fault.subject, "detail": fault.detail} for fault in refusal.claim_faults),
        ]
    return [
        *({"kind": fault.kind, "subject": fault.subject, "detail": fault.detail}
          for result in outcome.report.checks().values() for fault in result.faults),
        *({"kind": result.state, "subject": name, "detail": result.reason}
          for name, result in outcome.report.checks().items() if result.reason),
    ]


def totals(records: Sequence[Mapping], spend: Mapping) -> dict:
    """The totals of the report of this module's docstring, from the cases' records and `spend`, the `calls` and `usd`
    of every line of every `calls.jsonl` under the out folder."""
    by_ending = Counter(
        record["suite"]["ending"] if record["state"] == CaseState.SuiteWritten else record["state"] for record in records
    )
    sealed_tests = [
        test for record in records
        if record["state"] == CaseState.SuiteWritten and record["suite"]["ending"] in SEALABLE
        for test in record["tests"]
    ]
    on_gold = Counter(test["outcomes"][GOLD_TREE] for test in sealed_tests)
    attempts = [(record, tree) for record in records for tree in record["trees"] if tree["tree"] == ATTEMPT_TREE]
    ran = [record["edits"] for record in records if record["edits"]["state"] == CaseEdits.Ran]
    edit_counts = {key: sum(edits[key] for edits in ran) for key in ("noticed", "unnoticed", "not_run", "not_valid_python")}
    return {
        "cases": len(records),
        "by_ending": dict(sorted(by_ending.items())),
        "merged_change": {
            "tests": len(sealed_tests),
            "passed": on_gold[TestOnTree.Passed],
            "not_passed": on_gold[TestOnTree.Failed] + on_gold[TestOnTree.Errored],
            "not_run": on_gold[TestOnTree.NotRun] + on_gold[TestOnTree.Skipped],
        },
        "attempts": _attempts_table([(tree, tree["verdict"]) for _, tree in attempts]),
        "attempts_stated_only": _attempts_table([(tree, stated_verdict(record, tree)) for record, tree in attempts]),
        "edits": {
            **edit_counts,
            "total": sum(edit_counts.values()),
            "cases": dict(sorted(Counter(record["edits"]["state"] for record in records).items())),
        },
        "spend": {"calls": spend["calls"], "usd": spend["usd"]},
    }


def _attempts_table(judged: Sequence[tuple[Mapping, str]]) -> dict:
    """The table of `totals.attempts` of attempt trees, each with the sealed verdict it is counted under."""
    pairs = Counter((tree["engine_grade"], sealed) for tree, sealed in judged)
    # A record written before #403 has no `shape` on its trees, and is counted as not lacking it.
    lacking = Counter((tree["engine_grade"], sealed) for tree, sealed in judged if tree.get("shape") == ShapeOnTree.Lacks)
    # Every sealed failure of a FailedOnlyAtTheShape tree is at the shape, so a failure of any part of its tests is too.
    only_at_the_shape = Counter(
        (tree["engine_grade"], sealed) for tree, sealed in judged
        if sealed == TreeVerdict.Failed and tree.get("shape_failures") == ShapeFailures.FailedOnlyAtTheShape
    )
    return {
        "total": sum(pairs.values()),
        "table": [
            {"engine_grade": grade, "sealed": sealed, "attempts": count, "lacking_shape": lacking[grade, sealed],
             "failed_only_at_the_shape": only_at_the_shape[grade, sealed]}
            for (grade, sealed), count in sorted(pairs.items())
        ],
    }


def stated_verdict(record: Mapping, tree: Mapping) -> StatedVerdict:
    """The StatedVerdict of one attempt tree of a case's record, from the outcomes its record keeps."""
    if tree["verdict"] == TreeVerdict.NoSealedSuite:
        return StatedVerdict.NoSealedSuite
    stated = [test["outcomes"][tree["attempt"]] for test in record["tests"] if test["basis"] == Basis.Stated]
    if not stated:
        return StatedVerdict.NoStatedTest
    if TestOnTree.NotRun in stated:
        return StatedVerdict(tree["verdict"])
    if TestOnTree.Failed in stated or TestOnTree.Errored in stated:
        return StatedVerdict.Failed
    if TestOnTree.Skipped in stated:
        return StatedVerdict.CouldNotRun
    return StatedVerdict.Passed
