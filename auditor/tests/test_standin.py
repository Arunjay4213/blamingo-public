"""The stand-in for the person of a made-up change, with a stand-in for the model. Nothing here is a result."""

import json
import unittest

from blamingo_auditor.questions import Question
from blamingo_auditor.standin import NOT_SAID, SAID_OTHERWISE, Answer, HumanText, HumanTextKind, Said, StandInRefused, answers

QUESTIONS = (
    Question("rounding", ("round up", "round down"), {"round up": ("reader-1",), "round down": ("reader-2",)}, ()),
    Question("message", ("exactly this form", "any form"), {}, ()),
    Question("zero amount", ("allowed", "refused"), {"allowed": ("reader-1",), "refused": ("reader-3",)}, ()),
)
WRITTEN = (
    HumanText(HumanTextKind.PullRequest, "made-up-author", "We round   up,\nalways.\nThanks for the review."),
    HumanText(HumanTextKind.Review, "made-up-reviewer", "We round up, always. Looks good to me."),
    HumanText(HumanTextKind.IssueComment, "made-up-reporter", "A zero amount should fail with a clear error."),
)
GOOD = [
    {"question": "q1", "choice": "q1c1", "quote": "We round up, always.", "answer": ""},
    {"question": "q2", "choice": NOT_SAID, "quote": "", "answer": ""},
    {"question": "q3", "choice": SAID_OTHERWISE, "quote": "A zero amount should fail with a clear error.",
     "answer": "A zero amount fails with an error that says why."},
]


def replying(items: list[dict], prompts: list[str]):
    def ask(prompt: str) -> str:
        prompts.append(prompt)
        return json.dumps({"answers": items})

    return ask


class AnswersTest(unittest.TestCase):
    def test_each_answer_is_a_choice_something_else_or_nothing_and_rests_on_words_people_wrote(self):
        given = answers(QUESTIONS, WRITTEN, replying(GOOD, []))

        self.assertEqual(given, (
            Answer(Said.AChoice, "round up", "We round up, always.", (HumanTextKind.PullRequest, HumanTextKind.Review)),
            Answer(Said.Nothing, "", "", ()),
            Answer(
                Said.SomethingElse, "A zero amount fails with an error that says why.",
                "A zero amount should fail with a clear error.", (HumanTextKind.IssueComment,),
            ),
        ))

    def test_any_other_reply_is_refused(self):
        def changed(position: int, **fields) -> list[dict]:
            items = [dict(item) for item in GOOD]
            items[position].update(fields)
            return items

        refused = {
            "a choice whose quote people did not write": changed(0, quote="We always round down."),
            "a choice with no quote": changed(0, quote=""),
            "something else whose quote people did not write": changed(2, quote="Zero is fine."),
            "something else with no answer": changed(2, answer="  "),
            "a choice that is not on offer": changed(0, choice="q1c3"),
            "a choice of another question": changed(0, choice="q2c1"),
            "a question left out": GOOD[:2],
            "a question answered twice": [*GOOD, GOOD[0]],
            "a question that was not asked": [*GOOD, {"question": "q4", "choice": NOT_SAID, "quote": "", "answer": ""}],
        }
        for name, items in refused.items():
            with self.subTest(name):
                with self.assertRaises(StandInRefused):
                    answers(QUESTIONS, WRITTEN, replying(items, []))
        with self.assertRaises(StandInRefused):
            answers(QUESTIONS, WRITTEN, lambda prompt: "not json")

    def test_the_prompt_holds_what_people_wrote_and_every_choice_and_no_question_makes_no_call(self):
        prompts: list[str] = []
        answers(QUESTIONS, WRITTEN, replying(GOOD, prompts))

        self.assertEqual(len(prompts), 1)
        for written in WRITTEN:
            self.assertIn(written.text, prompts[0])
            self.assertIn(written.author, prompts[0])
        for question in QUESTIONS:
            self.assertIn(question.topic, prompts[0])
            for choice in question.choices:
                self.assertIn(choice, prompts[0])

        self.assertEqual(answers((), WRITTEN, replying(GOOD, prompts)), ())
        self.assertEqual(len(prompts), 1)


if __name__ == "__main__":
    unittest.main()
