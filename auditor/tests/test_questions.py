"""Readings of a made-up ticket, with a stand-in for the model. Nothing here is a result."""

import json
import unittest

from blamingo_auditor.questions import Decision, Question, Reading, ReadingRefused, open_questions, read_ticket

TICKET = "Add transfer(accounts, source, target, amount) to bank.py. It moves the amount from one account to another."
REPO_NOTES = "Balances are whole cents. bank.py has no dependencies."


class OpenQuestionsTest(unittest.TestCase):
    def test_a_topic_is_a_question_only_where_the_choices_differ_beyond_case_and_spacing(self):
        readings = [
            Reading("reader-1", (Decision("Overdraft", "Refuse the transfer"), Decision("same account", "do nothing"))),
            Reading("reader-2", (Decision("overdraft", "allow a negative balance"), Decision("Same  Account", "Do nothing "))),
            Reading("reader-3", (Decision(" overdraft ", "refuse  the TRANSFER"), Decision("same account", "do nothing"))),
        ]
        self.assertEqual(
            open_questions(readings),
            (
                Question(
                    topic="overdraft",
                    choices=("allow a negative balance", "refuse the transfer"),
                    readers_by_choice={
                        "allow a negative balance": ("reader-2",),
                        "refuse the transfer": ("reader-1", "reader-3"),
                    },
                    silent_readers=(),
                ),
            ),
        )

    def test_a_topic_one_reader_decided_and_another_did_not_mention_is_a_question(self):
        readings = [
            Reading("reader-1", (Decision("negative amount", "raise ValueError"),)),
            Reading("reader-2", ()),
            Reading("reader-3", (Decision("negative amount", "raise ValueError"),)),
        ]
        self.assertEqual(
            open_questions(readings),
            (
                Question(
                    topic="negative amount",
                    choices=("raise valueerror",),
                    readers_by_choice={"raise valueerror": ("reader-1", "reader-3")},
                    silent_readers=("reader-2",),
                ),
            ),
        )


class ReadTicketTest(unittest.TestCase):
    def test_a_reading_is_the_decisions_of_the_reply_to_a_prompt_that_holds_the_ticket(self):
        prompts = []

        def ask(prompt: str) -> str:
            prompts.append(prompt)
            return json.dumps(
                {
                    "decisions": [
                        {"topic": "overdraft", "choice": "refuse the transfer"},
                        {"topic": "negative amount", "choice": "raise ValueError"},
                    ]
                }
            )

        reading = read_ticket(TICKET, REPO_NOTES, ask, "reader-7")
        self.assertEqual(
            reading,
            Reading(
                "reader-7",
                (Decision("overdraft", "refuse the transfer"), Decision("negative amount", "raise ValueError")),
            ),
        )
        self.assertEqual(len(prompts), 1)
        self.assertIn(TICKET, prompts[0])
        self.assertIn(REPO_NOTES, prompts[0])

    def test_a_reply_that_is_not_a_reading_is_refused_and_never_read_as_nothing_open(self):
        replies = {
            "prose": "I see nothing unclear in this ticket.",
            "prose around the object": 'Here is my reading: {"decisions": []}',
            "decisions not a list": json.dumps({"decisions": "none"}),
            "a decision with no choice": json.dumps({"decisions": [{"topic": "overdraft"}]}),
            "an empty topic": json.dumps({"decisions": [{"topic": "", "choice": "refuse"}]}),
            "not an object": json.dumps([{"topic": "overdraft", "choice": "refuse"}]),
        }
        for name, reply in replies.items():
            with self.subTest(reply=name):
                with self.assertRaises(ReadingRefused):
                    read_ticket(TICKET, REPO_NOTES, lambda prompt, reply=reply: reply, "reader-1")


if __name__ == "__main__":
    unittest.main()
