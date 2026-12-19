"""The open points a start result names over the limit are written in the chat with the form (review of 2026-12-12, A9):
the person was shown three questions and had no sign that more points were open."""

import itertools
import unittest

from blamingo_connector.form import NOT_ASKED
from tests import test_tools as frozen
from tests.fake_blamingo import TASK
from tests.test_tools import CLAUDE_CODE_PROTOCOL, START, YES, Form, payload

UNASKED = ["A transfer of a fraction of a cent", "A transfer to a closed account"]


class NotAsked(unittest.IsolatedAsyncioTestCase):
    setUp = frozen.ConnectorTools.setUp
    client = frozen.ConnectorTools.client

    async def test_the_points_the_limit_left_unasked_are_written_after_the_questions(self) -> None:
        cases = {
            "named": ({**START, "over_the_limit": [{"kind": "ReadingsDiffer", "topic": topic} for topic in UNASKED]}, True),
            "none": ({**START, "over_the_limit": []}, False),
            "not in the result": (START, False),
        }
        for (case, (start, named)), mode in itertools.product(cases.items(), ("legacy", CLAUDE_CODE_PROTOCOL)):
            with self.subTest(case=case, mode=mode):
                self.fake.start_result = start
                async with self.client(Form("accept", {**YES, "q1": "It raises an error."}), mode=mode) as client:
                    payload(await client.call_tool("start_task", {"ticket": "Add transfer between accounts."}))
                    text = payload(await client.call_tool("wait", {"task": TASK}))["form_text"]

                self.assertEqual(NOT_ASKED in text, named, text)
                if named:
                    self.assertTrue(text.endswith(f"{NOT_ASKED}\n\n- {UNASKED[0]}\n- {UNASKED[1]}"), text)
                    self.assertLess(text.index("1. A transfer of more than the balance"), text.index(NOT_ASKED))


if __name__ == "__main__":
    unittest.main()
