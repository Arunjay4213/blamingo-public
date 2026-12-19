"""Why a run could not run: a suite pytest cannot collect is the writer's doing and is written once more, and a base
workspace that cannot be used is not. Prepared replies in place of the model, pytest run for real on a made-up repo."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.pipeline import AttemptState, ModelCalls, SuiteEnding, write_suite
from blamingo_auditor.runner import LocalRunner, RunCause, RunState
from blamingo_auditor.standin import Answer, Said
from blamingo_auditor.testwriter import listed_files_call

BASE = "def balance():\n    return 0\n"
R1 = "Add transfer(amount) to bank.py, which returns the amount moved."
R2 = "The balance stays as it is."
GOOD = '''def test_returns_amount():
    """A transfer returns the amount moved.

    Checks the answer on: R1
    """
    import bank

    assert bank.transfer(5) == 5


def test_balance():
    """The balance is unchanged.

    Checks the answer on: R2
    Guards existing behaviour.
    """
    import bank

    assert bank.balance() == 0
'''
# The same tests behind an import, at the top of the file, of a module the ticket is still to create.
CANNOT_BE_COLLECTED = "import ledger_the_ticket_creates\n\n\n" + GOOD


def listed(source: str) -> str:
    return json.dumps({"files": [{"path": "tests/test_bank.py", "source": source}]})


class RunCauseTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.base = self.root / "base"
        self.base.mkdir()
        (self.base / "bank.py").write_text(BASE)

    def calls(self, writing: list[str], prompts: list[str]) -> ModelCalls:
        replies = iter(writing)

        def writer(prompt: str) -> str:
            prompts.append(prompt)
            return next(replies)

        return ModelCalls(
            prepare=lambda prompt: json.dumps({"outside_documents": [], "alternatives": [], "files": ["bank.py"]}),
            requirements=lambda prompt: json.dumps({"requirements": [
                {"sentence": R1, "kind": "Requirement"}, {"sentence": R2, "kind": "Requirement"}]}),
            reading=lambda prompt: json.dumps({"decisions": []}),
            grouping=lambda prompt: json.dumps({"groups": []}),
            writing=listed_files_call(writer),
        )

    def test_a_runner_says_whose_doing_it_is_that_a_run_could_not_run(self):
        runner = LocalRunner()
        ran = runner.run(self.base, {"tests/test_bank.py": GOOD}, 120.0)
        self.assertEqual((ran.state, ran.cause), (RunState.Completed, RunCause.Ran))
        not_collected = runner.run(self.base, {"tests/test_bank.py": CANNOT_BE_COLLECTED}, 120.0)
        self.assertEqual((not_collected.state, not_collected.cause), (RunState.CouldNotRun, RunCause.TestsNotCollected))
        no_test = runner.run(self.base, {"tests/test_bank.py": "VALUE = 1\n"}, 120.0)
        self.assertEqual((no_test.state, no_test.cause), (RunState.CouldNotRun, RunCause.TestsNotCollected))
        outside = runner.run(self.base, {"../test_bank.py": GOOD}, 120.0)
        self.assertEqual((outside.state, outside.cause), (RunState.CouldNotRun, RunCause.TestFilePathRefused))
        missing = runner.run(self.root / "no-such-folder", {"tests/test_bank.py": GOOD}, 120.0)
        self.assertEqual((missing.state, missing.cause), (RunState.CouldNotRun, RunCause.WorkspaceUnusable))
        os.mkfifo(self.base / "events.fifo")
        not_copied = runner.run(self.base, {"tests/test_bank.py": GOOD}, 120.0)
        self.assertEqual((not_copied.state, not_copied.cause), (RunState.CouldNotRun, RunCause.WorkspaceUnusable))

    def test_a_suite_pytest_cannot_collect_is_written_once_more_and_the_writer_is_told_why(self):
        prompts: list[str] = []
        result = write_suite(
            f"Transfers are missing.\n{R1}\n{R2}", "made/up", self.base,
            self.calls([listed(CANNOT_BE_COLLECTED), listed(GOOD)], prompts),
            lambda questions: [Answer(Said.Nothing, "", "", ()) for _ in questions], LocalRunner(), timeout_s=120.0)

        self.assertEqual(result.ending, SuiteEnding.SealableAfterRewrite)
        self.assertEqual([attempt.state for attempt in result.attempts],
                         [AttemptState.TestsCouldNotBeRun, AttemptState.HeldAtTheSeal])
        self.assertEqual(len(prompts), 2)
        self.assertIn("ledger_the_ticket_creates", prompts[1])

    def test_a_suite_pytest_cannot_collect_twice_is_refused_and_never_counted_as_checks_not_made(self):
        prompts: list[str] = []
        result = write_suite(
            f"Transfers are missing.\n{R1}\n{R2}", "made/up", self.base,
            self.calls([listed(CANNOT_BE_COLLECTED)] * 2, prompts),
            lambda questions: [Answer(Said.Nothing, "", "", ()) for _ in questions], LocalRunner(), timeout_s=120.0)

        self.assertEqual(result.ending, SuiteEnding.Refused)
        self.assertEqual([attempt.state for attempt in result.attempts], [AttemptState.TestsCouldNotBeRun] * 2)
        self.assertEqual(len(prompts), 2)


if __name__ == "__main__":
    unittest.main()
