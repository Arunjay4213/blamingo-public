"""Reading a made-up ticket before any reading of it, and the questions it gives, with stand-ins for the model.

Nothing here is a result.
"""

import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.questions import (
    ANY_FORM_THAT_SAYS_THE_SAME, EXACTLY_THIS_FORM, OFFERS_A_CHOICE, ONLY_AN_EXAMPLE, Question, QuestionKind,
    questions_for,
)
from blamingo_auditor.ticketread import (
    Alternative, Auditable, PrepareRefused, Requirement, RequirementKind, RequirementsRefused, notes, outline, prepare,
    requirements, sources,
)

CART = '''\
def total(items):
    return sum(items)


def _rounded(value):
    return round(value)


class Cart:
    def add(self, item):
        pass

    def _forget(self):
        pass
'''

TICKET = (
    "Add a discount to the cart.\n"
    "The rules are in https://specs.example.org/discount and nowhere else.\n"
    "The rounding could be up or down,\neither is fine.\n"
    "See also https://github.com/made/up/blob/main/shop/cart.py for today's code."
)


def replying(reply: dict, prompts: list[str]):
    def ask(prompt: str) -> str:
        prompts.append(prompt)
        return json.dumps(reply)

    return ask


class OutlineTest(unittest.TestCase):
    def test_the_outline_and_sources_hold_the_code_that_is_not_a_test_and_name_what_cannot_be_read(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "shop").mkdir()
            (root / "shop" / "__init__.py").write_text("")
            (root / "shop" / "cart.py").write_text(CART)
            (root / "broken.py").write_text("def (:\n")
            (root / "latin.py").write_bytes(b"name = '\xff\xfe'\n")
            (root / "conftest.py").write_text("def total_fixture():\n    pass\n")
            (root / "shop" / "test_cart.py").write_text("def test_total():\n    pass\n")
            (root / "tests").mkdir()
            (root / "tests" / "helpers.py").write_text("def make_cart():\n    pass\n")
            (root / "docs").mkdir()
            (root / "docs" / "conf.py").write_text("def setup(app):\n    pass\n")

            listed = outline(root)
            found = sources(root)

        self.assertIn("shop/cart.py", listed)
        self.assertIn("def total(items)", listed)
        self.assertIn("class Cart", listed)
        self.assertIn("def add(self, item)", listed)
        for left_out in ("_rounded", "_forget", "test_cart", "total_fixture", "make_cart", "docs/conf.py"):
            self.assertNotIn(left_out, listed)
        for unreadable in ("broken.py", "latin.py"):
            line = next(line for line in listed.splitlines() if unreadable in line)
            self.assertIn("could not be read as Python", line)
        self.assertEqual(set(found), {"shop/__init__.py", "shop/cart.py", "broken.py"})
        self.assertEqual(found["shop/cart.py"], CART)


class PrepareTest(unittest.TestCase):
    def test_a_link_or_a_quote_the_ticket_does_not_have_refuses_the_reply(self):
        good = {"outside_documents": [], "alternatives": [], "files": []}
        replies = {
            "a link not in the ticket": {**good, "outside_documents": ["https://elsewhere.example.org/x"]},
            "a link into the repo": {**good, "outside_documents": ["https://github.com/made/up/blob/main/shop/cart.py"]},
            "a quote not in the ticket": {**good, "alternatives": [{"quote": "Round to the nearest cent.", "outcomes": ["a", "b"]}]},
            "a choice of one outcome": {**good, "alternatives": [{"quote": "either is fine.", "outcomes": ["up"]}]},
            "an empty outcome": {**good, "alternatives": [{"quote": "either is fine.", "outcomes": ["up", " "]}]},
            "a missing key": {"outside_documents": [], "alternatives": []},
        }
        for name, reply in replies.items():
            with self.subTest(name):
                with self.assertRaises(PrepareRefused):
                    prepare(TICKET, "made/up", "shop/cart.py", {"shop/cart.py"}, replying(reply, []))
        with self.assertRaises(PrepareRefused):
            prepare(TICKET, "made/up", "shop/cart.py", {"shop/cart.py"}, lambda prompt: "not json")

    def test_the_checked_reply_names_what_it_left_out_and_whether_the_ticket_rests_on_an_outside_document(self):
        prompts: list[str] = []
        reply = {
            "outside_documents": ["https://specs.example.org/discount"],
            "alternatives": [{"quote": "The rounding could be up   or down, either is fine.", "outcomes": ["up", "down"]}],
            "files": ["shop/cart.py", "nowhere.py", "shop/__init__.py"],
        }
        prepared = prepare(
            TICKET, "made/up", "shop/cart.py\n  def total(items)", {"shop/cart.py", "shop/__init__.py"},
            replying(reply, prompts), max_files=1,
        )

        self.assertEqual(prepared.auditable, Auditable.RestsOnAnOutsideDocument)
        self.assertEqual(prepared.outside_documents, ("https://specs.example.org/discount",))
        self.assertEqual(
            prepared.alternatives,
            (Alternative("The rounding could be up or down, either is fine.", ("up", "down")),),
        )
        self.assertEqual(prepared.files, ("shop/cart.py",))
        self.assertEqual(prepared.files_not_in_the_repo, ("nowhere.py",))
        self.assertEqual(prepared.files_over_the_limit, ("shop/__init__.py",))
        self.assertEqual(len(prompts), 1)
        self.assertIn(TICKET, prompts[0])
        self.assertIn("def total(items)", prompts[0])

        without = prepare(
            TICKET, "made/up", "shop/cart.py", {"shop/cart.py"},
            replying({**reply, "outside_documents": [], "files": []}, []),
        )
        self.assertEqual(without.auditable, Auditable.Yes)


class RequirementsTest(unittest.TestCase):
    TICKET = (
        "Transfers are missing.\n"
        "Add transfer(amount) to bank.py,\nwhich returns the amount moved.\n"
        "The message could be e.g. 'negative amount'."
    )

    def test_each_requirement_is_a_sentence_of_the_ticket_listed_once(self):
        prompts: list[str] = []
        listed = requirements(self.TICKET, replying({"requirements": [
            {"sentence": "Add transfer(amount) to bank.py, which returns the amount moved.", "kind": "Requirement"},
            {"sentence": "The message could be e.g.   'negative amount'.", "kind": "Example"},
        ]}, prompts))

        self.assertEqual(listed, (
            Requirement("Add transfer(amount) to bank.py, which returns the amount moved.", RequirementKind.Requirement),
            Requirement("The message could be e.g. 'negative amount'.", RequirementKind.Example),
        ))
        self.assertIn(self.TICKET, prompts[0])

        refused = {
            "a sentence not in the ticket": [{"sentence": "Transfers are logged.", "kind": "Requirement"}],
            "a sentence listed twice": [
                {"sentence": "Transfers are missing.", "kind": "Requirement"},
                {"sentence": "Transfers  are\nmissing.", "kind": "Requirement"},
            ],
            "an empty sentence": [{"sentence": "  ", "kind": "Requirement"}],
            "a kind that does not exist": [{"sentence": "Transfers are missing.", "kind": "Wish"}],
        }
        for name, items in refused.items():
            with self.subTest(name):
                with self.assertRaises(RequirementsRefused):
                    requirements(self.TICKET, replying({"requirements": items}, []))


class NotesTest(unittest.TestCase):
    def test_the_notes_show_the_chosen_files_up_to_the_size_and_name_those_left_out(self):
        found = {"a.py": "A" * 60, "b.py": "B" * 50, "c.py": "C" * 30}
        built = notes("made/up", "a.py\nb.py\nc.py\n  def total(items)", found, ["a.py", "b.py", "c.py"], max_chars=100)

        self.assertEqual(built.shown, ("a.py", "c.py"))
        self.assertEqual(built.left_out_for_size, ("b.py",))
        for text in (built.for_reading, built.for_writer):
            self.assertIn("made/up", text)
            self.assertIn("A" * 60, text)
            self.assertIn("C" * 30, text)
            self.assertNotIn("B" * 50, text)
        self.assertIn("def total(items)", built.for_writer)


class QuestionsForTest(unittest.TestCase):
    def test_questions_come_as_offered_choices_then_examples_then_differences_and_agreed_points_are_assumptions(self):
        offered = Alternative("The rounding could be up or down, either is fine.", ("up", "down"))
        example = Requirement("The message could be e.g. 'negative amount'.", RequirementKind.Example)
        stated = Requirement("A negative amount is refused.", RequirementKind.Requirement)
        differ = Question("zero amount", ("allowed", "refused"), {"allowed": ("reader-1",), "refused": ("reader-2", "reader-3")}, ())
        agreed = Question("currency", ("euros",), {"euros": ("reader-1", "reader-2", "reader-3")}, ())
        some = Question("logging", ("none",), {"none": ("reader-1",)}, ("reader-2", "reader-3"))

        plan = questions_for([offered], [stated, example], [agreed, some, differ], limit=2)

        self.assertEqual([item.kind for item in plan.asked], [QuestionKind.TicketOffersAChoice, QuestionKind.Example])
        self.assertEqual([item.kind for item in plan.over_the_limit], [QuestionKind.ReadingsDiffer])
        choice, as_example = plan.asked
        self.assertEqual(choice.question.topic, f"{OFFERS_A_CHOICE} {offered.quote}")
        self.assertEqual(choice.question.choices, ("up", "down"))
        self.assertEqual(choice.source, offered.quote)
        self.assertEqual(as_example.question.topic, f"{ONLY_AN_EXAMPLE} {example.sentence}")
        self.assertEqual(as_example.question.choices, (EXACTLY_THIS_FORM, ANY_FORM_THAT_SAYS_THE_SAME))
        self.assertEqual(as_example.source, example.sentence)
        self.assertEqual(plan.over_the_limit[0].question, differ)
        self.assertEqual(plan.assumptions, (agreed, some))


if __name__ == "__main__":
    unittest.main()
