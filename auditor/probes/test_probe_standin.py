"""Probes of standin.py, with inputs the frozen tests do not use. Nothing here is a result."""

import json
import unittest

from blamingo_auditor.questions import Question
from blamingo_auditor.standin import NOT_SAID, SAID_OTHERWISE, Answer, HumanText, HumanTextKind, Said, StandInRefused, answers

QUESTIONS = (
    Question("timeout unit", ("milliseconds", "seconds"), {}, ()),
    Question("retry count", ("milliseconds", "seconds"), {}, ()),
)
WRITTEN = (
    HumanText(HumanTextKind.ReviewComment, "made-up-reviewer", "The timeout is in seconds.\n\nNice work."),
    HumanText(HumanTextKind.PullRequest, "made-up-author", "Retries stop after three tries."),
    HumanText(HumanTextKind.Issue, "made-up-reporter", "The   timeout is in\tseconds. It hangs today."),
    HumanText(HumanTextKind.IssueComment, "made-up-reporter", "the timeout is in seconds."),
)


def item(question: str, choice: str, quote: str = "", answer: str = "") -> dict:
    return {"question": question, "choice": choice, "quote": quote, "answer": answer}


def replying(payload):
    return lambda prompt: json.dumps(payload)


def with_first(first: dict) -> dict:
    return {"answers": [first, item("q2", NOT_SAID)]}


class StandInProbe(unittest.TestCase):
    def test_a_quote_found_only_by_joining_two_texts_is_refused(self):
        """A quote is found when it occurs in one of the texts, not across two of them or their headings."""
        joined = {
            "two texts": "Nice work. Retries stop after three tries.",
            "a text and the next heading": "Nice work. [PullRequest by made-up-author] Retries stop",
            "a heading": "[ReviewComment by made-up-reviewer] The timeout is in seconds.",
        }
        for name, quote in joined.items():
            with self.subTest(name):
                with self.assertRaises(StandInRefused):
                    answers(QUESTIONS, WRITTEN, replying(with_first(item("q1", "q1c2", quote))))

    def test_a_quote_from_the_question_or_one_word_or_letter_off_is_refused(self):
        """Every answer that is not Nothing rests on a quote found word for word in what people wrote."""
        not_theirs = {
            "the question's topic": "timeout unit",
            "a choice that people never wrote": "milliseconds",
            "one word changed": "The timeout is in milliseconds.",
            "one word added": "The timeout is always in seconds.",
            "another case": "THE TIMEOUT IS IN SECONDS.",
        }
        for name, quote in not_theirs.items():
            for choice, answer in (("q1c2", ""), (SAID_OTHERWISE, "Seconds, as a float.")):
                with self.subTest(name, choice=choice):
                    with self.assertRaises(StandInRefused):
                        answers(QUESTIONS, WRITTEN, replying(with_first(item("q1", choice, quote, answer))))

    def test_with_nothing_written_only_nothing_is_accepted(self):
        """No text from people holds a quote, so every answer must be Nothing."""
        with self.assertRaises(StandInRefused):
            answers(QUESTIONS, (), replying(with_first(item("q1", "q1c2", "seconds"))))
        given = answers(QUESTIONS, (), replying({"answers": [item("q1", NOT_SAID), item("q2", NOT_SAID)]}))
        self.assertEqual(given, (Answer(Said.Nothing, "", "", ()), Answer(Said.Nothing, "", "", ())))

    def test_quote_from_names_every_kind_in_the_order_of_the_kinds_with_white_space_squeezed(self):
        """`quote_from` holds, in the order of HumanTextKind's members, each kind of text in which the quote is found."""
        quote = "The timeout\n is in seconds."
        given = answers(QUESTIONS, WRITTEN, replying(with_first(item("q1", "q1c2", quote))))
        self.assertEqual(given[0], Answer(Said.AChoice, "seconds", quote, (HumanTextKind.Issue, HumanTextKind.ReviewComment)))

    def test_a_choice_must_be_an_id_of_its_own_question(self):
        """A choice id of that question gives AChoice; the same choice text under another question's id is not on offer."""
        offers = {
            "the choice's text and not its id": "seconds",
            "the same choice under the other question's id": "q2c2",
            "an id with white space": " q1c2",
        }
        for name, choice in offers.items():
            with self.subTest(name):
                with self.assertRaises(StandInRefused):
                    answers(QUESTIONS, WRITTEN, replying(with_first(item("q1", choice, "The timeout is in seconds."))))

    def test_a_reply_of_another_shape_is_refused(self):
        """The reply is one JSON object of the shape of STAND_IN_SCHEMA; any other reply raises StandInRefused."""
        good = item("q1", "q1c2", "The timeout is in seconds.")
        shapes = {
            "a list at the top": [good, item("q2", NOT_SAID)],
            "answers as an object": {"answers": {"q1": good}},
            "a field left out": with_first({"question": "q1", "choice": "q1c2", "quote": "The timeout is in seconds."}),
            "a field that is not text": with_first({**good, "answer": None}),
            "a question id that is a number": {"answers": [{**good, "question": 1}, item("q2", NOT_SAID)]},
            "a field the schema does not have": with_first({**good, "confidence": "high"}),
            "a key the schema does not have": {**with_first(good), "notes": "none"},
        }
        for name, payload in shapes.items():
            with self.subTest(name):
                with self.assertRaises(StandInRefused):
                    answers(QUESTIONS, WRITTEN, replying(payload))
        with self.assertRaises(StandInRefused):
            answers(QUESTIONS, WRITTEN, lambda prompt: "```json\n" + json.dumps(with_first(good)) + "\n```")

    def test_nothing_carries_no_choice_quote_or_answer(self):
        """For Nothing, `choice` and `quote` are empty and `quote_from` too, whatever the other fields hold."""
        given = answers(QUESTIONS, WRITTEN, replying(with_first(
            item("q1", NOT_SAID, "The timeout is in seconds.", "seconds"),
        )))
        self.assertEqual(given[0], Answer(Said.Nothing, "", "", ()))

    def test_one_question_answered_twice_is_refused_even_when_another_is_left_out(self):
        """Every question's id exactly once and no other: the count of items matches though one question is missing."""
        payload = {"answers": [item("q1", "q1c2", "The timeout is in seconds."), item("q1", NOT_SAID)]}
        with self.assertRaises(StandInRefused):
            answers(QUESTIONS, WRITTEN, replying(payload))


if __name__ == "__main__":
    unittest.main()
