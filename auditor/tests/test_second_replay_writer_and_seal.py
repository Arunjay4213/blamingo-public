"""Four faults the second replay's readings found in what the writer is given and in the checks at the seal (issues
#507, #510, #511 and the writer's part of #497). Made-up tickets, readings, answers and suites; nothing here is a
result.
"""

import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.pipeline import ModelCalls, write_suite
from blamingo_auditor.questions import Decision, Question
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.standin import (
    Answer, HumanText, HumanTextKind, RequirementFate, Said, answers, requirement_changes,
)
from blamingo_auditor.suitechecks import CheckState, SuiteFault, SuiteFaultKind, check_literals
from blamingo_auditor.testwriter import (
    REQUIREMENT_RULES, ChangedRequirement, SettledInTheirWords, WriterAnswer, Basis, listed_files_call,
    requirements_writing_prompt, subject_of, writer_answers,
)
from blamingo_auditor.ticketread import Requirement, RequirementKind


def a_test(name: str, answer: str, body: str, guard: bool = False) -> str:
    marked = "\n    Guards existing behaviour." if guard else ""
    return f'\n\ndef {name}():\n    """The install says so.\n\n    Checks the answer on: {answer}{marked}\n    """\n{body}\n'


WARN_ANSWER = "Changelog: Feature: Warn when `conan config install` is used after `conan config install-pkg`."
TICKET = "The config record is stale after a plain install.\n"


def unsaid(expected: str, answer: str = WARN_ANSWER) -> tuple:
    suite = (
        "import conf\n"
        + a_test("test_warns", "Q1", f'    assert "{expected}" in conf.install()')
        + a_test("test_installs", "Q1", "    assert conf.files()", guard=True)
    )
    result = check_literals({"tests/test_conf.py": suite}, TICKET, [Decision("Q1", answer)], [])
    return result.state, result.faults


class LetterCaseTest(unittest.TestCase):
    """Issue #510, conan 20188: the answer writes the verb "Warn" and conan prints the level `WARN:`."""

    def test_a_word_in_capitals_is_allowed_when_the_answers_hold_it_in_another_case(self):
        self.assertEqual(unsaid("WARN"), (CheckState.Held, ()))

    def test_every_other_difference_of_letter_case_or_word_is_still_refused(self):
        refused = {
            "a word not in capitals": ("Warn", "Changelog: WARN when a plain install follows a package install."),
            "more than one word": ("WARN: config", "Warn: config packages are no longer tracked."),
            "a longer word": ("WARNING", WARN_ANSWER),
            "a word only inside another": ("WARN", "The install warned nobody."),
        }
        for why, (expected, answer) in refused.items():
            with self.subTest(why):
                state, faults = unsaid(expected, answer)
                self.assertEqual(state, CheckState.Faults)
                self.assertEqual(
                    faults, (SuiteFault(SuiteFaultKind.AssertsAnUnsaidLiteral, "tests/test_conf.py::test_warns", expected),),
                )


LIST_DIR_PR = (
    "## Fix\n\n"
    "`list_dir` now:\n"
    "- skips entries that contain `#` or `?`;\n"
    "- strips the trailing `/`;\n"
    "- drops names that are empty or still contain `/`;\n"
    "- yields each name once.\n\n"
    "The fsspec behaviour is arguably an fsspec bug too.\n"
)
DROPS = "drops names that are empty or still contain `/`;"


class QuoteKeepsItsSubjectTest(unittest.TestCase):
    """Issue #511, zarr 4402: the quote was an item of a list whose subject, the line that heads it, was left out."""

    def test_an_item_of_a_list_keeps_the_line_that_heads_the_list(self):
        self.assertEqual(subject_of(DROPS, LIST_DIR_PR), "`list_dir` now:")

    def test_a_nested_item_keeps_its_parent_item_and_a_table_row_its_header(self):
        nested = "Changes:\n- `list_dir` now:\n  - strips the trailing `/`;\n  - drops empty names.\n"
        self.assertEqual(subject_of("drops empty names.", nested), "`list_dir` now:")
        table = (
            "The copy differs from its source:\n\n| Parameter | Source | Copy today | Expected |\n|---|---|---|---|\n"
            "| `fill_value` | `42` | `0` | `42` |\n"
        )
        self.assertEqual(subject_of("| `fill_value` | `42` | `0` | `42` |", table),
                         "| Parameter | Source | Copy today | Expected |")

    def test_a_sentence_a_quote_that_holds_its_subject_and_a_header_row_have_none(self):
        self.assertEqual(subject_of("The fsspec behaviour is arguably an fsspec bug too.", LIST_DIR_PR), "")
        self.assertEqual(subject_of(f"`list_dir` now:\n- skips entries that contain `#` or `?`;", LIST_DIR_PR), "")
        self.assertEqual(subject_of("| a | b |", "| a | b |\n|---|---|\n| 1 | 2 |\n"), "")
        self.assertEqual(subject_of("- loose item", "Some words.\n\n- loose item\n"), "")

    def test_the_stand_ins_answer_carries_the_subject_and_the_writer_is_given_it_beside_the_quote(self):
        question = Question("Effect on group keys()", ("No '' member.", "Every store skips ''."), {}, ())
        written = (HumanText(HumanTextKind.PullRequest, "maintainer", LIST_DIR_PR),)
        reply = {"answers": [{"question": "q1", "choice": "q1c1", "quote": DROPS, "answer": ""}]}

        (given,) = answers([question], written, lambda prompt: json.dumps(reply))

        self.assertEqual(given, Answer(Said.AChoice, "No '' member.", DROPS, (HumanTextKind.PullRequest,),
                                       "`list_dir` now:"))
        (q1,) = writer_answers([], [SettledInTheirWords(question.topic, given.quote, given.subject)])
        self.assertIn('In their words, under "`list_dir` now:": "drops names', q1.text)

    def test_a_changed_requirement_keeps_its_subject_too(self):
        sentence = "Listing a folder over HTTP gives every link on its page."
        written = (
            HumanText(HumanTextKind.Issue, "reporter", sentence),
            HumanText(HumanTextKind.PullRequest, "maintainer", LIST_DIR_PR),
        )
        reply = {"requirements": [{"requirement": "r1", "fate": "Changed", "quote": DROPS}]}

        (change,) = requirement_changes(
            [Requirement(sentence, RequirementKind.Requirement)], written, lambda prompt: json.dumps(reply),
        )

        self.assertEqual((change.fate, change.subject), (RequirementFate.Changed, "`list_dir` now:"))
        (q1,) = writer_answers([], [ChangedRequirement(sentence, change.quote, change.subject)])
        self.assertIn('In their words, under "`list_dir` now:": "drops names', q1.text)


ANSWERS = (WriterAnswer("R1", "Add transfer(amount) to bank.py, which returns the amount moved.", Basis.Stated),)
FILL_NONE = Question(
    "Explicit fill_value=None", ("No longer means 'keep the source'. Treat it as `create_array` does.",),
    {"No longer means 'keep the source'. Treat it as `create_array` does.": ("reader-1", "reader-2", "reader-3")}, (),
)


class AssumptionsReachTheWriterTest(unittest.TestCase):
    """Issue #507, zarr 4288: a guard kept today's `fill_value=None` while all three readings expected it to change."""

    def test_the_writer_is_given_each_assumption_with_the_rule_and_without_a_readers_quoted_wording(self):
        prompt = requirements_writing_prompt("Add transfers.", ANSWERS, "notes", assumptions=(FILL_NONE,))

        self.assertIn("Explicit fill_value=None: No longer means [a wording withheld]. Treat it as [a wording "
                      "withheld] does.", prompt)
        self.assertNotIn("keep the source", prompt)
        self.assertIn("never assert the opposite of one", prompt)

    def test_with_no_assumption_the_prompt_is_as_before(self):
        prompt = requirements_writing_prompt("Add transfers.", ANSWERS, "notes")
        self.assertEqual(requirements_writing_prompt("Add transfers.", ANSWERS, "notes", assumptions=()), prompt)
        self.assertNotIn("nobody confirmed", prompt)

    def test_write_suite_gives_the_writer_the_reads_assumptions_and_the_stand_ins_subject(self):
        ticket = (
            "Transfers are missing.\nAdd transfer(amount) to bank.py, which returns the amount moved.\n"
        )
        r1 = "Add transfer(amount) to bank.py, which returns the amount moved."
        suite = (
            a_test("test_returns_amount", "R1", "    import bank\n    assert bank.transfer(5) == 5")
            + a_test("test_limit", "Q1", "    import bank\n    assert bank.transfer(10**9) == 0")
            + a_test("test_balance", "R1", "    import bank\n    assert bank.balance() == 0", guard=True)
        )
        agreed = {"topic": "Transfer of a negative amount", "choice": "Refuse it with ValueError."}
        replies = {
            "prepare": [{"outside_documents": [], "alternatives": [], "files": ["bank.py"]}],
            "requirements": [{"requirements": [{"sentence": r1, "kind": "Requirement"}]}],
            "reading": [{"decisions": [{"topic": "limit", "choice": "No limit."}, agreed]}]
                       + [{"decisions": [{"topic": "limit", "choice": "A limit of a million."}, agreed]}] * 2,
            "grouping": [{"groups": [
                {"positions": [{"decisions": ["d1"]}, {"decisions": ["d3", "d5"]}]},
                {"positions": [{"decisions": ["d2", "d4", "d6"]}]},
            ]}],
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
            return [Answer(Said.AChoice, question.choices[1], "caps transfers at a million.",
                           (HumanTextKind.PullRequest,), "`transfer` now:") for question in questions]

        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch)
            (base / "bank.py").write_text("def balance():\n    return 0\n")
            result = write_suite(ticket, "made/up", base, calls, stand_in, LocalRunner(), timeout_s=120.0)

        self.assertEqual([question.topic for question in result.assumptions], ["Transfer of a negative amount"])
        self.assertIn("- Transfer of a negative amount: Refuse it with ValueError.", prompts["writing"][0])
        self.assertIn('In their words, under "`transfer` now:": "caps transfers at a million."', prompts["writing"][0])


class TheCaseTheTicketNamesTest(unittest.TestCase):
    """Issue #497, conan 20208: the writer tested a folder no one named instead of the ticket's own failing call."""

    def test_the_rule_names_the_tickets_own_failing_call_and_forbids_another_input_in_a_guard_too(self):
        for part in (
            "Where the ticket shows calls or commands that go wrong today, each of them is made as the ticket writes "
            "it by at least one test of new behaviour",
            "a file where it gives a file, not a folder",
            "A guard, too, checks only a case its answer is about.",
        ):
            self.assertIn(part, REQUIREMENT_RULES)


if __name__ == "__main__":
    unittest.main()
