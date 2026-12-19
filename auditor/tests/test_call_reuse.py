"""The readings sent together with the provider's prompt cache, and the exact-call store, with a stand-in for the
HTTPS request (issue #543, decision 220). No model is called. Nothing here is a result."""

import json
import tempfile
import threading
import unittest
from pathlib import Path

from blamingo_auditor import cases, foundry, questions
from blamingo_auditor.model import (
    BudgetSpent, CallSpend, CallStore, ModelUnreachable, Price, Spend, json_call, messages_call,
)
from blamingo_auditor.pipeline import CALL_REPEATS, READERS

SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}
PROMPT = "Below is a ticket.\n\nThe ticket, word for word:\nIt says “naïve” and ends with two spaces.  \n"


def response(text: str, input_tokens: int = 100, output_tokens: int = 10, written: int = 0, read: int = 0) -> dict:
    return {
        "id": "msg_made_up", "type": "message", "role": "assistant", "model": "made-up-model",
        "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
        "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens,
                  "cache_creation_input_tokens": written, "cache_read_input_tokens": read},
    }


class CopiesPost:
    """Answers the n-th request it is sent with `answers[n]`; the first is held until the test lets it begin, and
    `started` is called when it begins."""

    def __init__(self, *answers: dict | Exception):
        self.answers = list(answers)
        self.requests: list[dict] = []
        self.lock = threading.Lock()
        self.let_the_first_begin = threading.Event()
        self.started_given: list[bool] = []

    def __call__(self, request: dict, started=None) -> dict:
        with self.lock:
            number = len(self.requests)
            self.requests.append(request)
            self.started_given.append(started is not None)
        if number == 0:
            self.let_the_first_begin.wait(10)
        if started is not None:
            started()
        answer = self.answers[number]
        if isinstance(answer, Exception):
            raise answer
        return answer


def asked_in_turn(post: CopiesPost, ask, times: int) -> list:
    post.let_the_first_begin.set()
    found = []
    for _ in range(times):
        try:
            found.append(ask(PROMPT))
        except Exception as error:
            found.append(error)
    return found


class SamplesTest(unittest.TestCase):
    def test_the_pipeline_asks_the_reading_once_per_reader_with_one_prompt(self):
        self.assertEqual(CALL_REPEATS, {"reading": len(READERS)})
        prompts = []

        def ask(prompt: str) -> str:
            prompts.append(prompt)
            return '{"decisions": [{"topic": "t", "choice": "c"}]}'

        for reader in READERS:
            questions.read_ticket("Add transfer(amount).", "The repo's notes.", ask, reader)
        self.assertEqual(len(set(prompts)), 1)

    def test_a_call_asked_once_is_sent_as_before_with_the_prompt_as_a_string(self):
        post = CopiesPost(response('{"answer": "a"}'))
        post.let_the_first_begin.set()
        json_call(post, "made-up-model", 4_000, foundry.OPUS_5_5, Spend(), 1.0, SCHEMA)(PROMPT)
        self.assertEqual(post.requests, [{
            "model": "made-up-model", "max_tokens": 4_000, "messages": [{"role": "user", "content": PROMPT}],
            "output_config": {"format": {"type": "json_schema", "schema": SCHEMA}},
        }])
        self.assertEqual(post.started_given, [False])

    def test_the_copies_carry_the_prompt_whole_in_one_block_marked_for_the_cache(self):
        post = CopiesPost(*(response(f'{{"answer": "{n}"}}') for n in "abc"))
        ask = json_call(post, "made-up-model", 4_000, foundry.OPUS_5_5, Spend(), 10.0, SCHEMA, repeats=3)
        asked_in_turn(post, ask, 3)
        expected = {
            "model": "made-up-model", "max_tokens": 4_000,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": PROMPT, "cache_control": {"type": "ephemeral"}},
            ]}],
            "output_config": {"format": {"type": "json_schema", "schema": SCHEMA}},
        }
        self.assertEqual(post.requests, [expected] * 3)
        self.assertEqual("".join(block["text"] for block in post.requests[0]["messages"][0]["content"]), PROMPT)

    def test_no_copy_is_sent_before_the_first_response_has_begun(self):
        post = CopiesPost(*(response(f'{{"answer": "{n}"}}') for n in "abc"))
        ask = json_call(post, "made-up-model", 4_000, foundry.OPUS_5_5, Spend(), 10.0, SCHEMA, repeats=3)
        first = threading.Thread(target=ask, args=(PROMPT,))
        first.start()
        for _ in range(100):
            if post.requests:
                break
            threading.Event().wait(0.01)
        threading.Event().wait(0.2)
        self.assertEqual(len(post.requests), 1)
        post.let_the_first_begin.set()
        first.join(10)
        self.assertEqual(len(post.requests), 3)
        self.assertEqual(post.started_given[0], True)

    def test_each_ask_gets_its_own_copy_and_records_its_own_spend_with_the_cache(self):
        post = CopiesPost(
            response("one", input_tokens=50, written=10_000),
            response("two", input_tokens=50, read=10_000),
            response("three", input_tokens=50, read=10_000),
        )
        spend = Spend()
        ask = messages_call(post, "made-up-model", 4_000, foundry.OPUS_5_5, spend, 10.0, repeats=3)
        replies = asked_in_turn(post, ask, 3)
        self.assertCountEqual(replies, ["one", "two", "three"])
        self.assertEqual(len(spend.calls), 3)
        self.assertEqual(sorted(call.cache_write_tokens for call in spend.calls), [0, 0, 10_000])
        self.assertEqual(sorted(call.cache_read_tokens for call in spend.calls), [0, 10_000, 10_000])
        # 150 input at $4, 30 output at $20, 10,000 written at $5 and 20,000 read at $0.20, per million.
        self.assertAlmostEqual(spend.total_usd, (150 * 4 + 30 * 20 + 10_000 * 5 + 20_000 * 0.20) / 1_000_000)

    def test_a_failing_copy_fails_only_its_own_ask(self):
        post = CopiesPost(response("one"), RuntimeError("the stream dropped"), response("three"))
        spend = Spend()
        ask = messages_call(post, "made-up-model", 4_000, foundry.OPUS_5_5, spend, 10.0, repeats=3)
        replies = asked_in_turn(post, ask, 3)
        self.assertEqual(replies[0], "one")
        self.assertEqual(sum(isinstance(reply, ModelUnreachable) for reply in replies), 1)
        self.assertEqual(len(spend.calls), 2)

    def test_without_room_in_the_cap_for_every_copy_at_its_most_the_asks_go_one_at_a_time(self):
        post = CopiesPost(*(response(n) for n in ("one", "two", "three")))
        # Each copy could cost 4,000 output tokens at $20 per million, $0.08, plus its input: two cannot fit in $0.10.
        ask = messages_call(post, "made-up-model", 4_000, foundry.OPUS_5_5, Spend(), 0.10, repeats=3)
        post.let_the_first_begin.set()
        self.assertEqual(ask(PROMPT), "one")
        self.assertEqual(len(post.requests), 1)
        self.assertEqual(post.started_given, [False])
        self.assertEqual([ask(PROMPT), ask(PROMPT)], ["two", "three"])

    def test_the_cap_refuses_as_one_at_a_time_would(self):
        post = CopiesPost(response("one", output_tokens=6_000))
        ask = messages_call(post, "made-up-model", 4_000, foundry.OPUS_5_5, Spend(), 0.10, repeats=3)
        post.let_the_first_begin.set()
        self.assertEqual(ask(PROMPT), "one")
        with self.assertRaises(BudgetSpent):
            ask(PROMPT)
        self.assertEqual(len(post.requests), 1)

    def test_copies_nobody_takes_are_paid_and_recorded_before_the_next_prompt(self):
        post = CopiesPost(response("one"), response("two"), response("three"), response("other"))
        spend = Spend()
        ask = messages_call(post, "made-up-model", 4_000, foundry.OPUS_5_5, spend, 10.0, repeats=3)
        post.let_the_first_begin.set()
        self.assertEqual(ask(PROMPT), "one")
        self.assertEqual(ask("another prompt"), "other")
        self.assertEqual(len(spend.calls), 4)


class CallStoreTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def run_with(self, store: CallStore, post: CopiesPost, spend: Spend) -> list:
        ask = json_call(post, "made-up-model", 4_000, foundry.OPUS_5_5, spend, 10.0, SCHEMA, 3, store)
        return asked_in_turn(post, ask, 3)

    def test_a_rerun_gives_each_sample_the_reply_it_had_with_no_call_and_no_spend(self):
        first_spend = Spend()
        post = CopiesPost(*(response(f'{{"answer": "{n}"}}') for n in "abc"))
        first = self.run_with(CallStore(self.folder, {"effort": "high"}), post, first_spend)
        self.assertEqual(len(first_spend.calls), 3)

        again = CopiesPost()
        spend = Spend()
        self.assertEqual(self.run_with(CallStore(self.folder, {"effort": "high"}), again, spend), first)
        self.assertEqual(again.requests, [])
        self.assertEqual(spend.calls, ())

    def test_the_three_samples_are_kept_apart(self):
        post = CopiesPost(*(response(f'{{"answer": "{n}"}}') for n in "abc"))
        self.run_with(CallStore(self.folder, {"effort": "high"}), post, Spend())
        self.assertEqual(len(list(self.folder.glob("*.json"))), 3)

    def test_other_settings_or_another_prompt_ask_the_model(self):
        post = CopiesPost(*(response(f'{{"answer": "{n}"}}') for n in "abc"))
        self.run_with(CallStore(self.folder, {"effort": "high"}), post, Spend())
        other = CopiesPost(*(response(f'{{"answer": "{n}"}}') for n in "def"))
        self.assertCountEqual(
            self.run_with(CallStore(self.folder, {"effort": "max"}), other, Spend()),
            ['{"answer": "d"}', '{"answer": "e"}', '{"answer": "f"}'],
        )
        self.assertEqual(len(other.requests), 3)

    def test_a_file_that_is_not_the_calls_response_is_a_miss(self):
        post = CopiesPost(*(response(f'{{"answer": "{n}"}}') for n in "abc"))
        self.run_with(CallStore(self.folder, {"effort": "high"}), post, Spend())
        for path in self.folder.glob("*.json"):
            path.write_text("not JSON", encoding="utf-8")
        again = CopiesPost(*(response(f'{{"answer": "{n}"}}') for n in "abc"))
        self.run_with(CallStore(self.folder, {"effort": "high"}), again, Spend())
        self.assertEqual(len(again.requests), 3)


class CallsFileTest(unittest.TestCase):
    def test_a_line_with_the_cache_counts_and_one_written_before_them_are_both_read(self):
        with tempfile.TemporaryDirectory() as folder:
            case = Path(folder) / "t-1"
            case.mkdir()
            older = {"input_tokens": 1, "output_tokens": 2, "usd": 0.5}
            newer = {**older, "cache_write_tokens": 3, "cache_read_tokens": 4}
            (case / cases.CALLS_FILE).write_text(
                "".join(json.dumps({"call": "reading", "spend": [spend]}) + "\n" for spend in (older, newer)),
                encoding="utf-8",
            )
            found = cases._calls_on_disk(Path(folder))
        self.assertEqual(found["t-1"], ((CallSpend(1, 2, 0.5),), (CallSpend(1, 2, 0.5, 3, 4),)))


class PriceTest(unittest.TestCase):
    def test_a_price_without_cache_prices_takes_the_usual_multiples_of_the_input(self):
        price = Price(4.0, 20.0)
        self.assertEqual((price.usd_per_million_cache_write, price.usd_per_million_cache_read), (5.0, 0.4))

    def test_opus_5_5_reads_its_cache_at_0_05_times_the_input(self):
        self.assertEqual((foundry.OPUS_5_5.usd_per_million_cache_write, foundry.OPUS_5_5.usd_per_million_cache_read),
                         (5.0, 0.20))


if __name__ == "__main__":
    unittest.main()
