"""A sealed test that fails on the code before the change only because a New name of the agreed shape is not there yet
shows no missing behaviour (issue #506, zarr-python 4385 of the second replay): the seal does not count it as a test
that fails there, and a suite whose last rewrite still shows nothing missing ends AlreadyHoldsOnTheBase.
pytest runs for real on a made-up repo in a temporary folder, with prepared replies in place of the model; nothing here
is a result."""

import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import jobs
from blamingo_auditor.pipeline import AttemptState, SuiteEnding, write_suite
from blamingo_auditor.questions import Decision
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.shape import ShapeChange, ShapeEntry, ShapeKind
from blamingo_auditor.suitechecks import CheckState, SuiteFault, SuiteFaultKind, check_seal
from tests.test_pipeline import PREPARED, Prepared, listed, nobody_settles

BASE = "def balance():\n    return 0\n"
TICKET = "A new account's balance is 0."
TICKET_NAMING_THE_HELPER = "A new account's balance is 0.\nAdd interest_due(balance), which gives the interest due."
HELPER = ShapeEntry("bank.interest_due", ShapeKind.Function, "(balance: int) -> int", ShapeChange.New)
CHANGED = ShapeEntry("bank.balance", ShapeKind.Function, "(opening: int = 0) -> int", ShapeChange.Changed)


def a_test(name: str, sentence: str, body: str, guard: bool = False) -> str:
    marked = "\n    Guards existing behaviour." if guard else ""
    return f'\n\ndef {name}():\n    """{sentence}\n\n    Checks the answer on: R1{marked}\n    """\n    import bank\n\n{body}\n'


GUARD = a_test("test_new_balance", "A new account's balance is 0.", "    assert bank.balance() == 0", guard=True)
IMPORTS_THE_HELPER = a_test(
    "test_helper_imported", "No interest is due on a new account.",
    "    from bank import interest_due\n    assert interest_due(bank.balance()) == 0",
)
CALLS_THE_HELPER = a_test(
    "test_helper_called", "No interest is due on a zero balance.", "    assert bank.interest_due(0) == 0",
)
FAILS_FOR_BEHAVIOUR = a_test(
    "test_opening_balance", "An account opened with 5 has a balance of 5.", "    assert bank.balance(opening=5) == 5",
)
PASSES_ALREADY = a_test("test_zero_again", "A new account's balance is still 0.", "    assert bank.balance() == 0")
ONLY_AT_THE_HELPER = GUARD + IMPORTS_THE_HELPER + CALLS_THE_HELPER
ONLY_GUARDS = GUARD
WITH_A_BEHAVIOUR_FAILURE = GUARD + IMPORTS_THE_HELPER + FAILS_FOR_BEHAVIOUR
WITH_A_TEST_THAT_PASSES = GUARD + IMPORTS_THE_HELPER + PASSES_ALREADY
TEST_FILE = "tests/test_bank.py"


class MadeUpRepo(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name) / "base"
        self.base.mkdir()
        (self.base / "bank.py").write_text(BASE)


class AtTheSeal(MadeUpRepo):
    def checks_something(self, suite: str, ticket: str = TICKET, shape=(HELPER,)):
        report = check_seal({TEST_FILE: suite}, ticket, [Decision("R1", TICKET)], [], self.base, LocalRunner(), 120.0,
                            runs=2, agreed_shape=shape)
        return report.suite.checks_something

    def test_tests_of_new_behaviour_that_fail_only_at_a_missing_agreed_name_show_nothing_missing(self):
        result = self.checks_something(ONLY_AT_THE_HELPER)

        self.assertEqual(result.state, CheckState.Faults)
        self.assertEqual(result.faults, (SuiteFault(SuiteFaultKind.FailsOnlyAtNewNames, "", "bank.interest_due"),))

    def test_one_test_that_fails_for_behaviour_is_enough_beside_tests_that_fail_at_the_name(self):
        result = self.checks_something(WITH_A_BEHAVIOUR_FAILURE)

        self.assertEqual((result.state, result.faults), (CheckState.Held, ()))

    def test_a_name_the_ticket_itself_asks_for_is_the_ticket_s_behaviour(self):
        result = self.checks_something(ONLY_AT_THE_HELPER, ticket=TICKET_NAMING_THE_HELPER)

        self.assertEqual((result.state, result.faults), (CheckState.Held, ()))

    def test_a_missing_name_that_is_not_a_new_name_of_the_agreed_shape_is_a_failure_of_behaviour(self):
        without_a_shape = self.checks_something(ONLY_AT_THE_HELPER, shape=())
        only_a_changed_name = self.checks_something(ONLY_AT_THE_HELPER, shape=(CHANGED,))

        self.assertEqual((without_a_shape.state, without_a_shape.faults), (CheckState.Held, ()))
        self.assertEqual((only_a_changed_name.state, only_a_changed_name.faults), (CheckState.Held, ()))


class TheEnding(MadeUpRepo):
    def write(self, first: str, rewrite: str):
        prepared = Prepared(
            prepare=[PREPARED], requirements=[{"requirements": [{"sentence": TICKET, "kind": "Requirement"}]}],
            reading=[{"decisions": []}] * 3, grouping=[{"groups": []}], writing=[listed(first), listed(rewrite)],
        )
        result = write_suite(TICKET, "made/up", self.base, prepared.calls(), nobody_settles, LocalRunner(),
                             timeout_s=120.0, agreed_shape_of=lambda read: (HELPER,))
        return result, prepared

    def test_a_rewrite_whose_tests_still_fail_only_at_the_agreed_name_ends_already_holding(self):
        result, prepared = self.write(ONLY_AT_THE_HELPER, ONLY_AT_THE_HELPER)

        self.assertEqual(result.ending, SuiteEnding.AlreadyHoldsOnTheBase)
        self.assertEqual([attempt.state for attempt in result.attempts],
                         [AttemptState.RefusedAtTheSeal, AttemptState.RefusedAtTheSeal])
        self.assertIn("FailsOnlyAtNewNames", prepared.prompts["writing"][1])
        self.assertIn("only because", prepared.prompts["writing"][0])

    def test_a_rewrite_of_guards_only_that_pass_ends_already_holding(self):
        result, _ = self.write(ONLY_AT_THE_HELPER, ONLY_GUARDS)

        self.assertEqual(result.ending, SuiteEnding.AlreadyHoldsOnTheBase)
        self.assertEqual([fault.kind for fault in result.attempts[1].outcome.report.sentences.faults],
                         [SuiteFaultKind.OnlyGuards])

    def test_a_rewrite_with_a_test_of_new_behaviour_that_passes_already_is_refused(self):
        result, _ = self.write(ONLY_AT_THE_HELPER, WITH_A_TEST_THAT_PASSES)

        self.assertEqual(result.ending, SuiteEnding.Refused)

    def test_a_rewrite_with_a_test_that_fails_for_behaviour_is_sealable(self):
        result, _ = self.write(ONLY_AT_THE_HELPER, WITH_A_BEHAVIOUR_FAILURE)

        self.assertEqual(result.ending, SuiteEnding.SealableAfterRewrite)

    def test_the_seal_job_ends_in_the_same_named_state_and_seals_nothing(self):
        self.assertIs(jobs.SealJobState(SuiteEnding.AlreadyHoldsOnTheBase.value), jobs.SealJobState.AlreadyHoldsOnTheBase)


if __name__ == "__main__":
    unittest.main()
