"""The client of the Blamingo server's `/connector` API (issue #352, section 2)."""

import http.client
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError

TASK_ID = re.compile(r"t\d{8}-\d+")
"""The server's task id, `t<yyyymmdd>-<n>`."""

TOKEN = re.compile(r"[\x21-\x7e]+")

REQUEST_SECONDS = 30


class TaskStage(Enum):
    Reading = "Reading"
    WaitingForAnswers = "WaitingForAnswers"
    Sealing = "Sealing"
    Sealed = "Sealed"
    Judging = "Judging"
    Judged = "Judged"
    Ended = "Ended"


class TaskEnding(Enum):
    """Why the server ended a task; `NotEnded` until it ends (issue #352, section 2)."""

    NotEnded = "NotEnded"
    Result = "Result"
    VaultRunEndedWithoutResult = "VaultRunEndedWithoutResult"
    VaultJobFailed = "VaultJobFailed"
    TicketNotConfirmed = "TicketNotConfirmed"
    PullRequestMerged = "PullRequestMerged"
    PullRequestClosed = "PullRequestClosed"


class VerdictCause(Enum):
    """Why a judge's verdict is what it is, the `cause` of its open result: a copy of the auditor's `verdict.VerdictCause` (issue #472, decision 213).

    `Ran` for a run that completed; for a `CouldNotRun` or `TimedOut`, a cause of the change's doing or of the judge's setup; `NotGiven` from an auditor before #472.
    """

    Ran = "Ran"
    CollectionFailedOnChange = "CollectionFailedOnChange"
    CollectionTimeLimit = "CollectionTimeLimit"
    TestSkippedOnChange = "TestSkippedOnChange"
    TestsTimeLimit = "TestsTimeLimit"
    CallbacksBeyondLimit = "CallbacksBeyondLimit"
    SubjectDidNotStart = "SubjectDidNotStart"
    WireBroken = "WireBroken"
    WorkspaceUnusable = "WorkspaceUnusable"
    TestFilePathRefused = "TestFilePathRefused"
    RunnerFault = "RunnerFault"
    NotGiven = "NotGiven"


class Confirmation(Enum):
    """Whether the person confirmed in the form that the ticket the server gave is theirs; the server seals only a confirmed ticket (decision 230)."""

    TicketConfirmed = "TicketConfirmed"
    TicketNotConfirmed = "TicketNotConfirmed"


class JudgeRunState(Enum):
    """How the task's latest judge run ended; `NotRun` until one ran (issue #352, section 2)."""

    NotRun = "NotRun"
    ResultRead = "ResultRead"
    CapReached = "CapReached"
    VaultRunEndedWithoutResult = "VaultRunEndedWithoutResult"
    VaultJobFailed = "VaultJobFailed"
    WrapperState = "WrapperState"
    UnknownState = "UnknownState"


class Refusal(Enum):
    NoOrigin = "NoOrigin"
    BranchNotFound = "BranchNotFound"
    NotPushed = "NotPushed"
    TokenMissing = "TokenMissing"
    TokenRefused = "TokenRefused"
    TokenForAnotherRepo = "TokenForAnotherRepo"
    TaskRefused = "TaskRefused"
    TaskIdRefused = "TaskIdRefused"
    TaskNotFound = "TaskNotFound"
    WrongStage = "WrongStage"
    ServerUnreachable = "ServerUnreachable"
    ServerFailed = "ServerFailed"
    ElicitationUnsupported = "ElicitationUnsupported"
    FormNotShown = "FormNotShown"


class Refused(ToolError):
    """A tool call the connector refuses, by name.

    The agent sees the call as an error whose text is the refusal's name, a colon and one short sentence, after the SDK's own `Error executing tool <tool>: `.
    The sentence is the connector's own words: it never holds the token, nor any text of the server's answer.
    """

    def __init__(self, refusal: Refusal, detail: str) -> None:
        super().__init__(f"{refusal.value}: {detail}")
        self.refusal = refusal
        self.detail = detail


@dataclass(frozen=True)
class TaskStatus:
    """One answer of `GET /connector/tasks/<task>`.

    `ticket` is the task's ticket exactly as the server received it, None when the server sent no text, as a server before decision 230 does not, and always None from `post_task`.
    `result` is the last open result exactly as the vault job wrote it, and None while no job of the task has ended (the stage `Reading`).
    `ending` and `last_judge_run` are None when the server did not send them, as a server before issue #454 does not, or sent a name this connector does not know; always None from `post_task`.
    """

    task: str
    stage: TaskStage
    ticket: str | None
    result: dict[str, Any] | None
    ending: TaskEnding | None
    last_judge_run: JudgeRunState | None


STATUS_REFUSALS = {
    400: (Refusal.TaskIdRefused, "The Blamingo server refused the task id."),
    401: (Refusal.TokenRefused, "The Blamingo server refused the token."),
    403: (Refusal.TokenRefused, "The Blamingo server refused the token."),
    404: (Refusal.TaskNotFound, "The Blamingo server has no such task for this token's repo."),
    409: (Refusal.WrongStage, "The task is not at a stage that takes this request."),
}


def start_refusals(repo: str) -> dict[int, tuple[Refusal, str]]:
    """The refusals of `POST /connector/tasks`, which sends no task id: its `404` means only that the token is for another repo than `repo`, and its `400` a body the server does not take."""
    return {
        **STATUS_REFUSALS,
        400: (
            Refusal.TaskRefused,
            "The Blamingo server refused the task as sent: an empty ticket, a text it cannot read, or a shape not of the form it takes.",
        ),
        404: (
            Refusal.TokenForAnotherRepo,
            f"The Blamingo token is not for this clone's repo {repo}; a token is for one repo, and the server compares "
            "its name with exact letter case. Tell the person to set BLAMINGO_TOKEN_FILE to the token issued for this repo.",
        ),
    }


def read_token(token_file: Path) -> str:
    """Gives the Blamingo token held in `token_file`, without its surrounding white space.

    Raises `Refused` with `TokenMissing` when the file is not there, cannot be read, is empty, or holds anything but one word of visible ASCII characters.
    """
    try:
        token = token_file.read_text().strip()
    except (OSError, UnicodeDecodeError):
        raise Refused(Refusal.TokenMissing, f"No Blamingo token could be read from {token_file}.") from None
    if not token:
        raise Refused(Refusal.TokenMissing, f"The Blamingo token file {token_file} is empty.")
    # A token that is not one header-safe word makes http.client raise an error whose text holds the token.
    if not TOKEN.fullmatch(token):
        raise Refused(Refusal.TokenMissing, f"The Blamingo token file {token_file} must hold the token alone, on one line.")
    return token


def checked_task_id(task: str) -> str:
    """Gives `task` when it is of the form `t<yyyymmdd>-<n>`, so nothing else is ever put into a request's path.

    Raises `Refused` with `TaskIdRefused` otherwise, before any request is sent.
    """
    if not TASK_ID.fullmatch(task):
        raise Refused(Refusal.TaskIdRefused, "A task id has the form t<yyyymmdd>-<n>.")
    return task


def post_task(
    server: str, token_file: Path, ticket: str, repo: str, base: str, shape: list[dict[str, Any]] | None
) -> TaskStatus:
    """Sends `POST /connector/tasks` with `{"ticket", "repo", "base"}` and gives the task and stage of the `202` answer, with no result.

    The body holds the key `shape` too when `shape` is a list, an empty one included; None sends no `shape` (issue #352, section 7).

    Every request carries `Authorization: Bearer <token>`, the token read from `token_file` at the time of the request.
    A status other than the one the contract names is `Refused`: `400` `TaskRefused` here and `TaskIdRefused` on every other route, `401` or `403` `TokenRefused`, `404` `TokenForAnotherRepo` here and `TaskNotFound` on every other route (`start_refusals`, `STATUS_REFUSALS`), `409` `WrongStage`, any other or an answer that is not the contract's JSON `ServerFailed`, and no answer at all `ServerUnreachable`.
    The contract's JSON names a task id of the form `t<yyyymmdd>-<n>` and a stage of `TaskStage`, and a `result` that is an object or null; anything else is `ServerFailed`.
    No text of the server's answer goes into a refusal.
    """
    body: dict[str, Any] = {"ticket": ticket, "repo": repo, "base": base}
    if shape is not None:
        body["shape"] = shape
    answer = _request(server, token_file, "POST", "/connector/tasks", body, 202, start_refusals(repo))
    return TaskStatus(_task_of(answer), _stage_of(answer), None, None, None, None)


def post_answers(server: str, token_file: Path, task: str, answers: dict[str, Any]) -> TaskStage:
    """Sends `POST /connector/tasks/<task>/answers` with `{"confirmation": "TicketConfirmed", "answers": answers}` and gives the stage of the `202` answer.

    The person confirmed the ticket; `answers` is their answers of `auditor/README.md`, "A person's answers", without `answered_by`, which the server sets to the token's person.
    Refuses as `post_task` does.
    """
    path = f"/connector/tasks/{checked_task_id(task)}/answers"
    body = {"confirmation": Confirmation.TicketConfirmed.value, "answers": answers}
    return _stage_of(_request(server, token_file, "POST", path, body, 202))


def post_ticket_not_confirmed(server: str, token_file: Path, task: str) -> TaskStage:
    """Sends `POST /connector/tasks/<task>/answers` with `{"confirmation": "TicketNotConfirmed"}`, on which the server ends the task and seals nothing, and gives the stage of the `202` answer.

    Refuses as `post_task` does.
    """
    path = f"/connector/tasks/{checked_task_id(task)}/answers"
    body = {"confirmation": Confirmation.TicketNotConfirmed.value}
    return _stage_of(_request(server, token_file, "POST", path, body, 202))


def post_change(server: str, token_file: Path, task: str, head: str, agent: str, model: str) -> TaskStage:
    """Sends `POST /connector/tasks/<task>/changes` with `{"head", "agent", "model"}` and gives the stage of the `202` answer.

    Refuses as `post_task` does.
    """
    path = f"/connector/tasks/{checked_task_id(task)}/changes"
    return _stage_of(_request(server, token_file, "POST", path, {"head": head, "agent": agent, "model": model}, 202))


def get_task(server: str, token_file: Path, task: str) -> TaskStatus:
    """Sends `GET /connector/tasks/<task>` and gives its task, stage, ticket, result, ending and last judge run.

    Refuses as `post_task` does, and with `ServerFailed` when the answer names another task.
    A `ticket` that is missing or not a text is None; the form refuses to ask without one.
    An `ending` or `last_judge_run` that is missing, or not a name of its enum, is None, so a server can add a state without breaking a connector already installed.
    """
    answer = _request(server, token_file, "GET", f"/connector/tasks/{checked_task_id(task)}", None, 200)
    if _task_of(answer) != task:
        raise _server_failed()
    result = answer.get("result")
    if result is not None and not isinstance(result, dict):
        raise _server_failed()
    ticket = answer.get("ticket")
    return TaskStatus(
        task,
        _stage_of(answer),
        ticket if isinstance(ticket, str) else None,
        result,
        _known_name(answer.get("ending"), TaskEnding),
        _known_name(answer.get("last_judge_run"), JudgeRunState),
    )


def _known_name[E: Enum](value: Any, names: type[E]) -> E | None:
    return names[value] if isinstance(value, str) and value in names.__members__ else None


def _request(
    server: str,
    token_file: Path,
    method: str,
    path: str,
    body: dict[str, Any] | None,
    expected: int,
    refusals: dict[int, tuple[Refusal, str]] = STATUS_REFUSALS,
) -> dict[str, Any]:
    token = read_token(token_file)
    request = urllib.request.Request(
        server + path,
        data=None if body is None else json.dumps(body).encode(),
        method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with _OPENER.open(request, timeout=REQUEST_SECONDS) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as error:
        status, raw = error.code, b""
        error.close()
    except (urllib.error.URLError, OSError):
        raise Refused(Refusal.ServerUnreachable, "The Blamingo server could not be reached.") from None
    except http.client.HTTPException:
        raise _server_failed() from None
    if status in refusals:
        raise Refused(*refusals[status])
    if status != expected:
        raise _server_failed()
    try:
        answer = json.loads(raw)
    except ValueError:
        raise _server_failed() from None
    if not isinstance(answer, dict):
        raise _server_failed()
    return answer


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


# A redirect is not followed, so the token is never sent anywhere but the configured server; it ends as ServerFailed.
_OPENER = urllib.request.build_opener(_NoRedirect())


def _task_of(answer: dict[str, Any]) -> str:
    task = answer.get("task")
    if not isinstance(task, str) or not TASK_ID.fullmatch(task):
        raise _server_failed()
    return task


def _stage_of(answer: dict[str, Any]) -> TaskStage:
    stage = answer.get("stage")
    if not isinstance(stage, str) or stage not in TaskStage.__members__:
        raise _server_failed()
    return TaskStage[stage]


def _server_failed() -> Refused:
    return Refused(Refusal.ServerFailed, "The Blamingo server gave an answer outside its contract.")
