"""Everything the server says to the vault repo: dispatch a workflow, find its run, read its open result.

The vault repo is reached with the vault credential alone, never with the app's key, and nothing under `vault/` is
ever read.
"""

import base64
import binascii
import json
import logging
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timedelta

from .config import Config
from .github import Fetched, GitHubError, api_get_unless_unchanged, api_request
from .states import (
    CAP_REACHED,
    JUDGE_ENDINGS,
    JUDGE_VERDICTS,
    JUDGE_WRAPPER_STATES,
    RunTimeLimit,
    TaskStage,
    VaultJob,
    VaultJobFailure,
    VaultRunState,
)

log = logging.getLogger(__name__)

RESULT_BRANCH = "vault-data"
RUN_STARTED = "RunStarted"
WORKFLOW_BRANCH = "main"
SIGNING_PUBLIC_KEY_PATH = "keys/signing.public.pem"
# A run just dispatched is among the newest, and one vault job runs at a time, so the first page holds it.
RUNS_PER_PAGE = 100
# The `timeout-minutes` of the job of the vault's `judge.yml`; a test holds it to the template's.
JUDGE_RUN_TIME_LIMIT = timedelta(minutes=60)
NEXT_STAGE = {
    VaultJob.START: {"ReadyForAnswers": TaskStage.WAITING_FOR_ANSWERS},
    VaultJob.SEAL: {"Sealed": TaskStage.SEALED},
    VaultJob.JUDGE: {state: TaskStage.JUDGED for state in JUDGE_VERDICTS},
}


class VaultTokenUnusable(Exception):
    """The vault token file is missing, unreadable or empty. The message names the file and never holds its text."""


class VaultRunEndedWithoutResult(Exception):
    """The run of the vault's workflow completed, and its open result file is not on `vault-data`."""


@dataclass(frozen=True)
class VaultRun:
    state: VaultRunState
    # GitHub's `conclusion` of a completed run, such as `success` or `failure`; empty unless COMPLETED.
    conclusion: str
    # GitHub's id of the run; 0 when NOT_FOUND.
    run_id: int


def vault_token(config: Config) -> str:
    """The credential the server reaches the vault repo with: the text of `config.vault_token_file`, stripped.

    It is read here and nowhere else, at each call, so a later change can return the app's installation token for
    the vault repo instead.
    Raises VaultTokenUnusable when the file is missing, unreadable or empty.
    """
    path = config.vault_token_file
    try:
        token = path.read_text().strip()
    except FileNotFoundError:
        raise VaultTokenUnusable(f"the vault token file {path} does not exist") from None
    except (OSError, UnicodeDecodeError) as e:
        raise VaultTokenUnusable(f"the vault token file {path} cannot be read: {type(e).__name__}") from None
    if not token:
        raise VaultTokenUnusable(f"the vault token file {path} is empty")
    return token


def run_name(job: VaultJob, task: str, request: str) -> str:
    """The run-name the vault's workflow gives its run: `<job> <task> <request>`."""
    return f"{job} {task} {request}"


def result_path(job: VaultJob, task: str, request: str) -> str:
    """Where the run writes its open result on `vault-data`: `open/<task>/<job>-<request>.json`."""
    return f"open/{task}/{job}-{request}.json"


def stage_after(job: VaultJob, result: dict) -> TaskStage:
    """The task's stage once a job's open result is read, from its `state` alone.

    `start` ReadyForAnswers is WaitingForAnswers and `seal` Sealed is Sealed; every other state of theirs, a wrapper's
    state such as RepoNotAllowed or CapReached, and a state this server does not know, is Ended. `judge`'s
    JUDGE_VERDICTS are Judged and its JUDGE_ENDINGS Ended. A judge's other states never move the task by this: its
    CapReached is the worker's to handle, and any other is a failed run (`judge_run_failure`).
    """
    state = result.get("state")
    return NEXT_STAGE[job].get(state, TaskStage.ENDED) if isinstance(state, str) else TaskStage.ENDED


def judge_run_failure(result: dict) -> VaultJobFailure | None:
    """Why a judge's open result judged nothing, so that its run is a failed run, or None when the result stands.

    It stands for a state in JUDGE_VERDICTS or JUDGE_ENDINGS, and for CapReached. Any other state in
    JUDGE_WRAPPER_STATES is WRAPPER_STATE, and every other state, or one that is missing or not a text, UNKNOWN_STATE.
    """
    state = result.get("state")
    if not isinstance(state, str):
        return VaultJobFailure.UNKNOWN_STATE
    if state in JUDGE_VERDICTS or state in JUDGE_ENDINGS or state == CAP_REACHED:
        return None
    if state in JUDGE_WRAPPER_STATES:
        return VaultJobFailure.WRAPPER_STATE
    return VaultJobFailure.UNKNOWN_STATE


class VaultClient:
    """The vault repo's API calls, made with `vault_token(config)` against `config.github_api`."""

    def __init__(self, config: Config):
        self._config = config
        self._repo_path = f"/repos/{config.vault_repo}"
        # Each list of runs as last read, by its path: asked again with its ETag, an unchanged list costs no rate limit.
        self._runs_lists: dict[str, Fetched] = {}

    def _call(self, method: str, path: str, body: dict | None = None, resend: bool | None = None):
        return api_request(self._config.github_api, method, self._repo_path + path, vault_token(self._config), body, resend)

    def dispatch(self, job: VaultJob, inputs: dict[str, str]) -> None:
        """Dispatches `<job>.yml` on `main` with these inputs, exactly the ones the workflow declares (#352, section
        1), since GitHub refuses any other. GitHub answers with no run id, and the run shows in the list of runs only
        some time later, so the caller finds the run with `find_run`, keeps looking while it is NotFound after a
        dispatch, and looks before it ever dispatches the same request again."""
        # Sent once: a second copy would be a second run of the same request.
        self._call("POST", f"/actions/workflows/{job}.yml/dispatches", {"ref": WORKFLOW_BRANCH, "inputs": inputs}, resend=False)

    def find_run(self, job: VaultJob, task: str, request: str) -> VaultRun:
        """The run of `<job>.yml` whose run-name is `run_name(job, task, request)`, by GitHub's list of the workflow's
        runs; NotFound when no run has it yet."""
        query = urllib.parse.urlencode({"event": "workflow_dispatch", "branch": WORKFLOW_BRANCH, "per_page": RUNS_PER_PAGE})
        path = f"{self._repo_path}/actions/workflows/{job}.yml/runs?{query}"
        fetched = api_get_unless_unchanged(self._config.github_api, path, vault_token(self._config), self._runs_lists.get(path))
        self._runs_lists[path] = fetched
        listed = fetched.answer
        name = run_name(job, task, request)
        run = next((r for r in listed["workflow_runs"] if r.get("display_title") == name), None)
        if run is None:
            return VaultRun(VaultRunState.NOT_FOUND, "", 0)
        if run["status"] != "completed":
            return VaultRun(VaultRunState.RUNNING, "", run["id"])
        return VaultRun(VaultRunState.COMPLETED, run.get("conclusion") or "", run["id"])

    def run_time_limit(self, run: VaultRun) -> RunTimeLimit:
        """Whether a completed judge run was stopped at its time limit.

        A run GitHub gives `timed_out` did. A `cancelled` one did when a job of it is `timed_out`, or ran for at least
        JUDGE_RUN_TIME_LIMIT by GitHub's list of the run's jobs: GitHub gives a run whose job hit `timeout-minutes`
        `cancelled`, as it does one a person cancelled sooner. Any other run did not. NOT_KNOWN when that list cannot
        be read or gives no job's times.
        """
        if run.conclusion == "timed_out":
            return RunTimeLimit.HIT
        if run.conclusion != "cancelled":
            return RunTimeLimit.NOT_HIT
        try:
            jobs = self._call("GET", f"/actions/runs/{run.run_id}/jobs?per_page={RUNS_PER_PAGE}")["jobs"]
            if any(job.get("conclusion") == "timed_out" for job in jobs):
                return RunTimeLimit.HIT
            ran = [datetime.fromisoformat(job["completed_at"]) - datetime.fromisoformat(job["started_at"])
                   for job in jobs if job.get("started_at") and job.get("completed_at")]
        except (GitHubError, AttributeError, KeyError, TypeError, ValueError) as e:
            log.warning("the jobs of the vault's run %s could not be read: %s", run.run_id, e)
            return RunTimeLimit.NOT_KNOWN
        if not ran:
            return RunTimeLimit.NOT_KNOWN
        return RunTimeLimit.HIT if max(ran) >= JUDGE_RUN_TIME_LIMIT else RunTimeLimit.NOT_HIT

    def read_result(self, job: VaultJob, task: str, request: str) -> dict:
        """The open result `result_path(job, task, request)` on `vault-data`, through the contents API, as the job
        wrote it, every key kept.

        Raises VaultRunEndedWithoutResult when the file is not there, or holds only the placeholder `RunStarted` that
        the run writes before the auditor runs and the auditor replaces (#352, section 1): a run that stopped early.
        """
        path = result_path(job, task, request)
        try:
            text = self._file(path, RESULT_BRANCH)
        except GitHubError as e:
            if e.status == 404:
                raise VaultRunEndedWithoutResult(f"{path} is not on {RESULT_BRANCH}") from None
            raise
        read = json.loads(text)
        if isinstance(read, dict) and read.get("state") == RUN_STARTED:
            raise VaultRunEndedWithoutResult(f"{path} holds only the placeholder {RUN_STARTED}: the run stopped before the auditor wrote its result")
        return read

    def signing_public_key(self) -> str:
        """The PEM text of `keys/signing.public.pem` on the vault repo's `main`, read at each call."""
        return self._file(SIGNING_PUBLIC_KEY_PATH, WORKFLOW_BRANCH)

    def _file(self, path: str, branch: str) -> str:
        entry = self._call("GET", f"/contents/{urllib.parse.quote(path)}?ref={branch}")
        # The contents API gives a file's text in base64 up to 1 MB; past that `encoding` is `none`.
        if not isinstance(entry, dict) or entry.get("type") != "file" or entry.get("encoding") != "base64":
            raise GitHubError("GET", path, 200, f"{path} on {branch} is not a file the contents API gives in base64")
        try:
            return base64.b64decode(entry["content"]).decode()
        except (binascii.Error, UnicodeDecodeError) as e:
            raise GitHubError("GET", path, 200, f"{path} on {branch} is not base64 of UTF-8 text: {e}") from None
