"""The real `foundry.foundry_post`, through the real Anthropic SDK, against a fake Messages endpoint served in this
process on 127.0.0.1, with a made-up key. Nothing leaves the machine, no model is called, and nothing here is a result.
"""

import json
import os
import tempfile
import threading
import unittest
from enum import StrEnum
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from anthropic import AnthropicFoundry

from blamingo_auditor import foundry
from blamingo_auditor.cases import ReplayCalls, ReplayCase, TicketSource, replay
from blamingo_auditor.model import ModelUnreachable, Price, Spend, json_call
from blamingo_auditor.pipeline import ModelCalls
from blamingo_auditor.runner import LocalRunner

MADE_UP_KEY = "made-up-key-0123456789"
PRICE = Price(usd_per_million_input=4.0, usd_per_million_output=20.0)
SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}
BODY_OF_AN_ERROR = "words of the provider that no log may keep"


class Answer(StrEnum):
    FullReply = "FullReply"
    ReadFromTheCache = "ReadFromTheCache"
    BadRequest = "BadRequest"
    Overloaded = "Overloaded"
    StreamDrops = "StreamDrops"


def event(name: str, data: dict) -> bytes:
    return f"event: {name}\ndata: {json.dumps(data)}\n\n".encode()


STREAM = b"".join([
    event("message_start", {"type": "message_start", "message": {
        "id": "msg_made_up", "type": "message", "role": "assistant", "model": "made-up-model", "content": [],
        "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1_000, "output_tokens": 1},
    }}),
    event("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
    event("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": '{"answer": '}}),
    event("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": '"yes"}'}}),
    event("content_block_stop", {"type": "content_block_stop", "index": 0}),
    event("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                            "usage": {"output_tokens": 200}}),
    event("message_stop", {"type": "message_stop"}),
])


CACHE_USAGE = {"input_tokens": 1_000, "output_tokens": 1, "cache_creation_input_tokens": 0,
               "cache_read_input_tokens": 9_000}
STREAM_READ_FROM_THE_CACHE = STREAM.replace(
    json.dumps({"input_tokens": 1_000, "output_tokens": 1}).encode(), json.dumps(CACHE_USAGE).encode(),
)


def error_body(kind: str) -> bytes:
    return json.dumps({"type": "error", "error": {"type": kind, "message": BODY_OF_AN_ERROR}}).encode()


class FakeEndpoint:
    """Answers every request with `answer`, and keeps each request's path, headers and JSON body."""

    def __init__(self, answer: Answer):
        self.answer = answer
        self.requests: list[tuple[str, dict, dict]] = []
        endpoint = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                endpoint.requests.append((self.path, dict(self.headers), body))
                if endpoint.answer is Answer.BadRequest:
                    self.reply(400, "application/json", error_body("invalid_request_error"))
                elif endpoint.answer is Answer.Overloaded:
                    self.reply(529, "application/json", error_body("overloaded_error"), {"retry-after-ms": "1"})
                elif endpoint.answer is Answer.FullReply:
                    self.reply(200, "text/event-stream", STREAM)
                elif endpoint.answer is Answer.ReadFromTheCache:
                    self.reply(200, "text/event-stream", STREAM_READ_FROM_THE_CACHE)
                else:
                    self.reply(200, "text/event-stream", STREAM[: len(STREAM) // 2], length=len(STREAM))

            def reply(self, status: int, content_type: str, body: bytes, headers: dict | None = None,
                      length: int | None = None):
                # A connection kept open would be reset by the client when it ends, which the server prints as an error.
                self.close_connection = True
                self.send_response(status)
                self.send_header("Connection", "close")
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(length if length is not None else len(body)))
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)
                self.wfile.flush()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def settings(self) -> foundry.FoundrySettings:
        return foundry.FoundrySettings(base_url=f"http://127.0.0.1:{self.server.server_port}/anthropic/", api_key=MADE_UP_KEY)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


class FoundryPostTest(unittest.TestCase):
    def endpoint(self, answer: Answer) -> FakeEndpoint:
        endpoint = FakeEndpoint(answer)
        self.addCleanup(endpoint.close)
        return endpoint

    def ask(self, endpoint: FakeEndpoint, spend: Spend) -> str:
        post = foundry.foundry_post(endpoint.settings, "high")
        return json_call(post, "made-up-model", 4_000, PRICE, spend, 1.0, SCHEMA)("the prompt")

    def test_a_full_reply_is_streamed_with_the_effort_beside_the_format_and_its_text_and_spend_come_back(self):
        endpoint = self.endpoint(Answer.FullReply)
        spend = Spend()

        self.assertEqual(self.ask(endpoint, spend), '{"answer": "yes"}')
        [(path, headers, body)] = endpoint.requests
        self.assertEqual(path, "/anthropic/v1/messages")
        self.assertIn(MADE_UP_KEY, headers.values())
        self.assertEqual(body, {
            "model": "made-up-model", "max_tokens": 4_000, "messages": [{"role": "user", "content": "the prompt"}],
            "output_config": {"format": {"type": "json_schema", "schema": SCHEMA}, "effort": "high"}, "stream": True,
        })
        self.assertEqual([(call.input_tokens, call.output_tokens) for call in spend.calls], [(1_000, 200)])

    def test_a_400_is_not_tried_again_and_is_unreachable_with_its_status_and_without_its_body(self):
        endpoint = self.endpoint(Answer.BadRequest)
        spend = Spend()

        with self.assertRaises(ModelUnreachable) as raised:
            self.ask(endpoint, spend)
        self.assertEqual(raised.exception.http_status, 400)
        self.assertIn("BadRequestError", str(raised.exception))
        self.assertNotIn(BODY_OF_AN_ERROR, str(raised.exception))
        self.assertEqual((len(endpoint.requests), spend.calls), (1, ()))

    def test_a_529_is_tried_twice_more_by_the_sdk_and_then_is_unreachable_with_its_status(self):
        endpoint = self.endpoint(Answer.Overloaded)
        spend = Spend()

        with self.assertRaises(ModelUnreachable) as raised:
            self.ask(endpoint, spend)
        self.assertEqual(raised.exception.http_status, 529)
        self.assertNotIn(BODY_OF_AN_ERROR, str(raised.exception))
        self.assertEqual((len(endpoint.requests), spend.calls), (3, ()))

    def test_a_stream_that_drops_mid_reply_is_unreachable_with_no_status_and_nothing_recorded(self):
        endpoint = self.endpoint(Answer.StreamDrops)
        spend = Spend()

        with self.assertRaises(ModelUnreachable) as raised:
            self.ask(endpoint, spend)
        self.assertIsNone(raised.exception.http_status)
        self.assertEqual((len(endpoint.requests), spend.calls), (1, ()))

    def test_the_key_file_gives_the_url_the_sdk_itself_makes_of_the_resource(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "foundry.env"
            path.write_text(f"ANTHROPIC_FOUNDRY_RESOURCE=made-up-resource\nANTHROPIC_FOUNDRY_API_KEY={MADE_UP_KEY}\n")
            os.chmod(path, 0o600)
            settings = foundry.read_settings(path)

        sdk = AnthropicFoundry(resource="made-up-resource", api_key=MADE_UP_KEY)
        self.assertEqual((settings.base_url, settings.api_key), (str(sdk.base_url), MADE_UP_KEY))

    def test_the_three_readings_are_sent_as_one_cached_block_each_and_their_cache_reads_are_priced(self):
        endpoint = self.endpoint(Answer.ReadFromTheCache)
        spend = Spend()
        ask = json_call(foundry.foundry_post(endpoint.settings, "high"), "made-up-model", 4_000, foundry.OPUS_5_5,
                        spend, 10.0, SCHEMA, repeats=3)

        self.assertEqual([ask("the prompt") for _ in range(3)], ['{"answer": "yes"}'] * 3)
        expected = {
            "model": "made-up-model", "max_tokens": 4_000,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": "the prompt", "cache_control": {"type": "ephemeral"}},
            ]}],
            "output_config": {"format": {"type": "json_schema", "schema": SCHEMA}, "effort": "high"}, "stream": True,
        }
        self.assertEqual([body for _, _, body in endpoint.requests], [expected] * 3)
        self.assertEqual([(call.input_tokens, call.output_tokens, call.cache_read_tokens) for call in spend.calls],
                         [(1_000, 200, 9_000)] * 3)
        self.assertAlmostEqual(spend.total_usd, 3 * (1_000 * 4 + 200 * 20 + 9_000 * 0.20) / 1_000_000)


class ReplayLogTest(unittest.TestCase):
    """What `cases.replay` writes in `calls.jsonl` for a call to the fake endpoint that failed."""

    def calls_written(self, answer: Answer) -> list[dict]:
        endpoint = FakeEndpoint(answer)
        self.addCleanup(endpoint.close)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "trees" / "t-1" / "base").mkdir(parents=True)
        (root / "trees" / "t-1" / "base" / "bank.py").write_text("def balance():\n    return 0\n")
        case = ReplayCase(
            task_id="t-1", repo="made/up", status="Validated", ticket="Add transfer(amount) to bank.py.",
            ticket_source=TicketSource.Issue, written_by_people=(), image_tag="made-up-image:t-1", attempts=(),
        )
        spend = Spend()
        ask = json_call(foundry.foundry_post(endpoint.settings, "high"), "made-up-model", 4_000, PRICE, spend, 1.0, SCHEMA)
        calls = ReplayCalls(
            model=ModelCalls(prepare=ask, requirements=ask, reading=ask, grouping=ask, writing=ask), stand_in=ask,
            spend=spend,
        )

        replay([case], root / "trees", root / "out", calls, lambda case: LocalRunner(), timeout_s=60.0)
        lines = (root / "out" / "t-1" / "calls.jsonl").read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines]

    def test_a_failed_call_keeps_its_http_status_as_a_number_beside_its_type_and_never_the_body(self):
        for answer, status, kind in ((Answer.BadRequest, 400, "BadRequestError"), (Answer.Overloaded, 529, "OverloadedError")):
            with self.subTest(answer=answer):
                [line] = self.calls_written(answer)
                self.assertEqual((line["call"], line["http_status"], line["spend"]), ("prepare", status, []))
                self.assertIn(kind, line["error"])
                self.assertNotIn(BODY_OF_AN_ERROR, json.dumps(line))

    def test_a_failure_with_no_response_has_no_http_status(self):
        [line] = self.calls_written(Answer.StreamDrops)
        self.assertIn("error", line)
        self.assertNotIn("http_status", line)


if __name__ == "__main__":
    unittest.main()
