"""The test writer's reply held to a JSON schema: a list of files, turned into the map the writer's parser reads."""

import json
import unittest

from blamingo_auditor.questions import Decision
from blamingo_auditor.testwriter import (
    FILES_SCHEMA,
    Refusal,
    TestsRefused,
    listed_files_call,
    write_tests_with_claims,
)

TICKET = "Add transfer(amount) to bank.py. A transfer of a negative amount is refused."
ANSWERS = (Decision("negative amount", "raise ValueError"),)
SOURCE = '''import pytest


def test_a_negative_amount_is_refused():
    """A transfer of a negative amount raises ValueError.

    Checks the answer on: negative amount
    """
    import bank

    with pytest.raises(ValueError):
        bank.transfer(-1)
'''


class ListedFiles(unittest.TestCase):
    def test_a_list_of_files_reaches_the_writer_as_its_map_and_the_model_is_told_the_list_form(self):
        prompts = []

        def provider(prompt: str) -> str:
            prompts.append(prompt)
            return json.dumps({"files": [{"path": "tests/test_bank.py", "source": SOURCE}]})

        written = write_tests_with_claims(TICKET, ANSWERS, "bank.py: def balance()", listed_files_call(provider))
        self.assertEqual(dict(written.files), {"tests/test_bank.py": SOURCE})
        self.assertIn(TICKET, prompts[0])
        self.assertIn('"path"', prompts[0])
        self.assertIn('"source"', prompts[0])
        self.assertEqual(FILES_SCHEMA["properties"]["files"]["type"], "array")

    def test_a_path_given_twice_or_a_reply_of_another_shape_is_refused_and_never_merged(self):
        bad = {
            "a path twice": json.dumps({"files": [{"path": "tests/test_bank.py", "source": SOURCE},
                                                  {"path": "tests/test_bank.py", "source": "x = 1\n"}]}),
            "the map form": json.dumps({"files": {"tests/test_bank.py": SOURCE}}),
            "an item with another key": json.dumps({"files": [{"path": "tests/test_bank.py", "source": SOURCE, "why": "x"}]}),
            "a fence": "```json\n" + json.dumps({"files": [{"path": "tests/test_bank.py", "source": SOURCE}]}) + "\n```",
        }
        for name, reply in bad.items():
            with self.subTest(reply=name):
                with self.assertRaises(TestsRefused) as refused:
                    write_tests_with_claims(TICKET, ANSWERS, "bank.py", listed_files_call(lambda prompt, reply=reply: reply))
                self.assertIs(refused.exception.reason, Refusal.ReplyUnreadable)


if __name__ == "__main__":
    unittest.main()
