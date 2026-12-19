"""In the replay, the stand-in is asked whether the people of the change changed or dropped a requirement of the ticket,
and a changed one reaches the writer as their words (issue #419). Made-up tickets and texts; nothing here is a result.
"""

import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.cases import ReplayCalls, ReplayCase, TicketSource, replay
from blamingo_auditor.model import Spend
from blamingo_auditor.pipeline import ModelCalls, Step, StepState, SuiteEnding, write_suite
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.standin import (
    HumanText, HumanTextKind, RequirementChange, RequirementFate, StandInRefused, requirement_changes,
)
from blamingo_auditor.testwriter import Basis, listed_files_call
from blamingo_auditor.ticketread import Requirement, RequirementKind

R1 = "Add transfer(amount) to bank.py, which returns the amount moved."
R2 = "A negative amount is refused with ValueError."
R3 = "Every transfer is written to the log."
TICKET = f"Transfers are missing.\n{R1}\n{R2}\n{R3}\n"
REVERSAL = "A negative amount is now moved as a refund, so it is no longer refused."
PULL_REQUEST = f"This adds transfers. {REVERSAL} The log is left for a later change."
DROPPING = "The log is left for a later change."
WRITTEN = (
    HumanText(HumanTextKind.Issue, "made-up-reporter", TICKET),
    HumanText(HumanTextKind.PullRequest, "made-up-author", PULL_REQUEST),
)
REQUIREMENTS = [Requirement(sentence, RequirementKind.Requirement) for sentence in (R1, R2, R3)]


def reply(*items: tuple[str, str, str]) -> str:
    return json.dumps({"requirements": [
        {"requirement": requirement, "fate": fate, "quote": quote} for requirement, fate, quote in items
    ]})


class RequirementChangesTest(unittest.TestCase):
    def test_each_requirement_gets_what_the_peoples_words_did_with_it_and_the_prompt_holds_both(self):
        prompts: list[str] = []

        def ask(prompt: str) -> str:
            prompts.append(prompt)
            return reply(("r1", "Unchanged", ""), ("r2", "Changed", REVERSAL), ("r3", "Dropped", DROPPING))

        changes = requirement_changes(REQUIREMENTS, WRITTEN, ask)

        self.assertEqual(changes, (
            RequirementChange(R1, RequirementFate.Unchanged, "", ()),
            RequirementChange(R2, RequirementFate.Changed, REVERSAL, (HumanTextKind.PullRequest,)),
            RequirementChange(R3, RequirementFate.Dropped, DROPPING, (HumanTextKind.PullRequest,)),
        ))
        self.assertEqual(len(prompts), 1)
        for part in (R1, R2, R3, "r1", "r2", "r3", PULL_REQUEST):
            self.assertIn(part, prompts[0])

    def test_a_reply_that_does_not_rest_a_change_on_peoples_words_or_misses_a_requirement_is_refused(self):
        refused = {
            "a quote found only in the issue": reply(
                ("r1", "Unchanged", ""), ("r2", "Changed", R2), ("r3", "Unchanged", "")),
            "a quote nobody wrote": reply(
                ("r1", "Unchanged", ""), ("r2", "Changed", "Negative amounts are fine."), ("r3", "Unchanged", "")),
            "a piece of their sentence": reply(
                ("r1", "Unchanged", ""), ("r2", "Changed", "so it is no longer refused."), ("r3", "Unchanged", "")),
            "a changed requirement with no quote": reply(
                ("r1", "Unchanged", ""), ("r2", "Changed", ""), ("r3", "Unchanged", "")),
            "a dropped requirement with no quote": reply(
                ("r1", "Unchanged", ""), ("r2", "Unchanged", ""), ("r3", "Dropped", "")),
            "a requirement left out": reply(("r1", "Unchanged", ""), ("r2", "Unchanged", "")),
            "a requirement nobody gave": reply(
                ("r1", "Unchanged", ""), ("r2", "Unchanged", ""), ("r3", "Unchanged", ""),
                ("r4", "Dropped", DROPPING)),
            "a requirement given twice": reply(
                ("r1", "Unchanged", ""), ("r1", "Unchanged", ""), ("r2", "Unchanged", ""), ("r3", "Unchanged", "")),
            "a fate that is not one": reply(("r1", "Unchanged", ""), ("r2", "Softened", REVERSAL), ("r3", "Unchanged", "")),
            "not JSON": "not JSON",
        }
        for case, text in refused.items():
            with self.subTest(case), self.assertRaises(StandInRefused):
                requirement_changes(REQUIREMENTS, WRITTEN, lambda prompt, text=text: text)

    def test_no_requirement_makes_no_call(self):
        def ask(prompt: str) -> str:
            raise AssertionError("no call is made when there is no requirement")

        self.assertEqual(requirement_changes([], WRITTEN, ask), ())


SUITE = (
    "import pytest\n\n\n"
    'def test_returns_amount():\n    """A transfer returns the amount moved.\n\n    Checks the answer on: R1\n'
    '    """\n    import bank\n    assert bank.transfer(5) == 5\n\n\n'
    'def test_refund():\n    """A negative amount is moved as a refund.\n\n    Checks the answer on: Q1\n'
    '    """\n    import bank\n    assert bank.transfer(-5) == -5\n\n\n'
    'def test_balance():\n    """The balance is unchanged.\n\n    Checks the answer on: R1\n'
    '    Guards existing behaviour.\n    """\n    import bank\n    assert bank.balance() == 0\n'
)
REPLIES = {
    "prepare": [{"outside_documents": [], "alternatives": [], "files": ["bank.py"]}],
    "requirements": [{"requirements": [{"sentence": sentence, "kind": "Requirement"} for sentence in (R1, R2, R3)]}],
    "reading": [{"decisions": []}] * 3,
    "grouping": [{"groups": []}],
    "writing": [{"files": [{"path": "tests/test_bank.py", "source": SUITE}]}] * 2,
}
BASE = "def balance():\n    return 0\n"


def prepared_calls(prompts: dict[str, list[str]]) -> ModelCalls:
    replies = {kind: list(texts) for kind, texts in REPLIES.items()}

    def call(kind: str):
        def ask(prompt: str) -> str:
            prompts.setdefault(kind, []).append(prompt)
            return json.dumps(replies[kind].pop(0))

        return ask

    return ModelCalls(prepare=call("prepare"), requirements=call("requirements"), reading=call("reading"),
                      grouping=call("grouping"), writing=listed_files_call(call("writing")))


class ReviewInTheSuiteTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.base = self.root / "base"
        self.base.mkdir()
        (self.base / "bank.py").write_text(BASE)

    def test_a_changed_requirement_reaches_the_writer_as_the_peoples_words_and_a_dropped_one_not_at_all(self):
        reviewed: list[list[Requirement]] = []
        changes = (
            RequirementChange(R1, RequirementFate.Unchanged, "", ()),
            RequirementChange(R2, RequirementFate.Changed, REVERSAL, (HumanTextKind.PullRequest,)),
            RequirementChange(R3, RequirementFate.Dropped, DROPPING, (HumanTextKind.PullRequest,)),
        )

        def review(requirements):
            reviewed.append(list(requirements))
            return changes

        prompts: dict[str, list[str]] = {}
        result = write_suite(TICKET, "made/up", self.base, prepared_calls(prompts), lambda questions: [],
                             LocalRunner(), timeout_s=120.0, review_requirements=review)

        self.assertEqual(reviewed, [REQUIREMENTS])
        self.assertEqual(result.requirement_changes, changes)
        self.assertIn((Step.RequirementChanges, StepState.Done), [(step.step, step.state) for step in result.steps])
        self.assertEqual([(answer.name, answer.basis) for answer in result.answers],
                         [("R1", Basis.Stated), ("Q1", Basis.Answered)])
        self.assertEqual(result.answers[0].text, R1)
        for part in (R2, REVERSAL):
            self.assertIn(part, result.answers[1].text)
        self.assertNotIn(DROPPING, prompts["writing"][0])

        def refuses(requirements):
            raise StandInRefused("made-up refusal")

        def leaves_one_out(requirements):
            return changes[:2]

        for reviewer in (refuses, leaves_one_out):
            failed = write_suite(TICKET, "made/up", self.base, prepared_calls({}), lambda questions: [],
                                 LocalRunner(), timeout_s=120.0, review_requirements=reviewer)
            self.assertEqual(failed.ending, SuiteEnding.StepFailed)
            self.assertEqual((failed.steps[-1].step, failed.steps[-1].state),
                             (Step.RequirementChanges, StepState.ReplyRefused))

    def test_the_replay_asks_the_stand_in_on_a_case_whose_ticket_is_the_issue_and_records_its_answer(self):
        for name, source in (("base", BASE), ("gold", BASE + "\ndef transfer(amount):\n    return amount\n")):
            folder = self.root / "trees" / "t-1" / name
            folder.mkdir(parents=True)
            (folder / "bank.py").write_text(source)
        case = ReplayCase(
            task_id="t-1", repo="made/up", status="Validated", ticket=TICKET, ticket_source=TicketSource.Issue,
            written_by_people=(HumanText(HumanTextKind.PullRequest, "made-up-author", PULL_REQUEST),),
            image_tag="made-up-image:t-1", attempts=(),
        )
        calls = ReplayCalls(
            model=prepared_calls({}), stand_in=lambda prompt: json.dumps({"answers": []}), spend=Spend(),
            requirement_review=lambda prompt: reply(
                ("r1", "Unchanged", ""), ("r2", "Changed", REVERSAL), ("r3", "Dropped", DROPPING)),
        )
        out = self.root / "out"

        replay([case], self.root / "trees", out, calls, lambda case: LocalRunner(), timeout_s=120.0, max_edits=20)

        record = json.loads((out / "t-1" / "case.json").read_text())
        self.assertEqual(record["suite"]["requirement_changes"], [
            {"sentence": R1, "fate": "Unchanged", "quote": "", "quote_from": []},
            {"sentence": R2, "fate": "Changed", "quote": REVERSAL, "quote_from": ["PullRequest"]},
            {"sentence": R3, "fate": "Dropped", "quote": DROPPING, "quote_from": ["PullRequest"]},
        ])
        self.assertEqual([(answer["name"], answer["basis"]) for answer in record["suite"]["answers"]],
                         [("R1", "Stated"), ("Q1", "Answered")])
        self.assertIn(REVERSAL, record["suite"]["answers"][1]["text"])
        logged = [json.loads(line) for line in (out / "t-1" / "calls.jsonl").read_text().splitlines()]
        asked = [entry for entry in logged if entry["call"] == "stand_in_requirements"]
        self.assertEqual(len(asked), 1)
        self.assertIn(PULL_REQUEST, asked[0]["prompt"])


if __name__ == "__main__":
    unittest.main()
