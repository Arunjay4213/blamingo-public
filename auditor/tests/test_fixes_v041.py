"""Six faults of version 0.4 that would distort the replay of real tickets (issue #339), each reproduced through the
public surface, with prepared replies in place of the model and pytest run for real on tiny made-up repos in temporary
folders. Nothing here is a result.
"""

import contextlib
import io
import json
import os
import tempfile
import unittest
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from blamingo_auditor import cli
from blamingo_auditor.cases import CallOrigin, ReplayCalls, ReplayCase, TicketSource, replay
from blamingo_auditor.model import Price, Spend, json_call
from blamingo_auditor.pipeline import (
    CALL_SCHEMAS, Asked, ModelCalls, SuiteEnding, WithheldRequirement, write_suite,
)
from blamingo_auditor.questions import ANY_FORM_THAT_SAYS_THE_SAME, EXACTLY_THIS_FORM, Question
from blamingo_auditor.runner import LocalRunner, RunResult, RunState
from blamingo_auditor.standin import (
    NOT_SAID, SAID_OTHERWISE, STAND_IN_SCHEMA, Answer, HumanText, HumanTextKind, Said, StandInRefused, answers,
)
from blamingo_auditor.suitechecks import CheckState
from blamingo_auditor.testwriter import Basis, listed_files_call
from blamingo_auditor.ticketread import PrepareRefused, Requirement, RequirementKind, prepare

BASE = "def balance():\n    return 0\n"
R1 = "Add transfer(amount) to bank.py, which returns the amount moved."
R2 = "A negative amount is refused with ValueError."
R3 = "The balance stays as it is."
EXAMPLE = "The message could be e.g. 'negative amount'."
CHOICE = "A transfer to the same account may raise ValueError or change nothing."
CHOICE_OUTCOMES = ["raises ValueError", "changes nothing"]
# The choice broken across two lines, followed by one more sentence.
CHOICE_AND_MORE = "A transfer to the same account may raise ValueError or\nchange nothing. Either is fine."
PEOPLES_WORDS = "The wording of the message is free."
PREPARED = {"outside_documents": [], "alternatives": [], "files": ["bank.py"]}
NO_READING = {"decisions": []}
NO_GROUP = {"groups": []}
UNREADABLE = "not the files asked for"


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
THREE_REQUIREMENTS = {"requirements": [{"sentence": sentence, "kind": "Requirement"} for sentence in (R1, R2, R3)]}


class Prepared:
    """Prepared replies for every kind of call, each kind answered in order, and every prompt kept by kind."""

    def __init__(self, **replies: list):
        self.replies = {kind: list(texts) for kind, texts in replies.items()}
        self.prompts: dict[str, list[str]] = {kind: [] for kind in ("prepare", "requirements", "reading", "grouping", "writing")}

    def call(self, kind: str) -> Callable[[str], str]:
        def ask(prompt: str) -> str:
            self.prompts[kind].append(prompt)
            reply = self.replies[kind].pop(0)
            return reply if isinstance(reply, str) else json.dumps(reply)

        return ask

    def calls(self) -> ModelCalls:
        return ModelCalls(
            prepare=self.call("prepare"), requirements=self.call("requirements"), reading=self.call("reading"),
            grouping=self.call("grouping"), writing=listed_files_call(self.call("writing")),
        )


def nobody_settles(questions):
    return [Answer(Said.Nothing, "", "", ()) for _ in questions]


def settles_as(choice: str, quote: str):
    return lambda questions: [Answer(Said.AChoice, choice, quote, (HumanTextKind.PullRequest,)) for _ in questions]


class TimesOut:
    """A runner whose every run on the base workspace is stopped at its time limit."""

    def run(self, workspace: Path, test_files, timeout_s: float) -> RunResult:
        return RunResult(RunState.TimedOut, {}, f"made-up: stopped after {timeout_s} s")


def replying(reply: dict) -> Callable[[str], str]:
    return lambda prompt: json.dumps(reply)


def run_command(*arguments: object) -> tuple[int, dict]:
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        status = cli.main([str(argument) for argument in arguments])
    return status, json.loads(printed.getvalue())


class WriteSuiteTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.base = self.root / "base"
        self.base.mkdir()
        (self.base / "bank.py").write_text(BASE)

    @staticmethod
    def choice_also_required(quote: str, sentence: str) -> Prepared:
        return Prepared(
            prepare=[{**PREPARED, "alternatives": [{"quote": quote, "outcomes": CHOICE_OUTCOMES}]}],
            requirements=[{"requirements": [
                {"sentence": R1, "kind": "Requirement"}, {"sentence": sentence, "kind": "Requirement"},
            ]}],
            reading=[NO_READING] * 3, grouping=[NO_GROUP], writing=[UNREADABLE] * 2,
        )

    def test_a_requirement_that_is_a_choice_nobody_settled_or_over_the_limit_is_withheld_from_the_writer_and_named(self):
        """Fix 1: a requirement whose sentence overlaps the quote of a choice the ticket offers is never given to the
        writer by itself; not settled or over the limit, the writer gets neither, and the result names it."""
        cases = {
            "the same sentence, nobody settles it": (
                f"Transfers are missing.\n{R1}\n{CHOICE}", CHOICE, CHOICE, 3, Asked.NobodySettledIt),
            "the requirement holds the quote": (
                f"Transfers are missing.\n{R1}\n{CHOICE_AND_MORE}", CHOICE, " ".join(CHOICE_AND_MORE.split()), 3,
                Asked.NobodySettledIt),
            "the quote holds the requirement": (
                f"Transfers are missing.\n{R1}\n{CHOICE_AND_MORE}", CHOICE_AND_MORE, CHOICE, 3, Asked.NobodySettledIt),
            "the same sentence, over the limit of questions": (
                f"Transfers are missing.\n{R1}\n{CHOICE}", CHOICE, CHOICE, 0, Asked.OverTheLimit),
        }
        for name, (ticket, quote, sentence, limit, asked) in cases.items():
            with self.subTest(name):
                prepared = self.choice_also_required(quote, sentence)

                result = write_suite(ticket, "made/up", self.base, prepared.calls(), nobody_settles, LocalRunner(),
                                     timeout_s=120.0, question_limit=limit)

                self.assertEqual([(answer.basis, answer.text) for answer in result.answers], [(Basis.Stated, R1)])
                self.assertEqual(result.withheld, (WithheldRequirement(
                    Requirement(sentence, RequirementKind.Requirement), " ".join(quote.split()), asked,
                ),))

    def test_a_requirement_that_is_a_settled_choice_gives_the_writer_the_answer_and_not_the_requirement(self):
        """Fix 1: when the choice is settled, the writer gets the settled answer and not the requirement, which is not
        named as withheld either."""
        cases = {
            "the same sentence": (f"Transfers are missing.\n{R1}\n{CHOICE}", CHOICE),
            "the requirement holds the quote": (
                f"Transfers are missing.\n{R1}\n{CHOICE_AND_MORE}", " ".join(CHOICE_AND_MORE.split())),
        }
        for name, (ticket, sentence) in cases.items():
            with self.subTest(name):
                prepared = self.choice_also_required(CHOICE, sentence)

                result = write_suite(ticket, "made/up", self.base, prepared.calls(),
                                     settles_as("changes nothing", "Same account: nothing happens."), LocalRunner(),
                                     timeout_s=120.0)

                self.assertEqual([answer.basis for answer in result.answers], [Basis.Stated, Basis.Answered])
                self.assertEqual(result.answers[0].text, R1)
                self.assertIn("changes nothing", result.answers[1].text)
                self.assertNotIn(sentence, [answer.text for answer in result.answers])
                self.assertEqual(result.withheld, ())

    def test_an_example_settled_as_any_form_refuses_a_test_of_its_literal_and_one_settled_as_exactly_this_form_may_hold_it(self):
        """Fix 2: a test may hold an example's literal only when the example was settled as exactly this form; settled
        as any form, or as something else, the literal is a fault."""
        ticket = f"Transfers are missing.\n{R1}\n{R2}\n{EXAMPLE}\n{R3}"
        tests_the_literal = SUITE + a_test(
            "test_message", "A negative amount gives the message of the example.", "Checks the answer on: Q1",
            '    with pytest.raises(ValueError) as e:\n        bank.transfer(-1)\n    assert "negative amount" in str(e.value)',
        )

        def written(answer):
            prepared = Prepared(
                prepare=[PREPARED],
                requirements=[{"requirements": [
                    {"sentence": R1, "kind": "Requirement"}, {"sentence": R2, "kind": "Requirement"},
                    {"sentence": EXAMPLE, "kind": "Example"}, {"sentence": R3, "kind": "Requirement"},
                ]}],
                reading=[NO_READING] * 3, grouping=[NO_GROUP], writing=[listed(tests_the_literal)] * 2,
            )
            return write_suite(ticket, "made/up", self.base, prepared.calls(), answer, LocalRunner(), timeout_s=120.0)

        not_exactly = {
            "any form that says the same": settles_as(ANY_FORM_THAT_SAYS_THE_SAME, PEOPLES_WORDS),
            "something else": lambda questions: [
                Answer(Said.SomethingElse, "Any message that names the amount.", PEOPLES_WORDS,
                       (HumanTextKind.PullRequest,))
                for _ in questions
            ],
        }
        for name, answer in not_exactly.items():
            with self.subTest(name):
                result = written(answer)
                self.assertEqual([record.asked for record in result.questions], [Asked.Settled])
                self.assertNotIn(result.ending, (SuiteEnding.Sealable, SuiteEnding.SealableAfterRewrite))
                self.assertIn(
                    ("tests/test_bank.py::test_message", "negative amount"),
                    [(fault.subject, fault.detail) for fault in result.attempts[0].outcome.report.sentences.faults],
                )
        self.assertEqual(written(settles_as(EXACTLY_THIS_FORM, PEOPLES_WORDS)).ending, SuiteEnding.Sealable)

    def test_checks_at_the_seal_that_could_not_be_made_end_in_a_state_of_their_own_with_no_rewrite(self):
        """Fix 3: a run on the base workspace that could not run or timed out, or a base workspace that is missing,
        ends in a state that says the checks could not be made and why, and pays for no rewrite."""
        with_a_pipe = self.root / "with_a_pipe"
        with_a_pipe.mkdir()
        (with_a_pipe / "bank.py").write_text(BASE)
        os.mkfifo(with_a_pipe / "events.fifo")
        cases = {
            "missing": (self.root / "missing", LocalRunner()),
            "cannot be copied": (with_a_pipe, LocalRunner()),
            "times out": (self.base, TimesOut()),
        }
        for name, (base, runner) in cases.items():
            with self.subTest(name):
                prepared = Prepared(
                    prepare=[PREPARED], requirements=[THREE_REQUIREMENTS], reading=[NO_READING] * 3,
                    grouping=[NO_GROUP], writing=[listed(SUITE)] * 2,
                )

                result = write_suite(f"Transfers are missing.\n{R1}\n{R2}\n{R3}", "made/up", base, prepared.calls(),
                                     nobody_settles, runner, timeout_s=120.0)

                self.assertEqual(result.ending, SuiteEnding.ChecksCouldNotBeMade)
                self.assertEqual(len(prepared.prompts["writing"]), 1)
                self.assertEqual(len(result.attempts), 1)
                reasons = [
                    check.reason for check in result.attempts[0].outcome.report.checks().values()
                    if check.state is CheckState.CouldNotBeChecked
                ]
                self.assertTrue(reasons and all(reasons))

    def test_an_answer_that_is_none_of_the_choices_gives_the_writer_the_peoples_words_and_not_the_stand_ins_sentence(self):
        """Fix 5: for SomethingElse the writer is given the people's quoted words; the stand-in's own sentence stays
        in the record and reaches no prompt of the writer."""
        peoples_words = "Same-account transfers should only log a warning."
        stand_ins_sentence = "The stand-in thinks a warning is written and the transfer is dropped."
        ticket = f"Transfers are missing.\n{R1}\n{CHOICE}"
        prepared = Prepared(
            prepare=[{**PREPARED, "alternatives": [{"quote": CHOICE, "outcomes": CHOICE_OUTCOMES}]}],
            requirements=[{"requirements": [{"sentence": R1, "kind": "Requirement"}]}],
            reading=[NO_READING] * 3, grouping=[NO_GROUP], writing=[UNREADABLE] * 2,
        )
        reply = {"answers": [{"question": "q1", "choice": SAID_OTHERWISE, "quote": peoples_words, "answer": stand_ins_sentence}]}
        written_by_people = (HumanText(HumanTextKind.PullRequest, "made-up-author", peoples_words),)

        result = write_suite(
            ticket, "made/up", self.base, prepared.calls(),
            lambda questions: answers(questions, written_by_people, replying(reply)),
            LocalRunner(), timeout_s=120.0,
        )

        (record,) = result.questions
        self.assertEqual((record.answer.said, record.answer.choice), (Said.SomethingElse, stand_ins_sentence))
        self.assertEqual(len(prepared.prompts["writing"]), 2)
        for prompt in prepared.prompts["writing"]:
            self.assertNotIn(stand_ins_sentence, prompt)
            self.assertIn(peoples_words, prompt)
        self.assertFalse([answer for answer in result.answers if stand_ins_sentence in answer.text])
        self.assertIn(peoples_words, result.answers[-1].text)


class QuotesTest(unittest.TestCase):
    def test_a_quote_of_a_choice_or_of_the_stand_in_that_is_a_piece_of_a_sentence_refuses_the_reply(self):
        """Fix 6: the quote of a choice the ticket offers and the quote of a stand-in's answer must be whole sentences
        of their text, by the check requirements use, so a piece that says the opposite of the whole is refused."""
        ticket = "Totals are shown in cents.\nNobody may choose whether to round up or down.\nThe fee may be 1 or 2."

        def offering(quote: str):
            return replying(
                {"outside_documents": [], "alternatives": [{"quote": quote, "outcomes": ["one", "two"]}], "files": []})

        for piece in ("choose whether to round up or down.", "Nobody may choose whether to round up"):
            with self.subTest("prepare", piece=piece), self.assertRaises(PrepareRefused):
                prepare(ticket, "made/up", "", set(), offering(piece))
        self.assertEqual(len(prepare(ticket, "made/up", "", set(), offering("The fee may be 1 or 2.")).alternatives), 1)

        questions = (Question("old name", ("keep it", "drop it"), {}, ()),)
        written = (HumanText(HumanTextKind.Review, "made-up-reviewer", "We must never keep the old name. Thanks."),)
        whole = "We must never keep the old name."
        for choice, answer in (("q1c2", ""), (SAID_OTHERWISE, "The old name is kept as an alias.")):
            for piece in ("keep the old name.", "We must never keep"):
                with self.subTest("stand-in", choice=choice, piece=piece), self.assertRaises(StandInRefused):
                    answers(questions, written, replying(
                        {"answers": [{"question": "q1", "choice": choice, "quote": piece, "answer": answer}]}))
            with self.subTest("stand-in", choice=choice):
                given = answers(questions, written, replying(
                    {"answers": [{"question": "q1", "choice": choice, "quote": whole, "answer": answer}]}))
                self.assertEqual(given[0].quote, whole)
        nothing = answers(questions, written, replying(
            {"answers": [{"question": "q1", "choice": NOT_SAID, "quote": "", "answer": ""}]}))
        self.assertEqual(nothing[0].said, Said.Nothing)


ONE_DOLLAR = Price(usd_per_million_input=1.0, usd_per_million_output=0.0)
NOTHING_TO_TEST = {
    "prepare": [PREPARED], "requirements": [{"requirements": []}], "reading": [NO_READING] * 3, "grouping": [NO_GROUP],
}


class ReplayTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.trees = self.root / "trees"
        self.out = self.root / "out"
        (self.trees / "t-1" / "base").mkdir(parents=True)
        (self.trees / "t-1" / "base" / "bank.py").write_text(BASE)
        self.case = ReplayCase(
            task_id="t-1", repo="made/up", status="Validated", ticket=f"Transfers are missing.\n{R1}",
            ticket_source=TicketSource.Issue,
            written_by_people=(HumanText(HumanTextKind.PullRequest, "made-up-author", PEOPLES_WORDS),),
            image_tag="made-up-image:t-1", attempts=(),
        )

    def replayed(self, replies: dict, cap_usd: float, posted: list[str], cases: list[ReplayCase] | None = None,
                 out: Path | None = None) -> dict:
        """One run of the replay over the cases, the case t-1 by default, into `out`, `self.out` by default, with every
        call made as `cli.foundry_replay_calls` makes it: through `model.json_call` over one fresh ledger capped at
        `cap_usd`, and a `post` in place of the provider whose every answer costs one dollar."""
        spend = Spend()

        def post_for(kind: str):
            left = [json.dumps(reply) for reply in replies.get(kind, [])]

            def post(body: dict) -> dict:
                posted.append(kind)
                return {"content": [{"type": "text", "text": left.pop(0)}], "stop_reason": "end_turn",
                        "usage": {"input_tokens": 1_000_000, "output_tokens": 0}}

            return post

        def held(kind: str, schema: dict):
            return json_call(post_for(kind), "made-up-model", 1_000, ONE_DOLLAR, spend, cap_usd, schema)

        model = ModelCalls(**{kind: held(kind, schema) for kind, schema in CALL_SCHEMAS.items() if kind != "writing"},
                           writing=listed_files_call(held("writing", CALL_SCHEMAS["writing"])))
        calls = ReplayCalls(model=model, stand_in=held("stand_in", STAND_IN_SCHEMA), spend=spend)
        report = replay(cases or [self.case], self.trees, out or self.out, calls, lambda case: LocalRunner(),
                        timeout_s=120.0)
        return json.loads(json.dumps(report))

    def lines(self) -> list[dict]:
        return [json.loads(line) for line in (self.out / "t-1" / "calls.jsonl").read_text().splitlines()]

    def test_the_cap_counts_what_the_cases_on_disk_already_cost_before_any_call_is_made(self):
        """Fix 4: the cap is over the whole replay in the out folder, so what a case stopped half way and a case that
        ended already cost counts toward it, and the totals sum every call ever paid for there."""
        posted: list[str] = []
        stopped = self.replayed(NOTHING_TO_TEST, 1.0, posted)
        self.assertEqual((stopped["state"], posted), ("StoppedAtTheCap", ["prepare"]))

        posted.clear()
        again = self.replayed(NOTHING_TO_TEST, 1.0, posted)

        self.assertEqual(posted, [])
        self.assertEqual(again["state"], "StoppedAtTheCap")
        self.assertEqual(again["totals"]["spend"]["usd"], 1.0)

        other_out = self.root / "other_out"
        posted.clear()
        ended = self.replayed(NOTHING_TO_TEST, 100.0, posted, out=other_out)
        self.assertEqual((ended["state"], len(posted)), ("Replayed", 6))
        (self.trees / "t-2" / "base").mkdir(parents=True)
        (self.trees / "t-2" / "base" / "bank.py").write_text(BASE)
        second = replace(self.case, task_id="t-2", image_tag="made-up-image:t-2")

        posted.clear()
        after = self.replayed(NOTHING_TO_TEST, 6.0, posted, cases=[self.case, second], out=other_out)

        self.assertEqual(posted, [])
        self.assertEqual((after["state"], after["not_run"]), ("StoppedAtTheCap", ["t-2"]))
        self.assertEqual([case["origin"] for case in after["cases"]], ["WrittenBefore"])
        self.assertEqual(after["totals"]["spend"]["usd"], 6.0)

    def test_a_case_found_half_written_runs_again_with_its_earlier_calls_kept_and_named_and_an_ended_case_never_does(self):
        """Fix 4: a case stopped half way is run again, the record of its earlier calls is kept beside the new ones and
        named as from an earlier run, and every call ever paid for is in the totals."""
        posted: list[str] = []
        self.replayed(NOTHING_TO_TEST, 1.0, posted)
        earlier = self.lines()
        self.assertEqual(len(earlier), 2)

        posted.clear()
        report = self.replayed(NOTHING_TO_TEST, 100.0, posted)

        self.assertEqual(report["state"], "Replayed")
        (record,) = report["cases"]
        self.assertEqual(record["suite"]["ending"], "NothingToTest")
        lines = self.lines()
        self.assertEqual(lines[:2], earlier)
        paid = 1.0 + len(posted)
        self.assertEqual(record["spend"].get("by_origin"), {
            CallOrigin.EarlierRun: {"calls": 2, "usd": 1.0},
            CallOrigin.ThisRun: {"calls": len(lines) - 2, "usd": float(len(posted))},
        })
        self.assertEqual((record["spend"]["calls"], record["spend"]["usd"]), (len(lines), paid))
        self.assertEqual(report["totals"]["spend"]["usd"], paid)

        posted.clear()
        ended = self.replayed({}, 100.0, posted)
        self.assertEqual(posted, [])
        self.assertEqual([case["origin"] for case in ended["cases"]], ["WrittenBefore"])
        self.assertEqual(ended["totals"]["spend"]["usd"], paid)

    def test_replay_cases_counts_a_case_whose_checks_could_not_be_made_apart_from_refused_suites(self):
        """Fix 3: the command replay-cases counts a case whose checks at the seal could not be made apart from refused
        suites, and pays for no rewrite."""
        os.mkfifo(self.trees / "t-1" / "base" / "events.fifo")
        ticket = f"Transfers are missing.\n{R1}\n{R2}\n{R3}"
        engine_case = {
            "task_id": "t-1", "repo": "made/up", "status": {"state": "Validated"},
            "human_text": {"state": "Fetched", "items": [
                {"kind": "Issue", "author": "made-up-reporter", "text": ticket},
                {"kind": "PullRequest", "author": "made-up-author", "text": PEOPLES_WORDS},
            ]},
            "image": {"now": {"tag": "made-up-image:t-1"}},
            "attempts": [],
        }
        replies = {
            "prepare": [PREPARED], "requirements": [THREE_REQUIREMENTS], "reading": [NO_READING] * 3,
            "grouping": [NO_GROUP], "writing": [{"files": [{"path": "tests/test_bank.py", "source": SUITE}]}] * 2,
        }
        (self.root / "cases.json").write_text(json.dumps([engine_case]))
        (self.root / "replies.json").write_text(
            json.dumps({kind: [json.dumps(reply) for reply in texts] for kind, texts in replies.items()}))

        status, report = run_command(
            "replay-cases", "--cases", self.root / "cases.json", "--tasks", "t-1", "--trees", self.trees,
            "--out", self.out, "--cap-usd", 1, "--runner", "local", "--replies", self.root / "replies.json",
            "--timeout", 120, "--max-edits", 5,
        )

        self.assertEqual((status, report["state"]), (0, "Replayed"))
        self.assertEqual(report["totals"]["by_ending"], {SuiteEnding.ChecksCouldNotBeMade: 1})
        self.assertEqual([line["call"] for line in self.lines()].count("writing"), 1)


if __name__ == "__main__":
    unittest.main()
