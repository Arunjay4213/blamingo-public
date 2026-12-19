"""Independent probes of the connector, with inputs its implementer did not see (issue #356)."""

import socket
import threading
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from mcp import Client

from blamingo_connector.server import Settings, build_server
from tests.fake_blamingo import TASK, FakeTask, git
from tests import test_tools as frozen
from tests.test_tools import JUDGE, SEAL, START, TOKEN, Form, payload, seen

HIDDEN = "def test_probe_secret(): assert transfer(9, 9, 9) == (0, 18)"


class _RawServer:
    """A TCP server that answers every connection with `reply` and records what it was sent."""

    def __init__(self, reply: bytes) -> None:
        self.reply = reply
        self.received: list[bytes] = []
        self._socket = socket.create_server(("127.0.0.1", 0))
        self._socket.settimeout(0.1)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._socket.getsockname()[1]}"

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                connection, _ = self._socket.accept()
            except TimeoutError:
                continue
            with connection:
                connection.settimeout(2)
                try:
                    self.received.append(connection.recv(65536))
                    connection.sendall(self.reply)
                except OSError:
                    pass

    def close(self) -> None:
        self._stop.set()
        self._thread.join()
        self._socket.close()


class _Recorder(BaseHTTPRequestHandler):
    seen_authorizations: list[str] = []

    def _record(self) -> None:
        type(self).seen_authorizations.append(self.headers.get("Authorization", ""))
        data = b'{"task": "t20261203-1", "stage": "Reading"}'
        self.send_response(202)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self._record()

    def do_POST(self) -> None:
        self._record()

    def log_message(self, *args: object) -> None:
        pass


class Probes(unittest.IsolatedAsyncioTestCase):
    setUp = frozen.ConnectorTools.setUp
    client = frozen.ConnectorTools.client
    push_branch = frozen.ConnectorTools.push_branch

    def client_for(self, server: str, form: Form | None = None) -> Client:
        settings = Settings(
            server=server,
            token_file=self.token_file,
            repo_dir=self.work,
            agent="made-up-agent",
            model="made-up-model",
            wait_seconds=2,
            poll_seconds=0,
        )
        return Client(build_server(settings), mode="legacy", elicitation_callback=form)

    async def test_probe_a_server_that_echoes_the_token_in_a_listed_key_does_not_pass_it_to_the_agent(self) -> None:
        self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
        self.fake.judge_result = {
            **JUDGE,
            "feedback": f"Your request carried Bearer {TOKEN}.",
            "failed_behaviours": [f"R1 {TOKEN}"],
            "proofs": [{"behaviour": "R1", "level": "Proved", "detail": f"token {TOKEN}"}],
        }
        self.push_branch("probe-echo", "def transfer(a, b, amount):\n    return a - amount, b + amount\n\n\n")
        async with self.client() as client:
            payload(await client.call_tool("check_change", {"task": TASK}))
            result = await client.call_tool("wait", {"task": TASK})

        self.assertNotIn(TOKEN, seen(result), "the scope says the token never appears in a tool result")

    async def test_probe_a_status_line_outside_http_does_not_pass_its_text_to_the_agent(self) -> None:
        raw = _RawServer(f"XTTP/1.1 200 {HIDDEN} Bearer {TOKEN}\r\n\r\n".encode())
        self.addCleanup(raw.close)
        async with self.client_for(raw.url) as client:
            result = await client.call_tool("start_task", {"ticket": "Add transfer between accounts."})

        self.assertTrue(result.is_error)
        for words in ("test_probe_secret", "assert", TOKEN):
            self.assertNotIn(words, seen(result))
        self.assertRegex(seen(result), r"(ServerFailed|ServerUnreachable): ", "a broken answer is a named refusal")

    async def test_probe_a_token_file_with_a_second_line_never_puts_the_token_in_a_tool_result(self) -> None:
        self.token_file.write_text(f"{TOKEN}\nsaved on 2026-12-03\n")
        async with self.client() as client:
            result = await client.call_tool("start_task", {"ticket": "Add transfer between accounts."})

        self.assertNotIn(TOKEN, seen(result))
        if result.is_error:
            self.assertRegex(seen(result), r"(TokenMissing|TokenRefused): ", "a token file the connector cannot use is a named refusal")

    async def test_probe_a_choice_named_like_the_forms_own_options_never_turns_the_persons_pick_into_that_choice(self) -> None:
        cases = {
            "a choice named No answer": ("No answer", {"q1": "No answer"}, {"question": "q1", "no_answer": True}),
            "a choice named Something else": (
                "Something else",
                {"q1": "Something else", "q1_words": "Ask the bank first."},
                {"question": "q1", "words": "Ask the bank first."},
            ),
        }
        for case, (text, content, wanted) in cases.items():
            with self.subTest(case=case):
                self.fake.start_result = {
                    **START,
                    "questions": [
                        {"id": "q1", "kind": "Disagreed", "topic": "Overdraft", "choices": [{"id": "q1c1", "text": text}]},
                    ],
                }
                form = Form("accept", {**frozen.YES, **content})
                async with self.client(form) as client:
                    payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
                    waited = await client.call_tool("wait", {"task": TASK})

                posted = self.fake.posted("/answers")
                if posted:
                    self.assertEqual(posted[-1], frozen.confirmed(wanted), "the person meant the form's own option")
                else:
                    self.assertIn("ServerFailed", seen(waited), "or the form is refused before it is shown")
                self.fake.requests.clear()

    async def test_probe_extra_tool_arguments_cannot_give_answers_or_a_head(self) -> None:
        async with self.client() as client:
            payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
            await client.call_tool(
                "wait", {"task": TASK, "answers": {"answers": [{"question": "q1", "choice": "q1c1"}]}, "q1": "It raises an error."}
            )
            self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
            (self.work / "bank.py").write_text("def transfer(a, b, amount):\n    return b, a\n")
            git(self.work, "commit", "-am", "not pushed")
            origin_main = git(self.work, "rev-parse", "origin/main")
            changed = await client.call_tool("check_change", {"task": TASK, "head": origin_main})

        self.assertEqual(self.fake.posted("/answers"), [], "no answer is posted without the person's form")
        self.assertTrue(changed.is_error)
        self.assertIn("NotPushed", seen(changed))
        self.assertEqual(self.fake.posted("/changes"), [])

    async def test_probe_a_redirect_never_carries_the_token_to_another_host(self) -> None:
        _Recorder.seen_authorizations = []
        elsewhere = ThreadingHTTPServer(("127.0.0.1", 0), _Recorder)
        threading.Thread(target=elsewhere.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(elsewhere.server_close)
        self.addCleanup(elsewhere.shutdown)
        location = f"http://127.0.0.1:{elsewhere.server_address[1]}/connector/tasks"
        for status in (301, 302, 303, 307, 308):
            with self.subTest(status=status):
                raw = _RawServer(f"HTTP/1.1 {status} Moved\r\nLocation: {location}\r\nContent-Length: 0\r\n\r\n".encode())
                self.addCleanup(raw.close)
                async with self.client_for(raw.url) as client:
                    result = await client.call_tool("start_task", {"ticket": "Add transfer between accounts."})

                self.assertTrue(result.is_error)
                self.assertIn("ServerFailed: ", seen(result))
        self.assertEqual(_Recorder.seen_authorizations, [])

    async def test_probe_nested_and_very_long_unlisted_values_never_reach_the_agent(self) -> None:
        long_hidden = HIDDEN * 2000
        self.fake.start_stage = "Ended"
        self.fake.start_result = {
            "state": "TicketTooLong",
            "task": TASK,
            "requirements": [{"sentence": "Keep the sum.", "kind": {"test": long_hidden}, "test": long_hidden}],
            "questions": [
                {
                    "id": "q1",
                    "topic": "Overdraft",
                    "choices": [{"id": "q1c1", "text": "Raise.", "test": long_hidden}, {"text": ["nested", long_hidden]}],
                    "sealed": long_hidden,
                }
            ],
            "behaviours": [{"name": "R1", "basis": "Stated", "text": "Keep the sum.", "extra": {"deep": [long_hidden]}}],
            "unanswered": [long_hidden, {"topic": "Wording", "test": long_hidden}],
            "unnoticed_edits": [{"path": "bank.py", "first_line": True, "kind": None, "sealed_test": long_hidden}],
            "proofs": [{"behaviour": "R1", "level": "Proved", "detail": "Kept.", "lean_text": long_hidden}],
            long_hidden[:200]: long_hidden,
        }
        async with self.client(Form("accept", {})) as client:
            payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
            result = await client.call_tool("wait", {"task": TASK})

        self.assertNotIn("test_probe_secret", seen(result))
        shown = payload(result)
        self.assertEqual(shown["questions"], [{"topic": "Overdraft", "choices": [{"text": "Raise."}]}])
        self.assertEqual(shown["unnoticed_edits"], [{"path": "bank.py"}], "a boolean is not a line number")

    async def test_probe_a_status_answer_for_another_task_is_refused(self) -> None:
        self.fake.tasks[TASK] = FakeTask("Sealed", SEAL)
        self.fake.forced = {("GET", f"/connector/tasks/{TASK}"): (200, {"task": "t20261203-2", "stage": "Sealed", "result": SEAL})}
        async with self.client() as client:
            result = await client.call_tool("wait", {"task": TASK})

        self.assertTrue(result.is_error)
        self.assertIn("ServerFailed: ", seen(result))

    async def test_probe_questions_not_in_the_contracts_form_show_no_form(self) -> None:
        cases = {
            "an id that is not qN": [{"id": "q1; drop", "topic": "T", "choices": []}],
            "a choice without text": [{"id": "q1", "topic": "T", "choices": [{"id": "q1c1"}]}],
            "no questions key": None,
        }
        for case, questions in cases.items():
            with self.subTest(case=case):
                result_body: dict[str, Any] = {"state": "ReadyForAnswers", "task": TASK}
                if questions is not None:
                    result_body["questions"] = questions
                self.fake.start_result = result_body
                form = Form("accept", {})
                async with self.client(form) as client:
                    payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
                    waited = await client.call_tool("wait", {"task": TASK})

                self.assertTrue(waited.is_error)
                self.assertIn("ServerFailed: ", seen(waited))
                self.assertEqual(form.shown, [])
                self.assertEqual(self.fake.posted("/answers"), [])

    def test_probe_a_server_url_that_is_not_http_stops_the_connector_at_start(self) -> None:
        for value in ("blamingo.example", "file:///etc/passwd", "ftp://host", "http://"):
            with self.subTest(value=value), unittest.mock.patch.dict("os.environ", {"BLAMINGO_SERVER": value}):
                with self.assertRaises(SystemExit) as stopped:
                    Settings.from_environment()
                self.assertIn("BLAMINGO_SERVER", str(stopped.exception.code))


if __name__ == "__main__":
    unittest.main()
