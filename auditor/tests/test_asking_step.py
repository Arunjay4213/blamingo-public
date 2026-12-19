"""The first step of the audit, asking the person what the ticket leaves open (issue #675, review of 2026-12-12 A7, A8
and A9): with prepared replies in place of the model, and pytest run for real on a tiny made-up repo only where a
check at the seal is the point. Nothing here is a result.
"""

import json
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path

from blamingo_auditor import jobs, personanswers, sealedvault, testwriter
from blamingo_auditor.pipeline import (
    Asked, AttemptState, CheckedAtTheSeal, ModelCalls, ReadEnding, Step, StepState, SuiteEnding, TicketRead,
    read_ticket, write_from, write_suite,
)
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.standin import Answer, HumanTextKind, Said
from blamingo_auditor.suitechecks import SuiteFaultKind
from blamingo_auditor.testwriter import WITHHELD_WORDING, listed_files_call, topic_without_quoted

BASE = "def balance():\n    return 0\n"
TICKET = "Transfers are missing.\nAdd transfer(amount) to bank.py, which returns the amount moved.\n"
R1 = "Add transfer(amount) to bank.py, which returns the amount moved."
PREPARED = {"outside_documents": [], "alternatives": [], "files": ["bank.py"]}
REQUIREMENTS = {"requirements": [{"sentence": R1, "kind": "Requirement"}]}


class StopTheWriter(Exception):
    """Raised by the writer's stand-in once it has kept its prompt, so no test is written and nothing runs."""


class Prepared:
    """Prepared replies for every kind of call, each kind answered in order, and every prompt kept by kind. A writer
    with no reply left keeps its prompt and stops the run."""

    def __init__(self, **replies: list):
        self.replies = {kind: list(texts) for kind, texts in replies.items()}
        self.prompts: dict[str, list[str]] = {kind: [] for kind in ("prepare", "requirements", "reading", "grouping", "writing")}

    def call(self, kind: str) -> Callable[[str], str]:
        def ask(prompt: str) -> str:
            self.prompts[kind].append(prompt)
            if kind == "writing" and not self.replies.get(kind):
                raise StopTheWriter()
            reply = self.replies[kind].pop(0)
            return reply if isinstance(reply, str) else json.dumps(reply)

        return ask

    def calls(self) -> ModelCalls:
        return ModelCalls(
            prepare=self.call("prepare"), requirements=self.call("requirements"), reading=self.call("reading"),
            grouping=self.call("grouping"), writing=listed_files_call(self.call("writing")),
        )


def answers_text(*items: dict) -> str:
    return json.dumps({"answered_by": "made-up-person", "answers": list(items)})


def disagreeing(*topics: str) -> tuple[list[dict], dict]:
    """Three readings that disagree on every topic, reader-1 against the other two, and their grouping."""
    readings = [
        {"decisions": [{"topic": topic, "choice": f"{choice} {number}"} for number, topic in enumerate(topics)]}
        for choice in ("allowed", "refused", "refused")
    ]
    count = len(topics)
    groups = [
        {"positions": [{"decisions": [f"d{i + 1}"]}, {"decisions": [f"d{i + 1 + count}", f"d{i + 1 + 2 * count}"]}]}
        for i in range(count)
    ]
    return readings, {"groups": groups}


class Workspace(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.base = self.root / "base"
        self.base.mkdir()
        (self.base / "bank.py").write_text(BASE)

    def start(self, prepared: Prepared, ticket: str = TICKET) -> dict:
        vault = self.root / "vault"
        _, public = sealedvault.new_keys()
        return jobs.start_job("T-1", ticket, "made/up", self.base, vault, public, prepared.calls())


class PersonsOwnWordsTest(Workspace):
    """A7: a person was shown the whole topic and answered it, so their own words reach the writer with it whole."""

    TOPICS = ("What `transfer(0)` returns", "What `transfer(None)` returns")

    def read(self) -> TicketRead:
        readings, grouping = disagreeing(*self.TOPICS)
        return read_ticket(TICKET, "made/up", self.base, Prepared(
            prepare=[PREPARED], requirements=[REQUIREMENTS], reading=readings, grouping=[grouping]).calls())

    def test_the_writer_can_tell_which_case_each_answer_in_own_words_is_about(self):
        read = self.read()
        self.assertEqual([item.question.topic for item in read.asked], list(self.TOPICS))
        person = personanswers.parse(answers_text(
            {"question": "q1", "words": "It returns 0 and logs a warning."},
            {"question": "q2", "words": "It raises TypeError."},
        ), read)
        writer = Prepared()
        result = write_from(read, person.answers, self.base, writer.calls(), LocalRunner())

        self.assertEqual(result.ending, SuiteEnding.StepFailed)
        self.assertEqual([answer.text for answer in result.answers], [
            R1,
            'What `transfer(0)` returns. The people of the change settled it as none of the choices on offer. In '
            'their words: "It returns 0 and logs a warning."',
            'What `transfer(None)` returns. The people of the change settled it as none of the choices on offer. In '
            'their words: "It raises TypeError."',
        ])
        self.assertNotIn(WITHHELD_WORDING, writer.prompts["writing"][0])

    def test_the_stand_ins_answer_in_other_words_still_gets_the_topic_without_a_readers_quoted_wording(self):
        # Issue #418: in the replay the topic is a reader's wording the people of the change never wrote or saw.
        readings, grouping = disagreeing(*self.TOPICS)
        prepared = Prepared(prepare=[PREPARED], requirements=[REQUIREMENTS], reading=readings, grouping=[grouping])

        def stand_in(questions):
            return [Answer(Said.SomethingElse, "It returns 0.", "It returns 0.", (HumanTextKind.PullRequest,)),
                    Answer(Said.Nothing, "", "", ())]

        result = write_suite(TICKET, "made/up", self.base, prepared.calls(), stand_in, LocalRunner())
        self.assertEqual(result.answers[1].text, (
            f"What {WITHHELD_WORDING} returns. The people of the change settled it as none of the choices on offer. In "
            'their words: "It returns 0."'
        ))


class FailedAskStepTest(Workspace):
    """A8: when the readings or their matching fail, the questions are not known, so the read is StepFailed and never
    ReadyForAnswers with no question."""

    def test_a_refused_matching_ends_the_read_and_the_start_step_failed(self):
        readings = [{"decisions": [{"topic": "zero amount", "choice": "allowed"},
                                   {"topic": "zero", "choice": "refused"}]},
                    {"decisions": [{"topic": "zero amount", "choice": "refused"}]},
                    {"decisions": [{"topic": "zero amount", "choice": "refused"}]}]
        # tox 4345's refusal: reader-1's two decisions, d1 and d2, in two positions of one group.
        refused = {"groups": [{"positions": [{"decisions": ["d1"]}, {"decisions": ["d2", "d3", "d4"]}]}]}
        prepared = Prepared(prepare=[PREPARED], requirements=[REQUIREMENTS], reading=readings, grouping=[refused])
        read = read_ticket(TICKET, "made/up", self.base, prepared.calls())

        self.assertEqual(read.ending, ReadEnding.StepFailed)
        self.assertEqual((read.steps[-1].step, read.steps[-1].state), (Step.Grouping, StepState.ReplyRefused))
        self.assertIn("readers are in two positions of one group", read.steps[-1].detail)
        self.assertEqual(TicketRead.from_json(read.to_json()), read)

        started = self.start(Prepared(prepare=[PREPARED], requirements=[REQUIREMENTS], reading=readings,
                                      grouping=[refused]))
        self.assertEqual((started["state"], started["step"], started["step_state"]),
                         ("StepFailed", "Grouping", "ReplyRefused"), started)
        self.assertNotIn("questions", started)

    def test_readings_that_all_fail_end_the_read_step_failed_with_no_matching_asked(self):
        prepared = Prepared(prepare=[PREPARED], requirements=[REQUIREMENTS], reading=["not a reading"] * 3)
        read = read_ticket(TICKET, "made/up", self.base, prepared.calls())

        self.assertEqual(read.ending, ReadEnding.StepFailed)
        self.assertEqual([(step.step, step.reader, step.state) for step in read.steps[2:]], [
            (Step.Reading, "reader-1", StepState.ReplyRefused), (Step.Reading, "reader-2", StepState.ReplyRefused),
            (Step.Reading, "reader-3", StepState.ReplyRefused),
        ])
        self.assertEqual(prepared.prompts["grouping"], [])
        started = self.start(Prepared(prepare=[PREPARED], requirements=[REQUIREMENTS], reading=["not a reading"] * 3))
        self.assertEqual((started["state"], started["step"], started["step_state"]),
                         ("StepFailed", "Reading", "ReplyRefused"), started)

    def test_one_failed_reading_ends_the_read_and_the_start_names_that_reading_though_the_others_were_read(self):
        readings, _ = disagreeing("zero amount")
        replies = [readings[0], "not a reading", readings[2]]
        prepared = Prepared(prepare=[PREPARED], requirements=[REQUIREMENTS], reading=list(replies))
        read = read_ticket(TICKET, "made/up", self.base, prepared.calls())

        self.assertEqual(read.ending, ReadEnding.StepFailed)
        # Every reading is still asked: on Foundry the three requests go together, and the ledger counts each.
        self.assertEqual(len(prepared.prompts["reading"]), 3)
        self.assertEqual(prepared.prompts["grouping"], [])
        self.assertEqual(read.readings, ())
        self.assertEqual(TicketRead.from_json(read.to_json()), read)

        started = self.start(Prepared(prepare=[PREPARED], requirements=[REQUIREMENTS], reading=list(replies)))
        self.assertEqual((started["state"], started["step"], started["step_state"]),
                         ("StepFailed", "Reading", "ReplyRefused"), started)
        self.assertIn("ReadingRefused", started["detail"])

    def test_the_replay_ends_step_failed_too_and_asks_its_stand_in_nothing(self):
        asked = []
        prepared = Prepared(prepare=[PREPARED], requirements=[REQUIREMENTS], reading=["not a reading"] * 3)
        result = write_suite(TICKET, "made/up", self.base, prepared.calls(),
                             lambda questions: asked.append(questions) or [], LocalRunner())
        self.assertEqual((result.ending, asked, prepared.prompts["writing"]), (SuiteEnding.StepFailed, [], []))
        self.assertEqual((result.steps[-1].step, result.steps[-1].state), (Step.Reading, StepState.ReplyRefused))


class UnsettledPointsTest(Workspace):
    """A9: a point the readings disagree on that is over the limit, or that the person leaves unanswered, is named to
    the person and to the writer, and is kept from the tests as the assumptions are."""

    # Sorted by topic, so the fourth, which holds a literal, is over the limit of three.
    TOPICS = ("amount of one", "amount of three", "amount of two", "message `amount too small`")

    def replies(self, **more: list) -> Prepared:
        readings, grouping = disagreeing(*self.TOPICS)
        return Prepared(prepare=[PREPARED], requirements=[REQUIREMENTS], reading=readings, grouping=[grouping], **more)

    def test_job_start_names_the_points_over_the_limit(self):
        started = self.start(self.replies())
        self.assertEqual(started["state"], "ReadyForAnswers")
        self.assertEqual([question["topic"] for question in started["questions"]], list(self.TOPICS[:3]))
        self.assertEqual(started["over_the_limit"], [{"kind": "ReadingsDiffer", "topic": self.TOPICS[3]}])

    def test_a_start_with_every_point_asked_names_none_over_the_limit(self):
        readings, grouping = disagreeing("zero amount")
        started = self.start(Prepared(prepare=[PREPARED], requirements=[REQUIREMENTS], reading=readings,
                                      grouping=[grouping]))
        self.assertEqual(started["over_the_limit"], [])

    def test_the_writer_is_told_to_test_neither_a_point_over_the_limit_nor_one_left_unanswered(self):
        read = read_ticket(TICKET, "made/up", self.base, self.replies().calls())
        person = personanswers.parse(answers_text(
            {"question": "q1", "choice": "q1c1"}, {"question": "q2", "no_answer": True},
            {"question": "q3", "choice": "q3c2"},
        ), read)
        writer = Prepared()
        result = write_from(read, person.answers, self.base, writer.calls(), LocalRunner())

        self.assertEqual([record.asked for record in result.questions],
                         [Asked.Settled, Asked.NobodySettledIt, Asked.Settled, Asked.OverTheLimit])
        prompt = writer.prompts["writing"][0]
        listed = prompt.split(testwriter.UNSETTLED_RULE, 1)[1]
        self.assertEqual(listed.splitlines()[:2], [
            f"  - {self.TOPICS[1]}", f"  - {topic_without_quoted(self.TOPICS[3])}",
        ])
        self.assertNotIn(self.TOPICS[0], listed)
        self.assertNotIn(self.TOPICS[2], listed)

    def test_a_suite_that_uses_the_literal_of_a_point_over_the_limit_is_refused_at_the_seal(self):
        suite = (
            '\n\ndef test_returns_amount():\n    """A transfer returns the amount moved.\n\n    Checks the answer on: R1\n'
            '    """\n    import bank\n\n    note = "amount too small"\n    assert bank.transfer(5) == 5, note\n'
            '\n\ndef test_balance():\n    """The balance is 0.\n\n    Checks the answer on: R1\n    Guards existing '
            'behaviour.\n    """\n    import bank\n\n    assert bank.balance() == 0\n'
        )
        listed = json.dumps({"files": [{"path": "tests/test_bank.py", "source": suite}]})
        read = read_ticket(TICKET, "made/up", self.base, self.replies().calls())
        person = personanswers.parse(answers_text(*(
            {"question": f"q{number}", "no_answer": True} for number in (1, 2, 3)
        )), read)
        result = write_from(read, person.answers, self.base, Prepared(writing=[listed] * 2).calls(), LocalRunner(),
                            timeout_s=120.0)

        self.assertEqual(result.ending, SuiteEnding.Refused)
        self.assertEqual([attempt.state for attempt in result.attempts], [AttemptState.RefusedAtTheSeal] * 2)
        outcome = result.attempts[0].outcome
        self.assertIsInstance(outcome, CheckedAtTheSeal)
        self.assertEqual([(fault.kind, fault.detail) for fault in outcome.report.literals.faults],
                         [(SuiteFaultKind.TestsAnAssumption, "amount too small")])


if __name__ == "__main__":
    unittest.main()
