import itertools
import json
import os
import tempfile
import time
import unicodedata
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from mcp import Client, types
from mcp.server import request_state
from mcp.shared.exceptions import MCPError

from blamingo_connector import gitremote
from blamingo_connector.form import TICKET_CONFIRMED, TICKET_NOT_CONFIRMED
from blamingo_connector.relay import JudgeRunState, TaskEnding
from blamingo_connector.server import (
    ENDING_DETAIL,
    JUDGE_RUN_DETAIL,
    WRITE_THE_FORM_TEXT,
    Settings,
    build_server,
)
from tests.fake_blamingo import (
    TASK,
    FakeBlamingo,
    FakeTask,
    JudgeRun,
    SealRun,
    clone_with_origin,
    git,
)

TOKEN = "made-up-token-5d1c9a7e"

CLAUDE_CODE_PROTOCOL = "2026-07-28"
"""The protocol version Claude Code 2.1.326 speaks to a stdio MCP server (`server/discover`, no `initialize`; issue #449)."""

CLAUDE_CODE_TEXT_LIMIT = 4096
"""The characters of a stdio MCP server's instructions, and of a tool's description, that Claude Code 2.1.326 passes to the model; it cuts the rest."""

CLAUDE_CODE_LABEL_COLUMNS = 48
"""The terminal columns of a form field's title, and of a choice's label, that Claude Code 2.1.326 shows whole, whatever the terminal's width."""

CLAUDE_CODE_MESSAGE_LINES = 4
"""The lines of a form's message that Claude Code 2.1.326 shows; it replaces the rest with "… (+N more lines)"."""

LONG_CHOICE = (
    "Say that task <id> has ended, so it judges no more changes and the check keeps its last verdict. "
    "Tell the person to start a new task with the editor's connector and link the pull request to it."
)
QUOTED_CHOICE = '"Re-run ignored: the task has ended"'
WIDE_CHOICE = "Show 「タスクは終了しました」 as the comment's first line, then the task's id and the time the task ended"
UNBROKEN_CHOICE = "blamingo_server.sealedcheck.re_run_ignored_comment_for_a_task_that_has_ended…"

YES = {"ticket": "Yes, seal it"}
"""The form's first field as a person who confirms the ticket fills it (decision 230)."""

ANSWERED = {**YES, "q1": "It moves what the balance holds.", "q2": "Something else", "q2_words": "Say: not enough money."}
POSTED_ANSWERS = {
    "confirmation": "TicketConfirmed",
    "answers": {"answers": [{"question": "q1", "choice": "q1c2"}, {"question": "q2", "words": "Say: not enough money."}]},
}
NOT_CONFIRMED = {"confirmation": "TicketNotConfirmed"}


def confirmed(*answers: dict[str, Any]) -> dict[str, Any]:
    """The body the connector posts for a confirmed ticket with these answers."""
    return {"confirmation": "TicketConfirmed", "answers": {"answers": list(answers)}}

START = {
    "state": "ReadyForAnswers",
    "task": TASK,
    "questions": [
        {
            "id": "q1",
            "kind": "Disagreed",
            "topic": "A transfer of more than the balance",
            "choices": [
                {"id": "q1c1", "text": "It raises an error."},
                {"id": "q1c2", "text": "It moves what the balance holds."},
            ],
        },
        {
            "id": "q2",
            "kind": "Example",
            "topic": "The wording of the error",
            "choices": [{"id": "q2c1", "text": "Not enough money."}],
        },
    ],
    "requirements": [{"sentence": "A transfer leaves the sum of the two balances unchanged.", "kind": "Requirement"}],
}

ROUND_2_START = {
    **START,
    "questions": [
        {
            "id": "q1",
            "kind": "Example",
            "topic": "Message when the task has ended",
            "choices": [
                {"id": "q1c1", "text": LONG_CHOICE},
                {"id": "q1c2", "text": QUOTED_CHOICE},
                {"id": "q1c3", "text": WIDE_CHOICE},
                {"id": "q1c4", "text": UNBROKEN_CHOICE},
            ],
        },
    ],
}
"""A start result with the kinds of choice round 2's form cut or escaped (issue #605): a long one, one in double quotes, one with wide characters and one long word."""

BEHAVIOURS = [
    {"name": "R1", "basis": "Stated", "text": "A transfer leaves the sum of the two balances unchanged."},
    {"name": "Q1", "basis": "Answered", "text": "It moves what the balance holds."},
]

SEAL = {
    "state": "Sealed",
    "task": TASK,
    "suite_sha256": "ab" * 32,
    "answered_by": "made-up-person",
    "behaviours": BEHAVIOURS,
    "unanswered": [{"id": "q2", "topic": "The wording of the error"}],
}

CERTIFICATE = {"verdict": "Passed", "head_commit": "made-up-head", "signature": "made-up-signature"}

JUDGE = {
    "state": "Passed",
    "task": TASK,
    "verdict": "Passed",
    "feedback": "",
    "failed_behaviours": [],
    "edits_state": "Ran",
    "unnoticed_edits": [
        {
            "path": "bank.py",
            "scope_kind": "function",
            "scope": "transfer",
            "first_line": 2,
            "last_line": 2,
            "kind": "Removed",
            "sealed_test": "test_hidden_sum_kept",
        }
    ],
    "attempts_used": 1,
    "attempts_left": 4,
    "proofs": [
        {
            "behaviour": "R1",
            "level": "Proved",
            "detail": "The sum is kept for every transfer.",
            "lean_text": "theorem hidden_sum_kept",
        }
    ],
    "certificate": CERTIFICATE,
    "workspace_sha256": "cd" * 32,
}

EARLIER_HEAD = "e" * 40

FAILED_JUDGE = {
    **JUDGE,
    "state": "Failed",
    "verdict": "Failed",
    "feedback": "Q1: It moves what the balance holds.",
    "failed_behaviours": ["Q1"],
    "certificate": {**CERTIFICATE, "verdict": "Failed"},
}

CHANGE_CAUSES = ("CollectionFailedOnChange", "CollectionTimeLimit", "TestSkippedOnChange", "TestsTimeLimit")
SETUP_CAUSES = ("SubjectDidNotStart", "WireBroken", "WorkspaceUnusable", "TestFilePathRefused", "RunnerFault", "CallbacksBeyondLimit")
"""The causes of a `CouldNotRun` or `TimedOut` verdict that the server's check posts as the change's doing (`failure`) and as the setup's (could-not-judge `cancelled`): `server/src/blamingo_server/sealedcheck.py`, decision 213."""


def could_not_run(cause: Any) -> dict[str, Any]:
    """A judge's open result whose sealed tests reached no verdict, for `cause`, as `job-judge` writes it (issue #472)."""
    verdict = "TimedOut" if cause == "TestsTimeLimit" else "CouldNotRun"
    return {
        **JUDGE,
        "state": verdict,
        "verdict": verdict,
        "cause": cause,
        "certificate": {**CERTIFICATE, "verdict": verdict, "cause": cause},
    }


SHAPE = [
    {
        "name": "bank.transfer",
        "kind": "function",
        "signature": "(a: int, b: int, amount: int, fee: int = 0) -> tuple[int, int]",
        "change": "Changed",
    }
]

AGREED_SHAPE_MISSING = {
    "state": "AgreedShapeMissing",
    "task": TASK,
    "verdict": "AgreedShapeMissing",
    "attempts_used": 0,
    "attempts_left": 5,
    "shape_missing": [
        {
            "name": "bank.transfer",
            "detail": "It takes (a, b, amount), not the agreed (a, b, amount, fee=0).",
            "agreed_signature": SHAPE[0]["signature"],
            "sealed_test": "test_hidden_fee",
        }
    ],
    "spend_usd": 0,
}


def resolved(schema: dict[str, Any], part: dict[str, Any]) -> dict[str, Any]:
    """`part` of a JSON schema, or the definition its `$ref` names."""
    ref = part.get("$ref")
    return schema["$defs"][ref.rsplit("/", 1)[-1]] if ref else part


def seen(result: types.CallToolResult) -> str:
    """Everything of a tool result that reaches the agent."""
    texts = [block.text for block in result.content if isinstance(block, types.TextContent)]
    return "\n".join(texts) + json.dumps(result.structured_content)


def payload(result: types.CallToolResult) -> dict[str, Any]:
    assert not result.is_error, seen(result)
    return json.loads(result.content[0].text)


async def wait_past_questions(client: Client, task: str = TASK) -> types.CallToolResult:
    """`wait` as the agent calls it: once, and once more when that call gave the questions to write in the chat, as the next one shows their form."""
    result = await client.call_tool("wait", {"task": task})
    if not result.is_error and "form_text" in payload(result):
        result = await client.call_tool("wait", {"task": task})
    return result


def offered(field: dict[str, Any]) -> list[str]:
    """The values a choice field of the form offers, in order: what the person's reply holds for each pick."""
    return [option["const"] for option in field["oneOf"]]


def columns(text: str) -> int:
    """The terminal columns `text` takes: two for a wide character, none for a combining one."""
    return sum(
        0 if unicodedata.combining(character) else 2 if unicodedata.east_asian_width(character) in "WF" else 1
        for character in text
    )


def claude_code_shows_whole(label: str) -> bool:
    """Whether Claude Code 2.1.326 shows a form field's title, or a choice's label, as it is.

    It cuts one wider than `CLAUDE_CODE_LABEL_COLUMNS` columns to 47 and "…", and shows one as a JSON string, with a backslash
    before each double quote, when it starts or ends with a double quote, ends with "…", or holds a newline or a run of spaces.
    """
    return (
        columns(label) <= CLAUDE_CODE_LABEL_COLUMNS
        and " ".join(label.split()) == label
        and not label.startswith('"')
        and not label.endswith(('"', "…"))
    )


class Form:
    """An elicitation handler that gives the person's reply and keeps each form it was shown, with its message."""

    def __init__(self, action: str, content: dict[str, Any] | None = None) -> None:
        self.action = action
        self.content = content
        self.shown: list[dict[str, Any]] = []
        self.messages: list[str] = []

    async def __call__(self, context: Any, params: types.ElicitRequestParams) -> types.ElicitResult:
        self.shown.append(params.requested_schema)
        self.messages.append(params.message)
        return types.ElicitResult(action=self.action, content=self.content)


class ConnectorTools(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.work = clone_with_origin(self.root)
        self.token_file = self.root / "token"
        self.token_file.write_text(TOKEN + "\n")
        self.fake = FakeBlamingo(token=TOKEN, start_result=START, seal_result=SEAL, judge_result=JUDGE)
        self.fake.__enter__()
        self.addCleanup(self.fake.__exit__)

    def client(
        self,
        form: Form | None = None,
        token_file: Path | None = None,
        wait_seconds: float = 10,
        mode: str = "legacy",
        model: str | None = "made-up-model",
    ) -> Client:
        settings = Settings(
            server=self.fake.url,
            token_file=token_file or self.token_file,
            repo_dir=self.work,
            agent="made-up-agent",
            model=model,
            wait_seconds=wait_seconds,
            poll_seconds=0,
        )
        return Client(build_server(settings), mode=mode, elicitation_callback=form)

    def push_branch(self, branch: str, file_text: str) -> str:
        git(self.work, "checkout", "-b", branch)
        (self.work / "bank.py").write_text(file_text)
        git(self.work, "commit", "-am", branch)
        git(self.work, "push", "origin", branch)
        return git(self.work, "rev-parse", "HEAD")

    async def test_the_server_offers_three_tools_and_tells_the_agent_the_order_of_work(self) -> None:
        async with self.client() as client:
            tools = await client.list_tools()
            instructions = client.instructions or ""
        inputs = {tool.name: set(tool.input_schema["properties"]) for tool in tools.tools}
        self.assertEqual(
            inputs,
            {"start_task": {"ticket", "base_branch", "shape"}, "wait": {"task"}, "check_change": {"task", "model"}},
            "no tool takes an answer, a head or a token from the agent",
        )
        for words in (
            "start_task", "Sealed", "Blamingo-Task:", "detail", "whether to call check_change again", "the id of the model you are", "form_text"
        ):
            self.assertIn(words, instructions)
        [start_task] = [tool for tool in tools.tools if tool.name == "start_task"]
        for text in (instructions, start_task.description or ""):
            for words in ("shape", "outside names", "signatures", "before you write any code", "the person will be asked to agree"):
                self.assertIn(words, text)

    async def test_at_both_protocols_the_agent_is_asked_for_a_pure_function_of_the_tickets_exact_rules_only(self) -> None:
        for mode in ("legacy", CLAUDE_CODE_PROTOCOL):
            with self.subTest(mode=mode):
                async with self.client(mode=mode) as client:
                    tools = await client.list_tools()
                    if mode == "legacy":
                        instructions = client.instructions or ""
                    else:
                        # A client pinned to a version adopts a made-up discover result; Claude Code sends server/discover.
                        instructions = (await client.session.send_discover(mode)).get("instructions", "")
                [start_task] = [tool for tool in tools.tools if tool.name == "start_task"]
                shape_argument = start_task.input_schema["properties"]["shape"]["description"]
                for text in (instructions, start_task.description or ""):
                    for words in (
                        "exact rules",
                        "numbers, limits, formats, or what counts as absent or invalid",
                        "small pure function",
                        "int, bool, str or None",
                        "name it in the shape with its signature",
                        "prove",
                        "Change nothing else of your design",
                        "When the ticket states no exact rule",
                    ):
                        self.assertIn(words, text)
                    self.assertLessEqual(len(text), CLAUDE_CODE_TEXT_LIMIT, "Claude Code cuts the rest")
                for words in ("pure function", "exact rule"):
                    self.assertIn(words, shape_argument)

    async def test_a_shape_with_a_pure_function_of_a_rule_is_posted_as_given_and_a_call_without_a_shape_still_works(self) -> None:
        helper = [
            {
                "name": "server.github._retry_after_seconds",
                "kind": "function",
                "signature": "(value: str | None) -> int | None",
                "change": "New",
            }
        ]
        ticket = "Honour Retry-After; a value that is not a whole number counts as absent; wait at most 60 seconds."
        async with self.client() as client:
            started = payload(await client.call_tool("start_task", {"ticket": ticket, "shape": helper}))
            without = payload(await client.call_tool("start_task", {"ticket": ticket}))
        self.assertEqual(started["stage"], "Reading")
        self.assertEqual(without["stage"], "Reading")
        base = git(self.work, "rev-parse", "HEAD")
        self.assertEqual(
            self.fake.posted("/connector/tasks"),
            [
                {"ticket": ticket, "repo": "made-up/bank", "base": base, "shape": helper},
                {"ticket": ticket, "repo": "made-up/bank", "base": base},
            ],
        )

    async def test_start_task_states_each_field_of_the_shape_and_its_limits_in_its_input_schema(self) -> None:
        async with self.client() as client:
            tools = await client.list_tools()
        [schema] = [tool.input_schema for tool in tools.tools if tool.name == "start_task"]
        self.assertNotIn("shape", schema.get("required", []))
        [shape] = [option for option in schema["properties"]["shape"]["anyOf"] if option.get("type") == "array"]
        self.assertEqual(shape["maxItems"], 20)
        entry = resolved(schema, shape["items"])
        self.assertEqual(set(entry["properties"]), {"name", "kind", "signature", "change"})
        self.assertEqual(set(entry["required"]), {"name", "kind", "signature", "change"})
        self.assertIs(entry["additionalProperties"], False)
        self.assertEqual(entry["properties"]["kind"]["enum"], ["function", "method", "class"])
        self.assertEqual(entry["properties"]["change"]["enum"], ["New", "Changed"])
        self.assertEqual(entry["properties"]["signature"]["maxLength"], 300)
        self.assertEqual(entry["properties"]["name"]["maxLength"], 200)
        self.assertIn("pattern", entry["properties"]["name"])
        for field in ("name", "kind", "signature", "change"):
            self.assertTrue(entry["properties"][field].get("description"), field)

    async def test_start_task_sends_the_proposed_shape_an_empty_one_and_no_key_without_one(self) -> None:
        async with self.client() as client:
            payload(await client.call_tool("start_task", {"ticket": "Add a fee.", "shape": SHAPE}))
            payload(await client.call_tool("start_task", {"ticket": "Add a fee.", "shape": []}))
            payload(await client.call_tool("start_task", {"ticket": "Add a fee."}))

        base = git(self.work, "rev-parse", "HEAD")
        self.assertEqual(
            self.fake.posted("/connector/tasks"),
            [
                {"ticket": "Add a fee.", "repo": "made-up/bank", "base": base, "shape": SHAPE},
                {"ticket": "Add a fee.", "repo": "made-up/bank", "base": base, "shape": []},
                {"ticket": "Add a fee.", "repo": "made-up/bank", "base": base},
            ],
        )

    async def test_a_shape_outside_its_schema_is_refused_and_nothing_is_posted(self) -> None:
        entry = SHAPE[0]
        shapes = {
            "more than 20 entries": [{**entry, "name": f"bank.f{n}", "change": "New"} for n in range(21)],
            "a signature of more than 300 characters": [{**entry, "signature": "(" + "a, " * 100 + "b)"}],
            "a kind not on the list": [{**entry, "kind": "module"}],
            "a change not on the list": [{**entry, "change": "Removed"}],
            "a key not in the schema": [{**entry, "test": "test_hidden_sum_kept"}],
            "a name that is a path": [{**entry, "name": "../../vault/x"}],
            "a name with a space": [{**entry, "name": "bank.transfer money"}],
            "a name with an empty part": [{**entry, "name": "bank..transfer"}],
            "a name that starts with a digit": [{**entry, "name": "bank.1transfer"}],
            "a name of 201 characters": [{**entry, "name": "bank." + "f" * 196}],
            "an entry without its signature": [{key: value for key, value in entry.items() if key != "signature"}],
        }
        async with self.client() as client:
            twenty = [{**entry, "name": f"bank.f{n}", "change": "New"} for n in range(19)]
            twenty.append({**entry, "name": "bank.Account._f" + "f" * 185, "change": "New"})
            self.assertEqual(len(twenty[-1]["name"]), 200)
            payload(await client.call_tool("start_task", {"ticket": "Add a fee.", "shape": twenty}))
            for case, shape in shapes.items():
                with self.subTest(case=case):
                    result = await client.call_tool("start_task", {"ticket": "Add a fee.", "shape": shape})
                    self.assertTrue(result.is_error)
        self.assertEqual([body["shape"] for body in self.fake.posted("/connector/tasks")], [twenty])

    async def test_a_proposed_shape_is_a_question_of_kind_shape_in_the_form_like_any_other(self) -> None:
        replies = {
            "Agree": (Form("accept", {**YES, "q1": "It raises an error.", "q2": "No answer", "q3": "Agree"}), {"question": "q3", "choice": "q3c1"}),
            "No answer": (Form("accept", {**YES, "q1": "It raises an error.", "q2": "No answer", "q3": "No answer"}), {"question": "q3", "no_answer": True}),
            "own words": (
                Form("accept", {**YES, "q1": "It raises an error.", "q2": "No answer", "q3": "Something else", "q3_words": "Call it fee_for."}),
                {"question": "q3", "words": "Call it fee_for."},
            ),
            "left unset": (Form("accept", YES), {"question": "q3", "no_answer": True}),
        }
        for case, (form, answer) in replies.items():
            with self.subTest(case=case):
                async with self.client(form) as client:
                    payload(await client.call_tool("start_task", {"ticket": "Add a fee.", "shape": SHAPE}))
                    waited = payload(await wait_past_questions(client))

                [schema] = form.shown
                self.assertEqual(offered(schema["properties"]["q3"]), ["Agree", "Something else", "No answer"])
                self.assertIn("bank.transfer", schema["properties"]["q3"]["description"])
                self.assertIn("q3_words", schema["properties"])
                self.assertIn("q3", schema["required"])
                self.assertNotIn("q3_words", schema["required"])
                self.assertEqual(self.fake.posted("/answers")[-1]["answers"]["answers"][2], answer)
                self.assertEqual(waited["stage"], "Sealed")

    async def test_at_both_protocols_each_label_is_shown_whole_and_each_choice_and_the_shape_are_written_whole_under_it(self) -> None:
        self.fake.start_result = ROUND_2_START
        for mode in ("legacy", CLAUDE_CODE_PROTOCOL):
            with self.subTest(mode=mode):
                form = Form("accept", {**YES, "q1": LONG_CHOICE, "q2": "Agree"})
                async with self.client(form, mode=mode) as client:
                    payload(await client.call_tool("start_task", {"ticket": "Say why a Re-run is ignored.", "shape": SHAPE}))
                    waited = payload(await wait_past_questions(client))

                [schema] = form.shown
                [message] = form.messages
                ticket, question, shape = (schema["properties"][key] for key in ("ticket", "q1", "q2"))
                labels = [field["title"] for field in schema["properties"].values()]
                labels += [option["title"] for field in (ticket, question, shape) for option in field["oneOf"]]
                for label in labels:
                    self.assertTrue(claude_code_shows_whole(label), label)
                choices = [LONG_CHOICE, QUOTED_CHOICE, WIDE_CHOICE, UNBROKEN_CHOICE]
                self.assertEqual(offered(question), [*choices, "Something else", "No answer"])
                lines = question["description"].splitlines()
                for option in [*question["oneOf"][: len(choices)], shape["oneOf"][0]]:
                    mark, shown = option["title"].split(" ", 1)
                    if shown != option["const"]:
                        self.assertIn(f"{mark} {option['const']}", lines, "the short label points to the choice's whole text")
                self.assertEqual(shape["oneOf"][0]["title"], "A. Agree")
                self.assertEqual(len({option["title"] for option in question["oneOf"]}), len(choices) + 2)
                for entry in SHAPE:
                    self.assertIn(f"{entry['name']}{entry['signature']}", shape["description"])
                for text in (*labels, question["description"], shape["description"], message):
                    self.assertNotIn("\\", text, "no choice is escaped")
                self.assertLessEqual(len(message.splitlines()), CLAUDE_CODE_MESSAGE_LINES)
                self.assertEqual(
                    self.fake.posted("/answers")[-1],
                    confirmed({"question": "q1", "choice": "q1c1"}, {"question": "q2", "choice": "q2c1"}),
                )
                self.assertEqual(waited["stage"], "Sealed")

    async def test_at_both_protocols_the_agent_gets_every_question_and_choice_whole_to_write_in_the_chat_before_the_form(self) -> None:
        self.fake.start_result = ROUND_2_START
        for mode in ("legacy", CLAUDE_CODE_PROTOCOL):
            with self.subTest(mode=mode):
                form = Form("accept", {**YES, "q1": LONG_CHOICE, "q2": "Agree"})
                posted_before = len(self.fake.posted("/answers"))
                async with self.client(form, mode=mode) as client:
                    payload(await client.call_tool("start_task", {"ticket": "Say why a Re-run is ignored.", "shape": SHAPE}))
                    first = payload(await client.call_tool("wait", {"task": TASK}))
                    self.assertEqual(
                        (form.shown, self.fake.posted("/answers")[posted_before:]), ([], []), "the form comes only after the chat"
                    )
                    questions = self.fake.tasks[TASK].result["questions"]
                    second = payload(await client.call_tool("wait", {"task": TASK}))

                self.assertEqual(set(first), {"task", "stage", "form_detail", "form_text"})
                self.assertEqual((first["task"], first["stage"]), (TASK, "WaitingForAnswers"))
                self.assertEqual(first["form_detail"], WRITE_THE_FORM_TEXT)
                text = first["form_text"]
                self.assertLess(text.index("Say why a Re-run is ignored."), text.index("1. "), "the ticket comes before the questions")
                [schema] = form.shown
                for number, (qid, question) in enumerate(zip(("q1", "q2"), questions), start=1):
                    field = schema["properties"][qid]
                    self.assertIn(f"{number}. {question['topic']}", text, "the topic is whole, after the form's number")
                    for option in field["oneOf"]:
                        mark = option["title"].split(" ", 1)[0]
                        whole = f"{mark} {option['const']}" if mark.endswith(".") else option["const"]
                        self.assertIn(whole, text, "each choice is whole, after the letter of its label in the form")
                self.assertLess(text.index(LONG_CHOICE), text.index(SHAPE[0]["signature"]))
                self.assertIn("chat", form.messages[0], "the form's message points to the questions written in the chat")
                self.assertEqual(second["stage"], "Sealed")
                self.assertEqual(
                    self.fake.posted("/answers")[-1],
                    confirmed({"question": "q1", "choice": "q1c1"}, {"question": "q2", "choice": "q2c1"}),
                )

    async def test_changed_questions_are_given_to_the_agent_again_before_their_form(self) -> None:
        for mode in ("legacy", CLAUDE_CODE_PROTOCOL):
            with self.subTest(mode=mode):
                form = Form("accept", {**YES, "q1": "It raises an error."})
                async with self.client(form, mode=mode) as client:
                    payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
                    first = payload(await client.call_tool("wait", {"task": TASK}))
                    started = self.fake.tasks[TASK].result
                    self.fake.tasks[TASK].result = {**started, "questions": started["questions"][:1]}
                    changed = payload(await client.call_tool("wait", {"task": TASK}))
                    self.assertEqual(form.shown, [])
                    sealed = payload(await client.call_tool("wait", {"task": TASK}))

                self.assertIn("2. The wording of the error", first["form_text"])
                self.assertNotIn("The wording of the error", changed["form_text"])
                self.assertEqual(changed["form_detail"], WRITE_THE_FORM_TEXT)
                self.assertEqual(form.shown[0]["required"], ["ticket", "q1"])
                self.assertEqual(sealed["stage"], "Sealed")

    async def test_a_ticket_or_questions_that_hold_the_token_are_refused_and_reach_neither_the_agent_nor_the_form(self) -> None:
        holding = {"id": "q1", "kind": "Example", "topic": f"Bearer {TOKEN}", "choices": [{"id": "q1c1", "text": "Yes."}]}
        cases = {
            "questions": ({**START, "questions": [holding]}, "Add transfer between accounts."),
            "ticket": (START, f"Add transfer between accounts. Bearer {TOKEN}"),
        }
        for (case, (start, ticket)), mode in itertools.product(cases.items(), ("legacy", CLAUDE_CODE_PROTOCOL)):
            with self.subTest(case=case, mode=mode):
                self.fake.start_result = start
                form = Form("accept", {**YES, "q1": "Yes."})
                async with self.client(form, mode=mode) as client:
                    payload(await client.call_tool("start_task", {"ticket": ticket}))
                    result = await client.call_tool("wait", {"task": TASK})
                    again = await client.call_tool("wait", {"task": TASK})

                for refused in (result, again):
                    self.assertTrue(refused.is_error)
                    self.assertIn("ServerFailed", seen(refused))
                    self.assertNotIn(TOKEN, seen(refused))
                self.assertEqual((form.shown, self.fake.posted("/answers")), ([], []))

    async def test_only_a_shape_question_may_name_a_choice_no_answer(self) -> None:
        self.fake.start_result = {
            **START,
            "questions": [
                {"id": "q1", "kind": "Disagreed", "topic": "Overdraft", "choices": [{"id": "q1c1", "text": "No answer"}]},
            ],
        }
        form = Form("accept", {**YES, "q1": "No answer"})
        async with self.client(form) as client:
            payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
            result = await wait_past_questions(client)

        self.assertTrue(result.is_error)
        self.assertIn("ServerFailed", seen(result))
        self.assertEqual(form.shown, [])
        self.assertEqual(self.fake.posted("/answers"), [])

    async def test_a_proposal_with_a_fault_offers_no_shape_question_and_its_faults_reach_the_agent(self) -> None:
        faults = [
            {"name": "bank.Transfer", "fault": "NotTheNamingHabit", "detail": "A function here is named in snake_case.", "habit": {"n": 3}},
            "a fault that is not an object",
            {"name": "bank.fee", "fault": "NewNameAtBase", "detail": f"Bearer {TOKEN}"},
        ]
        self.fake.shape_faults = faults
        form = Form("accept", YES)
        async with self.client(form) as client:
            payload(await client.call_tool("start_task", {"ticket": "Add a fee.", "shape": SHAPE}))
            result = await wait_past_questions(client)
            sealed_again = payload(await wait_past_questions(client))
            self.push_branch("faulted", "def transfer(a, b, amount):\n    return a - amount, b + amount\n\n")
            payload(await client.call_tool("check_change", {"task": TASK}))
            judged = payload(await wait_past_questions(client))

        [schema] = form.shown
        self.assertEqual(set(schema["required"]), {"ticket", "q1", "q2"}, "a proposal with a fault is not offered")
        cut = [
            {"name": "bank.Transfer", "fault": "NotTheNamingHabit", "detail": "A function here is named in snake_case."},
            {"name": "bank.fee", "fault": "NewNameAtBase"},
        ]
        waited = payload(result)
        self.assertEqual(waited["stage"], "Sealed")
        self.assertEqual(waited["shape_faults"], cut, "the start result's faults stay with the task until it is judged")
        self.assertEqual(sealed_again["shape_faults"], cut)
        self.assertNotIn("shape_faults", judged)
        self.assertNotIn(TOKEN, seen(result))
        self.assertNotIn("habit", seen(result))

    async def test_agreed_shape_missing_and_skipped_behaviours_reach_the_agent_with_only_their_listed_keys(self) -> None:
        self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
        cases = {
            "the agreed shape is missing": (AGREED_SHAPE_MISSING, {
                "state": "AgreedShapeMissing",
                "verdict": "AgreedShapeMissing",
                "attempts_used": 0,
                "attempts_left": 5,
                "shape_missing": [{"name": "bank.transfer", "detail": "It takes (a, b, amount), not the agreed (a, b, amount, fee=0)."}],
            }),
            "a sealed test was skipped": ({**FAILED_JUDGE, "skipped_behaviours": ["R1"]}, {"skipped_behaviours": ["R1"]}),
            "skipped behaviours not of the contract's kind": ({**FAILED_JUDGE, "skipped_behaviours": [{"name": "R1"}]}, {}),
        }
        head = self.push_branch("shaped", "def transfer(a, b, amount):\n    return a - amount, b + amount\n\n")
        for case, (judge_result, wanted) in cases.items():
            with self.subTest(case=case):
                self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
                self.fake.judge_result = judge_result
                async with self.client() as client:
                    payload(await client.call_tool("check_change", {"task": TASK}))
                    result = await wait_past_questions(client)

                waited = payload(result)
                self.assertEqual(waited["stage"], "Judged")
                self.assertEqual({key: waited[key] for key in wanted}, wanted)
                if not wanted:
                    self.assertNotIn("skipped_behaviours", waited)
                for hidden in ("test_hidden_fee", "agreed_signature", "spend_usd"):
                    self.assertNotIn(hidden, seen(result))
        self.assertEqual({body["head"] for body in self.fake.posted("/changes")}, {head})

    async def test_at_sealed_the_agent_is_told_whether_the_person_agreed_to_its_shape_and_their_reason(self) -> None:
        reason = "Not as proposed: the fee is a keyword with a default."
        detail = f'The person did not agree to the shape you proposed, so the judge checks no shape; in their words: "{reason}"'
        declined = {**SEAL, "shape_state": "NotAgreed", "agreed_shape": [], "shape_reason": reason, "shape_detail": detail}
        agreed = {**SEAL, "shape_state": "Agreed", "agreed_shape": [{**SHAPE[0], "nearest": "bank.balance"}], "shape_reason": "", "shape_detail": "The person agreed."}
        cases = {
            "declined with a reason": (declined, {"shape_state": "NotAgreed", "agreed_shape": [], "shape_reason": reason, "shape_detail": detail}),
            "agreed": (agreed, {"shape_state": "Agreed", "agreed_shape": SHAPE, "shape_reason": "", "shape_detail": "The person agreed."}),
            "not of the contract's kind": ({**SEAL, "shape_state": 3, "shape_reason": [reason], "shape_detail": {"text": detail}}, {}),
        }
        for case, (seal_result, wanted) in cases.items():
            with self.subTest(case=case):
                self.fake.tasks[TASK] = FakeTask("Sealed", seal_result)
                async with self.client() as client:
                    result = await wait_past_questions(client)

                waited = payload(result)
                self.assertEqual(waited["stage"], "Sealed")
                self.assertEqual({key: waited[key] for key in wanted}, wanted)
                if not wanted:
                    for key in ("shape_state", "shape_reason", "shape_detail"):
                        self.assertNotIn(key, waited)
                self.assertNotIn("nearest", seen(result))

    async def test_a_task_runs_to_sealed_with_the_persons_answers_from_the_form(self) -> None:
        form = Form("accept", ANSWERED)
        async with self.client(form) as client:
            started = payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
            waited = payload(await wait_past_questions(client, started["task"]))

        self.assertEqual(started, {"task": TASK, "stage": "Reading"})
        self.assertEqual(
            self.fake.posted("/connector/tasks"),
            [{"ticket": "Add transfer between accounts.", "repo": "made-up/bank", "base": git(self.work, "rev-parse", "HEAD")}],
        )
        [schema] = form.shown
        self.assertEqual(list(schema["properties"])[0], "ticket", "the ticket's confirmation is the form's first field")
        self.assertEqual(
            offered(schema["properties"]["q1"]),
            ["It raises an error.", "It moves what the balance holds.", "Something else", "No answer"],
        )
        self.assertIn("q1_words", schema["properties"])
        self.assertNotIn("q1_words", schema.get("required", []))
        self.assertEqual(self.fake.posted("/answers"), [POSTED_ANSWERS], "the confirmation is no answer of the person's")
        self.assertEqual(waited["stage"], "Sealed")
        self.assertEqual(waited["behaviours"], BEHAVIOURS)
        self.assertEqual(waited["unanswered"], [{"topic": "The wording of the error"}])

    async def test_a_confirmed_form_without_a_choice_on_offer_answers_no_answer_to_every_question(self) -> None:
        form = Form("accept", {**YES, "q1": "q1c2", "q2": "Something else", "q2_words": "   ", "q3": "It raises an error."})
        async with self.client(form) as client:
            payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
            waited = payload(await wait_past_questions(client))

        self.assertEqual(waited["stage"], "Sealed")
        self.assertEqual(
            self.fake.posted("/answers"), [confirmed({"question": "q1", "no_answer": True}, {"question": "q2", "no_answer": True})]
        )

    async def test_with_no_question_the_form_still_comes_with_the_ticket_the_server_holds_and_asks_only_to_confirm_it(self) -> None:
        self.fake.start_result = {**START, "questions": []}
        servers_copy = "Add transfer between accounts.\nA transfer of more than the balance raises an error.\n"
        for mode in ("legacy", CLAUDE_CODE_PROTOCOL):
            with self.subTest(mode=mode):
                form = Form("accept", YES)
                posted_before = len(self.fake.posted("/answers"))
                async with self.client(form, mode=mode) as client:
                    payload(await client.call_tool("start_task", {"ticket": "Add transfer."}))
                    self.fake.tasks[TASK].ticket = servers_copy
                    first = payload(await client.call_tool("wait", {"task": TASK}))
                    self.assertEqual((form.shown, self.fake.posted("/answers")[posted_before:]), ([], []))
                    sealed = payload(await client.call_tool("wait", {"task": TASK}))

                self.assertEqual(set(first), {"task", "stage", "form_detail", "form_text"})
                self.assertEqual(first["form_detail"], WRITE_THE_FORM_TEXT)
                text = first["form_text"]
                heading, rest = text.split("\n\n", 1)
                self.assertIn(TASK, heading)
                self.assertTrue(rest.startswith(servers_copy), "the ticket follows its heading exactly as the server holds it")
                self.assertNotIn("Add transfer.\n", text, "never the agent's own argument")
                self.assertIn(TICKET_CONFIRMED, text)
                [schema] = form.shown
                self.assertEqual(schema["required"], ["ticket"])
                self.assertEqual(list(schema["properties"]), ["ticket"])
                field = schema["properties"]["ticket"]
                self.assertEqual(offered(field), [TICKET_CONFIRMED, TICKET_NOT_CONFIRMED])
                for label in [field["title"], *(option["title"] for option in field["oneOf"])]:
                    self.assertTrue(claude_code_shows_whole(label), label)
                [message] = form.messages
                self.assertLessEqual(len(message.splitlines()), CLAUDE_CODE_MESSAGE_LINES)
                self.assertIn("chat", message)
                self.assertEqual(self.fake.posted("/answers")[posted_before:], [confirmed()])
                self.assertEqual(sealed["stage"], "Sealed")

    async def test_no_a_declined_or_a_cancelled_form_ends_the_task_ticket_not_confirmed_and_nothing_is_sealed(self) -> None:
        forms = {
            "No": Form("accept", {**ANSWERED, "ticket": TICKET_NOT_CONFIRMED}),
            "not picked": Form("accept", {key: value for key, value in ANSWERED.items() if key != "ticket"}),
            "declined": Form("decline", ANSWERED),
            "cancelled": Form("cancel"),
        }
        for (case, form), mode in itertools.product(forms.items(), ("legacy", CLAUDE_CODE_PROTOCOL)):
            with self.subTest(case=case, mode=mode):
                form.shown.clear()
                posted_before = len(self.fake.posted("/answers"))
                async with self.client(form, mode=mode) as client:
                    payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
                    waited = payload(await wait_past_questions(client))

                self.assertEqual(len(form.shown), 1)
                self.assertEqual(self.fake.posted("/answers")[posted_before:], [NOT_CONFIRMED])
                self.assertEqual(self.fake.tasks[TASK].result, START, "no seal ran")
                self.assertEqual(
                    waited,
                    {"task": TASK, "stage": "Ended", "ending": "TicketNotConfirmed", "detail": ENDING_DETAIL[TaskEnding.TicketNotConfirmed]},
                )
                self.assertIn("start_task", waited["detail"])
                self.assertIn("exactly as the person wrote it", waited["detail"])

    async def test_a_server_that_gives_no_ticket_shows_no_form_and_posts_nothing(self) -> None:
        form = Form("accept", ANSWERED)
        async with self.client(form) as client:
            payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
            self.fake.tasks[TASK].ticket = None
            result = await wait_past_questions(client)

        self.assertTrue(result.is_error)
        self.assertIn("ServerFailed", seen(result))
        self.assertEqual((form.shown, self.fake.posted("/answers")), ([], []))

    async def test_a_key_the_server_sends_that_is_not_listed_never_reaches_the_agent(self) -> None:
        self.fake.seal_result = {
            **SEAL,
            "state": {"name": "Sealed", "sealed_test": "test_hidden_sum_kept"},
            "tests": ["test_hidden_sum_kept"],
            "behaviours": [
                {**BEHAVIOURS[0], "test_name": "test_hidden_sum_kept"},
                {**BEHAVIOURS[1], "text": {"sentence": BEHAVIOURS[1]["text"], "sealed_test": "test_hidden_sum_kept"}},
            ],
            "unanswered": [{"id": "q2", "topic": "The wording of the error", "tests": ["test_hidden_sum_kept"]}],
        }
        async with self.client(Form("accept", YES)) as client:
            payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
            result = await wait_past_questions(client)

        waited = payload(result)
        self.assertEqual(
            waited,
            {
                "task": TASK,
                "stage": "Sealed",
                "behaviours": [BEHAVIOURS[0], {"name": "Q1", "basis": "Answered"}],
                "unanswered": [{"topic": "The wording of the error"}],
            },
            "a listed key whose value is not of the contract's kind is left out as well",
        )
        for hidden in ("test_hidden_sum_kept", "suite_sha256", "answered_by", "made-up-person", "ab" * 32):
            self.assertNotIn(hidden, seen(result))

    async def test_check_change_refuses_not_pushed_for_a_commit_that_is_no_branch_head_on_origin(self) -> None:
        self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
        (self.work / "bank.py").write_text("def transfer(a, b, amount):\n    return a, b\n")
        git(self.work, "commit", "-am", "not pushed")
        async with self.client() as client:
            local_only = await client.call_tool("check_change", {"task": TASK})
            git(self.work, "update-ref", "refs/remotes/origin/made-up", "HEAD")
            only_a_local_tracking_ref = await client.call_tool("check_change", {"task": TASK})
            git(self.work, "tag", "only-a-tag")
            git(self.work, "push", "origin", "only-a-tag")
            tag_only = await client.call_tool("check_change", {"task": TASK})
            git(self.work, "push", "origin", "HEAD:refs/heads/side")
            git(self.work, "commit", "--allow-empty", "-m", "side moves on")
            git(self.work, "push", "origin", "HEAD:refs/heads/side")
            git(self.work, "checkout", "--detach", "HEAD~1")
            older_commit_of_a_branch = await client.call_tool("check_change", {"task": TASK})

        for result in (local_only, only_a_local_tracking_ref, tag_only, older_commit_of_a_branch):
            self.assertTrue(result.is_error)
            self.assertIn("NotPushed", seen(result))
        self.assertEqual(self.fake.posted("/changes"), [])

    async def test_a_judged_change_reaches_the_agent_with_only_the_listed_keys_and_its_proofs(self) -> None:
        self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
        head = self.push_branch("good-change", "def transfer(a, b, amount):\n    return a - amount, b + amount\n\n")
        async with self.client() as client:
            checked = payload(await client.call_tool("check_change", {"task": TASK}))
            result = await wait_past_questions(client)

        self.assertEqual(checked, {"task": TASK, "stage": "Judging"})
        self.assertEqual(self.fake.posted("/changes"), [{"head": head, "agent": "made-up-agent", "model": "made-up-model"}])
        self.assertEqual(
            payload(result),
            {
                "task": TASK,
                "stage": "Judged",
                "state": "Passed",
                "verdict": "Passed",
                "feedback": "",
                "failed_behaviours": [],
                "edits_state": "Ran",
                "unnoticed_edits": [
                    {"path": "bank.py", "scope_kind": "function", "scope": "transfer", "first_line": 2, "last_line": 2, "kind": "Removed"}
                ],
                "attempts_used": 1,
                "attempts_left": 4,
                "proofs": [{"behaviour": "R1", "level": "Proved", "detail": "The sum is kept for every transfer."}],
                "certificate": {**CERTIFICATE, "head_commit": head},
            },
        )
        self.assertNotIn("hidden_sum_kept", seen(result))

    async def test_without_blamingo_model_the_change_names_the_model_the_agent_gives_else_unknown(self) -> None:
        self.push_branch("named-model", "def transfer(a, b, amount):\n    return a - amount, b + amount\n\n")
        cases = {
            "the agent names its model": (None, {"model": "claude-opus-5-5"}, "claude-opus-5-5"),
            "the agent names none": (None, {}, "unknown"),
            "the setting wins over the agent": ("made-up-model", {"model": "claude-opus-5-5"}, "made-up-model"),
        }
        for mode in ("legacy", CLAUDE_CODE_PROTOCOL):
            for case, (setting, given, named) in cases.items():
                with self.subTest(mode=mode, case=case):
                    self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
                    async with self.client(mode=mode, model=setting) as client:
                        payload(await client.call_tool("check_change", {"task": TASK, **given}))
                    self.assertEqual(self.fake.posted("/changes")[-1]["model"], named)

        posted = len(self.fake.posted("/changes"))
        self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
        async with self.client(model=None) as client:
            for model in ("claude opus", "", "m" * 101, "claude-opus\n"):
                with self.subTest(model=model):
                    self.assertTrue((await client.call_tool("check_change", {"task": TASK, "model": model})).is_error)
        self.assertEqual(len(self.fake.posted("/changes")), posted, "a model outside its schema posts nothing")

        with mock.patch.dict(os.environ, {"BLAMINGO_SERVER": self.fake.url}, clear=True):
            self.assertIsNone(Settings.from_environment().model, "without BLAMINGO_MODEL the setting names no model")

    async def test_a_verdict_for_an_earlier_head_after_a_new_check_change_is_judge_run_failed_with_nothing_of_it(self) -> None:
        self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
        self.fake.judge_result = FAILED_JUDGE
        first = self.push_branch("first-change", "def transfer(a, b, amount):\n    return a, b\n")
        async with self.client() as client:
            payload(await client.call_tool("check_change", {"task": TASK}))
            judged_first = payload(await wait_past_questions(client))
            self.fake.judge_run = JudgeRun.FailsBeforeResult
            (self.work / "bank.py").write_text("def transfer(a, b, amount):\n    return a - amount, b + amount\n")
            git(self.work, "commit", "-am", "second change")
            git(self.work, "push", "origin", "first-change")
            second = git(self.work, "rev-parse", "HEAD")
            checked = payload(await client.call_tool("check_change", {"task": TASK}))
            result = await wait_past_questions(client)

        self.assertEqual((judged_first["verdict"], judged_first["certificate"]["head_commit"]), ("Failed", first))
        self.assertEqual(checked, {"task": TASK, "stage": "Judging"})
        self.assertEqual([body["head"] for body in self.fake.posted("/changes")], [first, second])
        self.assertEqual(
            payload(result),
            {
                "task": TASK,
                "stage": "Judged",
                "state": "JudgeRunFailed",
                "last_judge_run": "VaultJobFailed",
                "detail": JUDGE_RUN_DETAIL[JudgeRunState.VaultJobFailed],
            },
        )
        for words in ('"verdict":', "Q1", "moves what the balance holds", first):
            self.assertNotIn(words, seen(result))

    async def test_after_a_judge_run_that_judged_nothing_wait_says_so_and_whether_to_call_check_change_again(self) -> None:
        # No head is posted in this connector, so the verdict shown may be for any head, and the detail always comes.
        persists = {"CapReached", "UnknownState"}
        passes = {"VaultRunEndedWithoutResult", "VaultJobFailed", "WrapperState"}
        self.assertEqual({state.value for state in JUDGE_RUN_DETAIL}, persists | passes)
        for last_judge_run in sorted(persists | passes):
            for stage, result in (("Sealed", SEAL), ("Judged", FAILED_JUDGE)):
                with self.subTest(last_judge_run=last_judge_run, stage=stage):
                    self.fake.tasks[TASK] = FakeTask(stage, {**result, "reason": "made-up server text"}, last_judge_run=last_judge_run)
                    async with self.client() as client:
                        waited = payload(await wait_past_questions(client))

                    detail = waited["detail"]
                    self.assertEqual((waited["stage"], waited["state"]), (stage, result["state"]))
                    self.assertEqual(waited["last_judge_run"], last_judge_run)
                    self.assertEqual(detail, JUDGE_RUN_DETAIL[JudgeRunState(last_judge_run)])
                    self.assertIn("judged nothing", detail)
                    if last_judge_run in persists:
                        self.assertIn("do not call check_change again", detail)
                        self.assertIn("tell the person", detail)
                    else:
                        self.assertIn("call check_change once more", detail)
                    if stage == "Sealed":
                        self.assertEqual(waited["behaviours"], BEHAVIOURS)
                    self.assertNotIn("made-up server text", json.dumps(waited))

    async def test_a_verdict_for_the_agents_own_head_comes_without_the_detail_of_a_later_run_that_judged_nothing(self) -> None:
        self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
        self.fake.judge_result = FAILED_JUDGE
        head = self.push_branch("own-verdict", "def transfer(a, b, amount):\n    return a, b\n")
        async with self.client() as client:
            payload(await client.call_tool("check_change", {"task": TASK}))
            # A later run, for another head of the linked pull request, judged nothing; the agent's verdict stands.
            self.fake.tasks[TASK].last_judge_run = "WrapperState"
            own = payload(await wait_past_questions(client))
            self.fake.tasks[TASK] = FakeTask("Judged", {**FAILED_JUDGE, "head_commit": EARLIER_HEAD}, last_judge_run="CapReached")
            not_own = payload(await wait_past_questions(client))
            self.fake.tasks[TASK] = FakeTask("Sealed", SEAL, last_judge_run="VaultJobFailed")
            sealed = payload(await wait_past_questions(client))

        self.assertEqual((own["state"], own["failed_behaviours"], own["certificate"]["head_commit"]), ("Failed", ["Q1"], head))
        self.assertFalse({"last_judge_run", "detail"} & set(own), "the agent's own Failed verdict is acted on, not retried")
        self.assertEqual(
            not_own,
            {
                "task": TASK,
                "stage": "Judged",
                "state": "JudgeRunFailed",
                "last_judge_run": "CapReached",
                "detail": JUDGE_RUN_DETAIL[JudgeRunState.CapReached],
            },
        )
        self.assertEqual((sealed["last_judge_run"], sealed["detail"]), ("VaultJobFailed", JUDGE_RUN_DETAIL[JudgeRunState.VaultJobFailed]))

    async def test_an_ending_or_last_judge_run_this_connector_does_not_know_gives_no_detail(self) -> None:
        status = ("GET", f"/connector/tasks/{TASK}")
        unknown = ("MadeUpStateAddedLater", None, 7, ["Result"])
        for value in unknown:
            with self.subTest(value=value):
                self.fake.forced = {status: (200, {"task": TASK, "stage": "Ended", "result": None, "ending": value, "last_judge_run": "NotRun"})}
                async with self.client() as client:
                    ended = payload(await wait_past_questions(client))
                self.fake.forced = {
                    status: (200, {"task": TASK, "stage": "Sealed", "result": SEAL, "ending": "NotEnded", "last_judge_run": value})
                }
                async with self.client() as client:
                    sealed = payload(await wait_past_questions(client))

                self.assertEqual(ended, {"task": TASK, "stage": "Ended"})
                self.assertEqual((sealed["stage"], sealed["behaviours"]), ("Sealed", BEHAVIOURS))
                self.assertFalse({"last_judge_run", "ending", "detail"} & set(sealed))
                self.assertNotIn("MadeUpStateAddedLater", json.dumps([ended, sealed]))

    async def test_a_server_that_sends_no_ending_or_last_judge_run_is_answered_as_before(self) -> None:
        self.fake.sends_run_states = False
        self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
        self.fake.judge_run = JudgeRun.FailsBeforeResult
        head = self.push_branch("old-server", "def transfer(a, b, amount):\n    return a - amount, b + amount\n\n")
        async with self.client() as client:
            payload(await client.call_tool("check_change", {"task": TASK}))
            sealed = payload(await wait_past_questions(client))
            self.fake.tasks[TASK] = FakeTask("Judged", {**FAILED_JUDGE, "head_commit": EARLIER_HEAD}, last_judge_run="VaultJobFailed")
            judged = payload(await wait_past_questions(client))
            self.fake.tasks[TASK] = FakeTask("Ended", START, ending="VaultRunEndedWithoutResult")
            ended = payload(await wait_past_questions(client))

        self.assertEqual((sealed["stage"], sealed["behaviours"]), ("Sealed", BEHAVIOURS))
        self.assertFalse({"last_judge_run", "ending", "detail"} & set(sealed))
        self.assertEqual(
            judged,
            {
                "task": TASK,
                "stage": "Judged",
                "state": "JudgeRunFailed",
                "detail": f"The verdict Blamingo holds is not for your change {head}; call check_change again to have it judged.",
            },
        )
        self.assertEqual(ended, {"task": TASK, "stage": "Ended"})

    async def test_an_ended_task_gives_why_it_ended_in_a_fixed_sentence_and_never_the_servers_text(self) -> None:
        cases = {
            "Result": (
                {"state": "NoAttemptLeft", "task": TASK, "attempts_used": 5, "attempts_left": 0, "reason": "made-up server text"},
                {"state": "NoAttemptLeft", "attempts_used": 5, "attempts_left": 0},
            ),
            "VaultRunEndedWithoutResult": ({**SEAL, "reason": "made-up server text"}, {}),
            "VaultJobFailed": (None, {}),
            "TicketNotConfirmed": ({**START, "reason": "made-up server text"}, {}),
            "PullRequestMerged": (None, {}),
            "PullRequestClosed": (None, {}),
        }
        self.assertEqual({ending.value for ending in ENDING_DETAIL}, set(cases))
        for ending, (result, kept) in cases.items():
            with self.subTest(ending=ending):
                self.fake.tasks[TASK] = FakeTask("Ended", result, ending=ending)
                async with self.client() as client:
                    waited = payload(await wait_past_questions(client))

                detail = ENDING_DETAIL[TaskEnding(ending)]
                self.assertEqual(waited, {"task": TASK, "stage": "Ended", **kept, "ending": ending, "detail": detail})
                for words in ("The task ended", "do not call check_change again", "tell the person"):
                    self.assertIn(words, detail)
                if ending in ("PullRequestMerged", "PullRequestClosed"):
                    for words in ("pull request", "start_task", "Blamingo-Task"):
                        self.assertIn(words, detail)
                self.assertNotIn("made-up server text", json.dumps(waited))

    async def test_a_verdict_the_sealed_tests_could_not_reach_says_whose_doing_it_is_and_what_to_do(self) -> None:
        # No head is posted in this connector, so the verdict shown may be for any head and its cause is told.
        for cause in (*CHANGE_CAUSES, *SETUP_CAUSES):
            with self.subTest(cause=cause):
                self.fake.tasks[TASK] = FakeTask("Judged", could_not_run(cause), last_judge_run="ResultRead")
                async with self.client() as client:
                    waited = payload(await wait_past_questions(client))

                detail = waited["detail"]
                self.assertEqual((waited["state"], waited["cause"]), (could_not_run(cause)["state"], cause))
                self.assertEqual(waited["certificate"]["cause"], cause)
                self.assertNotIn("last_judge_run", waited)
                if cause in SETUP_CAUSES:
                    for words in ("Blamingo could not judge your change", "tell the person", "only if the person asks"):
                        self.assertIn(words, detail)
                    self.assertIn("do not change your code", detail.lower())
                else:
                    for words in ("your change's doing", "call check_change again"):
                        self.assertIn(words, detail)
                    self.assertNotIn("could not judge", detail)

    async def test_the_cause_of_the_agents_own_verdict_is_told_and_a_detail_on_whether_to_judge_again_wins(self) -> None:
        self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
        self.fake.judge_result = could_not_run("SubjectDidNotStart")
        self.push_branch("setup-fault", "def transfer(a, b, amount):\n    return a - amount, b + amount\n\n")
        async with self.client() as client:
            payload(await client.call_tool("check_change", {"task": TASK}))
            own = payload(await wait_past_questions(client))
        self.assertEqual(own["cause"], "SubjectDidNotStart")
        self.assertIn("Blamingo could not judge your change", own["detail"])

        overruled = {
            "an ended task": FakeTask("Ended", could_not_run("CollectionFailedOnChange"), ending="PullRequestClosed"),
            "a later run that judged nothing for a cause that persists": FakeTask(
                "Judged", could_not_run("CollectionFailedOnChange"), last_judge_run="CapReached"
            ),
        }
        for case, task in overruled.items():
            with self.subTest(case=case):
                self.fake.tasks[TASK] = task
                async with self.client() as client:
                    waited = payload(await wait_past_questions(client))

                self.assertNotIn("cause", waited)
                self.assertIn("do not call check_change again", waited["detail"])

    async def test_a_cause_this_connector_does_not_name_reaches_the_agent_as_no_cause_and_no_detail(self) -> None:
        hidden = "def test_hidden_sum_kept(): assert transfer(1, 2, 3) == (-2, 5)"
        for cause in ("Ran", "NotGiven", "MadeUpCauseAddedLater", hidden, 7, None):
            with self.subTest(cause=cause):
                result = {**could_not_run(cause), "certificate": CERTIFICATE}
                self.fake.tasks[TASK] = FakeTask("Judged", result, last_judge_run="ResultRead")
                async with self.client() as client:
                    waited = payload(await wait_past_questions(client))

                self.assertFalse({"cause", "detail"} & set(waited))
                self.assertNotIn("hidden_sum_kept", json.dumps(waited))

    async def test_while_a_change_is_judging_wait_gives_only_the_stage_and_nothing_of_the_earlier_result(self) -> None:
        self.fake.tasks[TASK] = FakeTask("Judged", {**FAILED_JUDGE, "head_commit": EARLIER_HEAD})
        self.fake.judge_run = JudgeRun.StaysRunning
        head = self.push_branch("running", "def transfer(a, b, amount):\n    return a - amount, b + amount\n\n")
        async with self.client(wait_seconds=0.2) as client:
            payload(await client.call_tool("check_change", {"task": TASK}))
            running = payload(await wait_past_questions(client))
            self.fake.tasks[TASK] = FakeTask("Judged", self.fake.judged(head))
            judged = payload(await wait_past_questions(client))

        self.assertEqual(running, {"task": TASK, "stage": "Judging"})
        self.assertEqual((judged["verdict"], judged["certificate"]["head_commit"]), ("Passed", head))

    async def test_an_ended_result_with_a_verdict_or_certificate_for_another_head_is_judge_run_failed(self) -> None:
        cases = {
            "a verdict for an earlier head": ({**FAILED_JUDGE, "state": "MadeUpEnding", "head_commit": EARLIER_HEAD}, "JudgeRunFailed"),
            "a certificate for an earlier head": (
                {"state": "MadeUpEnding", "certificate": {**CERTIFICATE, "head_commit": EARLIER_HEAD}},
                "JudgeRunFailed",
            ),
            "no verdict and no certificate": ({"state": "NoAttemptLeft", "attempts_used": 5, "attempts_left": 0}, "NoAttemptLeft"),
        }
        self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
        self.fake.judge_run = JudgeRun.StaysRunning
        self.push_branch("ended", "def transfer(a, b, amount):\n    return a - amount, b + amount\n\n")
        async with self.client() as client:
            payload(await client.call_tool("check_change", {"task": TASK}))
            for case, (result, state) in cases.items():
                with self.subTest(case=case):
                    self.fake.tasks[TASK] = FakeTask("Ended", result, ending="Result")
                    waited = payload(await wait_past_questions(client))
                    self.assertEqual((waited["stage"], waited["state"]), ("Ended", state))
                    self.assertNotIn("verdict", waited)
                    # An ended task takes no change, so the agent is never told to call check_change again.
                    self.assertEqual((waited["ending"], waited["detail"]), ("Result", ENDING_DETAIL[TaskEnding.Result]))

    async def test_a_result_is_for_its_own_head_commit_else_its_certificates_and_with_neither_for_no_change(self) -> None:
        self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
        self.fake.judge_run = JudgeRun.StaysRunning
        head = self.push_branch("which-head", "def transfer(a, b, amount):\n    return a - amount, b + amount\n\n")
        uncertified = {key: value for key, value in FAILED_JUDGE.items() if key != "certificate"}
        changed = {"state": "WorkspaceChangedDuringRun", "attempts_used": 2, "attempts_left": 3}
        cases = {
            "its own head_commit is the posted head": ({**changed, "head_commit": head}, "WorkspaceChangedDuringRun"),
            "its own head_commit is another head": ({**FAILED_JUDGE, "head_commit": EARLIER_HEAD}, "JudgeRunFailed"),
            "its own head_commit wins over the certificate's": (
                {**FAILED_JUDGE, "head_commit": EARLIER_HEAD, "certificate": {**CERTIFICATE, "head_commit": head}},
                "JudgeRunFailed",
            ),
            "only the certificate names the posted head": (
                {**FAILED_JUDGE, "certificate": {**CERTIFICATE, "head_commit": head}},
                "Failed",
            ),
            "only the certificate names another head": (FAILED_JUDGE, "JudgeRunFailed"),
            "neither names a head": (uncertified, "JudgeRunFailed"),
        }
        async with self.client() as client:
            payload(await client.call_tool("check_change", {"task": TASK}))
            for case, (result, state) in cases.items():
                with self.subTest(case=case):
                    self.fake.tasks[TASK] = FakeTask("Judged", result)
                    waited = payload(await wait_past_questions(client))
                    self.assertEqual(waited["state"], state)
                    if state == "JudgeRunFailed":
                        self.assertEqual(set(waited), {"task", "stage", "state", "detail"})
                        self.assertIn(head, waited["detail"])

    async def test_a_head_its_pull_request_had_judged_is_the_agents_change_while_it_is_the_pushed_head(self) -> None:
        self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
        first = self.push_branch("pull-request", "def transfer(a, b, amount):\n    return a, b\n")
        async with self.client() as client:
            payload(await client.call_tool("check_change", {"task": TASK}))
            (self.work / "bank.py").write_text("def transfer(a, b, amount):\n    return a - amount, b + amount\n")
            git(self.work, "commit", "-am", "second change")
            git(self.work, "push", "origin", "pull-request")
            second = git(self.work, "rev-parse", "HEAD")
            self.fake.tasks[TASK] = FakeTask("Judging", self.fake.judged(first))
            refused = await client.call_tool("check_change", {"task": TASK})
            self.fake.tasks[TASK] = FakeTask("Judged", self.fake.judged(second))
            pushed = payload(await wait_past_questions(client))
            (self.work / "bank.py").write_text("def transfer(a, b, amount):\n    return b, a\n")
            git(self.work, "commit", "-am", "third change, not pushed")
            not_pushed = payload(await wait_past_questions(client))

        self.assertIn("WrongStage", seen(refused))
        self.assertEqual((pushed["verdict"], pushed["certificate"]["head_commit"]), ("Passed", second))
        self.assertEqual(not_pushed["state"], "JudgeRunFailed")
        self.assertIn(first, not_pushed["detail"])

    async def test_a_wait_with_no_head_posted_in_this_connector_gives_the_judged_result_as_it_is(self) -> None:
        self.fake.tasks[TASK] = FakeTask("Judged", FAILED_JUDGE)
        async with self.client() as client:
            result = payload(await wait_past_questions(client))

        self.assertEqual(
            (result["verdict"], result["failed_behaviours"], result["certificate"]),
            ("Failed", ["Q1"], FAILED_JUDGE["certificate"]),
        )

    async def test_the_token_comes_from_the_given_file_and_never_reaches_a_tool_result(self) -> None:
        async with self.client(Form("accept", YES)) as client:
            results = [
                await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}),
                await wait_past_questions(client),
                await client.call_tool("check_change", {"task": TASK}),
                await client.call_tool("wait", {"task": "t20261203-9"}),
            ]
            self.token_file.write_text("made-up-wrong-token\n")
            refused = await wait_past_questions(client)
            requests_made = len(self.fake.requests)
            self.token_file.unlink()
            missing = await client.call_tool("start_task", {"ticket": "Add transfer between accounts."})

        self.assertIn("TaskNotFound", seen(results[-1]))
        self.assertTrue(refused.is_error)
        self.assertIn("TokenRefused", seen(refused))
        self.assertTrue(missing.is_error)
        self.assertIn("TokenMissing", seen(missing))
        self.assertEqual(len(self.fake.requests), requests_made, "no request is sent without a token")
        self.assertEqual({r.authorization for r in self.fake.requests[:-1]}, {f"Bearer {TOKEN}"})
        for result in [*results, refused, missing]:
            self.assertNotIn(TOKEN, seen(result))
            self.assertNotIn("made-up-wrong-token", seen(result))
        with mock.patch.dict(os.environ, {"BLAMINGO_SERVER": self.fake.url, "BLAMINGO_TOKEN_FILE": ""}):
            self.assertEqual(Settings.from_environment().token_file, Path.home() / ".config" / "blamingo-connector" / "token")
        with mock.patch.dict(os.environ, {"BLAMINGO_SERVER": self.fake.url, "BLAMINGO_TOKEN_FILE": str(self.token_file)}):
            self.assertEqual(Settings.from_environment().token_file, self.token_file)

    async def test_an_answer_outside_the_contract_is_refused_and_none_of_its_text_reaches_the_agent(self) -> None:
        hidden = f"def test_hidden_sum_kept(): assert transfer(1, 2, 3) == (-2, 5)  # Bearer {TOKEN}"
        start = ("POST", "/connector/tasks")
        status = ("GET", f"/connector/tasks/{TASK}")
        answers = {
            "a failure whose body holds test text": (start, (500, {"error": hidden}), "ServerFailed"),
            "a refusal whose body holds test text": (start, (409, {"error": hidden}), "WrongStage"),
            "a task id that is not the contract's form": (start, (202, {"task": hidden, "stage": "Reading"}), "ServerFailed"),
            "a stage not on the contract's list": (start, (202, {"task": TASK, "stage": hidden}), "ServerFailed"),
            "a task whose stage is not on the list": (status, (200, {"task": TASK, "stage": hidden, "result": None}), "ServerFailed"),
        }
        self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
        for case, (route, answer, refusal) in answers.items():
            with self.subTest(case=case):
                self.fake.forced = {route: answer}
                async with self.client() as client:
                    if route == start:
                        result = await client.call_tool("start_task", {"ticket": "Add transfer between accounts."})
                    else:
                        result = await wait_past_questions(client)

                self.assertTrue(result.is_error)
                self.assertIn(f"{refusal}: ", seen(result))
                for words in ("test_hidden_sum_kept", "assert", TOKEN):
                    self.assertNotIn(words, seen(result))

    async def test_start_task_takes_the_named_base_branch_and_refuses_one_origin_lacks(self) -> None:
        release = self.push_branch("release", "def transfer(a, b, amount):\n    raise NotImplementedError\n")
        git(self.work, "checkout", "main")
        async with self.client() as client:
            started = await client.call_tool("start_task", {"ticket": "Add transfer.", "base_branch": "release"})
            missing = await client.call_tool("start_task", {"ticket": "Add transfer.", "base_branch": "no-such-branch"})

        payload(started)
        self.assertEqual([body["base"] for body in self.fake.posted("/connector/tasks")], [release])
        self.assertTrue(missing.is_error)
        self.assertIn("BranchNotFound", seen(missing))

    async def test_start_task_refused_for_the_repo_says_a_token_is_for_one_repo_and_names_the_clones_repo(self) -> None:
        repo = gitremote.origin_repo(self.work)
        server_text = "this token is for another repo"
        refusals = {
            404: ("TokenForAnotherRepo", (repo, "one repo", "BLAMINGO_TOKEN_FILE", "Tell the person")),
            400: ("TaskRefused", ("ticket", "shape")),
        }
        for status, (refusal, words) in refusals.items():
            with self.subTest(status=status):
                self.fake.forced = {("POST", "/connector/tasks"): (status, {"error": server_text})}
                async with self.client() as client:
                    result = await client.call_tool("start_task", {"ticket": "Add transfer between accounts."})

                self.assertTrue(result.is_error)
                self.assertIn(f"{refusal}: ", seen(result))
                for word in words:
                    self.assertIn(word, seen(result))
                for wrong in ("TaskNotFound", "TaskIdRefused", "task id", server_text):
                    self.assertNotIn(wrong, seen(result))

    async def test_an_ended_task_gives_its_state_without_asking_the_person(self) -> None:
        self.fake.start_stage = "Ended"
        self.fake.start_result = {"state": "RepoNotAllowed", "task": TASK}
        form = Form("accept", {})
        async with self.client(form) as client:
            payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
            waited = payload(await wait_past_questions(client))

        self.assertEqual(
            waited,
            {"task": TASK, "stage": "Ended", "state": "RepoNotAllowed", "ending": "Result", "detail": ENDING_DETAIL[TaskEnding.Result]},
        )
        self.assertEqual(form.shown, [])

    async def test_a_change_sent_before_the_seal_is_refused_as_wrong_stage(self) -> None:
        async with self.client() as client:
            payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
            result = await client.call_tool("check_change", {"task": TASK})

        self.assertTrue(result.is_error)
        self.assertIn("WrongStage", seen(result))

    async def test_a_client_without_elicitation_is_refused_and_no_answer_is_sent_also_with_no_question(self) -> None:
        for case, start in (("questions", START), ("no question", {**START, "questions": []})):
            with self.subTest(case=case):
                self.fake.start_result = start
                async with self.client() as client:
                    payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
                    result = await wait_past_questions(client)

                self.assertTrue(result.is_error)
                self.assertIn("ElicitationUnsupported", seen(result))
                self.assertEqual(self.fake.posted("/answers"), [])
                self.assertEqual(self.fake.tasks[TASK].stage, "WaitingForAnswers")

    async def test_at_the_protocol_version_claude_code_speaks_the_form_reaches_the_person_and_the_task_runs_to_sealed(self) -> None:
        form = Form("accept", ANSWERED)
        async with self.client(form, mode=CLAUDE_CODE_PROTOCOL) as client:
            payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
            waited = payload(await wait_past_questions(client))

        self.assertEqual(len(form.shown), 1)
        self.assertEqual(form.shown[0]["required"], ["ticket", "q1", "q2"])
        self.assertEqual(self.fake.posted("/answers"), [POSTED_ANSWERS])
        self.assertEqual(waited["stage"], "Sealed")
        self.assertEqual(waited["behaviours"], BEHAVIOURS)

    async def test_a_reply_counts_only_for_the_form_the_person_was_shown(self) -> None:
        reply = {"questions": types.ElicitResult(action="accept", content=ANSWERED)}
        async with self.client(Form("accept", ANSWERED), mode=CLAUDE_CODE_PROTOCOL) as client:

            async def wait(responses: Any = None, state: str | None = None) -> Any:
                return await client.session.call_tool(
                    "wait", {"task": TASK}, input_responses=responses, request_state=state, allow_input_required=True
                )

            payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
            self.assertIn("form_text", payload(await wait()))
            first = await wait()
            self.assertIsInstance(first, types.InputRequiredResult)
            self.assertEqual(first.input_requests["questions"].params.requested_schema["required"], ["ticket", "q1", "q2"])

            no_state = await wait(reply)
            self.assertIsInstance(no_state, types.InputRequiredResult)

            started = self.fake.tasks[TASK].result
            self.fake.tasks[TASK].result = {**started, "questions": started["questions"][:1]}
            self.assertIn("form_text", payload(await wait(reply, first.request_state)), "changed questions go to the chat first")
            changed = await wait(reply, first.request_state)
            self.assertIsInstance(changed, types.InputRequiredResult)
            self.assertEqual(changed.input_requests["questions"].params.requested_schema["required"], ["ticket", "q1"])
            self.fake.tasks[TASK].result = started

            with self.assertRaises(MCPError):
                await wait(reply, first.request_state + "made-up")

            not_a_form_reply = await wait({"questions": types.ListRootsResult(roots=[])}, first.request_state)
            self.assertTrue(not_a_form_reply.is_error)
            self.assertIn("FormNotShown: ", seen(not_a_form_reply))
            self.assertEqual(self.fake.posted("/answers"), [], "no reply but one to the form shown is posted")

            answered = await wait(reply, first.request_state)

        self.assertEqual(self.fake.posted("/answers"), [POSTED_ANSWERS])
        self.assertEqual(payload(answered)["stage"], "Sealed")

    async def test_a_reply_after_ten_minutes_is_still_taken_and_one_after_twelve_hours_is_refused_by_the_sdk(self) -> None:
        reply = {"questions": types.ElicitResult(action="accept", content=ANSWERED)}

        def clock_moved(seconds: float) -> Any:
            return mock.patch.object(request_state, "time", SimpleNamespace(time=lambda: time.time() + seconds))

        async with self.client(Form("accept", ANSWERED), mode=CLAUDE_CODE_PROTOCOL) as client:
            payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
            self.assertIn("form_text", payload(await client.session.call_tool("wait", {"task": TASK})))
            first = await client.session.call_tool("wait", {"task": TASK}, allow_input_required=True)
            self.assertIsInstance(first, types.InputRequiredResult)

            with clock_moved(12 * 3600 + 1), self.assertRaises(MCPError) as expired:
                await client.session.call_tool(
                    "wait", {"task": TASK}, input_responses=reply, request_state=first.request_state, allow_input_required=True
                )
            self.assertEqual(str(expired.exception), "Invalid or expired requestState")
            self.assertEqual(self.fake.posted("/answers"), [])

            with clock_moved(11 * 60):
                answered = await client.session.call_tool(
                    "wait", {"task": TASK}, input_responses=reply, request_state=first.request_state, allow_input_required=True
                )

        self.assertEqual(self.fake.posted("/answers"), [POSTED_ANSWERS])
        self.assertEqual(payload(answered)["stage"], "Sealed")

    async def test_while_the_seal_runs_wait_gives_the_servers_stage_and_nothing_of_the_start_result(self) -> None:
        self.fake.seal_run = SealRun.StaysRunning
        reply = {"questions": types.ElicitResult(action="accept", content=ANSWERED)}
        async with self.client(Form("accept", ANSWERED), mode=CLAUDE_CODE_PROTOCOL, wait_seconds=0.2) as client:

            async def wait(responses: Any = None, state: str | None = None) -> Any:
                return await client.session.call_tool(
                    "wait", {"task": TASK}, input_responses=responses, request_state=state, allow_input_required=True
                )

            payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
            self.assertIn("form_text", payload(await wait()))
            first = await wait()
            again = await wait()
            self.assertIsInstance(first, types.InputRequiredResult)
            self.assertIsInstance(again, types.InputRequiredResult)
            self.assertEqual((self.fake.tasks[TASK].stage, self.fake.posted("/answers")), ("WaitingForAnswers", []))

            sealing = payload(await wait(reply, again.request_state))
            self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
            sealed = payload(await wait())

        self.assertEqual(self.fake.posted("/answers"), [POSTED_ANSWERS])
        self.assertEqual(sealing, {"task": TASK, "stage": "Sealing"})
        self.assertEqual((sealed["stage"], sealed["behaviours"]), ("Sealed", BEHAVIOURS))

    async def test_after_posting_the_answers_wait_gives_the_stage_of_the_servers_last_answer_never_one_it_assumed(self) -> None:
        self.fake.seal_run = SealRun.StaysRunning
        take = self.fake.answer
        for polls_held, last_stage in ((3, "Sealing"), (None, "WaitingForAnswers")):
            with self.subTest(polls_held=polls_held):
                given: list[str] = []
                after_answers: list[int] = []

                def slow_to_move(method: str, path: str, authorization: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
                    if method == "GET" and after_answers:
                        if after_answers[0] == polls_held:
                            self.fake.tasks[TASK].stage = "Sealing"
                        after_answers[0] += 1
                    status, reply = take(method, path, authorization, body)
                    if method == "POST" and path.endswith("/answers"):
                        self.fake.tasks[TASK].stage = "WaitingForAnswers"
                        after_answers.append(0)
                    if method == "GET":
                        given.append(reply["stage"])
                    return status, reply

                self.fake.answer = slow_to_move
                async with self.client(Form("accept", ANSWERED), mode=CLAUDE_CODE_PROTOCOL, wait_seconds=0.3) as client:
                    payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
                    waited = payload(await wait_past_questions(client))

                self.assertEqual(waited["stage"], given[-1])
                self.assertEqual(waited["stage"], last_stage)
                if last_stage == "Sealing":
                    self.assertEqual(waited, {"task": TASK, "stage": "Sealing"})

    async def test_a_task_ended_by_a_seal_run_without_a_result_gives_nothing_of_the_start_result(self) -> None:
        self.fake.seal_run = SealRun.FailsBeforeResult
        async with self.client(Form("accept", ANSWERED), mode=CLAUDE_CODE_PROTOCOL) as client:
            payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
            waited = payload(await wait_past_questions(client))

        self.assertEqual(self.fake.tasks[TASK].result, START, "the server keeps the start result")
        self.assertEqual(
            waited,
            {
                "task": TASK,
                "stage": "Ended",
                "ending": "VaultRunEndedWithoutResult",
                "detail": ENDING_DETAIL[TaskEnding.VaultRunEndedWithoutResult],
            },
        )

    async def test_a_token_file_setting_that_is_relative_or_inside_a_git_working_tree_stops_the_connector_at_start(self) -> None:
        (self.work / "sub").mkdir()
        for value in ("token", "./made-up/token", str(self.work / "token"), str(self.work / "sub" / "token")):
            with self.subTest(value=value), mock.patch.dict(
                os.environ, {"BLAMINGO_SERVER": self.fake.url, "BLAMINGO_TOKEN_FILE": value}
            ):
                with self.assertRaises(SystemExit) as stopped:
                    Settings.from_environment()
                self.assertIn("BLAMINGO_TOKEN_FILE", str(stopped.exception.code))

    async def test_a_client_that_does_not_take_the_form_is_refused_by_name_without_its_own_error(self) -> None:
        async def refuses(context: Any, params: types.ElicitRequestParams) -> types.ErrorData:
            return types.ErrorData(code=-32600, message="made-up client error: no back-channel for the form")

        async with Client(
            build_server(
                Settings(self.fake.url, self.token_file, self.work, "made-up-agent", "made-up-model", wait_seconds=10, poll_seconds=0)
            ),
            mode="legacy",
            elicitation_callback=refuses,
        ) as client:
            payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
            result = await wait_past_questions(client)

        self.assertTrue(result.is_error)
        self.assertIn("FormNotShown: The editor did not show the person Blamingo's form", seen(result))
        self.assertNotIn("made-up client error", seen(result))
        self.assertEqual(self.fake.posted("/answers"), [])


if __name__ == "__main__":
    unittest.main()
