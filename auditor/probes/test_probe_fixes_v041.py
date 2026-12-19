"""Probes of the six fixes of issue #339, by a reviewer who did not write them, through the public surface, with
prepared replies in place of the model and pytest run for real on tiny made-up repos in temporary folders.
Nothing here is a result.
"""

import json
import os
import tempfile
import unittest
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from blamingo_auditor.cases import CallOrigin, ReplayCalls, ReplayCase, TicketSource, replay
from blamingo_auditor.model import Price, Spend, json_call
from blamingo_auditor.pipeline import (
    CALL_SCHEMAS, Asked, AttemptState, ModelCalls, SuiteEnding, WithheldRequirement, write_suite,
)
from blamingo_auditor.questions import ANY_FORM_THAT_SAYS_THE_SAME, EXACTLY_THIS_FORM
from blamingo_auditor.runner import LocalRunner, RunResult, RunState
from blamingo_auditor.standin import (
    SAID_OTHERWISE, STAND_IN_SCHEMA, Answer, HumanText, HumanTextKind, Said, StandInRefused, answers,
)
from blamingo_auditor.suitechecks import CheckState, SuiteFaultKind
from blamingo_auditor.testwriter import Basis, listed_files_call
from blamingo_auditor.ticketread import PrepareRefused, Requirement, RequirementKind, prepare

BASE = "def balance():\n    return 0\n"
R1 = "Add transfer(amount) to bank.py, which returns the amount moved."
R2 = "A negative amount is refused with ValueError."
R3 = "The balance stays as it is."
SAME_ACCOUNT = "A transfer to the same account may raise ValueError or change nothing."
ZERO = "A zero transfer may be refused or allowed."
LOGGED = "The log says why."
PREPARED = {"outside_documents": [], "alternatives": [], "files": ["bank.py"]}
NO_READING = {"decisions": []}
NO_GROUP = {"groups": []}
UNREADABLE = "not the files asked for"
THREE = {"requirements": [{"sentence": s, "kind": "Requirement"} for s in (R1, R2, R3)]}


def a_test(name: str, sentence: str, check: str, body: str, guard: bool = False) -> str:
    marked = "\n    Guards existing behaviour." if guard else ""
    return f'\n\ndef {name}():\n    """{sentence}\n\n    {check}{marked}\n    """\n    import bank\n\n{body}\n'


def listed(source: str) -> str:
    return json.dumps({"files": [{"path": "tests/test_bank.py", "source": source}]})


SUITE = (
    "import pytest\n"
    + a_test("test_returns_amount", "A transfer returns the amount moved.", "Checks the answer on: R1",
             "    assert bank.transfer(5) == 5")
    + a_test("test_negative", "A negative amount raises ValueError.", "Checks the answer on: R2",
             "    with pytest.raises(ValueError):\n        bank.transfer(-1)")
    + a_test("test_balance", "The balance is unchanged.", "Checks the answer on: R3", "    assert bank.balance() == 0",
             guard=True)
)
# A test of new behaviour that already passes on the base workspace, so the checks at the seal find a fault.
SUITE_WITH_A_FAULT = SUITE + a_test(
    "test_already", "The balance starts at zero.", "Checks the answer on: R1", "    assert bank.balance() == 0")


class Queued:
    """Prepared replies by kind of call, each kind answered in order, and the writer's prompts kept."""

    def __init__(self, **replies: list):
        self.replies = {kind: list(texts) for kind, texts in replies.items()}
        self.writing_prompts: list[str] = []

    def call(self, kind: str) -> Callable[[str], str]:
        def ask(prompt: str) -> str:
            if kind == "writing":
                self.writing_prompts.append(prompt)
            reply = self.replies[kind].pop(0)
            return reply if isinstance(reply, str) else json.dumps(reply)

        return ask

    def calls(self) -> ModelCalls:
        return ModelCalls(
            prepare=self.call("prepare"), requirements=self.call("requirements"), reading=self.call("reading"),
            grouping=self.call("grouping"), writing=listed_files_call(self.call("writing")),
        )


def settling(*topics_settled: str):
    """An answerer that settles, as the second choice on offer, each question whose topic holds one of the texts, and
    leaves the others to nobody."""

    def answer(questions):
        return [
            Answer(Said.AChoice, question.choices[1], "Settled by the people.", (HumanTextKind.PullRequest,))
            if any(text in question.topic for text in topics_settled) else Answer(Said.Nothing, "", "", ())
            for question in questions
        ]

    return answer


class AfterRuns:
    """A LocalRunner whose runs from the `first_stopped`-th on (counting from 1) are stopped at their time limit."""

    def __init__(self, first_stopped: int):
        self.first_stopped = first_stopped
        self.runs = 0

    def run(self, workspace: Path, test_files, timeout_s: float) -> RunResult:
        self.runs += 1
        if self.runs >= self.first_stopped:
            return RunResult(RunState.TimedOut, {}, f"probe: run {self.runs} stopped after {timeout_s} s")
        return LocalRunner().run(workspace, test_files, timeout_s)


class Folder(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.base = self.root / "base"
        self.base.mkdir()
        (self.base / "bank.py").write_text(BASE)


class ChoiceAlsoRequiredProbe(Folder):
    def test_one_requirement_over_two_choices_and_a_requirement_that_overlaps_only_in_part(self):
        """Fix 1: a requirement that holds two choices' quotes is given to the writer only through their settled
        answers; one of them open or over the limit withholds it with that choice. A requirement that shares only part
        of a choice's quote, neither holding the other, is no overlap by the rule and is given."""
        both = f"{SAME_ACCOUNT} {ZERO}"
        ticket = f"Transfers are missing.\n{R1}\n{both}\n{SAME_ACCOUNT} {ZERO} {LOGGED}"
        alternatives = [
            {"quote": SAME_ACCOUNT, "outcomes": ["raises ValueError", "changes nothing"]},
            {"quote": ZERO, "outcomes": ["is refused", "is allowed"]},
        ]

        def written(sentence: str, answer, limit: int = 3, offered=alternatives):
            queued = Queued(
                prepare=[{**PREPARED, "alternatives": offered}],
                requirements=[{"requirements": [
                    {"sentence": R1, "kind": "Requirement"}, {"sentence": sentence, "kind": "Requirement"},
                ]}],
                reading=[NO_READING] * 3, grouping=[NO_GROUP], writing=[UNREADABLE] * 2,
            )
            return write_suite(ticket, "made/up", self.base, queued.calls(), answer, LocalRunner(), timeout_s=120.0,
                               question_limit=limit)

        with self.subTest("both settled"):
            result = written(both, settling(SAME_ACCOUNT, ZERO))
            self.assertEqual([a.basis for a in result.answers], [Basis.Stated, Basis.Answered, Basis.Answered])
            self.assertNotIn(both, [a.text for a in result.answers])
            self.assertEqual(result.withheld, ())
        with self.subTest("the second nobody settled"):
            result = written(both, settling(SAME_ACCOUNT))
            self.assertEqual([(a.basis, a.name) for a in result.answers], [(Basis.Stated, "R1"), (Basis.Answered, "Q1")])
            self.assertEqual(result.withheld, (
                WithheldRequirement(Requirement(both, RequirementKind.Requirement), ZERO, Asked.NobodySettledIt),))
        with self.subTest("the second over the limit"):
            result = written(both, settling(SAME_ACCOUNT), limit=1)
            self.assertEqual([a.basis for a in result.answers], [Basis.Stated, Basis.Answered])
            self.assertEqual(result.withheld, (
                WithheldRequirement(Requirement(both, RequirementKind.Requirement), ZERO, Asked.OverTheLimit),))
        with self.subTest("only in part"):
            in_part = f"{ZERO} {LOGGED}"
            offered = [{"quote": both, "outcomes": ["one", "two"]}]
            result = written(f"{SAME_ACCOUNT} {ZERO} {LOGGED}", settling("nothing matches"), offered=offered)
            self.assertEqual(len(result.withheld), 1)
            result = written(in_part, settling("nothing matches"), offered=offered)
            self.assertEqual(result.withheld, ())
            self.assertEqual([(a.basis, a.text) for a in result.answers], [(Basis.Stated, R1), (Basis.Stated, in_part)])


class ExampleLiteralProbe(Folder):
    def test_each_example_is_judged_by_its_own_settling_and_a_second_literal_of_one_sentence_counts(self):
        """Fix 2: of two examples, the one settled as exactly this form may be tested in its literal and the one
        settled as any form may not, whichever of its literals the test holds."""
        exact = "The message could be e.g. 'negative amount'."
        loose = "The log line could be e.g. 'transfer refused' or \"refused transfer\"."
        ticket = f"Transfers are missing.\n{R1}\n{R2}\n{exact}\n{loose}\n{R3}"
        message = a_test(
            "test_message", "A negative amount gives the message of the example.", "Checks the answer on: Q1",
            '    with pytest.raises(ValueError) as e:\n        bank.transfer(-1)\n    assert "negative amount" in str(e.value)')

        def log(body: str) -> str:
            return a_test("test_log", "A refused transfer is logged.", "Checks the answer on: Q2", body)

        def answer(questions):
            return [
                Answer(Said.AChoice, EXACTLY_THIS_FORM if exact in q.topic else ANY_FORM_THAT_SAYS_THE_SAME,
                       "Settled by the people.", (HumanTextKind.PullRequest,))
                for q in questions
            ]

        def written(source: str):
            queued = Queued(
                prepare=[PREPARED],
                requirements=[{"requirements": [
                    {"sentence": R1, "kind": "Requirement"}, {"sentence": R2, "kind": "Requirement"},
                    {"sentence": exact, "kind": "Example"}, {"sentence": loose, "kind": "Example"},
                    {"sentence": R3, "kind": "Requirement"},
                ]}],
                reading=[NO_READING] * 3, grouping=[NO_GROUP], writing=[listed(source)] * 2,
            )
            return write_suite(ticket, "made/up", self.base, queued.calls(), answer, LocalRunner(), timeout_s=120.0)

        second_literal = written(SUITE + message + log(
            '    with pytest.raises(ValueError) as e:\n        bank.transfer(-2)\n    assert "refused transfer" in str(e.value)'))
        faults = [
            (fault.kind, fault.subject, fault.detail)
            for fault in second_literal.attempts[0].outcome.report.sentences.faults
        ]
        self.assertEqual(faults, [(SuiteFaultKind.TestsAnExampleLiteral, "tests/test_bank.py::test_log", "refused transfer")])
        self.assertIs(SuiteFaultKind.TestsAnUnsettledExample, SuiteFaultKind.TestsAnExampleLiteral)

        exact_only = written(SUITE + message + log(
            "    with pytest.raises(ValueError):\n        bank.transfer(-2)"))
        self.assertEqual(exact_only.ending, SuiteEnding.Sealable)


class ChecksNotMadeProbe(Folder):
    def written(self, runner, writing: list[str]) -> tuple[object, Queued]:
        queued = Queued(prepare=[PREPARED], requirements=[THREE], reading=[NO_READING] * 3, grouping=[NO_GROUP],
                        writing=writing)
        result = write_suite(f"Transfers are missing.\n{R1}\n{R2}\n{R3}", "made/up", self.base, queued.calls(),
                             settling(), runner, timeout_s=120.0, seal_runs=2)
        return result, queued

    def test_the_second_run_of_the_seal_times_out(self):
        """Fix 3: the first run on the base workspace completes and the second times out: no rewrite, and the reason
        names the second run."""
        result, queued = self.written(AfterRuns(2), [listed(SUITE)] * 2)
        self.assertEqual(result.ending, SuiteEnding.ChecksCouldNotBeMade)
        self.assertEqual(len(queued.writing_prompts), 1)
        self.assertEqual(result.attempts[0].state, AttemptState.ChecksCouldNotBeMade)
        steady = result.attempts[0].outcome.report.checks()["steady"]
        self.assertIs(steady.state, CheckState.CouldNotBeChecked)
        self.assertIn("Run 2", steady.reason)

    def test_a_rewrite_whose_checks_could_not_be_made_does_not_end_refused(self):
        """Fix 3: the first suite is refused with a fault, the rewrite's runs time out: the run ends
        ChecksCouldNotBeMade, not Refused, after two writer calls and no third."""
        result, queued = self.written(AfterRuns(3), [listed(SUITE_WITH_A_FAULT), listed(SUITE)])
        self.assertEqual(result.ending, SuiteEnding.ChecksCouldNotBeMade)
        self.assertEqual(len(queued.writing_prompts), 2)
        self.assertEqual([a.state for a in result.attempts],
                         [AttemptState.RefusedAtTheSeal, AttemptState.ChecksCouldNotBeMade])


def a_case(task_id: str, ticket: str) -> ReplayCase:
    return ReplayCase(
        task_id=task_id, repo="made/up", status="Validated", ticket=ticket, ticket_source=TicketSource.Issue,
        written_by_people=(HumanText(HumanTextKind.PullRequest, "made-up-author", "The wording is free."),),
        image_tag=f"made-up-image:{task_id}", attempts=(),
    )


ONE_DOLLAR = Price(usd_per_million_input=1.0, usd_per_million_output=0.0)
NOTHING_TO_TEST = {
    "prepare": [PREPARED], "requirements": [{"requirements": []}], "reading": [NO_READING] * 3, "grouping": [NO_GROUP],
}


class ReplayProbe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.trees = self.root / "trees"
        self.out = self.root / "out"
        for task_id in ("t-1", "t-2"):
            (self.trees / task_id / "base").mkdir(parents=True)
            (self.trees / task_id / "base" / "bank.py").write_text(BASE)

    def paid_run(self, cap_usd: float, posted: list[str], cases: list[ReplayCase]) -> dict:
        """One run of the replay into `self.out` over one fresh ledger capped at `cap_usd`, every answer one dollar,
        with the replies of a ticket that gives nothing to test."""
        spend = Spend()

        def held(kind: str, schema: dict):
            left = [json.dumps(reply) for reply in NOTHING_TO_TEST.get(kind, [])] * len(cases)

            def post(body: dict) -> dict:
                posted.append(kind)
                return {"content": [{"type": "text", "text": left.pop(0)}], "stop_reason": "end_turn",
                        "usage": {"input_tokens": 1_000_000, "output_tokens": 0}}

            return json_call(post, "made-up-model", 1_000, ONE_DOLLAR, spend, cap_usd, schema)

        model = ModelCalls(**{kind: held(kind, schema) for kind, schema in CALL_SCHEMAS.items() if kind != "writing"},
                           writing=listed_files_call(held("writing", CALL_SCHEMAS["writing"])))
        calls = ReplayCalls(model=model, stand_in=held("stand_in", STAND_IN_SCHEMA), spend=spend)
        return json.loads(json.dumps(replay(cases, self.trees, self.out, calls, lambda case: LocalRunner(),
                                            timeout_s=120.0)))

    def lines(self, task_id: str) -> list[dict]:
        return [json.loads(line) for line in (self.out / task_id / "calls.jsonl").read_text().splitlines()]

    def test_a_case_stopped_twice_then_ended_counts_every_run(self):
        """Fix 4: stopped at a cap of 1, then at a cap of 3, then run to its end: the record keeps both earlier runs'
        lines first, named EarlierRun, and the totals sum all three runs; a fourth run pays nothing."""
        case = a_case("t-1", f"Transfers are missing.\n{R1}")
        posted: list[str] = []
        first = self.paid_run(1.0, posted, [case])
        self.assertEqual((first["state"], len(posted)), ("StoppedAtTheCap", 1))
        posted.clear()
        second = self.paid_run(3.0, posted, [case])
        self.assertEqual((second["state"], len(posted)), ("StoppedAtTheCap", 2))
        self.assertEqual(second["totals"]["spend"]["usd"], 3.0)
        self.assertEqual(second["stopped_spend"]["usd"], 3.0)
        earlier = self.lines("t-1")

        posted.clear()
        third = self.paid_run(100.0, posted, [case])
        self.assertEqual((third["state"], len(posted)), ("Replayed", 6))
        (record,) = third["cases"]
        lines = self.lines("t-1")
        self.assertEqual(lines[:len(earlier)], earlier)
        self.assertEqual(record["spend"]["by_origin"], {
            CallOrigin.EarlierRun: {"calls": len(earlier), "usd": 3.0},
            CallOrigin.ThisRun: {"calls": len(lines) - len(earlier), "usd": 6.0},
        })
        self.assertEqual((record["spend"]["calls"], record["spend"]["usd"]), (len(lines), 9.0))
        self.assertEqual(third["totals"]["spend"], {"calls": len(lines), "usd": 9.0})

        posted.clear()
        fourth = self.paid_run(100.0, posted, [case])
        self.assertEqual((posted, fourth["cases"][0]["origin"]), ([], "WrittenBefore"))
        self.assertEqual(fourth["totals"]["spend"]["usd"], 9.0)

    def test_a_cap_already_passed_by_another_case_on_disk_makes_no_call(self):
        """Fix 4: a case that ended cost 6 in the out folder; a run of another case alone with a cap of 5 posts
        nothing, stops at the cap, and its totals still count the case not in its report."""
        posted: list[str] = []
        ended = self.paid_run(100.0, posted, [a_case("t-1", f"Transfers are missing.\n{R1}")])
        self.assertEqual((ended["state"], len(posted)), ("Replayed", 6))

        posted.clear()
        other = self.paid_run(5.0, posted, [a_case("t-2", f"Transfers are missing.\n{R2}")])
        self.assertEqual(posted, [])
        self.assertEqual((other["state"], other["not_run"], other["cases"]), ("StoppedAtTheCap", ["t-2"], []))
        self.assertEqual(other["totals"]["spend"]["usd"], 6.0)
        self.assertEqual(other["stopped_spend"]["usd"], 0.0)

    def test_totals_count_checks_not_made_apart_from_refused_in_one_replay(self):
        """Fix 3: in one replay, a case whose base tree cannot be copied and a case whose suite is refused twice are
        counted under two different endings, and the first record names why its checks could not be made."""
        os.mkfifo(self.trees / "t-1" / "base" / "events.fifo")
        ticket = f"Transfers are missing.\n{R1}\n{R2}\n{R3}"
        queued = Queued(
            prepare=[PREPARED] * 2, requirements=[THREE] * 2, reading=[NO_READING] * 6, grouping=[NO_GROUP] * 2,
            writing=[listed(SUITE), listed(SUITE_WITH_A_FAULT), listed(SUITE_WITH_A_FAULT)],
        )
        calls = ReplayCalls(model=queued.calls(), stand_in=lambda prompt: "{}", spend=Spend())

        report = json.loads(json.dumps(replay(
            [a_case("t-1", ticket), a_case("t-2", ticket)], self.trees, self.out, calls, lambda case: LocalRunner(),
            timeout_s=120.0)))

        self.assertEqual(report["totals"]["by_ending"], {"ChecksCouldNotBeMade": 1, "Refused": 1})
        first = report["cases"][0]["suite"]
        self.assertEqual([attempt["state"] for attempt in first["attempts"]], ["ChecksCouldNotBeMade"])
        self.assertTrue([f for f in first["attempts"][0]["faults"] if f["kind"] == "CouldNotBeChecked" and f["detail"]])
        self.assertEqual(len(queued.writing_prompts), 3)


class PeoplesWordsProbe(Folder):
    def test_an_answer_that_is_none_of_the_choices_quoting_two_sentences_across_a_line_break(self):
        """Fix 5: the writer is given both of the people's sentences, squeezed, and never the stand-in's sentence."""
        peoples_text = "Thanks for this.\nSame-account transfers only log a warning.\nNothing else changes."
        quote = "Same-account transfers only log a warning.\nNothing else changes."
        stand_ins_sentence = "The stand-in reads this as a warning and a dropped transfer."
        ticket = f"Transfers are missing.\n{R1}\n{SAME_ACCOUNT}"
        queued = Queued(
            prepare=[{**PREPARED, "alternatives": [{"quote": SAME_ACCOUNT, "outcomes": ["raises", "nothing"]}]}],
            requirements=[{"requirements": [{"sentence": R1, "kind": "Requirement"}]}],
            reading=[NO_READING] * 3, grouping=[NO_GROUP], writing=[UNREADABLE] * 2,
        )
        reply = {"answers": [{"question": "q1", "choice": SAID_OTHERWISE, "quote": quote, "answer": stand_ins_sentence}]}
        people = (HumanText(HumanTextKind.PullRequestComment, "made-up-commenter", peoples_text),)

        result = write_suite(ticket, "made/up", self.base, queued.calls(),
                             lambda questions: answers(questions, people, lambda prompt: json.dumps(reply)),
                             LocalRunner(), timeout_s=120.0)

        self.assertEqual(result.questions[0].answer.choice, stand_ins_sentence)
        self.assertEqual(len(queued.writing_prompts), 2)
        for prompt in queued.writing_prompts:
            self.assertNotIn(stand_ins_sentence, prompt)
            self.assertNotIn("dropped transfer", prompt)
            self.assertIn(" ".join(quote.split()), prompt)


class WholeSentencesProbe(unittest.TestCase):
    def test_a_sentence_and_a_half_or_sentences_from_two_items_are_refused(self):
        """Fix 6: a quote of one whole sentence and half of the next, or of whole sentences from two list items or two
        texts people wrote, is refused; two whole sentences of one line or one text are accepted."""
        ticket = "Fees are new.\nThe fee is kept. It may be 1 or 2 cents.\n- Rounding may go up.\n- Or it may go down."

        def offering(quote: str):
            return lambda prompt: json.dumps(
                {"outside_documents": [], "alternatives": [{"quote": quote, "outcomes": ["a", "b"]}], "files": []})

        for quote in ("The fee is kept. It may be 1", "Rounding may go up. Or it may go down."):
            with self.subTest("prepare", quote=quote), self.assertRaises(PrepareRefused):
                prepare(ticket, "made/up", "", set(), offering(quote))
        accepted = prepare(ticket, "made/up", "", set(), offering("The fee is kept. It may be 1 or 2 cents."))
        self.assertEqual(accepted.alternatives[0].quote, "The fee is kept. It may be 1 or 2 cents.")

        from blamingo_auditor.questions import Question
        questions = (Question("old name", ("keep it", "drop it"), {}, ()),)
        written = (
            HumanText(HumanTextKind.Review, "made-up-reviewer", "Keep the old name. Do not drop it yet."),
            HumanText(HumanTextKind.PullRequestComment, "made-up-commenter", "Drop it later. Not now."),
        )

        def asked(quote: str):
            return answers(questions, written, lambda prompt: json.dumps(
                {"answers": [{"question": "q1", "choice": "q1c1", "quote": quote, "answer": ""}]}))

        for quote in ("Keep the old name. Do not drop it", "Do not drop it yet. Drop it later."):
            with self.subTest("stand-in", quote=quote), self.assertRaises(StandInRefused):
                asked(quote)
        self.assertEqual(asked("Keep the old name. Do not drop it yet.")[0].quote, "Keep the old name. Do not drop it yet.")


if __name__ == "__main__":
    unittest.main()
