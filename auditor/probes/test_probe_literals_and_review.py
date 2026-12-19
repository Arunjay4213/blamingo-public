"""Independent probes of the literal check at the seal and of the stand-in's review of the requirements (issues #417 to
#419), with made-up tickets and suites the frozen tests do not use. Nothing here is a result.

Each test states what decision 210 asks for. A test that fails is either a finding or a limit to name.
"""

import json
import unittest

from blamingo_auditor.questions import Decision, Question
from blamingo_auditor.standin import (
    HumanText, HumanTextKind, RequirementFate, StandInRefused, requirement_changes,
)
from blamingo_auditor.suitechecks import CheckState, SuiteFaultKind, check_literals
from blamingo_auditor.testwriter import SettledInTheirWords, writer_answers
from blamingo_auditor.ticketread import Requirement, RequirementKind

RULE = "A symlinked meta_dir fails the run and is left alone."
TICKET = f"Package metadata can be written through a symlink.\n{RULE}\n"
ANSWERS = [Decision("R1", RULE)]
UNSAID = "is a link where the package metadata should live"


def a_test(name: str, body: str, guard: bool = False) -> str:
    marked = "\n    Guards existing behaviour." if guard else ""
    return f'\n\ndef {name}():\n    """It fails.\n\n    Checks the answer on: R1{marked}\n    """\n{body}\n'


def unsaid_faults(suite: str, ticket: str = TICKET, answers=ANSWERS, assumptions=()) -> list:
    result = check_literals({"tests/test_meta.py": suite}, ticket, answers, list(assumptions))
    return [fault for fault in result.faults if fault.kind is SuiteFaultKind.AssertsAnUnsaidLiteral]


class UnsaidWordingStillAssertedTest(unittest.TestCase):
    """Ways a test of new behaviour can pin a wording that neither the ticket nor an answer holds."""

    def test_startswith_pins_a_wording(self):
        suite = "import meta\n" + a_test("test_fails", f'    assert meta.error().startswith("meta_dir {UNSAID}")')
        self.assertTrue(unsaid_faults(suite), "a wording asserted with str.startswith passes the seal")

    def test_format_method_pins_a_wording(self):
        suite = "import meta\n" + a_test(
            "test_fails", f'    assert meta.error() == "{{}} {UNSAID}".format(meta.path())',
        )
        self.assertTrue(unsaid_faults(suite), "a wording built with str.format passes the seal")

    def test_percent_format_pins_a_wording(self):
        suite = "import meta\n" + a_test("test_fails", f'    assert meta.error() == "%s {UNSAID}" % meta.path()')
        self.assertTrue(unsaid_faults(suite), "a wording built with % passes the seal")

    def test_class_attribute_constant_pins_a_wording(self):
        suite = (
            "import meta\n\n\nclass TestMeta:\n"
            f'    EXPECTED = "{UNSAID}"\n\n'
            '    def test_fails(self):\n'
            '        """It fails.\n\n        Checks the answer on: R1\n        """\n'
            "        assert self.EXPECTED in meta.error()\n"
        )
        self.assertTrue(unsaid_faults(suite), "a wording held in a class attribute passes the seal")

    def test_a_wording_named_once_in_a_forbidding_comparison_is_then_allowed_everywhere(self):
        suite = "import meta\n" + a_test(
            "test_fails",
            f'    assert meta.path() != "{UNSAID}"\n'
            f'    assert "{UNSAID}" in meta.error()',
        )
        self.assertTrue(
            unsaid_faults(suite),
            "a text the file only forbids counts as one of the file's own texts and so allows the same text expected",
        )


class ReadersWordingThroughTheTopicTest(unittest.TestCase):
    def test_a_readers_wording_in_the_topic_of_a_question_the_stand_in_settled_is_not_allowed_text(self):
        topic = f'The error for a symlinked meta_dir, for example "{UNSAID}".'
        quote = "tox now refuses either form and reports the path before cleanup."
        answers = writer_answers(
            [Requirement(RULE, RequirementKind.Requirement)], [SettledInTheirWords(topic, quote)],
        )
        suite = "import meta\n" + a_test("test_fails", f'    assert "{UNSAID}" in meta.error()').replace("R1", "Q1")

        self.assertNotIn(UNSAID, answers[1].text, "the reader's wording reaches the writer through the topic")
        self.assertTrue(
            unsaid_faults(suite, answers=[answer.decision for answer in answers]),
            "a reader's wording in a ReadingsDiffer topic counts as allowed text",
        )


class GoodSuiteRefusedTest(unittest.TestCase):
    """Tests that expect only what the ticket says, which the check should not refuse."""

    def test_a_pattern_that_escapes_the_tickets_own_words(self):
        ticket = "The version line is wrong.\nThe version line reads `demo (1.0)`.\n"
        suite = "import re\nimport demo\n" + a_test(
            "test_version", '    assert re.search(r"demo \\(1\\.0\\)", demo.version_line())',
        )
        self.assertEqual(
            unsaid_faults(suite, ticket=ticket, answers=[Decision("R1", "The version line reads `demo (1.0)`.")]), [],
        )

    def test_a_count_the_ticket_gives_in_words(self):
        ticket = "Passwords are shown.\nThe password in a URL is shown as four asterisks.\n"
        suite = "import redact\n" + a_test(
            "test_masked", '    assert "****" in redact.shown("https://u:p@host/x")',
        )
        self.assertEqual(
            unsaid_faults(
                suite, ticket=ticket,
                answers=[Decision("R1", "The password in a URL is shown as four asterisks.")],
            ),
            [],
        )


class RequirementReviewTest(unittest.TestCase):
    def test_a_change_whose_quote_is_the_requirements_own_sentence_is_refused(self):
        sentence = "A negative amount is refused with ValueError."
        written = (
            HumanText(HumanTextKind.Issue, "made-up-reporter", f"Transfers are missing. {sentence}"),
            HumanText(HumanTextKind.PullRequest, "made-up-author", f"Closes the issue. {sentence}"),
        )

        def ask(prompt: str) -> str:
            return json.dumps({"requirements": [{"requirement": "r1", "fate": "Changed", "quote": sentence}]})

        try:
            changes = requirement_changes([Requirement(sentence, RequirementKind.Requirement)], written, ask)
        except StandInRefused:
            return
        self.fail(
            f"a quote that repeats the requirement word for word was taken as changing it: {changes[0].fate}"
            if changes and changes[0].fate is RequirementFate.Changed else "no change"
        )


if __name__ == "__main__":
    unittest.main()
