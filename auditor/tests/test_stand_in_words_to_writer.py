"""An answer reaches the writer only as the people's own words, never as a reader's suggested wording (issue #418).
Made-up tickets, readings and answers; nothing here is a result.
"""

import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.pipeline import Asked, ModelCalls, write_suite
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.standin import Answer, HumanTextKind, Said
from blamingo_auditor.testwriter import (
    Basis, ChangedRequirement, SettledInTheirWords, listed_files_call, writer_answers,
)
from blamingo_auditor.ticketread import Requirement, RequirementKind

PEOPLES_WORDS = "We refuse it and say that the funds are too low."
READERS_WORDING = "The message is `funds too low: <amount> asked, <balance> held`"


class WriterAnswersTest(unittest.TestCase):
    def test_a_stand_ins_choice_and_a_changed_requirement_reach_the_writer_as_the_peoples_words(self):
        given = writer_answers(
            [Requirement("A transfer returns the amount moved.", RequirementKind.Requirement)],
            [
                SettledInTheirWords("masking", "Errors now replace URL userinfo with asterisks."),
                ChangedRequirement("A \\; separates the marker.", "A ; keeps its existing rule."),
            ],
        )

        self.assertEqual([(answer.name, answer.basis) for answer in given],
                         [("R1", Basis.Stated), ("Q1", Basis.Answered), ("Q2", Basis.Answered)])
        for part in ("masking", "Errors now replace URL userinfo with asterisks."):
            self.assertIn(part, given[1].text)
        for part in ("A \\; separates the marker.", "A ; keeps its existing rule."):
            self.assertIn(part, given[2].text)


class StandInChoiceTest(unittest.TestCase):
    def test_the_writer_is_given_the_quote_the_stand_in_rests_on_and_never_the_readers_wording_it_picked(self):
        ticket = (
            "Transfers are missing.\nAdd transfer(amount) to bank.py, which returns the amount moved.\n"
            "A transfer above the balance is refused with ValueError.\n"
        )
        r1 = "Add transfer(amount) to bank.py, which returns the amount moved."
        r2 = "A transfer above the balance is refused with ValueError."
        suite = (
            "import pytest\n\n\n"
            'def test_returns_amount():\n    """A transfer returns the amount moved.\n\n    Checks the answer on: R1\n'
            '    """\n    import bank\n    assert bank.transfer(5) == 5\n\n\n'
            'def test_above_balance():\n    """A transfer above the balance raises ValueError.\n\n'
            '    Checks the answer on: Q1\n    """\n    import bank\n    with pytest.raises(ValueError):\n'
            "        bank.transfer(10)\n\n\n"
            'def test_balance():\n    """The balance is unchanged.\n\n    Checks the answer on: R2\n'
            '    Guards existing behaviour.\n    """\n    import bank\n    assert bank.balance() == 0\n'
        )
        replies = {
            "prepare": [{"outside_documents": [], "alternatives": [], "files": ["bank.py"]}],
            "requirements": [{"requirements": [{"sentence": r1, "kind": "Requirement"},
                                               {"sentence": r2, "kind": "Requirement"}]}],
            "reading": [{"decisions": [{"topic": "message", "choice": READERS_WORDING}]}]
                       + [{"decisions": [{"topic": "message", "choice": "The message is `insufficient funds`"}]}] * 2,
            "grouping": [{"groups": [{"positions": [{"decisions": ["d1"]}, {"decisions": ["d2", "d3"]}]}]}],
            "writing": [{"files": [{"path": "tests/test_bank.py", "source": suite}]}] * 2,
        }
        prompts: dict[str, list[str]] = {kind: [] for kind in replies}

        def call(kind: str):
            def ask(prompt: str) -> str:
                prompts[kind].append(prompt)
                return json.dumps(replies[kind].pop(0))

            return ask

        calls = ModelCalls(prepare=call("prepare"), requirements=call("requirements"), reading=call("reading"),
                           grouping=call("grouping"), writing=listed_files_call(call("writing")))

        def stand_in(questions) -> list[Answer]:
            return [Answer(Said.AChoice, READERS_WORDING, PEOPLES_WORDS, (HumanTextKind.PullRequest,))
                    for _ in questions]

        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch)
            (base / "bank.py").write_text("def balance():\n    return 0\n")
            result = write_suite(ticket, "made/up", base, calls, stand_in, LocalRunner(), timeout_s=120.0)

        self.assertEqual([(record.asked, record.answer.choice) for record in result.questions],
                         [(Asked.Settled, READERS_WORDING)])
        self.assertEqual(result.answers[-1].basis, Basis.Answered)
        self.assertIn(PEOPLES_WORDS, result.answers[-1].text)
        self.assertNotIn("funds too low:", result.answers[-1].text)
        for prompt in prompts["writing"]:
            self.assertIn(PEOPLES_WORDS, prompt)
            self.assertNotIn("funds too low:", prompt)


if __name__ == "__main__":
    unittest.main()
