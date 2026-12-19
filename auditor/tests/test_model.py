"""The model call adapter with a stand-in for the HTTPS request. No model is called. Nothing here is a result."""

import unittest

from blamingo_auditor.model import BudgetSpent, ModelReplyUnusable, Price, Spend, messages_call

PRICE = Price(usd_per_million_input=5.0, usd_per_million_output=25.0)


def reply(text: str | None, input_tokens: int, output_tokens: int, stop_reason: str = "end_turn") -> dict:
    content = [] if text is None else [{"type": "text", "text": text}]
    return {
        "id": "msg_made_up",
        "type": "message",
        "role": "assistant",
        "model": "made-up-model",
        "content": content,
        "stop_reason": stop_reason,
        "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
    }


class StandInPost:
    def __init__(self, *replies: dict):
        self.replies = list(replies)
        self.requests = []

    def __call__(self, request: dict) -> dict:
        self.requests.append(request)
        return self.replies.pop(0)


class MessagesCallTest(unittest.TestCase):
    def test_one_user_message_is_sent_and_the_reply_text_returned_with_its_spend_recorded(self):
        post = StandInPost(reply("the answer", input_tokens=1_000, output_tokens=200))
        spend = Spend()
        ask = messages_call(post, "made-up-model", 4_096, PRICE, spend, cap_usd=1.0)

        self.assertEqual(ask("the question"), "the answer")
        self.assertEqual(
            post.requests,
            [{"model": "made-up-model", "max_tokens": 4_096, "messages": [{"role": "user", "content": "the question"}]}],
        )
        self.assertEqual([(call.input_tokens, call.output_tokens) for call in spend.calls], [(1_000, 200)])
        self.assertAlmostEqual(spend.calls[0].usd, 1_000 * 5.0 / 1e6 + 200 * 25.0 / 1e6)
        self.assertAlmostEqual(spend.total_usd, 0.01)

    def test_the_call_that_crosses_the_cap_is_returned_and_the_next_is_refused_before_the_model_is_called(self):
        # Each reply costs 0.03 dollars.
        post = StandInPost(*(reply(f"answer {number}", 1_000, 1_000) for number in range(5)))
        spend = Spend()
        ask = messages_call(post, "made-up-model", 4_096, PRICE, spend, cap_usd=0.05)

        self.assertEqual(ask("first"), "answer 0")
        self.assertEqual(ask("second"), "answer 1")
        with self.assertRaises(BudgetSpent):
            ask("third")
        self.assertEqual(len(post.requests), 2)
        self.assertEqual(len(spend.calls), 2)
        self.assertAlmostEqual(spend.total_usd, 0.06)

        another = messages_call(post, "made-up-model", 4_096, PRICE, spend, cap_usd=0.05)
        with self.assertRaises(BudgetSpent):
            another("fourth")
        self.assertEqual(len(post.requests), 2)

    def test_a_reply_with_no_text_or_cut_off_at_max_tokens_is_unusable_after_its_spend_is_recorded(self):
        for name, cut, stop_reason in (
            ("no text block", reply(None, 300, 0, stop_reason="refusal"), "refusal"),
            ("cut off", reply("the start of an answ", 300, 50, stop_reason="max_tokens"), "max_tokens"),
        ):
            with self.subTest(reply=name):
                spend = Spend()
                ask = messages_call(StandInPost(cut), "made-up-model", 50, PRICE, spend, cap_usd=1.0)
                with self.assertRaises(ModelReplyUnusable) as raised:
                    ask("the question")
                self.assertEqual(raised.exception.stop_reason, stop_reason)
                self.assertEqual(len(spend.calls), 1)
                self.assertGreater(spend.total_usd, 0)


if __name__ == "__main__":
    unittest.main()
