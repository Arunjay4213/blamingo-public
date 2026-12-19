"""The outline's length limit (issue #480): an outline under the limit is given word for word, and one over it is
shortened in named steps, with a line that says what was left out. Made-up workspaces; nothing here is a result.
"""

import dataclasses
import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import cases, jobs, sealedvault, ticketread
from blamingo_auditor.pipeline import (
    ModelCalls, NotATicketRead, ReadEnding, SuiteEnding, TicketRead, read_ticket, write_suite,
)
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.ticketread import OutlineState, outline, outline_within, prepare, prepare_prompt
from blamingo_auditor.vault import canonical_json as vault_json

TICKET = "The cart's total must include the discount."
REPO = "made/up"
CART = "class Cart:\n" + "".join(
    f"    def method_{index}(self, first_argument, second_argument=None):\n        pass\n\n" for index in range(12)
) + "\ndef total(items):\n    return sum(items)\n"
STOCK = "".join(f"def function_{index}(some_argument, other_argument):\n    pass\n\n" for index in range(12))
FILLERS = 40


def workspace(root: Path) -> Path:
    (root / "shop").mkdir()
    (root / "shop" / "__init__.py").write_text("")
    (root / "shop" / "cart.py").write_text(CART)
    (root / "shop" / "stock.py").write_text(STOCK)
    (root / "other").mkdir()
    for index in range(FILLERS):
        (root / "other" / f"filler_{index:02}.py").write_text("")
    return root


def module_paths(root: Path) -> list[str]:
    return sorted(path for path in ticketread.sources(root))


class OutlineLimitTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = workspace(Path(temporary.name))
        self.whole = outline(self.root)

    def test_an_outline_under_the_limit_is_given_word_for_word(self):
        for limit in (ticketread.DEFAULT_MAX_OUTLINE_CHARS, len(self.whole)):
            given = outline_within(self.root, TICKET, limit)
            self.assertEqual((given.text, given.state), (self.whole, OutlineState.Whole))

    def test_over_the_limit_the_methods_are_left_out_first_and_a_line_says_so(self):
        limit = len(self.whole) - 1
        given = outline_within(self.root, TICKET, limit)
        self.assertEqual(given.state, OutlineState.WithoutMethods)
        self.assertLessEqual(len(given.text), limit)
        *listed, said = given.text.split("\n")
        self.assertFalse([line for line in listed if line.startswith("    ")])
        self.assertIn("  class Cart", listed)
        self.assertIn("  def total(items)", listed)
        self.assertTrue(set(module_paths(self.root)) <= set(listed))
        self.assertIn("12 method lines", said)
        self.assertIn(f"{limit:,} characters", said)

    def test_then_only_the_module_paths_are_listed(self):
        limit = 1_400
        given = outline_within(self.root, TICKET, limit)
        self.assertEqual(given.state, OutlineState.ModulePaths)
        self.assertLessEqual(len(given.text), limit)
        *listed, said = given.text.split("\n")
        self.assertEqual(listed, module_paths(self.root))
        self.assertIn("26 lines", said)

    def test_then_only_the_module_paths_nearest_the_ticket_and_the_count_left_out(self):
        limit = 400
        given = outline_within(self.root, TICKET, limit)
        self.assertEqual(given.state, OutlineState.NearestModulePaths)
        self.assertLessEqual(len(given.text), limit)
        *listed, said = given.text.split("\n")
        self.assertIn("shop/cart.py", listed)
        self.assertTrue(set(listed) < set(module_paths(self.root)))
        total = len(module_paths(self.root))
        self.assertIn(f"the {len(listed)} of the {total} module paths", said)
        self.assertIn(f"the other {total - len(listed)}", said)

    def test_a_module_the_outline_leaves_out_may_still_be_chosen_by_prepare(self):
        given = outline_within(self.root, TICKET, 400)
        self.assertNotIn("other/filler_39.py", given.text)
        reply = json.dumps({"outside_documents": [], "alternatives": [], "files": ["other/filler_39.py"]})
        prepared = prepare(TICKET, REPO, given.text, ticketread.sources(self.root).keys(), lambda prompt: reply)
        self.assertEqual(prepared.files, ("other/filler_39.py",))

    def test_a_ticket_naming_a_method_but_not_its_folder_keeps_its_module(self):
        (self.root / "service").mkdir()
        (self.root / "service" / "backend.py").write_text(
            "class Backend:\n    def run_task(self, cluster):\n        pass\n\n"
            "    def capacity_provider_strategy(self):\n        pass\n"
        )
        given = outline_within(self.root, "Does RunTask support capacityProviderStrategy?", 400)
        self.assertEqual(given.state, OutlineState.NearestModulePaths)
        *listed, _ = given.text.split("\n")
        # Every path shares no word with the ticket, so by paths alone the fillers, first in path order, fill it.
        self.assertIn("service/backend.py", listed)
        self.assertLess(len(listed), FILLERS)

    def test_a_negative_limit_is_refused(self):
        with self.assertRaises(ValueError):
            outline_within(self.root, TICKET, -1)


class OutlineInTheReadTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = workspace(Path(temporary.name))
        self.prompts: dict[str, list[str]] = {}

    def calls(self, prepared: dict) -> ModelCalls:
        def answering(kind: str, reply: str):
            def call(prompt: str) -> str:
                self.prompts.setdefault(kind, []).append(prompt)
                return reply
            return call

        return ModelCalls(
            prepare=answering("prepare", json.dumps(prepared)),
            requirements=answering("requirements", json.dumps({"requirements": []})),
            reading=answering("reading", json.dumps({"decisions": []})),
            grouping=answering("grouping", json.dumps({"groups": []})),
            writing=answering("writing", ""),
        )

    def test_under_the_limit_prepare_gets_the_whole_outline_as_before(self):
        read = read_ticket(TICKET, REPO, self.root, self.calls(
            {"outside_documents": [], "alternatives": [], "files": ["shop/cart.py"]}))
        self.assertEqual(read.outline, OutlineState.Whole)
        self.assertEqual(self.prompts["prepare"], [prepare_prompt(TICKET, REPO, outline(self.root), 12)])
        self.assertIn(outline(self.root), read.notes.for_writer)

    def test_over_the_limit_prepare_and_the_writer_get_the_shortened_outline_and_the_read_names_its_state(self):
        given = outline_within(self.root, TICKET, 400)
        read = read_ticket(TICKET, REPO, self.root, self.calls(
            {"outside_documents": [], "alternatives": [], "files": ["shop/cart.py"]}), max_outline_chars=400)
        self.assertEqual(read.ending, ReadEnding.ReadyForAnswers)
        self.assertEqual(read.outline, OutlineState.NearestModulePaths)
        self.assertEqual(self.prompts["prepare"], [prepare_prompt(TICKET, REPO, given.text, 12)])
        self.assertIn(given.text, read.notes.for_writer)
        self.assertNotIn("def method_0", read.notes.for_writer.split("The source of the files")[0])
        self.assertEqual(TicketRead.from_json(read.to_json()).outline, OutlineState.NearestModulePaths)

    def shortened_read(self) -> TicketRead:
        read = read_ticket(TICKET, REPO, self.root, self.calls(
            {"outside_documents": [], "alternatives": [], "files": ["shop/cart.py"]}), max_outline_chars=400)
        self.assertEqual(read.outline, OutlineState.NearestModulePaths)
        return read

    def test_a_task_started_before_the_limit_is_read_with_the_whole_outline(self):
        read = self.shortened_read()
        stored = json.loads(read.to_json())
        del stored["outline"]
        stored["form"] = "blamingo-ticket-read-1"
        private, public = sealedvault.new_keys()
        vault = self.root / "vault"
        sealedvault.put(vault, "T-1", vault_json({"stage": "WaitingForAnswers", "read": stored}), public)
        taken = jobs._taken(vault, "T-1", private)
        self.assertIsInstance(taken, jobs.WaitingTask)
        self.assertEqual(taken.read, dataclasses.replace(read, outline=OutlineState.Whole))

    def test_a_read_of_the_one_form_with_the_others_keys_is_refused(self):
        stored = json.loads(self.shortened_read().to_json())
        with self.assertRaises(NotATicketRead):
            TicketRead.from_json(json.dumps(stored | {"form": "blamingo-ticket-read-1"}))
        del stored["outline"]
        with self.assertRaises(NotATicketRead):
            TicketRead.from_json(json.dumps(stored))

    def test_the_case_record_names_the_outline_state(self):
        suite = write_suite(
            "See https://specs.example.org/discount for the rules.", REPO, self.root,
            self.calls({"outside_documents": ["https://specs.example.org/discount"], "alternatives": [], "files": []}),
            lambda questions: [], LocalRunner(), max_outline_chars=1_400,
        )
        self.assertEqual(suite.ending, SuiteEnding.NotAuditable)
        self.assertEqual(suite.outline, OutlineState.ModulePaths)
        self.assertEqual(cases._suite_fields(suite)["outline"], "ModulePaths")


if __name__ == "__main__":
    unittest.main()
