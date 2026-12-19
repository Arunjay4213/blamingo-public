"""Five fixes to how the ticket is read, found by the second replay: a quote cut before its sentence ends (#509), a
bug report with no sentence of expected result (#508, and the requirement step's part of #497), a reproduction
repository taken for an outside document (#505), and a source file over the size left out whole (#483).
Made-up tickets and workspaces shaped like the stored cases; nothing here is a result.
"""

import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import cases, ticketread
from blamingo_auditor.pipeline import ModelCalls, ReadEnding, SuiteEnding, TicketRead, read_ticket, write_suite
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.ticketread import (
    Requirement, RequirementKind, RequirementsRefused, notes, prepare_prompt, requirements, requirements_prompt,
)

REPO = "made/up"
SPEC_LINK = "https://example.org/specs/blob/abc/sharding.rst?plain=1#L131-L135"
CUT_TICKET = (
    "Nested sharding is never validated\n"
    "\n"
    "**Expected.** Each codec is validated against the shape it is handed. "
    "For a sharding codec, that means recursing into its inner codecs.\n"
    f'**The spec.** The inner chunk shape "must evenly divide the shard shape" ([sharding, L131-L135]({SPEC_LINK})). '
    "An inner sharding codec is applied to the outer shard's inner chunks.\n"
    "A transfer must never move a negative amount.\n"
)
WHOLE_SPEC_SENTENCE = (
    f'The inner chunk shape "must evenly divide the shard shape" ([sharding, L131-L135]({SPEC_LINK})).'
)


def replying(reply: object, prompts: list[str] | None = None):
    def ask(prompt: str) -> str:
        if prompts is not None:
            prompts.append(prompt)
        return json.dumps(reply)

    return ask


class QuoteCutBeforeItsSentenceEndsTest(unittest.TestCase):
    """Issue #509: on zarr-python 4480 the model quoted a sentence without its trailing link, and the whole reply was
    refused, ending the case StepFailed."""

    def test_a_requirement_cut_before_its_sentence_ends_is_given_whole_and_the_others_are_kept(self):
        listed = requirements(CUT_TICKET, replying({"requirements": [
            {"sentence": "Each codec is validated against the shape it is handed.", "kind": "Requirement"},
            {"sentence": "For a sharding codec, that means recursing into its inner codecs.", "kind": "Requirement"},
            {"sentence": 'The inner chunk shape "must evenly divide the shard shape"', "kind": "Requirement"},
        ]}))

        self.assertEqual(listed, (
            Requirement("Each codec is validated against the shape it is handed.", RequirementKind.Requirement),
            Requirement("For a sharding codec, that means recursing into its inner codecs.", RequirementKind.Requirement),
            Requirement(WHOLE_SPEC_SENTENCE, RequirementKind.Requirement),
        ))

    def test_a_quote_that_starts_inside_a_sentence_or_is_not_the_tickets_still_refuses_the_reply(self):
        refused = {
            "the end of a sentence": "move a negative amount.",
            "the middle of a sentence": "must never move",
            "a word the ticket does not have": 'The inner chunk shape "must divide the shard shape"',
            "two sentences far apart": "Each codec is validated against the shape it is handed. A transfer must never",
        }
        for name, sentence in refused.items():
            with self.subTest(name):
                with self.assertRaises(RequirementsRefused):
                    requirements(CUT_TICKET, replying({"requirements": [{"sentence": sentence, "kind": "Requirement"}]}))

    def test_a_cut_quote_given_whole_that_is_listed_already_refuses_the_reply_as_a_sentence_listed_twice(self):
        with self.assertRaises(RequirementsRefused):
            requirements(CUT_TICKET, replying({"requirements": [
                {"sentence": WHOLE_SPEC_SENTENCE, "kind": "Requirement"},
                {"sentence": "The inner chunk shape", "kind": "Requirement"},
            ]}))

    def test_a_read_whose_requirement_was_given_whole_is_ready_and_stores(self):
        with tempfile.TemporaryDirectory() as scratch:
            read = read_ticket(CUT_TICKET, REPO, Path(scratch), ModelCalls(
                prepare=replying({"outside_documents": [], "alternatives": [], "files": []}),
                requirements=replying({"requirements": [
                    {"sentence": "The inner chunk shape", "kind": "Requirement"},
                ]}),
                reading=replying({"decisions": []}), grouping=replying({"groups": []}), writing=lambda prompt: "",
            ))
        self.assertEqual(read.ending, ReadEnding.ReadyForAnswers)
        self.assertEqual(read.requirements, (Requirement(WHOLE_SPEC_SENTENCE, RequirementKind.Requirement),))
        self.assertEqual(TicketRead.from_json(read.to_json()), read)


class BugReportWithNoExpectedResultTest(unittest.TestCase):
    """Issue #508 (zarr-python 4316: a title and a failing reproduction got no requirement) and the requirement step's
    part of #497 (conan 20208: three runs listed three different sentences, one a step that says what works today)."""

    def test_the_prompt_asks_for_the_failure_of_a_bug_report_that_states_no_expected_result(self):
        prompt = requirements_prompt("Indexing fails\n```\nx[0, 1] = 2\n# ValueError: shape mismatch\n```")
        for part in (
            "a bug report that states no expected result in a sentence of its own",
            "requires that this failure no longer happens",
            "names the failing call or input and its failure most fully, the title when nothing else does",
            "Never list for it a step that says what works today or what fails as expected.",
            "A report that something is slow, with a right result, is not such a failure.",
        ):
            self.assertIn(part, prompt)
        self.assertIn("a step to reproduce it", prompt)


class ReproductionLinkTest(unittest.TestCase):
    """Issue #505: on conan 20305 prepare listed the reporter's reproduction repository as an outside document, though
    the ticket writes its expected result in full."""

    def test_prepare_is_told_a_reproduction_is_evidence_when_the_ticket_holds_a_link_outside_the_repo(self):
        ticket = "Expected: the block is generated.\nSee [our repo](https://github.com/someone/repro/tree/main)."
        prompt = prepare_prompt(ticket, REPO, "outline", 12)
        self.assertIn(ticketread.REPRODUCTION_IS_EVIDENCE, prompt)
        self.assertIn("A link to a reproduction of the fault", ticketread.REPRODUCTION_IS_EVIDENCE)

    def test_a_ticket_with_no_link_outside_the_repo_gets_the_prompt_without_it(self):
        for ticket in (
            "The total must include the coupon.",
            "Today's code is at https://github.com/made/up/blob/main/shop/cart.py.",
        ):
            with self.subTest(ticket):
                self.assertNotIn(ticketread.REPRODUCTION_IS_EVIDENCE, prepare_prompt(ticket, REPO, "outline", 12))


BACKEND = (
    "import os\n"
    "\n"
    "SETTING = 'a constant no part shows'\n"
    "\n"
    "\n"
    "class CapacityProvider:\n"
    "    def __init__(self, name, auto_scaling_group_arn):\n"
    "        self.name = name\n"
    "\n"
    "\n"
    "class Backend:\n"
    + "".join(
        f"    def method_{index}(self, first, second=None):\n        return 'body of method {index}'\n\n"
        for index in range(30)
    )
    + "    def run_task(self, cluster, capacity_provider_strategy=None):\n"
    "        return 'body of run_task'\n"
    "\n"
    "    def _helper(self):\n"
    "        return 'body of the helper'\n"
)
RESPONSES = "def handle(request):\n    return 'body of handle'\n"
TICKET = "Does RunTask support capacityProviderStrategy? The capacityProvider uses an autoScalingGroup."
RUN_TASK = (
    "    def run_task(self, cluster, capacity_provider_strategy=None):\n"
    "        return 'body of run_task'"
)
CAPACITY_PROVIDER = (
    "class CapacityProvider:\n"
    "    def __init__(self, name, auto_scaling_group_arn):\n"
    "        self.name = name"
)
SOURCES = {"service/backend.py": BACKEND, "service/responses.py": RESPONSES, "service/data.py": "DATA = 1\n" * 400}


def part_shown(text: str, path: str) -> str:
    """The text the notes give under the heading of a file shown in part, which they give last in these tests."""
    return text.split(f"=== {path}, only in part ===\n", 1)[1].removesuffix("\n")


class PartOfAFileOverTheSizeTest(unittest.TestCase):
    """Issue #483: on moto 10070 prepare chose moto/ecs/models.py first, 96,152 characters, over the 90,000 of the
    notes, so the readings and the writer never saw any of it."""

    def test_a_file_over_the_size_shows_its_public_names_and_the_source_of_what_the_ticket_names(self):
        max_chars = 2_500
        self.assertGreater(len(BACKEND), max_chars)
        built = notes(REPO, "outline", SOURCES, ["service/responses.py", "service/backend.py"], max_chars, TICKET)

        self.assertEqual(built.shown, ("service/responses.py",))
        self.assertEqual(built.shown_in_part, ("service/backend.py",))
        self.assertEqual(built.left_out_for_size, ())
        for text in (built.for_reading, built.for_writer):
            part = part_shown(text, "service/backend.py")
            self.assertLessEqual(len(RESPONSES) + len(part), max_chars)
            self.assertIn(RESPONSES, text)
            self.assertIn(RUN_TASK, part)
            self.assertIn(CAPACITY_PROVIDER, part)
            self.assertIn("  def method_7(self, first, second=None)", part)
            self.assertIn("  class Backend", part)
            for left_out in ("body of method 7", "body of the helper", "a constant no part shows", "import os"):
                self.assertNotIn(left_out, part)
            said = part.splitlines()[0]
            self.assertIn(f"{len(BACKEND):,} characters", said)
            self.assertIn(f"{max_chars:,}", said)
            self.assertIn("Backend.run_task", said)
            self.assertIn("CapacityProvider", said)

    def test_with_little_room_the_source_of_what_the_ticket_names_comes_before_the_public_names(self):
        built = notes(REPO, "outline", SOURCES, ["service/backend.py"], 600, TICKET)
        self.assertEqual(built.shown_in_part, ("service/backend.py",))
        part = part_shown(built.for_reading, "service/backend.py")
        self.assertLessEqual(len(part), 600)
        self.assertIn(RUN_TASK, part)
        self.assertNotIn("def method_7", part)

    def test_every_file_that_fits_whole_is_shown_whole_before_any_part_takes_room(self):
        alone = part_shown(notes(REPO, "outline", SOURCES, ["service/backend.py"], 2_500, TICKET).for_reading,
                           "service/backend.py")
        max_chars = len(alone) + len(RESPONSES) - 1
        built = notes(REPO, "outline", SOURCES, ["service/backend.py", "service/responses.py"], max_chars, TICKET)

        self.assertEqual((built.shown, built.shown_in_part), (("service/responses.py",), ("service/backend.py",)))
        self.assertIn(RESPONSES, built.for_reading)
        given = built.for_reading.split("=== service/backend.py, only in part ===\n", 1)[1].split("\n\n=== ", 1)[0]
        self.assertLess(len(given), len(alone))
        self.assertLessEqual(len(given) + len(RESPONSES), max_chars)
        self.assertLess(built.for_reading.index("=== service/backend.py"),
                        built.for_reading.index("=== service/responses.py"))

    def test_a_file_with_nothing_to_show_or_no_room_for_it_is_left_out_whole_as_before(self):
        built = notes(REPO, "outline", SOURCES, ["service/data.py", "service/responses.py"], 1_000, TICKET)
        self.assertEqual((built.shown, built.shown_in_part, built.left_out_for_size),
                         (("service/responses.py",), (), ("service/data.py",)))
        self.assertNotIn("DATA = 1", built.for_reading)
        tight = notes(REPO, "outline", SOURCES, ["service/backend.py"], 40, TICKET)
        self.assertEqual((tight.shown, tight.shown_in_part, tight.left_out_for_size), ((), (), ("service/backend.py",)))

    def test_with_no_ticket_given_a_part_holds_only_the_public_names(self):
        built = notes(REPO, "outline", SOURCES, ["service/backend.py"], 2_500)
        part = part_shown(built.for_reading, "service/backend.py")
        self.assertIn("  def run_task(self, cluster, capacity_provider_strategy=None)", part)
        self.assertNotIn("body of run_task", part)

    def test_notes_with_every_file_under_the_size_are_as_before(self):
        built = notes(REPO, "outline", SOURCES, ["service/responses.py"], 1_000, TICKET)
        self.assertEqual(built.for_reading, f"The repo is {REPO}.\n\nThe source of the files this ticket is about, as "
                                            f"they are today:\n=== service/responses.py ===\n{RESPONSES}\n")


class PartOfAFileInTheReadTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "service").mkdir()
        for path, text in SOURCES.items():
            (self.root / path).write_text(text)
        self.prompts: dict[str, list[str]] = {}

    def calls(self) -> ModelCalls:
        def answering(kind: str, reply: str):
            def call(prompt: str) -> str:
                self.prompts.setdefault(kind, []).append(prompt)
                return reply
            return call

        return ModelCalls(
            prepare=answering("prepare", json.dumps(
                {"outside_documents": [], "alternatives": [], "files": ["service/backend.py", "service/responses.py"]})),
            requirements=answering("requirements", json.dumps({"requirements": []})),
            reading=answering("reading", json.dumps({"decisions": []})),
            grouping=answering("grouping", json.dumps({"groups": []})),
            writing=answering("writing", ""),
        )

    def test_the_readings_get_the_part_and_the_read_names_it_and_stores_it(self):
        read = read_ticket(TICKET, REPO, self.root, self.calls(), max_source_chars=2_500)
        self.assertEqual(read.notes.shown_in_part, ("service/backend.py",))
        for prompt in self.prompts["reading"]:
            self.assertIn(RUN_TASK, prompt)
        stored = read.to_json()
        self.assertEqual(json.loads(stored)["form"], "blamingo-ticket-read-3")
        self.assertEqual(TicketRead.from_json(stored), read)

    def test_a_read_stored_before_parts_is_read_with_no_file_shown_in_part(self):
        read = read_ticket(TICKET, REPO, self.root, self.calls())
        stored = json.loads(read.to_json())
        del stored["notes"]["shown_in_part"]
        stored["form"] = "blamingo-ticket-read-2"
        self.assertEqual(TicketRead.from_json(json.dumps(stored)), read)

    def test_the_case_record_names_a_file_shown_in_part(self):
        suite = write_suite(TICKET, REPO, self.root, self.calls(), lambda questions: [], LocalRunner(),
                            max_source_chars=2_500)
        self.assertEqual(suite.ending, SuiteEnding.NothingToTest)
        self.assertIn({"path": "service/backend.py", "reason": "InPartForSize"},
                      cases._suite_fields(suite)["files_left_out"])


if __name__ == "__main__":
    unittest.main()
