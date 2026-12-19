"""The flow in two steps with a person's answers: `pipeline.read_ticket`, a stored TicketRead read back in a fresh call,
`personanswers.parse` and `pipeline.write_from`, with prepared replies in place of the model and pytest run for real on
a tiny made-up repo in a temporary folder. Nothing here is a result.
"""

import dataclasses
import json
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path

from blamingo_auditor import personanswers
from blamingo_auditor.personanswers import ChoiceShown, QuestionShown, RefusalKind
from blamingo_auditor.pipeline import (
    Asked, AttemptState, ModelCalls, NotATicketRead, NotReadyForAnswers, ReadEnding, Step, StepState, SuiteEnding,
    TicketRead, read_ticket, write_from, write_suite,
)
from blamingo_auditor.questions import ANY_FORM_THAT_SAYS_THE_SAME, EXACTLY_THIS_FORM, ONLY_AN_EXAMPLE, QuestionKind
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.standin import HumanTextKind, Said
from blamingo_auditor.testwriter import Basis, listed_files_call

BASE = "def balance():\n    return 0\n"
TICKET = (
    "Transfers are missing.\nAdd transfer(amount) to bank.py, which returns the amount moved.\n"
    "A negative amount is refused with ValueError.\nThe message could be e.g. 'negative amount'.\n"
    "The balance stays as it is."
)
R1 = "Add transfer(amount) to bank.py, which returns the amount moved."
R2 = "A negative amount is refused with ValueError."
EXAMPLE = "The message could be e.g. 'negative amount'."
R3 = "The balance stays as it is."
REQUIREMENTS = {"requirements": [
    {"sentence": R1, "kind": "Requirement"},
    {"sentence": R2, "kind": "Requirement"},
    {"sentence": EXAMPLE, "kind": "Example"},
    {"sentence": R3, "kind": "Requirement"},
]}
PREPARED = {"outside_documents": [], "alternatives": [], "files": ["bank.py"]}
# Two readers allow a zero amount and one refuses it, so it is a question.
READINGS = [
    {"decisions": [{"topic": "zero amount", "choice": "allowed"}]},
    {"decisions": [{"topic": "zero amount", "choice": "refused"}]},
    {"decisions": [{"topic": "zero amount", "choice": "allowed"}]},
]
GROUPING = {"groups": [{"positions": [{"decisions": ["d1", "d3"]}, {"decisions": ["d2"]}]}]}
PERSONS_WORDS = "A transfer of zero moves nothing and returns 0."


def a_test(name: str, sentence: str, check: str, body: str, guard: bool = False) -> str:
    marked = "\n    Guards existing behaviour." if guard else ""
    return f'\n\ndef {name}():\n    """{sentence}\n\n    {check}{marked}\n    """\n    import bank\n\n{body}\n'


STATED = (
    "import pytest\n"
    + a_test("test_returns_amount", "A transfer returns the amount moved.", "Checks the answer on: R1",
             "    assert bank.transfer(5) == 5")
    + a_test("test_negative", "A negative amount raises ValueError.", "Checks the answer on: R2",
             "    with pytest.raises(ValueError):\n        bank.transfer(-1)")
    + a_test("test_balance", "The balance is unchanged.", "Checks the answer on: R3", "    assert bank.balance() == 0",
             guard=True)
)
MESSAGE_SUITE = STATED + a_test(
    "test_message_free", "A negative amount gives some message.", "Checks the answer on: Q1",
    "    with pytest.raises(ValueError) as e:\n        bank.transfer(-1)\n    assert str(e.value)",
)
ZERO_SUITE = STATED + a_test(
    "test_zero", "A transfer of zero returns 0.", "Checks the answer on: Q1", "    assert bank.transfer(0) == 0",
)


def listed(source: str) -> str:
    return json.dumps({"files": [{"path": "tests/test_bank.py", "source": source}]})


def answers_text(*items: dict, answered_by: str = "made-up-person") -> str:
    return json.dumps({"answered_by": answered_by, "answers": list(items)})


class Prepared:
    """Prepared replies for every kind of call, each kind answered in order, and every prompt kept by kind."""

    def __init__(self, **replies: list):
        self.replies = {kind: list(texts) for kind, texts in replies.items()}
        self.prompts: dict[str, list[str]] = {kind: [] for kind in ("prepare", "requirements", "reading", "grouping", "writing")}

    def call(self, kind: str) -> Callable[[str], str]:
        def ask(prompt: str) -> str:
            self.prompts[kind].append(prompt)
            reply = self.replies[kind].pop(0)
            if isinstance(reply, BaseException):
                raise reply
            return reply if isinstance(reply, str) else json.dumps(reply)

        return ask

    def calls(self) -> ModelCalls:
        return ModelCalls(
            prepare=self.call("prepare"), requirements=self.call("requirements"), reading=self.call("reading"),
            grouping=self.call("grouping"), writing=listed_files_call(self.call("writing")),
        )


def reading_replies(**more: list) -> Prepared:
    return Prepared(prepare=[PREPARED], requirements=[REQUIREMENTS], reading=list(READINGS), grouping=[GROUPING], **more)


class TwoStepsTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name) / "base"
        self.base.mkdir()
        (self.base / "bank.py").write_text(BASE)

    def read(self, prepared: Prepared, ticket: str = TICKET) -> TicketRead:
        return read_ticket(ticket, "made/up", self.base, prepared.calls())

    def test_a_read_stored_as_json_and_written_from_in_a_fresh_call_gives_the_suite_write_suite_gives(self):
        first = reading_replies()
        read = self.read(first)
        self.assertEqual(read.ending, ReadEnding.ReadyForAnswers)
        self.assertEqual(first.prompts["writing"], [])
        stored = read.to_json()

        shown = personanswers.questions_for_a_person(TicketRead.from_json(stored))
        self.assertEqual(shown, (
            QuestionShown("q1", QuestionKind.Example, f"{ONLY_AN_EXAMPLE} {EXAMPLE}",
                          (ChoiceShown("q1c1", EXACTLY_THIS_FORM), ChoiceShown("q1c2", ANY_FORM_THAT_SAYS_THE_SAME))),
            QuestionShown("q2", QuestionKind.ReadingsDiffer, "zero amount",
                          (ChoiceShown("q2c1", "allowed"), ChoiceShown("q2c2", "refused"))),
        ))

        back = TicketRead.from_json(stored)
        self.assertEqual(back, read)
        person = personanswers.parse(
            answers_text({"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}), back,
        )
        self.assertEqual(person.answered_by, "made-up-person")
        self.assertEqual(person.unanswered, ("q2",))
        self.assertEqual([(answer.said, answer.choice) for answer in person.answers],
                         [(Said.AChoice, ANY_FORM_THAT_SAYS_THE_SAME), (Said.Nothing, "")])

        second = Prepared(writing=[listed(MESSAGE_SUITE)])
        written = write_from(back, person.answers, self.base, second.calls(), LocalRunner(), timeout_s=120.0)
        self.assertEqual([len(second.prompts[kind]) for kind in ("prepare", "requirements", "reading", "grouping")],
                         [0, 0, 0, 0])

        def the_same_answers(questions):
            return [dataclasses.replace(answer, quote_from=(HumanTextKind.PullRequest,))
                    if answer.said is not Said.Nothing else answer for answer in person.answers]

        whole = write_suite(TICKET, "made/up", self.base, reading_replies(writing=[listed(MESSAGE_SUITE)]).calls(),
                            the_same_answers, LocalRunner(), timeout_s=120.0)

        self.assertEqual(written.ending, SuiteEnding.Sealable)
        for field in ("ending", "steps", "prepared", "notes", "requirements", "readings", "assumptions", "answers",
                      "tests", "withheld"):
            self.assertEqual(getattr(written, field), getattr(whole, field), field)
        self.assertEqual(dict(written.files), dict(whole.files))
        self.assertEqual(dict(written.files), {"tests/test_bank.py": MESSAGE_SUITE})
        self.assertEqual(
            [(record.question, record.asked, record.name, record.answer.said, record.answer.choice) for record in written.questions],
            [(record.question, record.asked, record.name, record.answer.said, record.answer.choice) for record in whole.questions],
        )
        self.assertEqual([attempt.state for attempt in written.attempts], [AttemptState.HeldAtTheSeal])
        self.assertEqual([(answer.name, answer.basis) for answer in written.answers],
                         [("R1", Basis.Stated), ("R2", Basis.Stated), ("R3", Basis.Stated), ("Q1", Basis.Answered)])

    def test_a_question_the_person_leaves_unanswered_gets_no_test_and_their_own_words_reach_the_writer(self):
        read = TicketRead.from_json(self.read(reading_replies()).to_json())
        person = personanswers.parse(
            answers_text({"question": "q1", "no_answer": True}, {"question": "q2", "words": PERSONS_WORDS}), read,
        )
        self.assertEqual(person.unanswered, ("q1",))

        prepared = Prepared(writing=[listed(ZERO_SUITE)])
        result = write_from(read, person.answers, self.base, prepared.calls(), LocalRunner(), timeout_s=120.0)

        self.assertEqual(result.ending, SuiteEnding.Sealable)
        self.assertEqual([(record.question.kind, record.asked, record.name) for record in result.questions],
                         [(QuestionKind.Example, Asked.NobodySettledIt, ""), (QuestionKind.ReadingsDiffer, Asked.Settled, "Q1")])
        self.assertEqual(result.unsettled_examples, (EXAMPLE,))
        self.assertEqual([answer.name for answer in result.answers], ["R1", "R2", "R3", "Q1"])
        self.assertIn(PERSONS_WORDS, result.answers[3].text)
        self.assertIn(PERSONS_WORDS, prepared.prompts["writing"][0])
        self.assertFalse(any(EXAMPLE in answer.text for answer in result.answers))
        self.assertEqual({test.answer for test in result.tests}, {"R1", "R2", "R3", "Q1"})

        # A suite with a test for a second settled question, which nobody settled, is refused twice.
        with_the_unanswered = ZERO_SUITE + a_test(
            "test_message_named", "A negative amount names itself.", "Checks the answer on: Q2",
            "    with pytest.raises(ValueError) as e:\n        bank.transfer(-1)\n    assert str(e.value)",
        )
        refused = write_from(read, person.answers, self.base,
                             Prepared(writing=[listed(with_the_unanswered)] * 2).calls(), LocalRunner(), timeout_s=120.0)
        self.assertEqual(refused.ending, SuiteEnding.Refused)
        self.assertEqual([attempt.state for attempt in refused.attempts],
                         [AttemptState.RefusedByTheWriter, AttemptState.RefusedByTheWriter])

    def test_answers_that_are_not_the_form_or_do_not_fit_the_questions_are_refused_and_say_why(self):
        read = self.read(reading_replies())
        q2_unanswered = {"question": "q2", "no_answer": True}
        refused = {
            "a question not asked": (
                answers_text({"question": "q1", "choice": "q1c1"}, q2_unanswered, {"question": "q3", "no_answer": True}),
                RefusalKind.QuestionNotAsked, "q3",
            ),
            "an id in another case": (
                answers_text({"question": "Q1", "choice": "q1c1"}, q2_unanswered), RefusalKind.QuestionNotAsked, "Q1",
            ),
            "a question answered twice": (
                answers_text({"question": "q1", "choice": "q1c1"}, {"question": "q1", "words": "Any wording."},
                             q2_unanswered),
                RefusalKind.QuestionAnsweredTwice, "q1",
            ),
            "a question left out": (answers_text(q2_unanswered), RefusalKind.QuestionLeftOut, "q1"),
            "a choice of another question": (
                answers_text({"question": "q1", "choice": "q2c1"}, q2_unanswered), RefusalKind.ChoiceNotOnOffer, "q1",
            ),
            "a choice and words": (
                answers_text({"question": "q1", "choice": "q1c1", "words": "Exactly so."}, q2_unanswered),
                RefusalKind.ChoiceAndWords, "q1",
            ),
            "not JSON": ("q1: q1c1", RefusalKind.NotTheForm, ""),
            "nobody named": (
                answers_text({"question": "q1", "choice": "q1c1"}, q2_unanswered, answered_by=""),
                RefusalKind.NotTheForm, "",
            ),
            "words that are empty": (
                answers_text({"question": "q1", "words": ""}, q2_unanswered), RefusalKind.NotTheForm, "",
            ),
        }
        for name, (text, kind, named) in refused.items():
            with self.subTest(name):
                with self.assertRaises(personanswers.AnswersRefused) as caught:
                    personanswers.parse(text, read)
                self.assertEqual(caught.exception.kind, kind)
                self.assertIn(named, caught.exception.detail)

    def test_a_read_that_is_not_ready_round_trips_and_cannot_be_written_from_and_a_text_that_is_no_read_is_refused(self):
        outside = "Follow https://specs.example.org/transfers exactly.\n" + TICKET
        not_auditable = self.read(
            Prepared(prepare=[{**PREPARED, "outside_documents": ["https://specs.example.org/transfers"]}]), outside,
        )
        failed = self.read(Prepared(prepare=[RuntimeError("made-up connection reset")]))
        self.assertEqual((not_auditable.ending, failed.ending), (ReadEnding.NotAuditable, ReadEnding.StepFailed))
        self.assertEqual((failed.steps[-1].step, failed.steps[-1].state), (Step.Prepare, StepState.CallFailed))
        for read in (not_auditable, failed):
            with self.subTest(read.ending):
                self.assertEqual(TicketRead.from_json(read.to_json()), read)
                with self.assertRaises(NotReadyForAnswers):
                    write_from(read, (), self.base, Prepared().calls(), LocalRunner(), timeout_s=120.0)
                with self.assertRaises(NotReadyForAnswers):
                    personanswers.questions_for_a_person(read)

        stored = json.loads(self.read(reading_replies()).to_json())
        no_ending = {key: value for key, value in stored.items() if key != "ending"}
        for name, text in {
            "not JSON": "a ticket read",
            "a list": "[]",
            "an empty object": "{}",
            "an ending that does not exist": json.dumps({**stored, "ending": "Bogus"}),
            "a key more": json.dumps({**stored, "sealed": True}),
            "a key missing": json.dumps(no_ending),
            "another form": json.dumps({**stored, "form": "blamingo-ticket-read-0"}),
            "nested too deep": "[" * 100000 + "]" * 100000,
        }.items():
            with self.subTest(name):
                with self.assertRaises(NotATicketRead):
                    TicketRead.from_json(text)

    def test_write_from_refuses_answers_that_are_not_one_per_question_before_any_call(self):
        read = self.read(reading_replies())
        person = personanswers.parse(
            answers_text({"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}), read,
        )
        for name, answers in {
            "one answer for two questions": person.answers[:1],
            "a choice not on offer": (dataclasses.replace(person.answers[0], choice="refused"), person.answers[1]),
        }.items():
            with self.subTest(name):
                prepared = Prepared(writing=[listed(MESSAGE_SUITE)])
                result = write_from(read, answers, self.base, prepared.calls(), LocalRunner(), timeout_s=120.0)
                self.assertEqual(result.ending, SuiteEnding.StepFailed)
                self.assertEqual((result.steps[-1].step, result.steps[-1].state), (Step.Answers, StepState.ReplyRefused))
                self.assertEqual(prepared.prompts["writing"], [])
                self.assertEqual(dict(result.files), {})


if __name__ == "__main__":
    unittest.main()
