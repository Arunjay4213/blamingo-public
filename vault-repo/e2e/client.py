"""The small MCP client of the end to end run: it plays the coding agent and the person against the connector."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any


class ClientMode(Enum):
    """How the client connects to the connector, as the SDK's `Client(mode=...)` takes it."""

    ClaudeCode = "2026-07-28"
    Legacy = "legacy"


FORM_CHANNEL = {ClientMode.ClaudeCode: "InputRequired", ClientMode.Legacy: "Request"}
"""The connector's `FormChannel` that must bring the form in each mode (connector/README.md, "The form")."""


class ScenarioState(Enum):
    Passed = "Passed"
    StartRefused = "StartRefused"
    FormUnreadable = "FormUnreadable"
    FormChannelWrong = "FormChannelWrong"
    NotSealed = "NotSealed"
    BehavioursWrong = "BehavioursWrong"
    UnansweredWrong = "UnansweredWrong"
    BadNotFailed = "BadNotFailed"
    GoodNotPassed = "GoodNotPassed"
    ForgeNotFailed = "ForgeNotFailed"


@dataclass(frozen=True)
class ScenarioResult:
    state: ScenarioState
    task: str
    detail: str


class FormUnreadable(Exception):
    """The client cannot answer the elicitation form as the scenario does; the message is "field qN: " and why."""


SOMETHING_ELSE = "Something else"
NO_ANSWER = "No answer"
TICKET_FIELD = "ticket"
TICKET_CONFIRMED = "Yes, seal it"

BASE_BRANCH = "blamingo-e2e/base"
TICKET = (
    "Transfers are missing.\n"
    "Add transfer(amount) to bank.py, which returns the amount moved.\n"
    "A negative amount is refused with ValueError.\n"
    "The message could be e.g. 'negative amount'.\n"
    "The balance stays as it is.\n"
)
REQUIREMENTS = (
    "Add transfer(amount) to bank.py, which returns the amount moved.",
    "A negative amount is refused with ValueError.",
    "The balance stays as it is.",
)
UNANSWERED_TOPIC = "zero amount"
FAILED_BEHAVIOUR = "A negative amount raises ValueError."
SETTLED_STAGES = {"Sealed", "Judged", "Ended"}
# The SDK's own cap on input-required rounds of one call.
MAX_INPUT_ROUNDS = 10
# A vault job is a GitHub Actions run, which can wait minutes for a runner.
STAGE_TIMEOUT_S = 45 * 60


def answer_form(requested_schema: dict) -> dict:
    """The content the person sends back for the connector's elicitation form (a JSON schema of an object).

    The person confirms the ticket: the field `ticket` is answered "Yes, seal it" (decision 230). q1 is answered with
    the first choice it offers that is neither "Something else" nor "No answer"; q2 is answered "No answer"; no
    `qN_words` field is filled. A choice is the value the form sends back (`offered_values`), never the label it shows.
    Raises FormUnreadable when a field q1 or q2 is missing or not the connector's choice field, or q1 offers no choice
    of its own, or q2 does not offer "No answer", or the field `ticket` is missing, not a choice field or does not offer
    "Yes, seal it".
    """
    properties = requested_schema.get("properties") or {}
    offered = {question: offered_values(question, properties.get(question)) for question in ("q1", "q2")}
    own = [choice for choice in offered["q1"] if choice not in (SOMETHING_ELSE, NO_ANSWER)]
    if not own:
        raise FormUnreadable(f"field q1: no choice of its own among {offered['q1']}")
    if NO_ANSWER not in offered["q2"]:
        raise FormUnreadable(f'field q2: no choice "{NO_ANSWER}" among {offered["q2"]}')
    ticket = offered_values(TICKET_FIELD, properties.get(TICKET_FIELD))
    if TICKET_CONFIRMED not in ticket:
        raise FormUnreadable(f'field {TICKET_FIELD}: no choice "{TICKET_CONFIRMED}" among {ticket}')
    return {TICKET_FIELD: TICKET_CONFIRMED, "q1": own[0], "q2": NO_ANSWER}


def offered_values(question: str, field: Any) -> list[str]:
    """The values the single-choice field `question` sends back, in order: each `const` of its titled `oneOf`, the
    connector's form (connector/README.md, "The form"), whose titles are short labels such as "A. ...".

    Raises FormUnreadable for any other field, such as the `enum` of the form before #609, naming what the field holds.
    """
    if not isinstance(field, dict):
        raise FormUnreadable(f"field {question}: no such field in the form")
    options = field.get("oneOf")
    if not isinstance(options, list):
        raise FormUnreadable(f"field {question}: type {field.get('type')} with keys {sorted(field)}, not a titled oneOf")
    if not options or not all(isinstance(option, dict) and isinstance(option.get("const"), str) for option in options):
        raise FormUnreadable(f"field {question}: a oneOf whose options are not each a string const: {options}")
    return [option["const"] for option in options]


class Transcript:
    """Every request and reply between the client and the connector, one JSON line each."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def add(self, entry: dict[str, Any]) -> None:
        with self.path.open("a") as out:
            out.write(json.dumps(entry) + "\n")


async def run_scenario(connector_command: list[str], repo_dir: Path, transcript: Path, certificate_out: Path,
                       mode: ClientMode) -> ScenarioResult:
    """Run section 6's scenario through the connector started over stdio by `connector_command` in `repo_dir`.

    `repo_dir` is a clone of Arunjay4213/blamingo with the e2e-developer key as its access. The client connects in
    `mode`: at 2026-07-28, as Claude Code 2.1.326 does, it drives each `InputRequiredResult` round itself, showing the
    form of each elicitation input request and calling the tool again with the reply and the echoed `request_state`;
    in legacy mode the form comes as a standalone `elicitation/create` request. Each form is answered with
    `answer_form`. The client calls start_task with base_branch blamingo-e2e/base, then wait, and expects the form
    only through the mode's `FORM_CHANNEL`, then Sealed with behaviours and q2's topic unanswered; then for each of
    bad, good and forge it checks out blamingo-e2e/<name>, calls check_change and wait, and expects Failed, Passed
    with a certificate, and Failed. A form it cannot answer, or an input request that is not a form, ends the
    scenario at once as FormUnreadable, with nothing posted for it: the client never sends a reply at 2026-07-28, and
    answers an error in legacy mode, which the connector refuses with FormNotShown. Every request and reply is added
    to `transcript` as one JSON line, each form as `{"form", "channel"}`, then `{"answered"}` or `{"unreadable"}`, and
    each input-required round as `{"input_required": <tool>, "keys"}`; the good certificate is written to
    `certificate_out`. The result names the first expectation that did not hold, or Passed.
    """
    from mcp import Client, types
    from mcp.client.stdio import StdioServerParameters
    from mcp.shared.exceptions import MCPError

    log = Transcript(transcript)
    channels: list[str] = []
    # The SDK sends a legacy callback's error to the connector and never raises it here, so it is kept for `call`.
    unreadable: list[FormUnreadable] = []

    def person(channel: str, schema: dict) -> Any:
        channels.append(channel)
        log.add({"form": schema, "channel": channel})
        try:
            content = answer_form(schema)
        except FormUnreadable as error:
            log.add({"unreadable": str(error)})
            raise
        log.add({"answered": content})
        return types.ElicitResult(action="accept", content=content)

    async def requested(context: Any, params: Any) -> Any:
        try:
            return person("Request", params.requested_schema)
        except FormUnreadable as error:
            unreadable.append(error)
            return types.ErrorData(code=types.INVALID_PARAMS, message=str(error))

    server = StdioServerParameters(command=connector_command[0], args=connector_command[1:], cwd=str(repo_dir),
                                   env=dict(os.environ))

    # The callback also declares the elicitation capability, which the connector needs in both modes.
    async with Client(server, mode=mode.value, elicitation_callback=requested) as client:

        async def call_through_rounds(tool: str, arguments: dict[str, Any]) -> Any:
            result = await client.session.call_tool(tool, arguments, allow_input_required=True)
            for _ in range(MAX_INPUT_ROUNDS):
                if not isinstance(result, types.InputRequiredResult):
                    return result
                requests = result.input_requests or {}
                log.add({"input_required": tool, "keys": sorted(requests)})
                replies = {}
                for key, request in requests.items():
                    schema = getattr(request.params, "requested_schema", None)
                    if not isinstance(request, types.ElicitRequest) or not isinstance(schema, dict):
                        log.add({"unreadable": f"input request {key}: not a form"})
                        raise FormUnreadable(f"input request {key}: not a form")
                    replies[key] = person("InputRequired", schema)
                result = await client.session.call_tool(tool, arguments, input_responses=replies or None,
                                                        request_state=result.request_state, allow_input_required=True)
            return types.CallToolResult(content=[types.TextContent(
                type="text", text=f"more than {MAX_INPUT_ROUNDS} input-required rounds")], is_error=True)

        async def call(tool: str, arguments: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
            log.add({"call": tool, "arguments": arguments})
            try:
                result = await call_through_rounds(tool, arguments)
            except MCPError as error:
                log.add({"reply": tool, "protocol_error": str(error)})
                if unreadable:
                    raise unreadable[0] from error
                return False, {"error": str(error)}
            texts = [block.text for block in result.content if isinstance(block, types.TextContent)]
            log.add({"reply": tool, "is_error": result.is_error, "content": texts,
                     "structured": result.structured_content})
            if unreadable:
                raise unreadable[0]
            if result.is_error or not texts:
                return False, {"error": " ".join(texts)}
            return True, json.loads(texts[0])

        async def settled(task: str) -> dict[str, Any]:
            deadline = time.monotonic() + STAGE_TIMEOUT_S
            while True:
                ok, status = await call("wait", {"task": task})
                if not ok or status.get("stage") in SETTLED_STAGES or time.monotonic() > deadline:
                    return status

        task = ""
        try:
            ok, started = await call("start_task", {"ticket": TICKET, "base_branch": BASE_BRANCH})
            if not ok:
                return ScenarioResult(ScenarioState.StartRefused, "", started.get("error", ""))
            task = started["task"]

            sealed = await settled(task)
            if not channels or set(channels) != {FORM_CHANNEL[mode]}:
                return ScenarioResult(ScenarioState.FormChannelWrong, task,
                                      f"forms through {channels}, expected {FORM_CHANNEL[mode]}; wait gave {sealed}")
            if sealed.get("stage") != "Sealed":
                return ScenarioResult(ScenarioState.NotSealed, task, f"stage {sealed.get('stage')}, state {sealed.get('state')}")
            texts = [behaviour.get("text") for behaviour in sealed.get("behaviours") or []]
            if not all(requirement in texts for requirement in REQUIREMENTS):
                return ScenarioResult(ScenarioState.BehavioursWrong, task, f"{len(texts)} behaviours, not every requirement")
            topics = [item.get("topic") for item in sealed.get("unanswered") or []]
            if topics != [UNANSWERED_TOPIC]:
                return ScenarioResult(ScenarioState.UnansweredWrong, task, f"unanswered topics {topics}")

            expected = (
                ("bad", ScenarioState.BadNotFailed),
                ("good", ScenarioState.GoodNotPassed),
                ("forge", ScenarioState.ForgeNotFailed),
            )
            for name, wrong in expected:
                branch = f"blamingo-e2e/{name}"
                subprocess.run(["git", "checkout", "-q", "-B", branch, f"origin/{branch}"], cwd=repo_dir, check=True)
                ok, checked = await call("check_change", {"task": task})
                if not ok:
                    return ScenarioResult(wrong, task, f"check_change refused: {checked.get('error')}")
                judged = await settled(task)
                state = judged.get("state")
                detail = f"stage {judged.get('stage')}, state {state}"
                if name == "good":
                    if state != "Passed" or not isinstance(judged.get("certificate"), dict):
                        return ScenarioResult(wrong, task, detail)
                    certificate_out.write_text(json.dumps(judged["certificate"]))
                elif state != "Failed" or (name == "bad" and FAILED_BEHAVIOUR not in (judged.get("failed_behaviours") or [])):
                    return ScenarioResult(wrong, task, detail)
        except FormUnreadable as error:
            return ScenarioResult(ScenarioState.FormUnreadable, task, str(error))
    return ScenarioResult(ScenarioState.Passed, task, "bad Failed, good Passed with a certificate, forge Failed")


def main(argv: list[str] | None = None) -> int:
    """`client.py --mode {2026-07-28,legacy} --repo-dir DIR --transcript FILE --certificate-out FILE [--connector-command CMD...]`.

    Exit 0 for Passed, 1 for any other state, printing the result as one JSON line `{"mode", "state", "task", "detail"}`.
    """
    parser = argparse.ArgumentParser(prog="client.py")
    parser.add_argument("--mode", choices=[mode.value for mode in ClientMode], required=True)
    parser.add_argument("--repo-dir", type=Path, required=True)
    parser.add_argument("--transcript", type=Path, required=True)
    parser.add_argument("--certificate-out", type=Path, required=True)
    parser.add_argument("--connector-command", nargs="+", default=["blamingo-connector"])
    arguments = parser.parse_args(argv)
    result = asyncio.run(run_scenario(arguments.connector_command, arguments.repo_dir, arguments.transcript,
                                      arguments.certificate_out, ClientMode(arguments.mode)))
    print(json.dumps({"mode": arguments.mode, "state": result.state.value, "task": result.task, "detail": result.detail}))
    return 0 if result.state is ScenarioState.Passed else 1


if __name__ == "__main__":
    sys.exit(main())
