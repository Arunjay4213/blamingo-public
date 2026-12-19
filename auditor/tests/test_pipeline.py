"""From a made-up ticket to a suite that passed the checks at the seal, with prepared replies in place of the model and
pytest run for real on a tiny repo in a temporary folder. Nothing here is a result.

The first test is the run of `experiments/auditor-first-calls-2026-11/dry_run3.py`, the last check of the pilot's
script before its paid run, as a test of `pipeline.write_suite`.
"""

import json
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path

from blamingo_auditor import suitechecks
from blamingo_auditor.model import BudgetSpent
from blamingo_auditor.pipeline import (
    Asked, AttemptState, ModelCalls, Step, StepState, SuiteEnding, write_suite,
)
from blamingo_auditor.questions import ANY_FORM_THAT_SAYS_THE_SAME, EXACTLY_THIS_FORM, QuestionKind
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.standin import Answer, HumanTextKind, Said
from blamingo_auditor.testwriter import Basis, listed_files_call
from blamingo_auditor.ticketread import Auditable, RequirementKind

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
AGREED_READING = {"decisions": [{"topic": "zero amount", "choice": "allowed"}]}
ONE_GROUP = {"groups": [{"positions": [{"decisions": ["d1", "d2", "d3"]}]}]}
PEOPLES_WORDS = "The wording of the message is free."


def a_test(name: str, sentence: str, check: str, body: str, guard: bool = False) -> str:
    marked = "\n    Guards existing behaviour." if guard else ""
    return f'\n\ndef {name}():\n    """{sentence}\n\n    {check}{marked}\n    """\n    import bank\n\n{body}\n'


NEGATIVE = a_test("test_negative", "A negative amount raises ValueError.", "Checks the answer on: R2",
                       "    with pytest.raises(ValueError):\n        bank.transfer(-1)")
FULL = (
    "import pytest\n"
    + a_test("test_returns_amount", "A transfer returns the amount moved.", "Checks the answer on: R1",
                  "    assert bank.transfer(5) == 5")
    + NEGATIVE
    + a_test("test_balance", "The balance is unchanged.", "Checks the answer on: R3", "    assert bank.balance() == 0",
                  guard=True)
    + a_test("test_message_free", "A negative amount gives some message.", "Checks the answer on: Q1",
                  "    with pytest.raises(ValueError) as e:\n        bank.transfer(-1)\n    assert str(e.value)")
)


def listed(source: str) -> str:
    return json.dumps({"files": [{"path": "tests/test_bank.py", "source": source}]})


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


def settles_with_any_form(asked: list):
    def answer(questions):
        asked.append(list(questions))
        return [Answer(Said.AChoice, ANY_FORM_THAT_SAYS_THE_SAME, PEOPLES_WORDS, (HumanTextKind.PullRequest,))
                for _ in questions]

    return answer


def nobody_settles(questions):
    return [Answer(Said.Nothing, "", "", ()) for _ in questions]


class PipelineTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name) / "base"
        self.base.mkdir()
        (self.base / "bank.py").write_text(BASE)

    def write(self, prepared: Prepared, answer=nobody_settles, ticket: str = TICKET):
        return write_suite(ticket, "made/up", self.base, prepared.calls(), answer, LocalRunner(), timeout_s=120.0)

    def test_the_dry_run_of_the_pilot_seals_after_a_rewrite_told_why_with_the_example_settled_and_no_test_of_an_assumption(self):
        prepared = Prepared(
            prepare=[PREPARED], requirements=[REQUIREMENTS], reading=[AGREED_READING] * 3, grouping=[ONE_GROUP],
            writing=[listed(FULL.replace(NEGATIVE, "")), listed(FULL)],
        )
        asked: list = []

        result = self.write(prepared, settles_with_any_form(asked))

        self.assertEqual(result.ending, SuiteEnding.SealableAfterRewrite)
        self.assertEqual(result.prepared.files, ("bank.py",))
        self.assertEqual([requirement.kind for requirement in result.requirements], [
            RequirementKind.Requirement, RequirementKind.Requirement, RequirementKind.Example, RequirementKind.Requirement,
        ])
        self.assertEqual(len(prepared.prompts["reading"]), 3)
        self.assertEqual(len(prepared.prompts["grouping"]), 1)
        self.assertIn("def balance()", prepared.prompts["prepare"][0])
        for prompt in (*prepared.prompts["reading"], prepared.prompts["writing"][0]):
            self.assertIn("def balance():\n    return 0", prompt)

        self.assertEqual(len(asked), 1)
        self.assertEqual([question.choices for question in asked[0]], [(EXACTLY_THIS_FORM, ANY_FORM_THAT_SAYS_THE_SAME)])
        self.assertEqual([(record.question.kind, record.asked, record.name) for record in result.questions],
                         [(QuestionKind.Example, Asked.Settled, "Q1")])
        self.assertEqual(result.unsettled_examples, ())
        self.assertEqual([assumption.topic for assumption in result.assumptions], ["zero amount"])

        self.assertEqual([(answer.name, answer.basis) for answer in result.answers],
                         [("R1", Basis.Stated), ("R2", Basis.Stated), ("R3", Basis.Stated), ("Q1", Basis.Answered)])
        self.assertIn(PEOPLES_WORDS, result.answers[3].text)

        self.assertEqual([attempt.state for attempt in result.attempts],
                         [AttemptState.RefusedByTheWriter, AttemptState.HeldAtTheSeal])
        self.assertEqual(len(prepared.prompts["writing"]), 2)
        self.assertIn("AnswerNotNamed", prepared.prompts["writing"][1])
        self.assertIn("AnswerNotNamed", result.attempts[1].told)
        self.assertEqual(result.attempts[1].outcome.report.state, suitechecks.SuiteChecksState.AllHeld)

        self.assertEqual(dict(result.files), {"tests/test_bank.py": FULL})
        self.assertEqual(
            {test.test_id.split("::")[1]: (test.answer, test.basis, test.role) for test in result.tests},
            {
                "test_returns_amount": ("R1", Basis.Stated, suitechecks.Role.NewBehaviour),
                "test_negative": ("R2", Basis.Stated, suitechecks.Role.NewBehaviour),
                "test_balance": ("R3", Basis.Stated, suitechecks.Role.Guard),
                "test_message_free": ("Q1", Basis.Answered, suitechecks.Role.NewBehaviour),
            },
        )
        self.assertEqual([path.name for path in self.base.iterdir()], ["bank.py"])
        self.assertEqual((self.base / "bank.py").read_text(), BASE)

    def test_a_ticket_that_rests_on_an_outside_document_or_gives_nothing_to_test_gets_no_suite(self):
        outside = "Follow https://specs.example.org/transfers exactly.\n" + TICKET
        prepared = Prepared(prepare=[{**PREPARED, "outside_documents": ["https://specs.example.org/transfers"]}])
        result = self.write(prepared, ticket=outside)
        self.assertEqual(result.ending, SuiteEnding.NotAuditable)
        self.assertEqual(result.prepared.auditable, Auditable.RestsOnAnOutsideDocument)
        self.assertEqual([len(prepared.prompts[kind]) for kind in ("requirements", "reading", "writing")], [0, 0, 0])

        prepared = Prepared(prepare=[PREPARED], requirements=[{"requirements": []}], reading=[AGREED_READING] * 3,
                            grouping=[ONE_GROUP])
        result = self.write(prepared)
        self.assertEqual(result.ending, SuiteEnding.NothingToTest)
        self.assertEqual(prepared.prompts["writing"], [])
        self.assertEqual(result.attempts, ())

    def test_a_suite_the_seal_refuses_twice_is_refused_and_the_rewrite_is_told_the_faults_and_pytests_output(self):
        passes_already = (
            a_test("test_balance_new", "The balance is zero.", "Checks the answer on: R1", "    assert bank.balance() == 0")
            + a_test("test_balance_guard", "The balance is unchanged.", "Checks the answer on: R1",
                          "    assert bank.balance() == 0", guard=True)
        )
        prepared = Prepared(
            prepare=[PREPARED], requirements=[{"requirements": [{"sentence": R3, "kind": "Requirement"}]}],
            reading=[{"decisions": []}] * 3, grouping=[{"groups": []}],
            writing=[listed(passes_already), listed(passes_already), listed(passes_already)],
        )

        result = self.write(prepared)

        self.assertEqual(result.ending, SuiteEnding.Refused)
        self.assertEqual(len(prepared.prompts["writing"]), 2)
        self.assertEqual([attempt.state for attempt in result.attempts],
                         [AttemptState.RefusedAtTheSeal, AttemptState.RefusedAtTheSeal])
        first = result.attempts[0].outcome.report
        self.assertIn(
            suitechecks.SuiteFault(suitechecks.SuiteFaultKind.PassesBeforeChange, "tests/test_bank.py::test_balance_new", ""),
            first.suite.checks_something.faults,
        )
        self.assertIn("2 passed", first.base_output)
        told = result.attempts[1].told
        for part in ("PassesBeforeChange", "tests/test_bank.py::test_balance_new", first.base_output.strip()[-100:]):
            self.assertIn(part, told)
            self.assertIn(part, prepared.prompts["writing"][1])
        self.assertEqual(dict(result.files), {"tests/test_bank.py": passes_already})

    def test_an_example_nobody_settled_refuses_a_suite_that_tests_its_literal(self):
        tests_the_example = FULL.replace(
            "    assert str(e.value)", '    assert "negative amount" in str(e.value)'
        ).replace("Checks the answer on: Q1", "Checks the answer on: R2")
        prepared = Prepared(
            prepare=[PREPARED], requirements=[REQUIREMENTS], reading=[AGREED_READING] * 3, grouping=[ONE_GROUP],
            writing=[listed(tests_the_example), listed(tests_the_example)],
        )

        result = self.write(prepared, nobody_settles)

        self.assertEqual(result.ending, SuiteEnding.Refused)
        self.assertEqual([(record.question.kind, record.asked) for record in result.questions],
                         [(QuestionKind.Example, Asked.NobodySettledIt)])
        self.assertEqual(result.unsettled_examples, (EXAMPLE,))
        self.assertEqual([answer.name for answer in result.answers], ["R1", "R2", "R3"])
        self.assertIn(
            suitechecks.SuiteFault(
                suitechecks.SuiteFaultKind.TestsAnUnsettledExample, "tests/test_bank.py::test_message_free", "negative amount",
            ),
            result.attempts[0].outcome.report.sentences.faults,
        )

    def test_a_step_the_suite_needs_that_fails_ends_the_run_and_names_the_step(self):
        failing = {
            "a requirement the ticket does not have": (
                Prepared(prepare=[PREPARED], requirements=[{"requirements": [{"sentence": "Transfers are logged.", "kind": "Requirement"}]}]),
                nobody_settles, Step.Requirements, StepState.ReplyRefused,
            ),
            "a call that fails": (
                Prepared(prepare=[RuntimeError("made-up connection reset")]),
                nobody_settles, Step.Prepare, StepState.CallFailed,
            ),
            "answers that are not one per question": (
                Prepared(prepare=[PREPARED], requirements=[REQUIREMENTS], reading=[AGREED_READING] * 3, grouping=[ONE_GROUP]),
                lambda questions: [], Step.Answers, StepState.ReplyRefused,
            ),
            "the budget spent at the writer": (
                Prepared(prepare=[PREPARED], requirements=[REQUIREMENTS], reading=[AGREED_READING] * 3, grouping=[ONE_GROUP],
                         writing=[BudgetSpent(spent_usd=1.0, cap_usd=1.0)]),
                settles_with_any_form([]), Step.Writing, StepState.BudgetSpent,
            ),
        }
        for name, (prepared, answer, step, state) in failing.items():
            with self.subTest(name):
                result = self.write(prepared, answer)
                self.assertEqual(result.ending, SuiteEnding.StepFailed)
                self.assertEqual((result.steps[-1].step, result.steps[-1].state), (step, state))
                self.assertEqual(result.attempts, ())
                self.assertEqual(dict(result.files), {})
        self.assertIn("RuntimeError", self.write(Prepared(prepare=[RuntimeError("made-up")])).steps[-1].detail)


if __name__ == "__main__":
    unittest.main()
