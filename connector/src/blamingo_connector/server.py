"""The stdio MCP server for Claude Code with the tools `start_task`, `wait` and `check_change` (issue #352, section 3)."""

import dataclasses
import hashlib
import json
import os
import urllib.parse
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio
from anyio import to_thread
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.request_state import RequestStateSecurity
from mcp.shared.exceptions import MCPError
from mcp_types import ElicitRequest, ElicitRequestFormParams, ElicitResult, InputRequiredResult
from mcp_types.version import is_version_at_least
from pydantic import BaseModel, ConfigDict, Field

from blamingo_connector import form, gitremote, relay, view
from blamingo_connector.relay import JudgeRunState, TaskEnding, TaskStage, VerdictCause

TOKEN_FILE = Path.home() / ".config" / "blamingo-connector" / "token"

SETTLED = (TaskStage.Sealed, TaskStage.Judged, TaskStage.Ended)
"""The stages at which `wait` gives the task back at once: the agent has something to act on."""

RUNNING = (TaskStage.Reading, TaskStage.Sealing, TaskStage.Judging)
"""The stages at which a vault job runs; the result the server holds is an earlier job's, so `wait` gives nothing of it."""

MOVED_ON_STATES = ("ReadyForAnswers", "Sealed")
"""The `state` of a start or seal result that moved the task on, to `WaitingForAnswers` or `Sealed`.

At `Ended` such a result is not the ending's own: a run that ends the task without writing a result leaves the server holding the last one.
"""


JUDGE_RUN_FAILED = "JudgeRunFailed"
"""The `state` `wait` gives when the judgement the server holds is not for the agent's change (`judge_run_failed`)."""

ENDING_DETAIL = {
    TaskEnding.Result: (
        "The task ended on the state of the last result Blamingo read for it, so no change of it can be judged: "
        "do not call check_change again, and tell the person."
    ),
    TaskEnding.VaultRunEndedWithoutResult: (
        "The task ended because a Blamingo vault run for it ended without writing a result, so no change of it can be judged: "
        "do not call check_change again, and tell the person, who may start the task again."
    ),
    TaskEnding.VaultJobFailed: (
        "The task ended because the Blamingo server could not run a vault job for it, so no change of it can be judged: "
        "do not call check_change again, and tell the person, who may start the task again."
    ),
    TaskEnding.TicketNotConfirmed: (
        "The task ended and nothing was sealed, because the person did not confirm that the ticket Blamingo received is the ticket they gave: "
        "do not call check_change again, and tell the person. Then call start_task again with the ticket exactly as the person wrote it, "
        "asking the person for it if you do not have it whole."
    ),
    TaskEnding.PullRequestMerged: (
        "The task ended because the pull request it belongs to was merged, so its change is on the base branch and no further change of it can be judged: "
        "do not call check_change again, and tell the person. For more work, call start_task with the new ticket, "
        "and put the new task's id in the Blamingo-Task line of a new pull request."
    ),
    TaskEnding.PullRequestClosed: (
        "The task ended because the pull request it belongs to was closed without a merge, and reopening it does not bring the task back, "
        "so no change of it can be judged: do not call check_change again, and tell the person. To go on with this work, "
        "call start_task again with the ticket exactly as the person wrote it, and put the new task's id in the Blamingo-Task line of the pull request."
    ),
}
"""The `detail` `wait` gives at `Ended`, by the task's ending; the connector's own words, never the server's.

A pull request merged or closed ends the task bound to it, and reopening it does not revive the task (decision 229).
"""

PERSISTENT_JUDGE_RUNS = frozenset({JudgeRunState.CapReached, JudgeRunState.UnknownState})
"""Judge runs that judged nothing for a cause another run would meet again, so the agent must not retry.

`WrapperState` is not one: the server's `GET` names no wrapper state, the commonest, `ImageNotBuilt`, is usually a passing fault, and a retry after any of them costs one Actions run, no attempt and nothing of the spend cap (issue #455).
"""

JUDGE_RUN_CAUSE = {
    JudgeRunState.CapReached: "the task's spend cap is used up",
    JudgeRunState.WrapperState: "the vault stopped it before the sealed tests ran, for example because its image was not built",
    JudgeRunState.UnknownState: "its result has a state this Blamingo server does not know",
    JudgeRunState.VaultRunEndedWithoutResult: "the vault's run ended without writing a result",
    JudgeRunState.VaultJobFailed: "the Blamingo server could not run it on the vault",
}

JUDGE_RUN_DETAIL = {
    state: f"Blamingo's last judge run judged nothing, because {cause}, so any verdict given here is from an earlier run: "
    + (
        "do not call check_change again, since another run would meet the same cause, and tell the person, who needs to act."
        if state in PERSISTENT_JUDGE_RUNS
        else "call check_change once more, and if its run judges nothing again, stop and tell the person."
    )
    for state, cause in JUDGE_RUN_CAUSE.items()
}
"""The `detail` `wait` gives at `Sealed` or `Judged` after a judge run that judged nothing; the connector's own words, never the server's."""

ASK_BEFORE_JUDGING_AGAIN = (
    "tell the person, and call check_change again only if the person asks, since a judge run can use one of the task's attempts."
)
"""A run that ended for a setup fault the change cannot cause gives its attempt back, and every other one spends it (issue #670), so the agent cannot know beforehand whether a new run is free."""

SETUP_CAUSE_DETAIL = {
    cause: f"Blamingo could not judge your change, because {why}. "
    "Blamingo counts this as a fault of its own setup, not of your code: do not change your code for it; "
    + ASK_BEFORE_JUDGING_AGAIN
    for cause, why in {
        VerdictCause.SubjectDidNotStart: "the process that runs your code in its judge did not start, for example because of the judge's image",
        VerdictCause.WorkspaceUnusable: "your change's workspace could not be copied to be tested",
        VerdictCause.TestFilePathRefused: "the judge's test runner refused the path of a sealed test file",
        VerdictCause.RunnerFault: "the judge's test runner failed",
        VerdictCause.CallbacksBeyondLimit: (
            "your code called the sealed tests' functions from more of its own threads at once than the judge serves, "
            "or such a call still ran after its test ended; a correct worker pool can do this, so it is the judge's limit"
        ),
    }.items()
} | {
    # The server posts it as the setup's, but a change can cause it too, and the judge cannot tell them apart (decision 213).
    VerdictCause.WireBroken: (
        "Blamingo could not judge your change, because the process that runs your code stopped answering the judge while the sealed tests were collected. "
        "A killed container does this, and Blamingo counts it as a fault of its own setup; but code that ends its process "
        "while it is imported, for example with os._exit or by closing file descriptors it did not open, does it too. "
        "If your change does that, fix it, push it, and call check_change again. Otherwise do not change your code for it; "
        + ASK_BEFORE_JUDGING_AGAIN
    ),
}

CHANGE_CAUSE_DETAIL = {
    VerdictCause.CollectionFailedOnChange: (
        "The sealed tests could not be collected on your change: it has a syntax error, a missing name or import, "
        "or it imports a package the base branch does not install. This is your change's doing, not Blamingo's: "
        "make your code import cleanly, push it, and call check_change again. "
        "A package your change adds must land on the base branch first, so if that is the cause, tell the person instead."
    ),
    VerdictCause.CollectionTimeLimit: (
        "Your code did not answer within the time limit while the sealed tests were collected, for example an import that is slow or never finishes. "
        "This is your change's doing, not Blamingo's: make your code import quickly, push it, and call check_change again."
    ),
    VerdictCause.TestSkippedOnChange: (
        "A sealed test was skipped on your change and none failed, so the change cannot pass; skipped_behaviours names the behaviours not tested. "
        "This is your change's doing, not Blamingo's, since the same tests ran unskipped on the base: "
        "find what in your change makes those tests skip, fix it, push it, and call check_change again."
    ),
    VerdictCause.TestsTimeLimit: (
        "The sealed tests did not finish within their time limit on your change, for example because your code loops forever "
        "or waits for something that never comes. This is your change's doing, not Blamingo's: fix it, push it, and call check_change again."
    ),
}

CAUSE_DETAIL = SETUP_CAUSE_DETAIL | CHANGE_CAUSE_DETAIL
"""The `detail` `wait` gives with a judgement whose sealed tests reached no verdict, by the result's `cause`; the connector's own words, never the server's.

The groups are the server's check's (`sealedcheck.SETUP_CAUSES`, posted as could-not-judge, and `CHANGE_CAUSES`, posted as a failure; decision 213), so the agent and the pull request say the same.
"""


class AskState(Enum):
    """Where one `wait` call stands with the person's form.

    `NotAsked`: not asked yet. `FormTextGiven`: the call gives the agent the ticket and the questions whole, to write in
    the chat before the form, and ends; the next call shows the form. `Asked`: the form was shown and the person's reply
    posted, the answers of a confirmed ticket or that it was not confirmed.
    """

    NotAsked = "NotAsked"
    FormTextGiven = "FormTextGiven"
    Asked = "Asked"


class FormChannel(Enum):
    """How the question form reaches the person, set by the protocol version the client speaks.

    `Request`: up to 2025-11-25, a standalone `elicitation/create` request from the connector during the `wait` call.
    `InputRequired`: from 2026-07-28, which forbids requests from the server, `wait` returns an `InputRequiredResult` holding the form, and the client calls `wait` again with the person's reply.
    """

    Request = "Request"
    InputRequired = "InputRequired"


INPUT_REQUIRED_VERSION = "2026-07-28"
"""The first protocol version whose server may send no request of its own, so a form rides an `InputRequiredResult`."""

FORM_KEY = "questions"
"""The key of the form in an `InputRequiredResult`'s `input_requests` and in the client's `input_responses`."""

FORM_STATE_SECONDS = 12 * 3600
"""How long a shown form's `request_state` is taken back; the SDK's default of 600 seconds would lose the answers of a person who takes more than 10 minutes."""

RULE_IN_A_PURE_FUNCTION = (
    "When the ticket states exact rules (numbers, limits, formats, or what counts as absent or invalid), "
    "put the logic of those rules in a small pure function: it reads only its arguments, changes nothing, "
    "and its arguments and result are plain values such as int, bool, str or None, "
    "for example (value: str | None) -> int | None. "
    "Then name it in the shape with its signature, even when only your own code calls it, "
    "because Blamingo can then prove the rules about it. "
    "Change nothing else of your design for this. "
    "When the ticket states no exact rule, add no such function. "
)
"""Blamingo proves a rule only about a function of plain values that the agreed shape names (issue #537); an agent left to itself may keep the rule inline, where nothing can be proved."""

PROPOSE_SHAPE = (
    "With the ticket, give start_task the shape of your change, decided before you write any code: "
    "the outside names and signatures your change will add or change (functions, methods and classes other code can call), "
    "each New or Changed. An empty shape says the change adds or changes no outside name. "
    "Blamingo checks the shape against the base code, and the person will be asked to agree to it; "
    "your change must then have each agreed name with exactly its agreed signature. "
    + RULE_IN_A_PURE_FUNCTION
)

START_TASK_DESCRIPTION = (
    "Bring a task to Blamingo before writing any code for it. "
    "Give the ticket exactly as the person wrote it, whole: the person is shown the ticket Blamingo received and must confirm it before anything is sealed. "
    "Give the branch the work starts from when it is not origin's default branch. "
    + PROPOSE_SHAPE
    + "Gives the task id and its stage; then call wait with the task id."
)

UNKNOWN_MODEL = "unknown"

MAX_MODEL_CHARACTERS = 100
MODEL_ID = r"^[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]*$"
"""A model id as Claude Code names one, for example claude-opus-5-5, claude-opus-5-5[1m] or us.anthropic.claude-opus-5-5: no space, no quote."""

MAX_SHAPE_ENTRIES = 20
MAX_SIGNATURE_CHARACTERS = 300
MAX_NAME_CHARACTERS = 200
DOTTED_NAME = r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$"
"""Python identifiers joined by dots, in ASCII so a JSON schema client and pydantic read it alike; never a path."""


class ShapeEntry(BaseModel):
    """One outside name the change will add or change."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        max_length=MAX_NAME_CHARACTERS,
        pattern=DOTTED_NAME,
        description="The module and qualified name, as <module>.<qualified name>, for example bank.Account.transfer: identifiers joined by dots.",
    )
    kind: Literal["function", "method", "class"] = Field(description="What the name is: function, method or class.")
    signature: str = Field(
        max_length=MAX_SIGNATURE_CHARACTERS,
        description="The def line's parameters and return annotation, as Python source, for example (a: int, b: int = 0) -> int.",
    )
    change: Literal["New", "Changed"] = Field(
        description="New for a name the base code does not have; Changed for a name the base code has, whose signature changes."
    )


INSTRUCTIONS = (
    "Blamingo writes sealed tests of behaviour for a task before the work starts, and judges the change against them. "
    "When you are given a task, call start_task with the ticket before you write any code for it. "
    + PROPOSE_SHAPE
    + "Then call wait with the task id, again each time it returns a stage that is still moving, "
    "and do not start the work until the stage is Sealed. "
    "While the stage is WaitingForAnswers, the person confirms the ticket and answers Blamingo's questions in a form; never answer it yourself. "
    "When wait gives form_text, write it to the person in your reply, whole and unchanged, then call wait again to show the form. "
    "Build the change to have every behaviour wait gives you. "
    "Put the line 'Blamingo-Task: <task>' in the description of your pull request. "
    "To have a change judged, push it to a branch on origin and call check_change with the task id and the id of the model you are, "
    "then wait until the stage is Judged. "
    "If wait gives the state JudgeRunFailed, the verdict Blamingo holds is not for your change. "
    "Whenever wait gives a detail, it says why the task ended, why a judge run judged nothing, "
    "or why the sealed tests could not reach a verdict on your change and whether that is your change's doing or Blamingo's, "
    "and whether to call check_change again; do as it says."
)


@dataclass(frozen=True)
class Settings:
    """What the connector runs with.

    `server` is the Blamingo server's base URL, with no trailing slash.
    `token_file` holds the Blamingo token; it is read at each request and its text never reaches a tool result.
    `repo_dir` is the developer's git clone, the folder Claude Code starts the connector in.
    `agent` names the coding agent in each change sent to be judged, and `model` its model; with no `model`, the model the agent gives `check_change` is named, else `UNKNOWN_MODEL`.
    `wait_seconds` is how long one `wait` call polls, and `poll_seconds` the pause between two polls.
    """

    server: str
    token_file: Path
    repo_dir: Path
    agent: str
    model: str | None
    wait_seconds: float
    poll_seconds: float

    @classmethod
    def from_environment(cls) -> "Settings":
        """Gives the settings of a connector started by Claude Code.

        `server` is `BLAMINGO_SERVER`, the token file is `BLAMINGO_TOKEN_FILE` or else `TOKEN_FILE`, `repo_dir` the working folder, `agent` is `BLAMINGO_AGENT` or else `claude-code`, `model` is `BLAMINGO_MODEL` or else None, `wait_seconds` 40 and `poll_seconds` 2.
        Claude Code tells an MCP server no model: its client info names only itself and its version (issue #605).
        Raises SystemExit with a message naming `BLAMINGO_SERVER` when it is not an http or https URL with a host,
        and one naming `BLAMINGO_TOKEN_FILE` when it is set to a relative path or a path inside a git working tree.
        """
        server = os.environ.get("BLAMINGO_SERVER", "").strip().rstrip("/")
        parts = urllib.parse.urlsplit(server)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise SystemExit("blamingo-connector: set BLAMINGO_SERVER to the Blamingo server's http or https base URL.")
        return cls(
            server=server,
            token_file=_token_file_setting(os.environ.get("BLAMINGO_TOKEN_FILE")),
            repo_dir=Path.cwd(),
            agent=os.environ.get("BLAMINGO_AGENT") or "claude-code",
            model=os.environ.get("BLAMINGO_MODEL") or None,
            wait_seconds=40,
            poll_seconds=2,
        )


def _token_file_setting(value: str | None) -> Path:
    if not value:
        return TOKEN_FILE
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise SystemExit("blamingo-connector: set BLAMINGO_TOKEN_FILE to an absolute path.")
    # Any git repo, as the server does for its vault token: a token in a working tree is one `git add` away from being pushed.
    if any((folder / ".git").exists() for folder in path.resolve().parents):
        raise SystemExit("blamingo-connector: BLAMINGO_TOKEN_FILE is inside a git working tree; keep the token outside it.")
    return path


def build_server(settings: Settings) -> MCPServer:
    """Gives the MCP server named `blamingo` with the instructions `INSTRUCTIONS` and exactly three tools.

    `start_task(ticket, base_branch=None, shape=None)` finds the repo from `origin` and the base with `git ls-remote` (`gitremote.origin_repo`, `gitremote.base_commit`), posts the task with the proposed shape (a list of `ShapeEntry`, at most `MAX_SHAPE_ENTRIES`), and gives `{"task", "stage"}`.
    A shape outside its schema is refused by the SDK's check of the input, and nothing is posted.

    `wait(task)` polls the task for up to `wait_seconds`.
    At `WaitingForAnswers`, the first call for a task's form gives `{"task", "stage", "form_detail", "form_text"}`: the fixed instruction `WRITE_THE_FORM_TEXT` and the ticket as the server holds it with the questions whole (`form.form_text`), for the agent to write in the chat.
    The next call asks the person with one elicitation form of `form.form_schema` over the client's `FormChannel`, also when there is no question, and polls on.
    It posts `form.person_answers` of a reply that confirms the ticket (`form.ticket_confirmed`), and else that the ticket is not confirmed, on which the server ends the task with the ending `TicketNotConfirmed`.
    Over `FormChannel.InputRequired` the call returns the `InputRequiredResult` that holds the form, and the client's retry of the call brings the reply.
    It gives the stage of the server's last answer, and `view.for_agent` of the task as soon as the stage is `Sealed`, `Judged` or `Ended`, or when the time is up.
    It gives only `{"task", "stage"}` when the result the server holds is not the stage's own (`_holds_result_of_stage`): at `Reading`, `Sealing` and `Judging`, and at `Ended` with a start or seal result that moved the task on.
    When this server posted a head for the task and the result is a judgement (any at `Judged`; at `Ended` one with a `verdict` or `certificate`), it gives `judge_run_failed` instead, with nothing of the result, unless the head the result is for (`_head_judged`) is the posted head or the clone's `HEAD` as pushed to origin.
    The second is the head a linked pull request had judged, whose own `check_change` the server refused while the run was on.
    At `Sealed`, a result with no `shape_faults` gets those this process saw in the task's start result, since the seal result replaces it.
    To all of this it adds `why`: at `Ended` the task's ending, at `Sealed` or `Judged` a last judge run that judged nothing unless the verdict shown is for the agent's head, and else at `Judged` the cause of a verdict the sealed tests could not reach, each with a fixed `detail`.
    A client that does not offer elicitation is `Refused` with `ElicitationUnsupported`, one that does not take the form with `FormNotShown`, and no answer is posted.

    `check_change(task, model=None)` takes the clone's `HEAD` with `gitremote.pushed_head`, which refuses `NotPushed`, posts the change with `settings.agent` and `settings.model`, else the `model` the agent gives (`MODEL_ID`), else `UNKNOWN_MODEL`, and gives `{"task", "stage"}`.
    Once the server has taken the change, the head is the task's posted head, kept in this process's memory only.

    Every refusal reaches the agent as a tool error whose text names the `Refusal` (`Refused`).
    No tool takes an argument other than these, so the agent can give neither an answer nor a head.
    """
    mcp = MCPServer(
        name="blamingo",
        instructions=INSTRUCTIONS,
        request_state_security=RequestStateSecurity.ephemeral(ttl=FORM_STATE_SECONDS),
    )
    posted_heads: dict[str, str] = {}
    start_faults: dict[str, Any] = {}
    forms_given: set[str] = set()

    @mcp.tool(description=START_TASK_DESCRIPTION)
    async def start_task(
        ticket: str,
        base_branch: str | None = None,
        shape: Annotated[
            Annotated[list[ShapeEntry], Field(max_length=MAX_SHAPE_ENTRIES)] | None,
            Field(
                description="The outside names and signatures the change will add or change, with the pure function of each exact rule "
                "the ticket states, at most 20; an empty list for none."
            ),
        ] = None,
    ) -> dict[str, Any]:
        repo = await to_thread.run_sync(gitremote.origin_repo, settings.repo_dir)
        base = await to_thread.run_sync(gitremote.base_commit, settings.repo_dir, base_branch)
        proposal = None if shape is None else [entry.model_dump() for entry in shape]
        status = await to_thread.run_sync(relay.post_task, settings.server, settings.token_file, ticket, repo, base, proposal)
        return {"task": status.task, "stage": status.stage.value}

    @mcp.tool()
    async def wait(task: str, ctx: Context) -> dict[str, Any] | InputRequiredResult:
        """Wait on a task for up to 40 seconds and give its stage and what it holds.

        The person confirms the ticket and answers Blamingo's questions in a form in the editor; never answer it yourself.
        Before the form, wait gives form_text: write it to the person whole and unchanged, then call wait again.
        Call wait again while the stage is Reading, WaitingForAnswers, Sealing or Judging.
        At Sealed it gives the behaviours the change must have; at Judged the verdict and feedback,
        or the state JudgeRunFailed when the verdict Blamingo holds is not for your change.
        A detail says why the task ended, why a judge run judged nothing, or, with a cause, why the sealed tests
        could not reach a verdict on your change and whether that is your change's doing or Blamingo's,
        and whether to call check_change again.
        """
        waited = await _wait(settings, task, ctx, start_faults, forms_given)
        if isinstance(waited, InputRequiredResult):
            return waited
        status, asked = waited
        if asked is AskState.FormTextGiven:
            text = form.form_text(
                status.task, _ticket_of(status), form.questions_of(status.result), form.not_asked_of(status.result),
            )
            return {"task": status.task, "stage": status.stage.value, "form_detail": WRITE_THE_FORM_TEXT, "form_text": text}
        answer, verdict = await shown(status)
        return {**answer, **why(status, verdict)}

    async def shown(status: relay.TaskStatus) -> tuple[dict[str, Any], ShownVerdict]:
        if not _holds_result_of_stage(status):
            return {"task": status.task, "stage": status.stage.value}, ShownVerdict.NoVerdict
        if status.stage is TaskStage.Sealed and status.task in start_faults and "shape_faults" not in (status.result or {}):
            status = dataclasses.replace(status, result={**(status.result or {}), "shape_faults": start_faults[status.task]})
        if not _holds_judgement(status):
            return view.for_agent(status, relay.read_token(settings.token_file)), ShownVerdict.NoVerdict
        posted = posted_heads.get(status.task)
        if posted is None:
            return view.for_agent(status, relay.read_token(settings.token_file)), ShownVerdict.NoHeadRemembered
        judged = _head_judged(status.result)
        if judged != posted:
            pushed = await to_thread.run_sync(_pushed_head_or_none, settings.repo_dir)
            if judged is None or judged != pushed:
                return judge_run_failed(status, pushed or posted), ShownVerdict.NotAgentsVerdict
        return view.for_agent(status, relay.read_token(settings.token_file)), ShownVerdict.AgentsVerdict

    @mcp.tool()
    async def check_change(
        task: str,
        model: Annotated[
            str | None,
            Field(
                max_length=MAX_MODEL_CHARACTERS,
                pattern=MODEL_ID,
                description="The id of the model you are, for example claude-opus-5-5; Blamingo names it in the change's certificate.",
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Have the change at the clone's HEAD judged against the task's sealed tests.

        Push HEAD to a branch on origin first. Gives the task's stage; then call wait until it is Judged.
        """
        head = await to_thread.run_sync(gitremote.pushed_head, settings.repo_dir)
        named = settings.model or model or UNKNOWN_MODEL
        stage = await to_thread.run_sync(
            relay.post_change, settings.server, settings.token_file, task, head, settings.agent, named
        )
        posted_heads[task] = head
        return {"task": task, "stage": stage.value}

    return mcp


def judge_run_failed(status: relay.TaskStatus, head: str) -> dict[str, Any]:
    """Gives what `wait` tells the agent when the judgement in `status` is not for `head`, the agent's change.

    After a failed judge run the server puts the task back at `Judged` with the earlier change's result (issue #352, section 2), so no key of that result is given.
    """
    return {
        "task": status.task,
        "stage": status.stage.value,
        "state": JUDGE_RUN_FAILED,
        "detail": f"The verdict Blamingo holds is not for your change {head}; call check_change again to have it judged.",
    }


class ShownVerdict(Enum):
    """Whose verdict `wait` shows the agent, which decides whether a later judge run that judged nothing concerns it."""

    NoVerdict = "NoVerdict"
    NoHeadRemembered = "NoHeadRemembered"
    AgentsVerdict = "AgentsVerdict"
    NotAgentsVerdict = "NotAgentsVerdict"


def why(status: relay.TaskStatus, verdict: ShownVerdict) -> dict[str, str]:
    """Gives the named state and `detail` that say why the task ended, at `Ended`, why its last judge run judged nothing, at `Sealed` or `Judged`, or why the sealed tests reached no verdict on the change shown, at `Judged`; else nothing.

    A judge run's detail is left out when the verdict shown is for the agent's head: a run that judged nothing came after it, for another head, and the agent acts on its own verdict, neither stopping nor spending an attempt to judge the same head again.
    The detail replaces `judge_run_failed`'s, which would tell the agent to call `check_change` again whatever the cause.
    The verdict's `cause` comes only when neither other detail does, since each of them says whether to call `check_change` at all, and only with a verdict `wait` shows.
    An `ending`, `last_judge_run` or `cause` the server did not send, or that this connector does not know, gives nothing.
    """
    if status.stage is TaskStage.Ended and status.ending in ENDING_DETAIL:
        return {"ending": status.ending.value, "detail": ENDING_DETAIL[status.ending]}
    if (
        status.stage in (TaskStage.Sealed, TaskStage.Judged)
        and status.last_judge_run in JUDGE_RUN_DETAIL
        and verdict is not ShownVerdict.AgentsVerdict
    ):
        return {"last_judge_run": status.last_judge_run.value, "detail": JUDGE_RUN_DETAIL[status.last_judge_run]}
    cause = _cause_of(status.result)
    if (
        status.stage is TaskStage.Judged
        and verdict in (ShownVerdict.AgentsVerdict, ShownVerdict.NoHeadRemembered)
        and cause in CAUSE_DETAIL
    ):
        return {"cause": cause.value, "detail": CAUSE_DETAIL[cause]}
    return {}


def _cause_of(result: dict[str, Any] | None) -> VerdictCause | None:
    """The result's `cause` when it is a name of `VerdictCause`, else None, so no other text of it reaches the agent."""
    cause = (result or {}).get("cause")
    return VerdictCause[cause] if isinstance(cause, str) and cause in VerdictCause.__members__ else None


def _holds_result_of_stage(status: relay.TaskStatus) -> bool:
    """Whether the result the server holds was written for the task's stage, so `wait` may give the agent keys of it.

    The server's `GET` gives its last open result at every stage, so at `Sealing` it is still the start result, whose `state` `ReadyForAnswers` would tell the agent the task still waits for answers.
    """
    if status.stage in RUNNING:
        return False
    return not (status.stage is TaskStage.Ended and (status.result or {}).get("state") in MOVED_ON_STATES)


def _holds_judgement(status: relay.TaskStatus) -> bool:
    result = status.result or {}
    return status.stage is TaskStage.Judged or (
        status.stage is TaskStage.Ended and ("verdict" in result or "certificate" in result)
    )


def _head_judged(result: dict[str, Any] | None) -> str | None:
    """The head a judge result is for: its own `head_commit`, else its certificate's, else None."""
    result = result or {}
    certificate = result.get("certificate")
    for head in (result.get("head_commit"), certificate.get("head_commit") if isinstance(certificate, dict) else None):
        if isinstance(head, str):
            return head
    return None


def _pushed_head_or_none(repo_dir: Path) -> str | None:
    try:
        return gitremote.pushed_head(repo_dir)
    except relay.Refused:
        return None


async def _wait(
    settings: Settings, task: str, ctx: Context, start_faults: dict[str, Any], forms_given: set[str]
) -> tuple[relay.TaskStatus, AskState] | InputRequiredResult:
    """Polls the task until its stage is one the agent acts on, or `settings.wait_seconds` have passed, and gives the last status with where the call stands with the form.

    The person is asked at most once per call, so a server that is slow to leave `WaitingForAnswers` after the answers never shows the form twice.
    A call that gives the agent the form's text to write in the chat (`AskState.FormTextGiven`) ends there, before the form.
    Over `FormChannel.InputRequired` asking ends the call with the `InputRequiredResult` of `_ask_the_person`; the client's retry of the call brings the reply.
    The `shape_faults` of a result at `WaitingForAnswers` or `Sealing`, the start result, are kept in `start_faults` under the task.
    """
    deadline = anyio.current_time() + settings.wait_seconds
    asked = AskState.NotAsked
    while True:
        status = await to_thread.run_sync(relay.get_task, settings.server, settings.token_file, task)
        if status.stage in (TaskStage.WaitingForAnswers, TaskStage.Sealing) and "shape_faults" in (status.result or {}):
            start_faults[task] = status.result["shape_faults"]
        if status.stage in SETTLED:
            return status, asked
        if status.stage is TaskStage.WaitingForAnswers and asked is AskState.NotAsked:
            asked = await _ask_the_person(settings, status, ctx, forms_given)
            if isinstance(asked, InputRequiredResult):
                return asked
            if asked is AskState.FormTextGiven:
                return status, asked
            continue
        if anyio.current_time() >= deadline:
            return status, asked
        await anyio.sleep(settings.poll_seconds)


FORM_NOT_SHOWN = "The editor did not show the person Blamingo's form, so nothing was confirmed or answered, and nothing was posted."

WRITE_THE_FORM_TEXT = (
    "Before Blamingo seals anything, the person confirms the ticket Blamingo received and answers its questions, "
    "in a form that shows each question and choice only as a short label. "
    "So before the form, write form_text to the person in your reply, whole and exactly as it is: "
    "the ticket, then every question and choice in full with its number and letter; do not shorten, reword or answer any of it. "
    "Then call wait again, which shows the person the form."
)
"""The `form_detail` `wait` gives with `form_text`, the ticket and the questions whole, in the call before their form (issue #610, decision 230).

Claude Code's fullscreen view shows a form field's description on one line, so neither the ticket nor a long choice nor the shape's names can be read whole in the form itself.
"""

FORM_TEXT_HOLDS_TOKEN = "The server's ticket or questions hold the Blamingo token, so they are given neither to the agent nor to the person."

NO_TICKET = "The task waits for the person, but the server gave no ticket to show them, so nothing can be confirmed."


async def _ask_the_person(
    settings: Settings, status: relay.TaskStatus, ctx: Context, forms_given: set[str]
) -> Literal[AskState.FormTextGiven, AskState.Asked] | InputRequiredResult:
    """Asks the person in one form over `_form_channel(ctx)` whether the ticket the server holds is theirs, and the task's questions, if any, and posts their reply.

    First, once per task and form, it gives `AskState.FormTextGiven` and keeps the form's `_form_state` in `forms_given`, so the call gives the agent the ticket and the questions whole to write in the chat; the next call shows the form.
    A form text that holds the token is `Refused` with `ServerFailed` there, as the agent may never see the token; so is a status with no ticket.
    Then it gives `AskState.Asked` once the reply is posted, or, over `FormChannel.InputRequired` when this call does not carry the person's reply to this very form, the `InputRequiredResult` that shows it.
    A reply that confirms the ticket posts the answers; any other reply, "No", a declined or a cancelled form, posts that the ticket is not confirmed.
    A client that offers no form elicitation is `Refused` with `ElicitationUnsupported`; a client that does not take the form is `Refused` with `FormNotShown`, never with the client's own error.
    """
    questions = form.questions_of(status.result)
    ticket = _ticket_of(status)
    capabilities = ctx.request_context.session.client_capabilities
    elicitation = capabilities.elicitation if capabilities is not None else None
    if elicitation is None or (elicitation.form is None and elicitation.url is not None):
        raise relay.Refused(
            relay.Refusal.ElicitationUnsupported,
            "This client cannot show the person a form, so the ticket cannot be confirmed here.",
        )
    schema = form.form_schema(questions)
    text = form.form_text(status.task, ticket, questions, form.not_asked_of(status.result))
    shown_form = _form_state(status.task, schema, text)
    if shown_form not in forms_given:
        if relay.read_token(settings.token_file) in text:
            raise relay.Refused(relay.Refusal.ServerFailed, FORM_TEXT_HOLDS_TOKEN)
        forms_given.add(shown_form)
        return AskState.FormTextGiven
    message = form.form_message(status.task, len(questions))
    if _form_channel(ctx) is FormChannel.InputRequired:
        reply = _reply_to_shown_form(ctx, shown_form)
        if reply is None:
            return InputRequiredResult(
                input_requests={FORM_KEY: ElicitRequest(params=ElicitRequestFormParams(message=message, requested_schema=schema))},
                request_state=shown_form,
            )
    else:
        try:
            reply = await ctx.request_context.session.elicit_form(
                message=message, requested_schema=schema, related_request_id=ctx.request_id
            )
        except MCPError as error:
            raise relay.Refused(relay.Refusal.FormNotShown, FORM_NOT_SHOWN) from error
    content = reply.content or {}
    if form.ticket_confirmed(form.FormAction(reply.action), content):
        answers = form.person_answers(questions, content)
        await to_thread.run_sync(relay.post_answers, settings.server, settings.token_file, status.task, answers)
    else:
        await to_thread.run_sync(relay.post_ticket_not_confirmed, settings.server, settings.token_file, status.task)
    return AskState.Asked


def _ticket_of(status: relay.TaskStatus) -> str:
    """The ticket the server holds for the task, never the agent's own `start_task` argument; `Refused` with `ServerFailed` when the server gave none."""
    if not status.ticket:
        raise relay.Refused(relay.Refusal.ServerFailed, NO_TICKET)
    return status.ticket


def _form_channel(ctx: Context) -> FormChannel:
    version = ctx.protocol_version
    if version is not None and is_version_at_least(version, INPUT_REQUIRED_VERSION):
        return FormChannel.InputRequired
    return FormChannel.Request


def _form_state(task: str, schema: dict[str, Any], text: str) -> str:
    """The `request_state` of a shown form: the task and a digest of the form and of the text written before it, so a reply counts only for the form and the ticket the person saw."""
    digest = hashlib.sha256(json.dumps([schema, text], sort_keys=True).encode()).hexdigest()
    return f"{task}:{digest}"


def _reply_to_shown_form(ctx: Context, shown_form: str) -> ElicitResult | None:
    """The person's reply that this retried call carries for exactly the form whose `_form_state` is `shown_form`, or None when it carries none.

    A reply to an earlier form, or to another task's, is None, so the person is shown the form as it is now.
    A response under `FORM_KEY` that is not an elicitation's reply is `Refused` with `FormNotShown`.
    """
    response = (ctx.input_responses or {}).get(FORM_KEY)
    if response is None or ctx.request_state != shown_form:
        return None
    if not isinstance(response, ElicitResult):
        raise relay.Refused(relay.Refusal.FormNotShown, FORM_NOT_SHOWN)
    return response


def main() -> None:
    """Runs `build_server(Settings.from_environment())` over stdio until Claude Code closes it."""
    build_server(Settings.from_environment()).run("stdio")
