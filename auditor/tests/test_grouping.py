"""Readings matched by meaning: a model says which decisions are about the same point, and a script checks its reply."""

import json
import unittest

from blamingo_auditor.model import Price, Spend, json_call
from blamingo_auditor.questions import (
    GROUPING_SCHEMA,
    Decision,
    GroupingRefused,
    Reading,
    PointKind,
    group_by_meaning,
    kind_of,
    to_ask,
)

READINGS = (
    Reading("r-a", (Decision("Empty name", "Refuse it with an error"), Decision("Name length", "Cut at 80"))),
    Reading("r-b", (Decision("What to do with a blank name", "Raise an error"), Decision("Long names", "Refuse them"))),
    Reading("r-c", (Decision("Blank names", "Reject, raising an error"), Decision("Sorting", "By id"))),
)
# The decisions are numbered d1 to d6 in the order of the readings: d1 d2 are r-a's, d3 d4 r-b's, d5 d6 r-c's.
HONEST = {"groups": [
    {"positions": [{"decisions": ["d1", "d3", "d5"]}]},
    {"positions": [{"decisions": ["d2"]}, {"decisions": ["d4"]}]},
    {"positions": [{"decisions": ["d6"]}]},
]}


def replying(reply: dict):
    return lambda prompt: json.dumps(reply)


class GroupingByMeaning(unittest.TestCase):
    def test_the_same_point_in_different_words_is_one_topic_and_only_a_real_difference_is_asked(self):
        prompts = []

        def ask(prompt: str) -> str:
            prompts.append(prompt)
            return json.dumps(HONEST)

        topics = group_by_meaning(READINGS, ask)
        for reading in READINGS:
            for decision in reading.decisions:
                self.assertIn(decision.topic, prompts[0])
                self.assertIn(decision.choice, prompts[0])
        by_topic = {topic.topic: topic for topic in topics}
        self.assertEqual(set(by_topic), {"Empty name", "Name length", "Sorting"})

        agreed = by_topic["Empty name"]
        self.assertEqual(agreed.choices, ("Refuse it with an error",))
        self.assertEqual(dict(agreed.readers_by_choice), {"Refuse it with an error": ("r-a", "r-b", "r-c")})
        self.assertIs(kind_of(agreed), PointKind.Agreed)

        differing = by_topic["Name length"]
        self.assertEqual(dict(differing.readers_by_choice), {"Cut at 80": ("r-a",), "Refuse them": ("r-b",)})
        self.assertEqual(differing.silent_readers, ("r-c",))
        self.assertIs(kind_of(differing), PointKind.Disagreed)

        raised_by_one = by_topic["Sorting"]
        self.assertEqual(raised_by_one.silent_readers, ("r-a", "r-b"))
        self.assertIs(kind_of(raised_by_one), PointKind.RaisedBySome)

        asked, not_asked = to_ask(topics, limit=3)
        self.assertEqual([topic.topic for topic in asked], ["Name length"])
        self.assertEqual(not_asked, ())
        asked, not_asked = to_ask(topics, limit=0)
        self.assertEqual((asked, [topic.topic for topic in not_asked]), ((), ["Name length"]))

    def test_a_reply_that_loses_repeats_or_invents_a_decision_or_splits_a_reader_is_refused(self):
        bad = {
            "a decision left out": {"groups": [{"positions": [{"decisions": ["d1", "d3", "d5"]}]},
                                              {"positions": [{"decisions": ["d2", "d4"]}]}]},
            "a decision twice": {"groups": HONEST["groups"] + [{"positions": [{"decisions": ["d6"]}]}]},
            "a decision that does not exist": {"groups": HONEST["groups"] + [{"positions": [{"decisions": ["d7"]}]}]},
            "not the shape": {"topics": []},
            "a fence": "```json\n" + json.dumps(HONEST) + "\n```",
        }
        bad["one reader in two positions of a topic"] = {"groups": [
            {"positions": [{"decisions": ["d1"]}, {"decisions": ["d2", "d3", "d5"]}]},
            {"positions": [{"decisions": ["d4"]}]},
            {"positions": [{"decisions": ["d6"]}]},
        ]}
        for name, reply in bad.items():
            with self.subTest(reply=name):
                ask = (lambda prompt, reply=reply: reply) if isinstance(reply, str) else replying(reply)
                with self.assertRaises(GroupingRefused):
                    group_by_meaning(READINGS, ask)

    def test_a_json_call_asks_the_provider_for_the_schema_and_keeps_the_ledger(self):
        requests = []

        def post(request: dict) -> dict:
            requests.append(request)
            return {"content": [{"type": "text", "text": json.dumps(HONEST)}], "stop_reason": "end_turn",
                    "usage": {"input_tokens": 1000, "output_tokens": 500}}

        spend = Spend()
        ask = json_call(post, "a-model", 4000, Price(2.0, 10.0), spend, 1.0, GROUPING_SCHEMA)
        self.assertEqual(json.loads(ask("the prompt")), HONEST)
        self.assertEqual(requests[0]["output_config"], {"format": {"type": "json_schema", "schema": GROUPING_SCHEMA}})
        self.assertEqual(requests[0]["messages"], [{"role": "user", "content": "the prompt"}])
        self.assertAlmostEqual(spend.total_usd, 0.007)


if __name__ == "__main__":
    unittest.main()
