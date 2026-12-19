"""Probes of the flow in two steps and a person's answers: a stored read that was tampered with, texts that are no
read, answers in spellings the frozen tests do not try, and write_suite against read_ticket then write_from, on a ticket
that offers a choice. Prepared replies stand in for the model; pytest runs for real on a tiny made-up repo.
"""

import dataclasses
import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import personanswers
from blamingo_auditor.pipeline import (
    Asked, NotATicketRead, ReadEnding, Step, StepState, SuiteEnding, TicketRead, read_ticket, write_from, write_suite,
)
from blamingo_auditor.questions import EXACTLY_THIS_FORM, QuestionKind
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.standin import Answer, HumanTextKind, Said
from tests.test_two_steps import Prepared, a_test, answers_text, listed

BASE = "def balance():\n    return 0\n"
R1 = "Add transfer(amount, to_self=False) to bank.py, which returns the amount moved."
SAME = "A transfer to the same account may raise ValueError or change nothing."
EXAMPLE = "The message could be e.g. 'same account'."
R3 = "The balance stays as it is."
TICKET = f"Transfers are missing.\n{R1}\n{SAME}\n{EXAMPLE}\n{R3}"
REQUIREMENTS = {"requirements": [
    {"sentence": R1, "kind": "Requirement"},
    {"sentence": SAME, "kind": "Requirement"},
    {"sentence": EXAMPLE, "kind": "Example"},
    {"sentence": R3, "kind": "Requirement"},
]}
PREPARED = {"outside_documents": [], "alternatives": [{"quote": SAME, "outcomes": ["raises", "changes nothing"]}],
            "files": ["bank.py"]}
NO_READING = {"decisions": []}
UNREADABLE = "these are not the files"
NOT_SAID = "Transfers also send a letter to the bank's manager."

SUITE = (
    "import pytest\n"
    + a_test("test_returns_amount", "A transfer returns the amount moved.", "Checks the answer on: R1",
             "    assert bank.transfer(5) == 5")
    + a_test("test_balance", "The balance is unchanged.", "Checks the answer on: R2", "    assert bank.balance() == 0",
             guard=True)
    + a_test("test_same_account", "A transfer to the same account raises.", "Checks the answer on: Q1",
             "    with pytest.raises(ValueError):\n        bank.transfer(5, to_self=True)")
)


def replies(**more: list) -> Prepared:
    return Prepared(prepare=[PREPARED], requirements=[REQUIREMENTS], reading=[NO_READING] * 3, grouping=[{"groups": []}], **more)


class TwoStepsProbe(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name) / "base"
        self.base.mkdir()
        (self.base / "bank.py").write_text(BASE)

    def stored(self) -> dict:
        read = read_ticket(TICKET, "made/up", self.base, replies().calls())
        self.assertEqual(read.ending, ReadEnding.ReadyForAnswers)
        self.assertEqual([item.question.topic for item in read.asked][0].endswith(SAME), True)
        return json.loads(read.to_json())

    def tampered_then_written(self, stored: dict, answers: str) -> tuple[TicketRead, object] | None:
        """The tampered read written from, or None when from_json refuses it with its named error."""
        try:
            read = TicketRead.from_json(json.dumps(stored))
        except NotATicketRead:
            return None
        person = personanswers.parse(answers, read)
        result = write_from(read, person.answers, self.base, Prepared(writing=[UNREADABLE] * 2).calls(), LocalRunner(),
                            timeout_s=120.0)
        return read, result

    def given_sentences(self, result) -> list[str]:
        return [answer.text for answer in result.answers]

    def test_a_stored_read_whose_overlapping_requirement_is_no_longer_listed_does_not_give_it_to_the_writer(self):
        """Contract: from_json refuses anything that is not a read_ticket result; a requirement that overlaps a choice
        nobody settled is withheld. A stored read with `overlapping_a_choice` emptied is no such result."""
        stored = self.stored()
        self.assertEqual([item["sentence"] for item in stored["overlapping_a_choice"]], [SAME])
        stored["overlapping_a_choice"] = []
        written = self.tampered_then_written(
            stored, answers_text({"question": "q1", "no_answer": True}, {"question": "q2", "no_answer": True}),
        )
        if written is None:
            return
        _, result = written
        self.assertFalse(any(SAME in text for text in self.given_sentences(result)),
                         "a tampered read gave the writer a requirement that waits on an unanswered choice")
        self.assertEqual([item.requirement.sentence for item in result.withheld], [SAME])

    def test_a_stored_read_with_a_requirement_the_ticket_does_not_hold_gives_it_to_no_writer(self):
        """Contract: from_json refuses anything that is not a read_ticket result; a Requirement's sentence is found
        word for word in the ticket. A requirement added to the stored read is in no ticket."""
        stored = self.stored()
        stored["requirements"].append({"sentence": NOT_SAID, "kind": "Requirement"})
        written = self.tampered_then_written(
            stored, answers_text({"question": "q1", "choice": "q1c1"}, {"question": "q2", "no_answer": True}),
        )
        if written is None:
            return
        _, result = written
        self.assertFalse(any(NOT_SAID in text for text in self.given_sentences(result)),
                         "a sentence nobody wrote in the ticket reached the writer as a requirement")

    def test_a_stored_read_with_the_choice_question_removed_is_refused_with_a_named_error_not_a_crash(self):
        """Contract: from_json refuses anything that is not such a result with a named error. A read whose choice the
        ticket offers has no question, asked or over the limit, is none."""
        stored = self.stored()
        stored["asked"] = [item for item in stored["asked"] if item["kind"] != QuestionKind.TicketOffersAChoice.name]
        try:
            written = self.tampered_then_written(stored, answers_text({"question": "q1", "no_answer": True}))
        except (NotATicketRead, personanswers.AnswersRefused):
            return
        if written is None:
            return
        _, result = written
        self.assertFalse(any(SAME in text for text in self.given_sentences(result)))

    def test_texts_of_another_shape_are_refused_with_the_named_error(self):
        """Contract: from_json refuses a key more or missing at any depth, a value of another type, and a name that is
        no member of its enum, always with NotATicketRead."""
        stored = self.stored()

        def changed(**top):
            return json.dumps({**stored, **top})

        prepared, asked = stored["prepared"], stored["asked"]
        first = asked[0]
        for name, text in {
            "a key more inside prepared": changed(prepared={**prepared, "sealed": True}),
            "a key missing inside an asked question": changed(asked=[{"kind": first["kind"], "source": first["source"]}]),
            "an enum by its value in lower case": changed(ending="readyforanswers"),
            "a requirement kind that does not exist": changed(requirements=[{"sentence": R1, "kind": "Must"}]),
            "a step state that does not exist": changed(steps=[{**stored["steps"][0], "state": "Skipped"}]),
            "a number where a text is": changed(repo=5),
            "true where a text is": changed(ticket=True),
            "an object where a list is": changed(readings={"reader": "x", "decisions": []}),
            "a list where a mapping is": changed(asked=[{**first, "question": {**first["question"], "readers_by_choice": []}}]),
            "lists nested deep where a reading is": changed(readings=json.loads("[" * 400 + "]" * 400)),
            "a suite result's shape with the form": json.dumps({"form": stored["form"], "ending": "Sealable",
                                                                "files": {}, "tests": []}),
            "NaN where a text is": json.dumps(stored).replace(json.dumps(stored["repo"]), "NaN", 1),
        }.items():
            with self.subTest(name):
                with self.assertRaises(NotATicketRead):
                    TicketRead.from_json(text)

    def test_answers_in_spellings_that_are_not_a_choice_on_offer_or_not_the_form_are_refused(self):
        """Contract: an answer is exactly one of a choice on offer by its id, words that are not empty, or no answer;
        anything else is refused with a named error."""
        read = TicketRead.from_json(json.dumps(self.stored()))
        q2 = {"question": "q2", "no_answer": True}
        for name, (text, kind) in {
            "a choice id in another case": (answers_text({"question": "q1", "choice": "Q1C1"}, q2),
                                            personanswers.RefusalKind.ChoiceNotOnOffer),
            "a choice by its text, not its id": (answers_text({"question": "q1", "choice": "raises"}, q2),
                                                 personanswers.RefusalKind.ChoiceNotOnOffer),
            "a question id with white space": (answers_text({"question": " q1", "choice": "q1c1"}, q2),
                                               personanswers.RefusalKind.QuestionNotAsked),
            "words that are only white space": (answers_text({"question": "q1", "words": " \n\t "}, q2),
                                                personanswers.RefusalKind.NotTheForm),
            "an answerer who is only white space": (answers_text({"question": "q1", "choice": "q1c1"}, q2,
                                                                 answered_by="  "),
                                                    personanswers.RefusalKind.NotTheForm),
            "no answer false": (answers_text({"question": "q1", "no_answer": False}, q2),
                                personanswers.RefusalKind.NotTheForm),
            "no answer as 1": (answers_text({"question": "q1", "no_answer": 1}, q2),
                               personanswers.RefusalKind.NotTheForm),
            "a choice as a list": (answers_text({"question": "q1", "choice": ["q1c1"]}, q2),
                                   personanswers.RefusalKind.NotTheForm),
        }.items():
            with self.subTest(name):
                with self.assertRaises(personanswers.AnswersRefused) as caught:
                    personanswers.parse(text, read)
                self.assertEqual(caught.exception.kind, kind)

    def test_a_reply_that_gives_a_key_twice_is_refused_not_read_as_its_last_value(self):
        """Contract: a reply that answers one question twice, or is not the form, is refused. A JSON object that gives
        one key twice says two things; taking the last silently writes a suite from one the parser picked."""
        read = TicketRead.from_json(json.dumps(self.stored()))
        q2 = '{"question": "q2", "no_answer": true}'
        for name, text in {
            "a choice twice in one item": (
                '{"answered_by": "made-up-person", "answers": ['
                '{"question": "q1", "choice": "q1c2", "choice": "q1c1"}, ' + q2 + ']}'),
            "the question twice in one item": (
                '{"answered_by": "made-up-person", "answers": ['
                '{"question": "q2", "question": "q1", "choice": "q1c1"}, ' + q2 + ']}'),
            "the answers twice": (
                '{"answered_by": "made-up-person", '
                '"answers": [{"question": "q1", "choice": "q1c2"}, ' + q2 + '], '
                '"answers": [{"question": "q1", "choice": "q1c1"}, ' + q2 + ']}'),
        }.items():
            with self.subTest(name):
                with self.assertRaises(personanswers.AnswersRefused):
                    personanswers.parse(text, read)

    def test_a_choice_the_person_leaves_unanswered_gets_no_test_and_keeps_its_requirement_withheld(self):
        """Contract: a question the person left unanswered is an answer of nothing, so it gets no test (decision 210)."""
        read = TicketRead.from_json(json.dumps(self.stored()))
        person = personanswers.parse(
            answers_text({"question": "q1", "no_answer": True}, {"question": "q2", "no_answer": True}), read,
        )
        self.assertEqual(person.unanswered, ("q1", "q2"))
        result = write_from(read, person.answers, self.base, Prepared(writing=[listed(SUITE)] * 2).calls(),
                            LocalRunner(), timeout_s=120.0)
        self.assertEqual([(record.question.kind, record.asked) for record in result.questions][0],
                         (QuestionKind.TicketOffersAChoice, Asked.NobodySettledIt))
        self.assertEqual([(item.requirement.sentence, item.asked) for item in result.withheld],
                         [(SAME, Asked.NobodySettledIt)])
        self.assertEqual([answer.name for answer in result.answers], ["R1", "R2"])
        self.assertNotIn(result.ending, (SuiteEnding.Sealable, SuiteEnding.SealableAfterRewrite),
                         "a suite with a test of the choice nobody settled was sealable")

    def test_write_suite_is_read_ticket_then_write_from_and_names_every_fault_of_the_answers(self):
        """Contract: write_suite stays, and is the two in a row; every test and probe of today must still pass, so its
        records are today's, also the detail of refused answers, which today names every fault."""
        stand_in = [Answer(Said.AChoice, "raises", "Raise it.", (HumanTextKind.PullRequest,))]
        whole = write_suite(TICKET, "made/up", self.base, replies(writing=[listed(SUITE)] * 2).calls(),
                            lambda questions: stand_in, LocalRunner(), timeout_s=120.0, question_limit=1)
        read = read_ticket(TICKET, "made/up", self.base, replies().calls(), question_limit=1)
        self.assertEqual([item.kind for item in read.over_the_limit], [QuestionKind.Example])
        split = write_from(TicketRead.from_json(read.to_json()), stand_in, self.base,
                           Prepared(writing=[listed(SUITE)] * 2).calls(), LocalRunner(), timeout_s=120.0)
        with self.subTest("the same result"):
            for field in ("ending", "steps", "prepared", "notes", "requirements", "readings", "questions",
                          "assumptions", "answers", "tests", "withheld"):
                self.assertEqual(getattr(split, field), getattr(whole, field), field)
            self.assertEqual(dict(split.files), dict(whole.files))
            self.assertEqual([(a.attempt, a.state, a.told) for a in split.attempts],
                             [(a.attempt, a.state, a.told) for a in whole.attempts])
        with self.subTest("every fault of the answers is named, as today"):
            two_faults = [Answer(Said.AChoice, "neither", "Neither.", (HumanTextKind.PullRequest,)),
                          Answer(Said.AChoice, EXACTLY_THIS_FORM, "Exactly.", ())]
            refused = write_suite(TICKET, "made/up", self.base, replies().calls(), lambda questions: two_faults,
                                  LocalRunner(), timeout_s=120.0, question_limit=2)
            self.assertEqual((refused.steps[-1].step, refused.steps[-1].state), (Step.Answers, StepState.ReplyRefused))
            self.assertIn("answer 1", refused.steps[-1].detail)
            self.assertIn("answer 2", refused.steps[-1].detail)


if __name__ == "__main__":
    unittest.main()
