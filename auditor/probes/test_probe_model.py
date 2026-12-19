"""Probes of the model call adapter by its reviewer, with inputs the frozen tests do not use. No model is called."""

import unittest

from blamingo_auditor.model import BudgetSpent, ModelReplyUnusable, Price, Spend, messages_call


def response(content: list[dict], input_tokens: int, output_tokens: int, stop_reason: str) -> dict:
    return {
        "id": "msg_probe",
        "type": "message",
        "role": "assistant",
        "model": "probe-model",
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        },
    }


class Recorder:
    def __init__(self, *responses: dict):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, request: dict) -> dict:
        self.requests.append(request)
        return self.responses.pop(0)


class ProbeModelTest(unittest.TestCase):
    def test_the_request_carries_the_given_model_max_tokens_and_prompt_and_nothing_else(self):
        post = Recorder(response([{"type": "text", "text": "ok"}], 7, 3, "end_turn"))
        ask = messages_call(post, "claude-sonnet-5-5", 123, Price(3.0, 15.0), Spend(), cap_usd=2.0)
        prompt = "Line one\nline two: ünïcode, \"quotes\" and {braces}"

        self.assertEqual(ask(prompt), "ok")
        self.assertEqual(
            post.requests,
            [{"model": "claude-sonnet-5-5", "max_tokens": 123, "messages": [{"role": "user", "content": prompt}]}],
        )

    def test_text_blocks_are_joined_in_order_and_other_blocks_are_skipped(self):
        content = [
            {"type": "thinking", "thinking": "private reasoning", "signature": "sig"},
            {"type": "text", "text": "first "},
            {"type": "tool_use", "id": "toolu_1", "name": "x", "input": {}},
            {"type": "text", "text": "second"},
        ]
        ask = messages_call(Recorder(response(content, 10, 10, "end_turn")), "m", 100, Price(1.0, 1.0), Spend(), 1.0)

        self.assertEqual(ask("q"), "first second")

    def test_a_reply_of_only_non_text_blocks_is_unusable_with_its_own_stop_reason_and_its_spend_recorded(self):
        content = [{"type": "tool_use", "id": "toolu_1", "name": "x", "input": {}}]
        spend = Spend()
        ask = messages_call(Recorder(response(content, 2_000, 40, "tool_use")), "m", 100, Price(2.0, 10.0), spend, 1.0)

        with self.assertRaises(ModelReplyUnusable) as raised:
            ask("q")
        self.assertEqual(raised.exception.stop_reason, "tool_use")
        self.assertEqual([(call.input_tokens, call.output_tokens) for call in spend.calls], [(2_000, 40)])
        self.assertAlmostEqual(spend.total_usd, 2_000 * 2.0 / 1e6 + 40 * 10.0 / 1e6)

    def test_a_ledger_at_exactly_the_cap_refuses_and_a_cap_of_zero_refuses_the_first_call(self):
        # 500,000 tokens each way at 1 dollar per million is exactly 1 dollar.
        post = Recorder(*(response([{"type": "text", "text": f"a{n}"}], 500_000, 500_000, "end_turn") for n in range(3)))
        spend = Spend()
        ask = messages_call(post, "m", 100, Price(1.0, 1.0), spend, cap_usd=1.0)
        self.assertEqual(ask("q"), "a0")
        with self.assertRaises(BudgetSpent):
            ask("q")
        self.assertEqual(len(post.requests), 1)

        zero_post = Recorder(response([{"type": "text", "text": "never"}], 1, 1, "end_turn"))
        with self.assertRaises(BudgetSpent):
            messages_call(zero_post, "m", 100, Price(1.0, 1.0), Spend(), cap_usd=0.0)("q")
        self.assertEqual(zero_post.requests, [])

    def test_one_ledger_shared_by_two_prices_costs_each_call_at_its_own_price_and_caps_on_the_sum(self):
        cheap_post = Recorder(response([{"type": "text", "text": "cheap"}], 1_000_000, 0, "end_turn"))
        dear_post = Recorder(*(response([{"type": "text", "text": "dear"}], 0, 1_000_000, "end_turn") for _ in range(2)))
        spend = Spend()
        cheap = messages_call(cheap_post, "small", 100, Price(1.0, 2.0), spend, cap_usd=50.0)
        dear = messages_call(dear_post, "big", 100, Price(10.0, 40.0), spend, cap_usd=41.0)

        self.assertEqual(cheap("q"), "cheap")
        self.assertEqual(dear("q"), "dear")
        self.assertEqual([call.usd for call in spend.calls], [1.0, 40.0])
        self.assertAlmostEqual(spend.total_usd, 41.0)
        with self.assertRaises(BudgetSpent):
            dear("q")
        self.assertEqual(len(dear_post.requests), 1)

    def test_the_spend_of_an_unusable_reply_counts_toward_the_cap(self):
        post = Recorder(
            response([{"type": "text", "text": "cut"}], 100_000, 100_000, "max_tokens"),
            response([{"type": "text", "text": "never sent"}], 1, 1, "end_turn"),
        )
        spend = Spend()
        ask = messages_call(post, "m", 100, Price(3.0, 15.0), spend, cap_usd=1.5)

        with self.assertRaises(ModelReplyUnusable):
            ask("q")
        self.assertAlmostEqual(spend.total_usd, 1.8)
        with self.assertRaises(BudgetSpent):
            ask("q")
        self.assertEqual(len(post.requests), 1)


if __name__ == "__main__":
    unittest.main()
