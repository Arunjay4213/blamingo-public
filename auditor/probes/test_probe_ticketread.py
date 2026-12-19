"""Probes of ticketread and of questions.questions_for, by the reviewer of that group, on inputs its tests do not use.

Each probe tries to get text into a result that is in neither the ticket nor the repo, or work dropped without a name.
"""

import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.questions import Question, QuestionKind, questions_for
from blamingo_auditor.ticketread import (
    Alternative, PrepareRefused, Requirement, RequirementKind, RequirementsRefused, notes, outline, prepare,
    requirements, sources,
)

TICKET = (
    "Invoices print the wrong total when a coupon is used.\n"
    "The total must include the coupon.\n"
    "The format is in https://specs.example.net/invoice-format and must be followed.\n"
    "Today's code is at https://github.com/acme/ledger/blob/main/ledger/invoice.py and the raw file at "
    "https://raw.githubusercontent.com/acme/ledger/main/ledger/invoice.py for reference.\n"
    "The clone URL is http://GitHub.com/Acme/Ledger.git if needed.\n"
    "The currency sign may go before or after the amount, both are fine.\n"
    "A total of zero is printed as 'free'.\n"
    "Totals are rounded to two places."
)
REPO = "acme/ledger"
EMPTY_PREPARE = {"outside_documents": [], "alternatives": [], "files": []}


def replying_text(text: str):
    return lambda prompt: text


def replying(reply: object):
    return replying_text(json.dumps(reply))


def nested(depth: int) -> str:
    return "[" * depth + "]" * depth


class PrepareProbe(unittest.TestCase):
    def test_a_link_into_the_repo_under_another_spelling_or_close_to_one_in_the_ticket_refuses_the_reply(self):
        for link in (
            "https://raw.githubusercontent.com/acme/ledger/main/ledger/invoice.py",
            "http://GitHub.com/Acme/Ledger.git",
            "https://github.com/acme/ledger/blob/main/ledger/invoice.py",
        ):
            with self.subTest(link):
                self.assertIn(link, TICKET)
                with self.assertRaises(PrepareRefused):
                    prepare(TICKET, REPO, "ledger/invoice.py", {"ledger/invoice.py"},
                            replying({**EMPTY_PREPARE, "outside_documents": [link]}))
        for link in (
            "https://specs.example.net/invoice",
            "https://specs.example.net/invoice-format/v2",
            "https://specs.example.net/Invoice-format",
            "https://specs.example.net/invoice-format and",
            "specs.example.net/invoice-format",
        ):
            with self.subTest(link):
                with self.assertRaises(PrepareRefused):
                    prepare(TICKET, REPO, "", set(), replying({**EMPTY_PREPARE, "outside_documents": [link]}))

    def test_a_quote_that_differs_from_the_ticket_or_joins_far_sentences_refuses_the_reply(self):
        quotes = {
            "one word": "The currency sign may go before or after the amount, both are good.",
            "case": "the currency sign may go before or after the amount, both are fine.",
            "a letter that looks the same": "The currency sign may go befоre or after the amount, both are fine.",
            "a zero width space": "The currency sign may go before​or after the amount, both are fine.",
            "two sentences far apart": "The total must include the coupon. Totals are rounded to two places.",
            "an ellipsis between two parts": "The currency sign may go ... both are fine.",
        }
        for name, quote in quotes.items():
            with self.subTest(name):
                with self.assertRaises(PrepareRefused):
                    prepare(TICKET, REPO, "", set(), replying(
                        {**EMPTY_PREPARE, "alternatives": [{"quote": quote, "outcomes": ["before", "after"]}]},
                    ))

    def test_a_reply_of_another_shape_refuses_the_reply_and_never_raises_anything_else(self):
        alternative = {"quote": "both are fine.", "outcomes": ["before", "after"]}
        replies = {
            "an extra key": json.dumps({**EMPTY_PREPARE, "notes": "x"}),
            "an extra key in an alternative": json.dumps(
                {**EMPTY_PREPARE, "alternatives": [{**alternative, "why": "x"}]}),
            "outcomes as one text": json.dumps(
                {**EMPTY_PREPARE, "alternatives": [{"quote": "both are fine.", "outcomes": "before, after"}]}),
            "two outcomes that are the same once squeezed": json.dumps(
                {**EMPTY_PREPARE, "alternatives": [{"quote": "both are fine.", "outcomes": ["before", " before\n"]}]}),
            "a list": json.dumps([EMPTY_PREPARE]),
            "a link that is not a text": json.dumps({**EMPTY_PREPARE, "outside_documents": [["https://specs.example.net/invoice-format"]]}),
            "files nested very deep": '{"outside_documents": [], "alternatives": [], "files": ' + nested(200_000) + "}",
            "the object in a fence": "```json\n" + json.dumps(EMPTY_PREPARE) + "\n```",
        }
        for name, reply in replies.items():
            with self.subTest(name):
                with self.assertRaises(PrepareRefused):
                    prepare(TICKET, REPO, "", {"ledger/invoice.py"}, replying_text(reply))

    def test_paths_outside_the_workspace_or_of_tests_are_named_and_every_named_path_is_accounted_for(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch) / "work"
            (root / "ledger").mkdir(parents=True)
            for name in ("__init__.py", "invoice.py", "coupon.py", "money.py", "test_invoice.py"):
                (root / "ledger" / name).write_text("def f():\n    pass\n")
            (Path(scratch) / "secret.py").write_text("KEY = 1\n")
            paths = set(sources(root))
        named = [
            "../secret.py", "/etc/passwd", "ledger/../ledger/invoice.py", "./ledger/invoice.py",
            "ledger/test_invoice.py", "ledger/invoice.py", "ledger/coupon.py", "ledger/invoice.py",
            "ledger/money.py", "ledger/__init__.py",
        ]
        prepared = prepare(TICKET, REPO, "", paths, replying({**EMPTY_PREPARE, "files": named}), max_files=2)

        self.assertEqual(prepared.files, ("ledger/invoice.py", "ledger/coupon.py"))
        self.assertEqual(prepared.files_not_in_the_repo, (
            "../secret.py", "/etc/passwd", "ledger/../ledger/invoice.py", "./ledger/invoice.py",
            "ledger/test_invoice.py",
        ))
        self.assertEqual(prepared.files_over_the_limit, ("ledger/money.py", "ledger/__init__.py"))


class OutlineProbe(unittest.TestCase):
    def test_a_package_folder_named_like_a_chore_is_still_code_and_is_listed(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "shop" / "tasks").mkdir(parents=True)
            (root / "shop" / "__init__.py").write_text("")
            (root / "shop" / "tasks" / "__init__.py").write_text("")
            (root / "shop" / "tasks" / "mail.py").write_text("def send_receipt(order):\n    pass\n")
            listed = outline(root)
            found = sources(root)

        self.assertIn("shop/tasks/mail.py", listed)
        self.assertIn("def send_receipt(order)", listed)
        self.assertIn("shop/tasks/mail.py", found)


class RequirementsProbe(unittest.TestCase):
    def test_a_sentence_twice_with_other_white_space_or_not_word_for_word_refuses_the_reply(self):
        refused = {
            "twice with a tab and a non breaking space": [
                {"sentence": "The total must include the coupon.", "kind": "Requirement"},
                {"sentence": "The total\tmust include the coupon.", "kind": "Requirement"},
            ],
            "twice with another kind": [
                {"sentence": "A total of zero is printed as 'free'.", "kind": "Requirement"},
                {"sentence": "A total of zero is printed as 'free'. ", "kind": "Example"},
            ],
            "another case": [{"sentence": "the total must include the coupon.", "kind": "Requirement"}],
            "other quotation marks": [{"sentence": "A total of zero is printed as ‘free’.", "kind": "Requirement"}],
            "two sentences joined": [{"sentence": "The total must include the coupon. Totals are rounded to two places.", "kind": "Requirement"}],
            "an extra key": [{"sentence": "The total must include the coupon.", "kind": "Requirement", "why": "x"}],
            "a kind in other case": [{"sentence": "The total must include the coupon.", "kind": "example"}],
        }
        for name, items in refused.items():
            with self.subTest(name):
                with self.assertRaises(RequirementsRefused):
                    requirements(TICKET, replying({"requirements": items}))
        for name, reply in {
            "nested very deep": '{"requirements": ' + nested(200_000) + "}",
            "an extra top key": json.dumps({"requirements": [], "title": "x"}),
        }.items():
            with self.subTest(name):
                with self.assertRaises(RequirementsRefused):
                    requirements(TICKET, replying_text(reply))


class QuestionsForProbe(unittest.TestCase):
    def test_every_example_and_choice_becomes_a_question_none_is_dropped_and_no_assumption_is_asked(self):
        choices = [
            Alternative("The currency sign may go before or after the amount, both are fine.", ("before", "after")),
            Alternative("Totals are rounded to two places.", ("half up", "half even", "down")),
        ]
        stated = Requirement("The total must include the coupon.", RequirementKind.Requirement)
        examples = [
            Requirement("A total of zero is printed as 'free'.", RequirementKind.Example),
            Requirement("Totals are rounded to two places.", RequirementKind.Example),
        ]
        wide = Question("coupon order", ("first", "last"), {"first": ("r1", "r2"), "last": ("r3",)}, ())
        narrow = Question("about tax", ("a", "b"), {"a": ("r1",), "b": ("r2",)}, ("r3",))
        agreed = Question("sign", ("$",), {"$": ("r1", "r2", "r3")}, ())
        some = Question("width", ("10",), {"10": ("r2",)}, ("r1", "r3"))
        topics = [narrow, agreed, wide, some]

        for limit in (0, 1, 3, 4, 6, 100):
            with self.subTest(limit=limit):
                plan = questions_for(choices, [examples[0], stated, examples[1]], topics, limit)
                every = (*plan.asked, *plan.over_the_limit)
                self.assertEqual(len(plan.asked), min(limit, 6))
                self.assertEqual([item.kind for item in every], [
                    QuestionKind.TicketOffersAChoice, QuestionKind.TicketOffersAChoice,
                    QuestionKind.Example, QuestionKind.Example,
                    QuestionKind.ReadingsDiffer, QuestionKind.ReadingsDiffer,
                ])
                self.assertEqual([item.source for item in every], [
                    choices[0].quote, choices[1].quote, examples[0].sentence, examples[1].sentence,
                    "coupon order", "about tax",
                ])
                self.assertEqual(plan.assumptions, (agreed, some))
                asked_topics = [item.question for item in every]
                self.assertNotIn(agreed, asked_topics)
                self.assertNotIn(some, asked_topics)


class NotesProbe(unittest.TestCase):
    def test_every_chosen_file_is_shown_or_named_and_no_left_out_source_reaches_either_note(self):
        found = {"big.py": "G" * 500, "a.py": "a = 1\n" * 10, "b.py": "b = 2\n" * 10, "c.py": "c = 3\n" * 3}
        built = notes(REPO, "outline", found, ["big.py", "a.py", "b.py", "c.py"], max_chars=80)

        self.assertEqual(built.shown, ("a.py", "c.py"))
        self.assertEqual(built.left_out_for_size, ("big.py", "b.py"))
        for text in (built.for_reading, built.for_writer):
            self.assertNotIn("G" * 20, text)
            self.assertNotIn("b = 2", text)
            self.assertIn(found["a.py"], text)
            self.assertIn(found["c.py"], text)

        nothing = notes(REPO, "outline", found, ["big.py"], max_chars=10)
        self.assertEqual(nothing.shown, ())
        self.assertEqual(nothing.left_out_for_size, ("big.py",))


if __name__ == "__main__":
    unittest.main()
