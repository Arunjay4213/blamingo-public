"""Probes of questions.py and testwriter.py, with inputs the frozen tests do not use. Nothing here is a result."""

import json
import unittest

from blamingo_auditor.questions import Decision, Reading, ReadingRefused, open_questions, read_ticket
from blamingo_auditor.testwriter import Fault, Refusal, TestsRefused, behaviour_faults, write_tests

TICKET = "Add PATCH /items/<id> to the API. It renames an item and returns the item."
NOTES_MESSAGE = "The item name must be between one and eighty characters long."
ANSWER_MESSAGE = "An empty name is refused with the message: name is required."
REPO_NOTES = f"The API is a Flask app. Its house style says: {NOTES_MESSAGE}"
ANSWERS = (Decision("empty name", ANSWER_MESSAGE),)


class PatchFaultProbe(unittest.TestCase):
    def test_an_http_patch_through_a_test_client_is_not_patching_internals(self):
        """PatchesInternals is a call of mock's patch in its forms, not any method that happens to be named patch."""
        source = '''\
import app


def test_rename():
    """A PATCH renames the item."""
    client = app.create().test_client()
    reply = client.patch("/items/1", json={"name": "pen"})
    assert reply.get_json()["name"] == "pen"
'''
        self.assertEqual([fault.fault for fault in behaviour_faults(source, TICKET)], [])

    def test_patch_under_an_alias_and_as_a_decorator_is_patching_internals(self):
        """A call of patch in any of its forms is PatchesInternals, whatever name it was imported under."""
        source = '''\
from unittest.mock import patch as replaced

import app


@replaced("app.store.save")
def test_rename(save):
    """A PATCH renames the item."""
    app.rename(1, "pen")
'''
        self.assertIn(Fault.PatchesInternals, {fault.fault for fault in behaviour_faults(source, TICKET)})


class WriteTestsProbe(unittest.TestCase):
    def test_a_long_text_is_allowed_from_the_answers_but_not_from_the_repo_notes(self):
        """The allowed text for ExactLongText is the ticket and the answers, never the repo notes."""
        from_answer = f'''\
import app


class TestRename:
    def test_empty_name(self):
        """An empty name is refused."""
        reply = app.create().test_client().put("/items/1", json={{"name": ""}})
        assert reply.get_json()["error"] == "{ANSWER_MESSAGE}"
'''
        written = write_tests(TICKET, ANSWERS, REPO_NOTES, lambda prompt: json.dumps({"files": {"t/test_a.py": from_answer}}))
        self.assertEqual(dict(written.behaviours), {"t/test_a.py::TestRename::test_empty_name": "An empty name is refused."})

        from_notes = from_answer.replace(ANSWER_MESSAGE, NOTES_MESSAGE)
        with self.assertRaises(TestsRefused) as refused:
            write_tests(TICKET, ANSWERS, REPO_NOTES, lambda prompt: json.dumps({"files": {"t/test_a.py": from_notes}}))
        self.assertEqual(refused.exception.reason, Refusal.FaultFound)
        self.assertEqual([fault.fault for fault in refused.exception.faults["t/test_a.py"]], [Fault.ExactLongText])

    def test_a_reply_with_a_path_outside_the_repo_or_no_test_is_unreadable(self):
        """Every path is relative, inside the repo and ends in .py, and the files hold at least one test function."""
        fair = 'def test_x():\n    """It works."""\n    assert 1 == 1\n'
        replies = {
            "absolute path": {"files": {"/etc/test_x.py": fair}},
            "climbs out": {"files": {"tests/../../test_x.py": fair}},
            "not .py": {"files": {"tests/test_x.txt": fair}},
            "no test function": {"files": {"tests/helpers.py": "def make():\n    return 1\n"}},
            "no files": {"files": {}},
            "an extra key": {"files": {"tests/test_x.py": fair}, "notes": "done"},
            "source not text": {"files": {"tests/test_x.py": ["def test_x(): pass"]}},
        }
        for name, reply in replies.items():
            with self.subTest(reply=name):
                with self.assertRaises(TestsRefused) as refused:
                    write_tests(TICKET, ANSWERS, REPO_NOTES, lambda prompt, reply=reply: json.dumps(reply))
                self.assertEqual(refused.exception.reason, Refusal.ReplyUnreadable)
                self.assertEqual(dict(refused.exception.faults), {})


class QuestionsProbe(unittest.TestCase):
    def test_agreement_is_no_question_and_tabs_and_newlines_count_as_spacing(self):
        """A topic on which every reader made the same choice, after normalising case and white space, is not a question."""
        readings = [
            Reading("r-a", (Decision("Empty\tname", "Refuse\nit"), Decision("long name", "cut it"))),
            Reading("r-b", (Decision("empty name", "refuse it"), Decision("Long Name", "refuse it"))),
            Reading("r-c", (Decision("  EMPTY NAME", "refuse   IT "), Decision("long name", "cut it"))),
        ]
        questions = open_questions(readings)
        self.assertEqual([question.topic for question in questions], ["long name"])
        self.assertEqual(questions[0].choices, ("cut it", "refuse it"))
        self.assertEqual(dict(questions[0].readers_by_choice), {"cut it": ("r-a", "r-c"), "refuse it": ("r-b",)})

    def test_a_reply_wrapped_in_a_fence_or_with_extra_fields_is_refused_and_a_good_one_is_kept_as_given(self):
        """The whole reply must be one JSON object of decisions; the reading holds them as given, in order."""
        good = {"decisions": [{"topic": "Empty Name", "choice": "Refuse It"}, {"topic": "id", "choice": "404"}]}
        bad = {
            "fenced": "```json\n" + json.dumps(good) + "\n```",
            "extra field": json.dumps({"decisions": [{"topic": "id", "choice": "404", "why": "REST"}]}),
            "choice not text": json.dumps({"decisions": [{"topic": "id", "choice": 404}]}),
            "blank choice": json.dumps({"decisions": [{"topic": "id", "choice": "  \n"}]}),
        }
        for name, reply in bad.items():
            with self.subTest(reply=name):
                with self.assertRaises(ReadingRefused):
                    read_ticket(TICKET, REPO_NOTES, lambda prompt, reply=reply: reply, "r-a")
        reading = read_ticket(TICKET, REPO_NOTES, lambda prompt: json.dumps(good), "r-z")
        self.assertEqual(reading, Reading("r-z", (Decision("Empty Name", "Refuse It"), Decision("id", "404"))))


if __name__ == "__main__":
    unittest.main()
