"""The connector's API: a person's token, and the routes under `/connector/tasks`.

Each request only records and queues, as `/webhook` does; a vault job does the work. Every answer is a JSON object.

| Request (`Authorization: Bearer <token>`) | Answer |
|---|---|
| `POST /connector/tasks` `{"ticket", "repo", "base"}`, optional `"shape"` | `202 {"task", "stage": "Reading"}` |
| `POST /connector/tasks/<task>/answers` `{"confirmation": "TicketConfirmed", "answers": <personanswers JSON>}` | `202 {"stage": "Sealing"}`; `409` unless WaitingForAnswers |
| `POST /connector/tasks/<task>/answers` `{"confirmation": "TicketNotConfirmed"}` | `202 {"stage": "Ended"}`, ending `TicketNotConfirmed`; `409` unless WaitingForAnswers |
| `POST /connector/tasks/<task>/changes` `{"head", "agent", "model"}` | `202 {"stage": "Judging"}`; `409` unless Sealed or Judged |
| `GET /connector/tasks/<task>` | `200 {"task", "stage", "ticket", "result", "ending", "last_judge_run"}` |

A missing or unknown token is `401`; a task id not of `sealedvault.NAME_FORM` is `400`; a task of another repo than
the token's, or no such task, is `404`; a body that is not a JSON object with the keys above is `400` (each key a text
that is not empty, but `answers`, a JSON object, `confirmation`, one of `Confirmation`, and `head`, a 40-character
lowercase hex commit), or whose `shape` is not of the form `SHAPE_FORM_ERROR` states or longer than
`SHAPE_MAX_BYTES`; a `repo` other than the token's is `404`.
A body with a lone UTF-16 surrogate in any text or key is `400` with `LONE_SURROGATE_ERROR`, and one nested deeper
than Python's recursion limit is `400` with `TOO_DEEP_ERROR`, before anything else is read from it.
A request that moves a stage checks and moves it in one store transaction, so of two sent at once one is `409`.
No answer holds the vault token.
"""

import hashlib
import json
import logging
import re
import secrets
import urllib.parse
from enum import StrEnum

from blamingo_auditor.sealedvault import NAME_FORM

from .config import Config
from .states import (
    CheckNotPostedReason,
    CheckState,
    JobKind,
    JobState,
    Notice,
    TaskBinding,
    TaskEnding,
    TaskStage,
    VaultJob,
)
from .store import NO_INSTALLATION, Change, ConnectorToken, Job, Store, Task

log = logging.getLogger(__name__)
ROUTE_PREFIX = "/connector/tasks"
REPO_FORM = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
COMMIT_FORM = re.compile(r"[0-9a-f]{40}")
JUDGEABLE = frozenset({TaskStage.SEALED, TaskStage.JUDGED})
# A judge job's check states in which a check named Blamingo is on its head.
POSTED_CHECK_STATES = frozenset({CheckState.POSTED, CheckState.CERTIFICATE_REJECTED, CheckState.HEAD_OF_ANOTHER_TASK,
                                 CheckState.SIGNING_KEY_NOT_READ})
ACTIONS = {"answers": "POST", "changes": "POST"}
SHAPE_MAX_ENTRIES = 20
NAME_MAX_CHARS = 200
# #352, section 7, states it as `^...$`; `fullmatch` gives the same without `$` taking a final line break.
SHAPE_NAME_FORM = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*")
SIGNATURE_MAX_CHARS = 300
SHAPE_KINDS = frozenset({"function", "method", "class"})
SHAPE_CHANGES = frozenset({"New", "Changed"})
SHAPE_KEYS = frozenset({"name", "kind", "signature", "change"})
SHAPE_FORM_ERROR = (f"shape must be a list of at most {SHAPE_MAX_ENTRIES} entries, each an object of exactly name (a "
                    f"dotted name of ASCII letters, digits and underscores, each part not starting with a digit, of at "
                    f"most {NAME_MAX_CHARS} characters), kind (function, method or class), signature (a text of at "
                    f"most {SIGNATURE_MAX_CHARS} characters) and change (New or Changed)")
# The vault refuses a longer JSON text as ShapeTooLong (#352, section 7); the server measures the text it would send.
SHAPE_MAX_BYTES = 20_000
SHAPE_TOO_LONG_ERROR = f"shape's JSON text must be at most {SHAPE_MAX_BYTES} bytes in UTF-8"
LONE_SURROGATE_ERROR = ("the body holds a lone UTF-16 surrogate, an escape from \\uD800 to \\uDFFF without its pair, "
                        "which is not text")
TOO_DEEP_ERROR = "the body nests arrays and objects deeper than the server reads"


class Confirmation(StrEnum):
    """Whether the person confirmed, in the connector's form, that the ticket `GET` gave is the ticket they gave
    (decision 230). Only a confirmed ticket is sealed; the coding agent writes the ticket, so the server holds the rule."""

    TICKET_CONFIRMED = "TicketConfirmed"
    TICKET_NOT_CONFIRMED = "TicketNotConfirmed"


CONFIRMATION_ERROR = (f"the body needs confirmation: {Confirmation.TICKET_CONFIRMED} with answers, or "
                      f"{Confirmation.TICKET_NOT_CONFIRMED} when the person did not confirm the ticket")


class Answered(Exception):
    """The request is answered with this status and error, and nothing more is done for it."""

    def __init__(self, status: int, error: str):
        super().__init__(error)
        self.status, self.error = status, error


def token_sha256(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(store: Store, person: str, repo: str, replies_fixture: str) -> str:
    """A new token for `person` on `repo` (`owner/name`). Only its SHA-256, in hex, is stored, so the token is shown
    once.

    `replies_fixture` is a file name under the vault's `fixtures/`, passed to `start.yml`, `seal.yml` and `judge.yml`
    for every task of this token, or empty for real model calls.
    Raises ValueError for an empty person or a repo not of the form `owner/name`.
    """
    if not person.strip():
        raise ValueError("the person is empty")
    if not REPO_FORM.fullmatch(repo):
        raise ValueError(f"the repo must be of the form OWNER/NAME: {repo!r}")
    if replies_fixture and not NAME_FORM.fullmatch(replies_fixture):
        raise ValueError(f"the replies fixture must be a file name under the vault's fixtures/: {replies_fixture!r}")
    token = "blc_" + secrets.token_urlsafe(32)
    store.add_connector_token(token_sha256(token), ConnectorToken(person.strip(), repo, replies_fixture))
    return token


def answer(config: Config, store: Store, method: str, path: str, authorization: str, body: bytes) -> tuple[int, dict]:
    """The status and JSON answer of one request to a path under `ROUTE_PREFIX`, as the module's table states.

    `POST /connector/tasks` makes the task id `t<yyyymmdd>-<n>` and queues `start.yml` with `requested_by` the token's
    person, the token's replies fixture and `shape`, the proposal's JSON text or empty. `.../answers` with the
    person's confirmation of the ticket sets `answered_by` to the token's person, whatever the body says, and queues
    `seal.yml` with the answers alone; without it, it ends the task and queues nothing. `.../changes` queues
    `judge.yml` for the head. `GET` gives the ticket exactly as `POST` received it, the last open result exactly as
    the vault's job wrote it, or `null` before there is one, and the task's `TaskEnding` and its latest judge run's
    `JudgeRunState` from their columns. No answer holds anything from `vault/`.
    """
    try:
        return _answer(store, method, path.partition("?")[0], authorization, body)
    except Answered as answered:
        return answered.status, {"error": answered.error}


def _answer(store: Store, method: str, path: str, authorization: str, body: bytes) -> tuple[int, dict]:
    owner = _owner(store, authorization)
    if path == ROUTE_PREFIX:
        _require_method(method, "POST")
        return _new_task(store, owner, _body(body))
    task_id, _, action = urllib.parse.unquote(path.removeprefix(ROUTE_PREFIX + "/")).partition("/")
    if not NAME_FORM.fullmatch(task_id):
        raise Answered(400, "a task id is a name of letters, digits, '.', '_' and '-' that starts with a letter or digit")
    if action and action not in ACTIONS:
        raise Answered(404, "not found")
    _require_method(method, ACTIONS.get(action, "GET"))
    task = store.task(task_id)
    if task is None or task.repo != owner.repo:
        raise Answered(404, "no such task of this token's repo")
    if action == "answers":
        return _answers(store, owner, task, _body(body))
    if action == "changes":
        return _changes(store, task, _body(body))
    return 200, {"task": task.id, "stage": task.stage, "ticket": store.ticket(task.id), "result": task.result,
                 "ending": task.ending, "last_judge_run": task.last_judge_run}


def _owner(store: Store, authorization: str) -> ConnectorToken:
    scheme, _, token = authorization.partition(" ")
    owner = store.connector_token(token_sha256(token.strip())) if scheme.lower() == "bearer" and token.strip() else None
    if owner is None:
        raise Answered(401, "a connector token is required: Authorization: Bearer <token>")
    return owner


def _require_method(method: str, allowed: str) -> None:
    if method != allowed:
        raise Answered(405, f"this path takes {allowed} only")


class NotText(ValueError):
    """A JSON body with a lone UTF-16 surrogate in a text or a key."""


class TooDeep(ValueError):
    """A JSON body that nests arrays and objects deeper than Python's JSON parser and encoder go."""


def load_json(body: bytes) -> object:
    """The JSON value of a request body, for the connector's routes and the webhook alike.

    Raises NotText when a text or a key holds a lone UTF-16 surrogate, TooDeep when arrays and objects nest deeper
    than Python's recursion limit, and ValueError when the body is not JSON in UTF-8. JSON lets an escape such as
    \\ud800 stand without its pair; Python reads it as a character that is not text and has no UTF-8 form, which the
    store, the logs and the vault's inputs must never get.
    """
    try:
        value = json.loads(body)
        json.dumps(value, ensure_ascii=False).encode()
    except UnicodeEncodeError:
        raise NotText(LONE_SURROGATE_ERROR) from None
    except RecursionError:
        raise TooDeep(TOO_DEEP_ERROR) from None
    return value


def _body(body: bytes) -> dict:
    try:
        parsed = load_json(body)
    except NotText:
        raise Answered(400, LONE_SURROGATE_ERROR) from None
    except TooDeep:
        raise Answered(400, TOO_DEEP_ERROR) from None
    except ValueError:
        raise Answered(400, "the body is not JSON") from None
    if not isinstance(parsed, dict):
        raise Answered(400, "the body is not a JSON object")
    return parsed


def _texts(body: dict, *keys: str) -> list[str]:
    values = [body.get(key) for key in keys]
    if not all(isinstance(value, str) and value.strip() for value in values):
        raise Answered(400, f"the body needs {', '.join(keys)}, each a text that is not empty")
    return values


def _shape_text(body: dict) -> str:
    """The JSON text of the body's agreed-shape proposal (#352, section 7) as `start.yml` takes it, UTF-8 with no
    escapes beyond JSON's own, empty when the key is missing or null. The server checks only its form and size;
    `job-start` checks it against the base code. The errors never hold what was sent."""
    shape = body.get("shape")
    if shape is None:
        return ""
    if not (isinstance(shape, list) and len(shape) <= SHAPE_MAX_ENTRIES and all(map(_is_shape_entry, shape))):
        raise Answered(400, SHAPE_FORM_ERROR)
    text = json.dumps(shape, ensure_ascii=False)
    if len(text.encode()) > SHAPE_MAX_BYTES:
        raise Answered(400, SHAPE_TOO_LONG_ERROR)
    return text


def _is_shape_entry(entry: object) -> bool:
    if not (isinstance(entry, dict) and entry.keys() == SHAPE_KEYS and all(isinstance(v, str) for v in entry.values())):
        return False
    name = entry["name"]
    return (len(name) <= NAME_MAX_CHARS and SHAPE_NAME_FORM.fullmatch(name) is not None
            and entry["kind"] in SHAPE_KINDS and entry["change"] in SHAPE_CHANGES
            and len(entry["signature"]) <= SIGNATURE_MAX_CHARS)


def _new_task(store: Store, owner: ConnectorToken, body: dict) -> tuple[int, dict]:
    ticket, repo, base = _texts(body, "ticket", "repo", "base")
    shape = _shape_text(body)
    if repo != owner.repo:
        raise Answered(404, "this token is for another repo")
    with store.transaction():
        task = store.add_task(owner, shape, TaskStage.READING, f"{VaultJob.START} queued")
        _queue(store, task, VaultJob.START, {"repo": repo, "base": base, "ticket": ticket, "requested_by": owner.person,
                                             "replies_fixture": owner.replies_fixture, "shape": shape})
    return 202, {"task": task.id, "stage": TaskStage.READING}


def _answers(store: Store, owner: ConnectorToken, task: Task, body: dict) -> tuple[int, dict]:
    confirmation = body.get("confirmation")
    if confirmation == Confirmation.TICKET_NOT_CONFIRMED:
        if not store.end_task(task.id, frozenset({TaskStage.WAITING_FOR_ANSWERS}), TaskEnding.TICKET_NOT_CONFIRMED,
                              "the person did not confirm the ticket, so nothing was sealed"):
            raise Answered(409, "answers are taken only while the task is WaitingForAnswers")
        return 202, {"stage": TaskStage.ENDED}
    if confirmation != Confirmation.TICKET_CONFIRMED:
        raise Answered(400, CONFIRMATION_ERROR)
    answers = body.get("answers")
    if not isinstance(answers, dict):
        raise Answered(400, "the body needs answers, a JSON object")
    sealed_answers = json.dumps(answers | {"answered_by": owner.person})
    with store.transaction():
        if not store.move_task(task.id, frozenset({TaskStage.WAITING_FOR_ANSWERS}), TaskStage.SEALING, f"{VaultJob.SEAL} queued"):
            raise Answered(409, "answers are taken only while the task is WaitingForAnswers")
        _queue(store, task, VaultJob.SEAL, {"answers": sealed_answers, "replies_fixture": task.replies_fixture})
    return 202, {"stage": TaskStage.SEALING}


def _changes(store: Store, task: Task, body: dict) -> tuple[int, dict]:
    head, agent, model = _texts(body, "head", "agent", "model")
    if not COMMIT_FORM.fullmatch(head):
        raise Answered(400, "head must be a commit: 40 lowercase hex characters")
    if not start_judging(store, task, head, agent, model):
        raise Answered(409, "a change is judged only while the task is Sealed or Judged")
    return 202, {"stage": TaskStage.JUDGING}


def start_judging(store: Store, task: Task, head: str, agent: str, model: str, pull_request: int | None = None) -> bool:
    """Moves a Sealed or Judged task to Judging and queues `judge.yml` for `head`, with the replies fixture of the
    task's token, in one transaction; says whether it did. The connector's `.../changes`, a Re-run and a linked pull
    request all come here. The job keeps the stage the task had, which a judge run that fails gives back, and, for a
    run a delivery of the task's pull request started, that pull request's number, so its check is posted on the head
    even once the pull request has moved on (`post_refusal`)."""
    with store.transaction():
        stage_before = store.task(task.id).stage
        if not store.move_task(task.id, JUDGEABLE, TaskStage.JUDGING, f"{VaultJob.JUDGE} queued for {head}"):
            return False
        started_by = {} if pull_request is None else {"pull_request": pull_request}
        _queue(store, task, VaultJob.JUDGE, {"head": head, "agent": agent, "model": model,
                                             "replies_fixture": task.replies_fixture}, returns_to=stage_before, **started_by)
        return True


def may_bind(store: Store, task: Task, pull_request: int) -> bool:
    """Whether `pull_request` of the task's repo may judge the task (decision 229): the task is bound to it or to no
    pull request, and the pull request is bound to no other task that has not ended."""
    if task.binding.state is TaskBinding.BOUND and task.binding.number != pull_request:
        return False
    other = store.bound_task(task.repo, pull_request)
    return other is None or other.id == task.id


def judge_pull_request_head(store: Store, task_id: str, pull_request: int, change: Change) -> bool:
    """Judges the head of `pull_request`, which names the task and `may_bind` it, or keeps the head to judge once the
    task's running vault job ends; says whether it did either.

    The task is bound to the pull request only while it is Sealed or Judged (decision 229), so a head that comes while
    it is not waits with its pull request, which binds the task when the head is taken up. A head the task's latest
    judge run had is not judged again, so editing the description spends no attempt; that run's verdict is posted
    instead when it is not the newest check on the head (`queue_held_verdict`), as for a run the connector started
    before any pull request named the task.
    """
    with store.transaction():
        task = store.task(task_id)
        if task.stage in JUDGEABLE:
            store.bind_task(task.id, pull_request, change.head)
            if last_judged_head(store, task) == change.head:
                return queue_held_verdict(store, store.task(task.id), change.head)
            return start_judging(store, task, change.head, change.agent, change.model, pull_request)
        if (task.stage is TaskStage.JUDGING and task.binding.state is TaskBinding.BOUND
                and last_judged_head(store, task) == change.head):
            # The run going on is for this head and the task's own pull request, so it posts its own check.
            store.take_waiting_head(task.id)
            return False
        store.set_waiting_head(task.id, pull_request, change)
        log.info("task %s: %s of pull request #%s waits until the task is Sealed or Judged", task.id, change.head, pull_request)
        return True


def take_up_waiting_head(store: Store, task_id: str) -> None:
    """Takes up the head that waited while the task's vault job ran, now that the job has ended, as a delivery of its
    pull request would (`judge_pull_request_head`); drops it when the task ended or another pull request has bound
    the task or the pull request meanwhile."""
    with store.transaction():
        waiting = store.take_waiting_head(task_id)
        if waiting is None:
            return
        task, change = store.task(task_id), waiting.change
        if task.stage not in JUDGEABLE or not may_bind(store, task, waiting.pull_request):
            log.info("task %s: the waiting head %s of pull request #%s is not judged: the task is %s, bound to %s",
                     task.id, change.head, waiting.pull_request, task.stage, task.binding)
            return
        store.bind_task(task.id, waiting.pull_request, change.head)
        if last_judged_head(store, task) == change.head:
            queue_held_verdict(store, store.task(task.id), change.head)
        else:
            start_judging(store, task, change.head, change.agent, change.model, waiting.pull_request)


def queue_held_verdict(store: Store, task: Task, head: str) -> bool:
    """Queues a Verdict notice that posts, with no new run, the check of the task's latest judge run of `head`; says
    whether it did. Nothing is queued while that run has not reached its check, since it posts its own, or when its
    check, or a Verdict notice of it, is the newest check this server put or will put on the head, unless that check
    is SigningKeyNotRead: the server could not read the key to check the certificate then, so it tries again (#670)."""
    judge = [job for job in store.judge_jobs(task.id)
             if job.data["inputs"]["head"] == head and job.state is not JobState.FAILED][-1]
    installation_id = store.installation_of(task.repo)
    if "check" not in judge.data or installation_id is None:
        return False
    newest = newest_check_on(store, task.repo, head)
    if newest is not None and (newest.id == judge.id or (
            newest.kind is JobKind.NOTICE_CHECK and newest.data["notice"] == Notice.VERDICT and newest.data["judge_job"] == judge.id)) \
            and newest.data.get("check", {}).get("state") != CheckState.SIGNING_KEY_NOT_READ:
        return False
    store.add_job(JobKind.NOTICE_CHECK, task.repo, installation_id,
                  {"notice": Notice.VERDICT, "head_sha": head, "task": task.id, "judge_job": judge.id})
    return True


def newest_check_on(store: Store, repo: str, head: str) -> Job | None:
    """The newest job of `repo` that put a check named Blamingo on `head`, or will: a judge job that has not failed and
    whose check is posted or not yet settled, or a NoticeCheck job that is queued, running or succeeded. Jobs are
    taken in the order they were made."""
    def puts_a_check(job: Job) -> bool:
        if job.kind is JobKind.NOTICE_CHECK:
            return job.data["head_sha"] == head and job.state in (JobState.QUEUED, JobState.RUNNING, JobState.SUCCEEDED)
        return (job.kind is JobKind.VAULT and job.data["job"] == VaultJob.JUDGE and job.data["inputs"]["head"] == head
                and job.state is not JobState.FAILED
                and ("check" not in job.data or CheckState(job.data["check"]["state"]) in POSTED_CHECK_STATES))
    return next((job for job in reversed(store.jobs(repo=repo)) if puts_a_check(job)), None)


def post_refusal(store: Store, task: Task, head: str, pull_request: int | None) -> CheckNotPostedReason | None:
    """Why a judge run of the task on `head` posts nothing on GitHub, or None when it posts its check: the task is
    bound to no pull request, or `head` is not the newest head of the task's pull request and the run was not started
    by that pull request (`pull_request`, from the judge job's data). A check on a commit counts for every pull request
    of that commit, so only the task's own pull request gets it (decision 229)."""
    if task.binding.state is TaskBinding.UNBOUND:
        return CheckNotPostedReason.NO_PULL_REQUEST
    if pull_request != task.binding.number and head != task.binding.head:
        return CheckNotPostedReason.NOT_HEAD_OF_PULL_REQUEST
    return None


def task_sharing_head(store: Store, task: Task, head: str) -> Task | None:
    """Another task of the repo that has not ended whose pull request's newest head is `head`, or None. The task's
    verdict is then not posted on the commit, which would count for that pull request too."""
    return next((other for other in store.tasks_bound_at(task.repo, head) if other.id != task.id), None)


def last_judged_head(store: Store, task: Task) -> str | None:
    """The head of the task's latest judge run that has not failed, or None when there is none. A failed run judged
    nothing, so its head can be judged again."""
    judged = [job.data["inputs"]["head"] for job in store.jobs(repo=task.repo)
              if job.kind is JobKind.VAULT and job.data["task"] == task.id and job.data["job"] == VaultJob.JUDGE
              and job.state is not JobState.FAILED]
    return judged[-1] if judged else None


def queue_notice(store: Store, repo: str, installation_id: int, head: str, notice: Notice, task: str, **data) -> bool:
    """Queues a NoticeCheck job for `head` of `repo`; says whether it did. A head gets at most one TaskNotFound and
    one TaskEnded notice, whatever task its lines name; a TaskOfAnotherPullRequest or PullRequestOfAnotherTask notice
    is not queued while the same notice is the newest check put on the head; a JudgeRunFailed notice is queued for
    each failed run."""
    notice_data = {"notice": notice, "head_sha": head, "task": task, **data}
    if notice in (Notice.TASK_NOT_FOUND, Notice.TASK_ENDED) and any(
            job.kind is JobKind.NOTICE_CHECK and (job.data["notice"], job.data["head_sha"]) == (notice, head)
            for job in store.jobs(repo=repo)):
        return False
    if notice in (Notice.TASK_OF_ANOTHER_PULL_REQUEST, Notice.PULL_REQUEST_OF_ANOTHER_TASK):
        newest = newest_check_on(store, repo, head)
        if newest is not None and newest.kind is JobKind.NOTICE_CHECK and newest.data == notice_data:
            return False
    store.add_job(JobKind.NOTICE_CHECK, repo, installation_id, notice_data)
    return True


def _queue(store: Store, task: Task, job: VaultJob, inputs: dict[str, str], **data) -> None:
    """A vault job for one run of `<job>.yml`. The request id is new for each run, so a run-name and a result file
    are never those of another run, even of a task id made again by a server that lost its database."""
    request = secrets.token_hex(8)
    store.add_job(JobKind.VAULT, task.repo, NO_INSTALLATION,
                  {"task": task.id, "job": job, "request": request, "inputs": {"task": task.id, "request": request, **inputs},
                   **data})
