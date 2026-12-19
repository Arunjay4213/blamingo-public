"""Probes of pipeline.write_suite and the command replay-cases as a person running a replay would use them, with
prepared replies in place of the model and pytest run for real on tiny made-up repos in temporary folders.
Nothing here is a result.
"""

import contextlib
import io
import json
import os
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path

from blamingo_auditor import cli
from blamingo_auditor.pipeline import ModelCalls, Step, StepState, SuiteEnding, write_suite
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.standin import Answer, Said
from blamingo_auditor.suitechecks import SuiteFaultKind
from blamingo_auditor.testwriter import listed_files_call

BASE = "def balance():\n    return 0\n"
GOLD = BASE + "\ndef transfer(amount):\n    if amount < 0:\n        raise ValueError('negative amount')\n    return amount\n"
LAZY = BASE + "\ndef transfer(amount):\n    return amount\n"
R1 = "Add transfer(amount) to bank.py, which returns the amount moved."
R2 = "A negative amount is refused with ValueError."
R3 = "The balance stays as it is."
PEOPLES_WORDS = "The wording of the message is free."
PREPARED = {"outside_documents": [], "alternatives": [], "files": ["bank.py"]}
NO_READING = {"decisions": []}
NO_GROUP = {"groups": []}


def a_test(name: str, sentence: str, check: str, body: str, guard: bool = False) -> str:
    marked = "\n    Guards existing behaviour." if guard else ""
    return f'\n\ndef {name}():\n    """{sentence}\n\n    {check}{marked}\n    """\n    import bank\n\n{body}\n'


def listed(source: str) -> str:
    return json.dumps({"files": [{"path": "tests/test_bank.py", "source": source}]})


GUARD = a_test("test_balance", "The balance is unchanged.", "Checks the answer on: R3", "    assert bank.balance() == 0",
               guard=True)
SUITE = (
    "import pytest\n"
    + a_test("test_returns_amount", "A transfer returns the amount moved.", "Checks the answer on: R1",
             "    assert bank.transfer(5) == 5")
    + a_test("test_negative", "A negative amount raises ValueError.", "Checks the answer on: R2",
             "    with pytest.raises(ValueError):\n        bank.transfer(-1)")
    + GUARD
)
TICKET = f"Transfers are missing.\n{R1}\n{R2}\n{R3}"
REQUIREMENTS = {"requirements": [{"sentence": sentence, "kind": "Requirement"} for sentence in (R1, R2, R3)]}


def nobody_settles(questions):
    return [Answer(Said.Nothing, "", "", ()) for _ in questions]


class Prepared:
    """Prepared replies for every kind of call, each kind answered in order."""

    def __init__(self, **replies: list):
        self.replies = {kind: list(texts) for kind, texts in replies.items()}

    def call(self, kind: str) -> Callable[[str], str]:
        def ask(prompt: str) -> str:
            reply = self.replies[kind].pop(0)
            return reply if isinstance(reply, str) else json.dumps(reply)

        return ask

    def calls(self) -> ModelCalls:
        return ModelCalls(
            prepare=self.call("prepare"), requirements=self.call("requirements"), reading=self.call("reading"),
            grouping=self.call("grouping"), writing=listed_files_call(self.call("writing")),
        )


class WriteSuiteProbe(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name) / "base"
        self.base.mkdir()
        (self.base / "bank.py").write_text(BASE)

    def test_a_piece_of_a_sentence_that_says_the_opposite_of_the_ticket_is_not_a_requirement(self):
        """Contract A: requirements are "each a sentence found word for word in the ticket" and "a sentence not in the
        ticket ... refuses the reply". "move a negative amount." is not a sentence of a ticket that says "A transfer
        must never move a negative amount."; taken as R2 it seals a test that a negative amount is moved."""
        ticket = f"Transfers are missing.\n{R1}\nA transfer must never move a negative amount."
        moves_negative = (
            "import pytest\n"
            + a_test("test_returns_amount", "A transfer returns the amount moved.", "Checks the answer on: R1",
                     "    assert bank.transfer(5) == 5")
            + a_test("test_negative_moves", "A negative amount is moved.", "Checks the answer on: R2",
                     "    assert bank.transfer(-3) == -3")
            + a_test("test_balance", "The balance is unchanged.", "Checks the answer on: R1",
                     "    assert bank.balance() == 0", guard=True)
        )
        prepared = Prepared(
            prepare=[PREPARED],
            requirements=[{"requirements": [
                {"sentence": R1, "kind": "Requirement"},
                {"sentence": "move a negative amount.", "kind": "Requirement"},
            ]}],
            reading=[NO_READING] * 3, grouping=[NO_GROUP], writing=[listed(moves_negative)] * 2,
        )

        result = write_suite(ticket, "made/up", self.base, prepared.calls(), nobody_settles, LocalRunner(),
                             timeout_s=120.0)

        self.assertNotIn("move a negative amount.", [answer.text for answer in result.answers])
        self.assertEqual(result.ending, SuiteEnding.StepFailed)
        self.assertEqual((result.steps[-1].step, result.steps[-1].state), (Step.Requirements, StepState.ReplyRefused))

    def test_an_unsettled_example_in_typographic_quotes_refuses_a_suite_that_tests_its_literal(self):
        """Contract D: TestsAnUnsettledExample is "a test holds a literal, that is a text in backticks or in quotes of
        at least a few characters, taken from a sentence listed as an Example whose question nobody settled". GitHub
        text often carries the quotes “ and ”, and a literal between them is still a text in quotes."""
        example = "The message could be e.g. “negative amount”."
        ticket = f"Transfers are missing.\n{R1}\n{R2}\n{example}\n{R3}"
        tests_the_literal = SUITE.replace(
            "        bank.transfer(-1)\n",
            '        bank.transfer(-1)\n\n\ndef test_message():\n    """The message names the negative amount.\n\n'
            '    Checks the answer on: R2\n    """\n    import bank\n\n    with pytest.raises(ValueError) as raised:\n'
            '        bank.transfer(-1)\n    assert "negative amount" in str(raised.value)\n',
            1,
        )
        prepared = Prepared(
            prepare=[PREPARED],
            requirements=[{"requirements": [
                {"sentence": R1, "kind": "Requirement"}, {"sentence": R2, "kind": "Requirement"},
                {"sentence": example, "kind": "Example"}, {"sentence": R3, "kind": "Requirement"},
            ]}],
            reading=[NO_READING] * 3, grouping=[NO_GROUP], writing=[listed(tests_the_literal)] * 2,
        )

        result = write_suite(ticket, "made/up", self.base, prepared.calls(), nobody_settles, LocalRunner(),
                             timeout_s=120.0)

        self.assertEqual(result.unsettled_examples, (example,))
        self.assertEqual(result.ending, SuiteEnding.Refused)
        self.assertIn(
            SuiteFaultKind.TestsAnUnsettledExample,
            {fault.kind for fault in result.attempts[0].outcome.report.sentences.faults},
        )


class ReplayCasesProbe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.trees = self.root / "trees"
        self.out = self.root / "out"
        for task in ("t-1", "t-2"):
            for name, source in (("base", BASE), ("gold", GOLD), ("attempts/a-1", GOLD), ("attempts/a-2", LAZY)):
                self.write(f"trees/{task}/{name}/bank.py", source)
        self.write("cases.json", json.dumps([self.engine_case(task) for task in ("t-1", "t-2")]))
        one_case = {
            "prepare": [PREPARED], "requirements": [REQUIREMENTS], "reading": [NO_READING] * 3,
            "grouping": [NO_GROUP], "writing": [{"files": [{"path": "tests/test_bank.py", "source": SUITE}]}],
        }
        self.write("replies.json", json.dumps({kind: [json.dumps(reply) for reply in texts] * 2
                                               for kind, texts in one_case.items()}))

    def write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    @staticmethod
    def engine_case(task_id: str) -> dict:
        return {
            "task_id": task_id, "repo": "made/up", "status": {"state": "Validated"},
            "human_text": {"state": "Fetched", "items": [
                {"kind": "Issue", "author": "made-up-reporter", "text": TICKET},
                {"kind": "PullRequest", "author": "made-up-author", "text": PEOPLES_WORDS},
            ]},
            "image": {"now": {"tag": f"made-up-image:{task_id}"}},
            "attempts": [
                {"id": "a-1", "grade": "Passed"},
                {"id": "a-2", "grade": "Failed"},
            ],
        }

    def replay_cases(self, *tasks: str, out: Path | None = None) -> tuple[int, dict | None]:
        """The exit status and the printed report; a wrong argument is status 2 with nothing printed. Any other
        exception is left to fail the probe."""
        printed = io.StringIO()
        try:
            with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
                status = cli.main([
                    "replay-cases", "--cases", str(self.root / "cases.json"), "--tasks", *tasks,
                    "--trees", str(self.trees), "--out", str(out or self.out), "--cap-usd", "1", "--runner", "local",
                    "--replies", str(self.root / "replies.json"), "--timeout", "120", "--max-edits", "5",
                ])
        except SystemExit as stop:
            return stop.code, None
        return status, json.loads(printed.getvalue())

    def test_a_base_tree_with_a_file_its_user_cannot_read_is_named_for_its_case_and_the_next_case_still_runs(self):
        """Contract F: "A tree that is missing is a named state for that run, never an error that stops the others",
        and the review: no path ends with a traceback where a named state should be given. A tree the user cannot
        read is as unusable as a missing one."""
        secret = self.write("trees/t-1/base/secret.py", "KEY = 1\n")
        os.chmod(secret, 0)
        self.addCleanup(os.chmod, secret, 0o600)

        status, report = self.replay_cases("t-1", "t-2")

        self.assertIsNotNone(report)
        self.assertEqual([case["task_id"] for case in report["cases"]], ["t-1", "t-2"])
        self.assertTrue((self.out / "t-2" / "case.json").is_file())

    def test_a_task_given_twice_is_counted_once_or_is_a_wrong_argument(self):
        """Contract F: the totals are counts over the cases; one case listed twice in `--tasks` must not count its
        tests, its attempts and its spend twice."""
        status, report = self.replay_cases("t-1", "t-1")

        if report is None:
            self.assertEqual(status, 2)
            return
        self.assertEqual([case["task_id"] for case in report["cases"]], ["t-1"])
        self.assertEqual(report["totals"]["cases"], 1)
        self.assertEqual(report["totals"]["attempts"]["total"], 2)

    def test_an_out_folder_that_is_a_file_is_a_wrong_argument_and_not_a_traceback(self):
        """cli.py: "An argument or an input file that cannot be used ends the command before it does anything, as a
        wrong argument does: a message on standard error, exit status 2, and nothing on standard output"."""
        taken = self.write("taken", "a file, not a folder\n")

        status, report = self.replay_cases("t-1", out=taken)

        self.assertEqual((status, report), (2, None))

    def test_a_case_record_that_cannot_be_read_back_is_named_and_not_a_traceback(self):
        """Contract F: a run started again reads back the cases already written. A record there that is not JSON (cut
        by a copy, or edited by hand) must end in a named state or a wrong argument, not a traceback."""
        self.write("out/t-1/case.json", '{"task_id": "t-1", "state": "SuiteWr')

        status, report = self.replay_cases("t-1", "t-2")

        self.assertTrue(status == 2 or report is not None)


if __name__ == "__main__":
    unittest.main()
