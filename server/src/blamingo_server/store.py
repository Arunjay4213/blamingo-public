"""Durable state in one SQLite file: deliveries seen, repos installed, jobs, their history and their steps."""

import json
import logging
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .states import (
    CANCELLABLE_WITHOUT_WORKER,
    NOTICES_OF_A_JUDGE_JOB,
    TRANSITIONS,
    UNFINISHED,
    CheckConclusion,
    CheckNotPostedReason,
    CheckState,
    DeliveryOutcome,
    JobKind,
    JobState,
    JudgeRunState,
    RepoState,
    Step,
    StepState,
    TaskBinding,
    TaskEnding,
    TaskStage,
    Transition,
    VaultJob,
)

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS deliveries (
    id TEXT PRIMARY KEY, event TEXT NOT NULL, action TEXT NOT NULL, outcome TEXT NOT NULL, received_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS repos (
    full_name TEXT PRIMARY KEY, installation_id INTEGER NOT NULL, state TEXT NOT NULL, changed_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, repo TEXT NOT NULL, installation_id INTEGER NOT NULL,
    state TEXT NOT NULL, detail TEXT NOT NULL, data TEXT NOT NULL, created_at TEXT NOT NULL, changed_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS job_events (
    job_id INTEGER NOT NULL REFERENCES jobs(id), at TEXT NOT NULL, transition TEXT NOT NULL,
    from_state TEXT NOT NULL, to_state TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS job_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT, job_id INTEGER NOT NULL REFERENCES jobs(id), name TEXT NOT NULL,
    attempt INTEGER NOT NULL, state TEXT NOT NULL, detail TEXT NOT NULL, started_at TEXT NOT NULL, ended_at TEXT);
CREATE TABLE IF NOT EXISTS connector_tokens (
    sha256 TEXT PRIMARY KEY, person TEXT NOT NULL, repo TEXT NOT NULL, replies_fixture TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY, repo TEXT NOT NULL, person TEXT NOT NULL, replies_fixture TEXT NOT NULL, stage TEXT NOT NULL,
    result TEXT NOT NULL, detail TEXT NOT NULL, created_at TEXT NOT NULL, changed_at TEXT NOT NULL);
"""
# Made by `_make_waiting_heads`, which also replaces the table of a server before decision 229, whose rows have no pull
# request.
WAITING_HEADS = """
CREATE TABLE IF NOT EXISTS waiting_heads (
    task TEXT PRIMARY KEY REFERENCES tasks(id), head TEXT NOT NULL, agent TEXT NOT NULL, model TEXT NOT NULL,
    received_at TEXT NOT NULL, pull_request INTEGER NOT NULL);
"""
# Added by `_add_binding_columns`. A task made before them is Unbound, so the first pull request that names it while it
# is Sealed or Judged binds it.
TASK_BINDING_COLUMNS = ("binding TEXT NOT NULL DEFAULT 'Unbound'", "pull_request INTEGER", "pull_request_head TEXT")
# Added to `tasks` by `_add_task_state_columns`, on a new database as on an old one, so they are defined once.
TASK_STATE_COLUMNS = ("ending TEXT NOT NULL DEFAULT 'NotEnded'", "last_judge_run TEXT NOT NULL DEFAULT 'NotRun'",
                      "check_state TEXT NOT NULL DEFAULT 'NoCheck'", "check_conclusion TEXT", "check_not_posted_reason TEXT")
# Added by `_add_shape_column`. A task made before it had no proposal, which is the empty text.
TASK_SHAPE_COLUMN = "shape TEXT NOT NULL DEFAULT ''"
# Added by `_add_body_column`. A delivery recorded before it has none, so its body is never refused as replayed.
DELIVERY_BODY_COLUMN = "body_sha256 TEXT"
FINISHED = frozenset({JobState.SUCCEEDED, JobState.FAILED})
# A vault job acts with the vault token, never as an installation, so its row's installation id is never read.
NO_INSTALLATION = 0


class IllegalTransition(Exception):
    pass


@dataclass(frozen=True)
class Job:
    id: int
    kind: JobKind
    repo: str
    installation_id: int
    state: JobState
    detail: str
    data: dict
    changed_at: datetime


@dataclass(frozen=True)
class Change:
    head: str
    agent: str
    model: str


@dataclass(frozen=True)
class ConnectorToken:
    person: str
    repo: str
    # A file name under the vault's `fixtures/`, or empty for real model calls, as `start.yml` and `seal.yml` take it.
    replies_fixture: str


@dataclass(frozen=True)
class CheckOutcome:
    state: CheckState
    # Set when a check was posted: Posted or CertificateRejected.
    conclusion: CheckConclusion | None
    # Set when CheckNotPosted.
    reason: CheckNotPostedReason | None


@dataclass(frozen=True)
class PullRequestBinding:
    state: TaskBinding
    # Set when Bound: the pull request's number in the task's repo, and the head GitHub last sent for it.
    number: int | None
    head: str | None


@dataclass(frozen=True)
class WaitingHead:
    # The pull request that sent the head, which the task is bound to when the head is taken up.
    pull_request: int
    change: Change


@dataclass(frozen=True)
class SealedTicket:
    # The ticket exactly as `start.yml` got it, which the seal holds.
    ticket: str
    # The Sealed result's `behaviours`, as the vault's job wrote them; empty until the task is sealed.
    behaviours: list


@dataclass(frozen=True)
class Task:
    id: str
    repo: str
    person: str
    replies_fixture: str
    # The JSON text of the agreed-shape proposal (#352, section 7) as `start.yml` got it, empty when none was sent.
    shape: str
    stage: TaskStage
    # The last open result exactly as the vault's job wrote it; JSON null before the first.
    result: dict | None
    # Why the stage last changed, for whoever operates the server. Nothing reads a state from it.
    detail: str
    ending: TaskEnding
    last_judge_run: JudgeRunState
    # The check of the latest judge run.
    check: CheckOutcome
    binding: PullRequestBinding


NO_CHECK = CheckOutcome(CheckState.NO_CHECK, None, None)
QUEUED_CHECK = CheckOutcome(CheckState.QUEUED, None, None)
NOT_INSTALLED = CheckOutcome(CheckState.CHECK_NOT_POSTED, None, CheckNotPostedReason.NOT_INSTALLED)
POST_FAILED = CheckOutcome(CheckState.CHECK_NOT_POSTED, None, CheckNotPostedReason.POST_FAILED)


def check_outcome(kept: dict) -> CheckOutcome:
    """A check as a judge job keeps it in its data under `check`. A job from before the task's check columns kept
    `conclusion` and `reason` only for the states that have them."""
    conclusion, reason = kept.get("conclusion"), kept.get("reason")
    return CheckOutcome(CheckState(kept["state"]), CheckConclusion(conclusion) if conclusion else None,
                        CheckNotPostedReason(reason) if reason else None)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _job(row: sqlite3.Row) -> Job:
    kind = JobKind(row["kind"]) if row["kind"] in JobKind else JobKind.UNKNOWN
    return Job(row["id"], kind, row["repo"], row["installation_id"], JobState(row["state"]),
               row["detail"], json.loads(row["data"]), datetime.fromisoformat(row["changed_at"]))


def _task(row: sqlite3.Row) -> Task:
    conclusion, reason = row["check_conclusion"], row["check_not_posted_reason"]
    check = CheckOutcome(CheckState(row["check_state"]), CheckConclusion(conclusion) if conclusion else None,
                         CheckNotPostedReason(reason) if reason else None)
    binding = PullRequestBinding(TaskBinding(row["binding"]), row["pull_request"], row["pull_request_head"])
    return Task(row["id"], row["repo"], row["person"], row["replies_fixture"], row["shape"], TaskStage(row["stage"]),
                json.loads(row["result"]), row["detail"], TaskEnding(row["ending"]), JudgeRunState(row["last_judge_run"]),
                check, binding)


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        # One connection shared by the request threads and the workers; the lock makes each method one transaction.
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript(SCHEMA)
        self._add_body_column()
        self._add_shape_column()
        # Before the state columns, whose filling reads every task with all its columns.
        self._add_binding_columns()
        self._add_task_state_columns()
        self._make_waiting_heads()

    def _task_columns(self) -> set[str]:
        return {column["name"] for column in self._db.execute("PRAGMA table_info(tasks)")}

    def _add_body_column(self) -> None:
        with self.transaction():
            if "body_sha256" not in {column["name"] for column in self._db.execute("PRAGMA table_info(deliveries)")}:
                self._db.execute(f"ALTER TABLE deliveries ADD COLUMN {DELIVERY_BODY_COLUMN}")
            self._db.execute("CREATE INDEX IF NOT EXISTS deliveries_body_sha256 ON deliveries (body_sha256)")

    def _add_shape_column(self) -> None:
        with self.transaction():
            if "shape" not in self._task_columns():
                self._db.execute(f"ALTER TABLE tasks ADD COLUMN {TASK_SHAPE_COLUMN}")

    def _add_task_state_columns(self) -> None:
        """Adds the task's named states to a `tasks` table without them, and fills them for its rows.

        A row's `last_judge_run` and check come from the newest finished judge job of its task. Its ending, which the
        server before these columns kept only as the start of `detail` (`VaultRunEndedWithoutResult: ...`), is read
        from there: nothing else recorded it. A judge job that server queued and that has not ended gets the stage its
        task goes back to if the run fails: Sealed while the task's result is the seal's, else Judged.
        """
        with self.transaction():
            if "ending" in self._task_columns():
                return
            for column in TASK_STATE_COLUMNS:
                self._db.execute(f"ALTER TABLE tasks ADD COLUMN {column}")
            judge_jobs = [job for job in self.jobs() if job.kind is JobKind.VAULT and job.data["job"] == "judge"]
            for task in self.tasks():
                ending = TaskEnding.NOT_ENDED
                if task.stage is TaskStage.ENDED:
                    ending = next((e for e in (TaskEnding.VAULT_RUN_ENDED_WITHOUT_RESULT, TaskEnding.VAULT_JOB_FAILED)
                                   if task.detail.startswith(f"{e}:")), TaskEnding.RESULT)
                run, check = JudgeRunState.NOT_RUN, NO_CHECK
                own = [job for job in judge_jobs if job.data["task"] == task.id]
                finished = [job for job in own if job.state in FINISHED]
                if finished and finished[-1].state is JobState.SUCCEEDED:
                    run, check = JudgeRunState.RESULT_READ, check_outcome(finished[-1].data["check"])
                elif finished:
                    # That server ended the task on a failed judge run, with the failure as its ending.
                    run = (JudgeRunState.VAULT_RUN_ENDED_WITHOUT_RESULT if ending is TaskEnding.VAULT_RUN_ENDED_WITHOUT_RESULT
                           else JudgeRunState.VAULT_JOB_FAILED)
                self._db.execute(
                    "UPDATE tasks SET ending = ?, last_judge_run = ?, check_state = ?, check_conclusion = ?, "
                    "check_not_posted_reason = ? WHERE id = ?", (ending, run, check.state, check.conclusion, check.reason, task.id))
                returns_to = TaskStage.SEALED if (task.result or {}).get("state") == "Sealed" else TaskStage.JUDGED
                for job in own:
                    if job.state in UNFINISHED and "returns_to" not in job.data:
                        self._db.execute("UPDATE jobs SET data = ? WHERE id = ?",
                                         (json.dumps(job.data | {"returns_to": returns_to}), job.id))

    def _add_binding_columns(self) -> None:
        with self.transaction():
            if "binding" not in self._task_columns():
                for column in TASK_BINDING_COLUMNS:
                    self._db.execute(f"ALTER TABLE tasks ADD COLUMN {column}")

    def _make_waiting_heads(self) -> None:
        """Makes `waiting_heads`, and replaces one of a server before decision 229: its rows name no pull request to
        bind the task to, so they are dropped, and the pull request's next push or edit judges its head."""
        with self.transaction():
            columns = {column["name"] for column in self._db.execute("PRAGMA table_info(waiting_heads)")}
            if columns and "pull_request" not in columns:
                dropped = self._db.execute("SELECT COUNT(*) FROM waiting_heads").fetchone()[0]
                self._db.execute("DROP TABLE waiting_heads")
                log.warning("dropped %s waiting heads of a server before decision 229, which name no pull request", dropped)
            self._db.execute(WAITING_HEADS)

    @contextmanager
    def transaction(self):
        with self._lock:
            if self._db.in_transaction:
                yield
                return
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    # Deliveries

    def record_delivery(self, delivery_id: str, event: str, action: str, outcome: DeliveryOutcome, body_sha256: str) -> None:
        with self.transaction():
            self._db.execute("INSERT INTO deliveries (id, event, action, outcome, received_at, body_sha256) VALUES (?, ?, ?, ?, ?, ?)",
                             (delivery_id, event, action, outcome, _now(), body_sha256))

    def delivery_seen(self, delivery_id: str) -> bool:
        with self.transaction():
            return self._db.execute("SELECT 1 FROM deliveries WHERE id = ?", (delivery_id,)).fetchone() is not None

    def body_seen(self, body_sha256: str) -> bool:
        with self.transaction():
            return self._db.execute("SELECT 1 FROM deliveries WHERE body_sha256 = ?", (body_sha256,)).fetchone() is not None

    def body_accepted(self, body_sha256: str) -> bool:
        """Whether a delivery with this body was Accepted, so acted on, not only seen."""
        with self.transaction():
            return self._db.execute("SELECT 1 FROM deliveries WHERE body_sha256 = ? AND outcome = ?",
                                    (body_sha256, DeliveryOutcome.ACCEPTED)).fetchone() is not None

    def deliveries(self) -> list[dict]:
        with self.transaction():
            return [dict(r) for r in self._db.execute("SELECT * FROM deliveries ORDER BY received_at, id")]

    # Repos

    def install_repo(self, full_name: str, installation_id: int) -> None:
        with self.transaction():
            self._db.execute("INSERT OR REPLACE INTO repos VALUES (?, ?, ?, ?)",
                             (full_name, installation_id, RepoState.INSTALLED, _now()))

    def remove_repo(self, full_name: str) -> None:
        """Marks the repo Removed and cancels its jobs that no worker holds. A Running job is cancelled by its worker."""
        with self.transaction():
            self._db.execute("UPDATE repos SET state = ?, changed_at = ? WHERE full_name = ?",
                             (RepoState.REMOVED, _now(), full_name))
            for job in self.jobs(repo=full_name):
                # A vault job reaches only the vault repo, with the vault token, so the app's removal does not stop it.
                if job.kind is not JobKind.VAULT and job.state in CANCELLABLE_WITHOUT_WORKER:
                    self.cancel_for_removal(job)

    def cancel_for_removal(self, job: Job) -> None:
        """Cancels a job of a repo the app was removed from. The check a cancelled NoticeCheck job was to post for a
        judge run is then NotInstalled."""
        with self.transaction():
            self.transition(job.id, Transition.CANCEL, "the app was removed from the repo")
            if job.kind is JobKind.NOTICE_CHECK and job.data["notice"] in NOTICES_OF_A_JUDGE_JOB:
                self.settle_notice_check(job, NOT_INSTALLED)

    def repos_of_installation(self, installation_id: int) -> list[str]:
        with self.transaction():
            rows = self._db.execute("SELECT full_name FROM repos WHERE installation_id = ?", (installation_id,))
            return [r["full_name"] for r in rows]

    def repo_state(self, full_name: str) -> RepoState:
        with self.transaction():
            row = self._db.execute("SELECT state FROM repos WHERE full_name = ?", (full_name,)).fetchone()
            return RepoState(row["state"]) if row else RepoState.REMOVED

    def installation_of(self, full_name: str) -> int | None:
        """The installation the app acts as on the repo, or None when the app is not installed there."""
        with self.transaction():
            row = self._db.execute("SELECT installation_id FROM repos WHERE full_name = ? AND state = ?",
                                   (full_name, RepoState.INSTALLED)).fetchone()
            return row["installation_id"] if row else None

    # The connector's tokens and tasks

    def add_connector_token(self, sha256: str, token: ConnectorToken) -> None:
        with self.transaction():
            self._db.execute("INSERT INTO connector_tokens VALUES (?, ?, ?, ?, ?)",
                             (sha256, token.person, token.repo, token.replies_fixture, _now()))

    def connector_token(self, sha256: str) -> ConnectorToken | None:
        with self.transaction():
            row = self._db.execute("SELECT * FROM connector_tokens WHERE sha256 = ?", (sha256,)).fetchone()
            return ConnectorToken(row["person"], row["repo"], row["replies_fixture"]) if row else None

    def add_task(self, owner: ConnectorToken, shape: str, stage: TaskStage, detail: str) -> Task:
        """A new task of the token's repo and person, with the id `t<yyyymmdd>-<n>`, `n` counting the day's tasks, and
        `shape`, the JSON text of its agreed-shape proposal or empty."""
        with self.transaction():
            now = datetime.now(UTC)
            day = now.strftime("%Y%m%d")
            count = self._db.execute("SELECT COUNT(*) FROM tasks WHERE id LIKE ?", (f"t{day}-%",)).fetchone()[0]
            task_id = f"t{day}-{count + 1}"
            stamp = now.isoformat(timespec="seconds")
            self._db.execute(
                "INSERT INTO tasks (id, repo, person, replies_fixture, shape, stage, result, detail, created_at, changed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'null', ?, ?, ?)",
                (task_id, owner.repo, owner.person, owner.replies_fixture, shape, stage, detail, stamp, stamp))
            return self.task(task_id)

    def task(self, task_id: str) -> Task | None:
        with self.transaction():
            row = self._db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            return _task(row) if row else None

    def tasks(self) -> list[Task]:
        with self.transaction():
            return [_task(r) for r in self._db.execute("SELECT * FROM tasks ORDER BY created_at, rowid")]

    def move_task(self, task_id: str, allowed_from: frozenset[TaskStage], to_stage: TaskStage, detail: str) -> bool:
        """Moves the task to `to_stage`, which is not Ended, only if it is in one of `allowed_from`, in one transaction;
        says whether it moved."""
        with self.transaction():
            task = self.task(task_id)
            return task is not None and self._set_task(task, allowed_from, to_stage, task.result, TaskEnding.NOT_ENDED, detail)

    def end_task(self, task_id: str, allowed_from: frozenset[TaskStage], ending: TaskEnding, detail: str) -> bool:
        """Moves the task to Ended with `ending`, as `move_task` moves it."""
        with self.transaction():
            task = self.task(task_id)
            return task is not None and self._set_task(task, allowed_from, TaskStage.ENDED, task.result, ending, detail)

    def set_waiting_head(self, task_id: str, pull_request: int, change: Change) -> None:
        """The latest head of a pull request linked to the task that came while the task could not be judged; it
        replaces any head that waited before it."""
        with self.transaction():
            self._db.execute("INSERT OR REPLACE INTO waiting_heads (task, head, agent, model, received_at, pull_request) "
                             "VALUES (?, ?, ?, ?, ?, ?)", (task_id, change.head, change.agent, change.model, _now(), pull_request))

    def take_waiting_head(self, task_id: str) -> WaitingHead | None:
        """Removes and returns the task's waiting head, or None when no head waits."""
        with self.transaction():
            row = self._db.execute("SELECT * FROM waiting_heads WHERE task = ?", (task_id,)).fetchone()
            self._db.execute("DELETE FROM waiting_heads WHERE task = ?", (task_id,))
            return WaitingHead(row["pull_request"], Change(row["head"], row["agent"], row["model"])) if row else None

    def bind_task(self, task_id: str, pull_request: int, head: str) -> None:
        """Binds an Unbound task to `pull_request` of its repo at `head`, or notes `head` as the newest head of the
        pull request it is bound to. Raises ValueError for a task bound to another pull request."""
        with self.transaction():
            binding = self.task(task_id).binding
            if binding.state is TaskBinding.BOUND and binding.number != pull_request:
                raise ValueError(f"task {task_id} is bound to pull request #{binding.number}, not #{pull_request}")
            self._db.execute("UPDATE tasks SET binding = ?, pull_request = ?, pull_request_head = ? WHERE id = ?",
                             (TaskBinding.BOUND, pull_request, head, task_id))
            if binding.state is TaskBinding.UNBOUND:
                log.info("task %s: bound to pull request #%s at %s", task_id, pull_request, head)

    def bound_task(self, repo: str, pull_request: int) -> Task | None:
        """The task bound to `pull_request` of `repo` that has not ended, or None. There is at most one: a pull request
        that has one binds no other."""
        with self.transaction():
            row = self._db.execute("SELECT * FROM tasks WHERE repo = ? AND binding = ? AND pull_request = ? AND stage != ?",
                                   (repo, TaskBinding.BOUND, pull_request, TaskStage.ENDED)).fetchone()
            return _task(row) if row else None

    def tasks_bound_at(self, repo: str, head: str) -> list[Task]:
        """The tasks of `repo` that have not ended whose pull request's newest head is `head`."""
        with self.transaction():
            rows = self._db.execute("SELECT * FROM tasks WHERE repo = ? AND binding = ? AND pull_request_head = ? AND stage != ?",
                                    (repo, TaskBinding.BOUND, head, TaskStage.ENDED))
            return [_task(row) for row in rows]

    def _vault_jobs_of(self, task_id: str, job: VaultJob) -> list[Job]:
        return [j for j in self.jobs() if j.kind is JobKind.VAULT and j.data["task"] == task_id and j.data["job"] == job]

    def ticket(self, task_id: str) -> str | None:
        """The ticket exactly as `POST /connector/tasks` received it, kept in the inputs of the task's start job, which
        the seal holds; None for a task with no start job, which only a test makes."""
        with self.transaction():
            return next((job.data["inputs"]["ticket"] for job in self._vault_jobs_of(task_id, VaultJob.START)), None)

    def sealed_ticket(self, task_id: str) -> SealedTicket:
        """The task's ticket (`ticket`), and the behaviours its seal run's Sealed result gave."""
        with self.transaction():
            sealed = [job.data["result"] for job in self._vault_jobs_of(task_id, VaultJob.SEAL)
                      if (job.data.get("result") or {}).get("state") == "Sealed"]
            behaviours = sealed[-1].get("behaviours") if sealed else []
            return SealedTicket(self.ticket(task_id) or "", behaviours if isinstance(behaviours, list) else [])

    def record_result(self, task_id: str, allowed_from: frozenset[TaskStage], to_stage: TaskStage, result: dict,
                      detail: str) -> bool:
        """As `move_task`, and the task's result becomes `result`, the open result a vault job just read. A result
        that moves the task to Ended ends it with the ending Result."""
        ending = TaskEnding.RESULT if to_stage is TaskStage.ENDED else TaskEnding.NOT_ENDED
        with self.transaction():
            task = self.task(task_id)
            return task is not None and self._set_task(task, allowed_from, to_stage, result, ending, detail)

    def record_judge_run(self, task_id: str, run: JudgeRunState, check: CheckOutcome) -> None:
        """How the task's latest judge run ended, and what became of its check."""
        with self.transaction():
            self._db.execute(
                "UPDATE tasks SET last_judge_run = ?, check_state = ?, check_conclusion = ?, check_not_posted_reason = ? "
                "WHERE id = ?", (run, check.state, check.conclusion, check.reason, task_id))

    def judge_jobs(self, task_id: str) -> list[Job]:
        """The task's judge jobs, oldest first."""
        with self.transaction():
            return [job for job in self.jobs() if job.kind is JobKind.VAULT and job.data["job"] == "judge"
                    and job.data["task"] == task_id]

    def settle_notice_check(self, notice: Job, check: CheckOutcome) -> None:
        """What became of the check a JudgeRunFailed NoticeCheck job posted, as the task's check, when the judge run it
        is for is still the task's latest; a later judge run has its own check."""
        with self.transaction():
            task_id = notice.data["task"]
            if self.judge_jobs(task_id)[-1].id == notice.data["judge_job"]:
                self._db.execute(
                    "UPDATE tasks SET check_state = ?, check_conclusion = ?, check_not_posted_reason = ? WHERE id = ?",
                    (check.state, check.conclusion, check.reason, task_id))

    def _set_task(self, task: Task, allowed_from: frozenset[TaskStage], to_stage: TaskStage, result: dict | None,
                  ending: TaskEnding, detail: str) -> bool:
        if (to_stage is TaskStage.ENDED) != (ending is not TaskEnding.NOT_ENDED):
            raise ValueError(f"task {task.id}: the stage {to_stage} cannot have the ending {ending}")
        if task.stage not in allowed_from:
            return False
        self._db.execute("UPDATE tasks SET stage = ?, result = ?, ending = ?, detail = ?, changed_at = ? WHERE id = ?",
                         (to_stage, json.dumps(result), ending, detail, _now(), task.id))
        log.info("task %s: %s -> %s %s", task.id, task.stage, to_stage, detail)
        return True

    # Jobs

    def add_job(self, kind: JobKind, repo: str, installation_id: int, data: dict) -> int:
        with self.transaction():
            now = _now()
            cur = self._db.execute(
                "INSERT INTO jobs (kind, repo, installation_id, state, detail, data, created_at, changed_at) VALUES (?, ?, ?, ?, '', ?, ?, ?)",
                (kind, repo, installation_id, JobState.QUEUED, json.dumps(data), now, now))
            return cur.lastrowid

    def has_unfinished_job(self, kind: JobKind, repo: str) -> bool:
        return any(j.kind is kind and j.state in UNFINISHED for j in self.jobs(repo=repo))

    def job(self, job_id: int) -> Job:
        with self.transaction():
            return _job(self._db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())

    def jobs(self, repo: str | None = None, state: JobState | None = None) -> list[Job]:
        with self.transaction():
            rows = self._db.execute(
                "SELECT * FROM jobs WHERE (?1 IS NULL OR repo = ?1) AND (?2 IS NULL OR state = ?2) ORDER BY id", (repo, state))
            return [_job(r) for r in rows]

    def transition(self, job_id: int, transition: Transition, detail: str = "") -> Job:
        allowed_from, to_state = TRANSITIONS[transition]
        with self.transaction():
            job = self.job(job_id)
            if job.state not in allowed_from:
                raise IllegalTransition(f"job {job_id}: {transition} is not allowed from {job.state}")
            now = _now()
            self._db.execute("UPDATE jobs SET state = ?, detail = ?, changed_at = ? WHERE id = ?", (to_state, detail, now, job_id))
            self._db.execute("INSERT INTO job_events VALUES (?, ?, ?, ?, ?, ?)", (job_id, now, transition, job.state, to_state, detail))
            log.info("job %s (%s, %s) %s: %s -> %s %s", job_id, job.kind, job.repo, transition, job.state, to_state, detail)
            return self.job(job_id)

    def claim_next(self) -> Job | None:
        """Moves the oldest Queued job to Running and returns it.

        Only one Diagnose job runs at a time: an engine command removes the Docker images it built when it ends,
        which would break another engine command that is using them. Only one Vault job runs at a time (#352).
        A job of a kind this server does not know is never taken.
        """
        with self.transaction():
            running = {j.kind for j in self.jobs(state=JobState.RUNNING)}
            for job in self.jobs(state=JobState.QUEUED):
                if job.kind is JobKind.UNKNOWN or (job.kind in (JobKind.DIAGNOSE, JobKind.VAULT) and job.kind in running):
                    continue
                return self.transition(job.id, Transition.START)
            return None

    def update_data(self, job_id: int, **values) -> Job:
        with self.transaction():
            data = {**self.job(job_id).data, **values}
            self._db.execute("UPDATE jobs SET data = ? WHERE id = ?", (json.dumps(data), job_id))
            return self.job(job_id)

    def events(self, job_id: int) -> list[dict]:
        with self.transaction():
            return [dict(r) for r in self._db.execute("SELECT * FROM job_events WHERE job_id = ? ORDER BY rowid", (job_id,))]

    # Steps

    def begin_step(self, job_id: int, name: Step) -> tuple[int, int]:
        """Returns the step's id and its attempt number, which counts earlier runs of the same step of this job."""
        with self.transaction():
            attempt = 1 + self._db.execute("SELECT COUNT(*) FROM job_steps WHERE job_id = ? AND name = ?", (job_id, name)).fetchone()[0]
            cur = self._db.execute(
                "INSERT INTO job_steps (job_id, name, attempt, state, detail, started_at) VALUES (?, ?, ?, ?, '', ?)",
                (job_id, name, attempt, StepState.RUNNING, _now()))
            return cur.lastrowid, attempt

    def end_step(self, step_id: int, state: StepState, detail: str) -> None:
        with self.transaction():
            self._db.execute("UPDATE job_steps SET state = ?, detail = ?, ended_at = ? WHERE id = ? AND state = ?",
                             (state, detail, _now(), step_id, StepState.RUNNING))

    def steps(self, job_id: int) -> list[dict]:
        with self.transaction():
            return [dict(r) for r in self._db.execute("SELECT * FROM job_steps WHERE job_id = ? ORDER BY id", (job_id,))]

    def step_succeeded(self, job_id: int, name: Step) -> bool:
        return any(s["name"] == name and s["state"] == StepState.SUCCEEDED for s in self.steps(job_id))

    def recover_after_restart(self) -> list[int]:
        """A step or job found Running at start belonged to a server process that is gone. Returns the requeued job ids."""
        with self.transaction():
            self._db.execute("UPDATE job_steps SET state = ?, detail = ?, ended_at = ? WHERE state = ?",
                             (StepState.INTERRUPTED, "the server stopped while this step ran", _now(), StepState.RUNNING))
            running = self.jobs(state=JobState.RUNNING)
            for job in running:
                self.transition(job.id, Transition.REQUEUE_INTERRUPTED, "found Running when the server started")
            return [j.id for j in running]
