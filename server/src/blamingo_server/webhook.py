"""What a GitHub delivery means: check who sent it, drop repeats, and turn it into repo changes and queued jobs."""

import hashlib
import hmac
from datetime import UTC, datetime, timedelta

from . import relay, sealedcheck
from .github import SEALED_CHECK_NAME
from .sealedcheck import LinkState, PullRequestLink
from .states import DeliveryOutcome, JobKind, Notice, TaskBinding, TaskEnding, TaskStage, VaultJob
from .store import Change, Job, Store

PULL_REQUEST_ACTIONS = frozenset({"opened", "synchronize", "reopened"})
# An edited description can add or change a `Blamingo-Task:` line; an unlinked edit changes nothing the earlier check shows.
LINKED_ONLY_ACTIONS = frozenset({"edited"})
# "Re-run" on one check sends `check_run`, and "Re-run all checks" sends `check_suite`.
RERUN_EVENTS = frozenset({"check_run", "check_suite"})
# Payloads that hold no field GitHub changes from one event to the next, so the same body comes again for a real
# event: a repo added, removed and added again by the same person (the installation's `updated_at` is not documented to
# move), or "Re-run" on a check run that nothing changed since the last one (GitHub: "the check run itself is not
# updated"). A replayed body of one of these is taken, unless it runs the judge again (`_judge_to_run_again`) and a
# delivery of it was Accepted; one of another event declared as one of these is `Ignored`, since none of their actions
# is an action of another event handled here.
REPEATABLE_BODY_EVENTS = frozenset({"installation_repositories", *RERUN_EVENTS})


def signature_valid(secret: bytes, body: bytes, header: str | None) -> bool:
    expected = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()
    return header is not None and hmac.compare_digest(expected.encode(), header.encode())


def receive(store: Store, mine_days: int, app_id: str, delivery_id: str, event: str, body: bytes,
            payload: dict) -> DeliveryOutcome:
    """Records the delivery, its body's SHA-256 and its effects in one transaction, so a delivery is never half applied.

    The signature covers the body and not the delivery id, so a captured delivery sent again under a new id is
    `ReplayedBody` and records nothing, however long ago its body was recorded: every other payload holds something
    that changes with each event (an installation's id, a pull request's `updated_at`), so a real one never repeats.
    "Redeliver" in GitHub keeps the delivery id and is `Duplicate`, as it always was.
    A Re-run that would judge a head again is a replay only when a delivery of its body was Accepted: a person's press
    that was Ignored, while the task was Judging, sends the same body when pressed again and is taken then.

    Raises KeyError when the payload lacks a documented field; nothing is recorded then.
    """
    body_sha256 = hashlib.sha256(body).hexdigest()
    with store.transaction():
        if store.delivery_seen(delivery_id):
            return DeliveryOutcome.DUPLICATE
        if event not in REPEATABLE_BODY_EVENTS:
            if store.body_seen(body_sha256):
                return DeliveryOutcome.REPLAYED_BODY
        elif store.body_accepted(body_sha256) and _judge_to_run_again(store, app_id, event, payload) is not None:
            return DeliveryOutcome.REPLAYED_BODY
        action = payload.get("action", "")
        outcome = _apply(store, mine_days, app_id, event, action, payload)
        store.record_delivery(delivery_id, event, action, outcome, body_sha256)
        return outcome


def _apply(store: Store, mine_days: int, app_id: str, event: str, action: str, payload: dict) -> DeliveryOutcome:
    if event == "ping":
        return DeliveryOutcome.PONG
    if event == "installation" and action == "created":
        _install(store, mine_days, payload["installation"]["id"], payload["repositories"])
    elif event == "installation" and action == "deleted":
        for repo in store.repos_of_installation(payload["installation"]["id"]):
            store.remove_repo(repo)
    elif event == "installation_repositories" and action == "added":
        _install(store, mine_days, payload["installation"]["id"], payload["repositories_added"])
    elif event == "installation_repositories" and action == "removed":
        for repo in payload["repositories_removed"]:
            store.remove_repo(repo["full_name"])
    elif event == "pull_request" and action == "closed":
        return _end_bound_task(store, payload["repository"]["full_name"], payload["pull_request"]["number"],
                               payload["pull_request"]["merged"])
    elif event == "pull_request" and action in PULL_REQUEST_ACTIONS | LINKED_ONLY_ACTIONS:
        repo, installation_id = payload["repository"]["full_name"], payload["installation"]["id"]
        number, head = payload["pull_request"]["number"], payload["pull_request"]["head"]["sha"]
        link = sealedcheck.pull_request_link(payload["pull_request"].get("body") or "")
        store.install_repo(repo, installation_id)
        if (bound := store.bound_task(repo, number)) is not None:
            store.bind_task(bound.id, number, head)
        if link.state is LinkState.LINKED:
            acted = _judge_linked(store, repo, installation_id, payload["pull_request"]["head"]["repo"], number, head, link)
            return DeliveryOutcome.ACCEPTED if acted else DeliveryOutcome.IGNORED
        if action in LINKED_ONLY_ACTIONS:
            return DeliveryOutcome.IGNORED
        store.add_job(JobKind.CHECK, repo, installation_id, {"number": payload["pull_request"]["number"], "head_sha": head})
    elif event in RERUN_EVENTS and action == "rerequested":
        repo, installation_id, head_sha = payload["repository"]["full_name"], payload["installation"]["id"], payload[event]["head_sha"]
        judge = _judge_to_run_again(store, app_id, event, payload)
        judged_again = judge is not None and _run_judge_again(store, judge)
        if judged_again:
            store.install_repo(repo, installation_id)
        # Re-run on the sealed check runs no review check.
        if event == "check_run" and judge is not None:
            return DeliveryOutcome.ACCEPTED if judged_again else DeliveryOutcome.IGNORED
        # The payload's own `pull_requests` list is empty for a pull request from a fork, so the pull requests are
        # those the earlier Check jobs of this commit were for.
        numbers = sorted({job.data["number"] for job in store.jobs(repo=repo)
                          if job.kind is JobKind.CHECK and job.data["head_sha"] == head_sha})
        if not numbers:
            return DeliveryOutcome.ACCEPTED if judged_again else DeliveryOutcome.IGNORED
        store.install_repo(repo, installation_id)
        for number in numbers:
            store.add_job(JobKind.CHECK, repo, installation_id, {"number": number, "head_sha": head_sha})
    else:
        return DeliveryOutcome.IGNORED
    return DeliveryOutcome.ACCEPTED


def _judge_to_run_again(store: Store, app_id: str, event: str, payload: dict) -> Job | None:
    """The latest judge job of the payload's head in its repo, when the delivery is a Re-run that judges that head
    again: `check_run` `rerequested` of the check named Blamingo, or `check_suite` `rerequested`, of this app, at the
    head of its task's newest judge job. None otherwise, and the delivery keeps the review check's Re-run.

    The head is linked by the server's own judge jobs, never by the payload: a `Blamingo-Task:` line reached a judge
    job only from a pull request whose head is in its own repo. GitHub sends `check_run` `rerequested` only to the app
    that made the check run, and the payload's `app` says which; this app names only the sealed check Blamingo. A
    review check of a server before decision 213 had that name too, and its head has no judge job. A head older than
    the task's newest judge job's is not judged again, so a Re-run on an earlier commit's check never replaces the
    task's verdict of its latest change.
    """
    if event not in RERUN_EVENTS or payload.get("action") != "rerequested":
        return None
    if str((payload[event].get("app") or {}).get("id")) != app_id:
        return None
    if event == "check_run" and payload["check_run"]["name"] != SEALED_CHECK_NAME:
        return None
    repo, head = payload["repository"]["full_name"], payload[event]["head_sha"]
    judges = [job for job in store.jobs(repo=repo) if job.kind is JobKind.VAULT and job.data["job"] == VaultJob.JUDGE
              and job.data["inputs"]["head"] == head]
    if not judges or store.judge_jobs(judges[-1].data["task"])[-1].data["inputs"]["head"] != head:
        return None
    return judges[-1]


def _run_judge_again(store: Store, judge: Job) -> bool:
    """Judges the judge job's head for its task again, with its agent and model, exactly as the connector's
    `.../changes` would: only while the task is Sealed or Judged, and whether or not that head was judged before, so
    the vault counts the attempt and the spend against the task's cap as for any judge run. Says whether it did."""
    inputs = judge.data["inputs"]
    return relay.start_judging(store, store.task(judge.data["task"]), inputs["head"], inputs["agent"], inputs["model"])


def _judge_linked(store: Store, repo: str, installation_id: int, head_repo: dict | None, number: int, head: str,
                  link: PullRequestLink) -> bool:
    """Judges the head of pull request `number` linked to a task of its own repo, now or once the task's running vault
    job ends, or queues the check that says why not; says whether it did any.

    A pull request whose head is in another repo, such as a fork (whose `head.repo` is null once the fork is
    deleted), gets none: anyone can open one and copy a task's line, which would spend the task's attempts and run
    code nobody with access to the repo pushed on the vault's runner, and a check would tell them which task ids
    exist. A task of another repo is not found, so the check does not tell that either.
    A task belongs to one pull request (decision 229): a pull request bound to a task that has not ended is judged
    for no other, and a task bound to another pull request is not judged for this one.
    """
    if head_repo is None or head_repo["full_name"] != repo:
        return False
    own = store.bound_task(repo, number)
    if own is not None and own.id != link.task:
        return relay.queue_notice(store, repo, installation_id, head, Notice.PULL_REQUEST_OF_ANOTHER_TASK, own.id,
                                  named=link.task)
    task = store.task(link.task)
    if task is None or task.repo != repo:
        return relay.queue_notice(store, repo, installation_id, head, Notice.TASK_NOT_FOUND, link.task)
    if task.binding.state is TaskBinding.BOUND and task.binding.number != number:
        return relay.queue_notice(store, repo, installation_id, head, Notice.TASK_OF_ANOTHER_PULL_REQUEST, task.id,
                                  pull_request=task.binding.number)
    if task.stage is TaskStage.ENDED:
        return relay.queue_notice(store, repo, installation_id, head, Notice.TASK_ENDED, task.id)
    return relay.judge_pull_request_head(store, task.id, number, Change(head, link.agent, link.model))


def _end_bound_task(store: Store, repo: str, number: int, merged: bool) -> DeliveryOutcome:
    """Ends the task bound to pull request `number` when it is merged or closed (decision 229); `Ignored` when no task
    that has not ended is bound to it. A head of it that waited is dropped, and a judge run going on ends with no
    effect on the task. Reopening the pull request does not bring the task back."""
    task = store.bound_task(repo, number)
    if task is None:
        return DeliveryOutcome.IGNORED
    ending = TaskEnding.PULL_REQUEST_MERGED if merged else TaskEnding.PULL_REQUEST_CLOSED
    store.end_task(task.id, frozenset(TaskStage) - {TaskStage.ENDED}, ending, f"pull request #{number} {ending}")
    store.take_waiting_head(task.id)
    return DeliveryOutcome.ACCEPTED


def _install(store: Store, mine_days: int, installation_id: int, repositories: list[dict]) -> None:
    until = datetime.now(UTC).date()
    window = {"since": (until - timedelta(days=mine_days)).isoformat(), "until": until.isoformat()}
    for repo in repositories:
        name = repo["full_name"]
        store.install_repo(name, installation_id)
        if not store.has_unfinished_job(JobKind.DIAGNOSE, name):
            store.add_job(JobKind.DIAGNOSE, name, installation_id, window)
