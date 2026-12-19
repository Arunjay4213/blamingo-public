"""The check at the seal that a test of new behaviour asserts an outcome, not only that something is absent (issue #523).

On conan 20208 of the fixes rerun the one test of new behaviour caught every exception and asserted only that the old
YAML error was not in the output, so the merged change, a change that did the opposite and a change that crashed all
passed it. Made-up tickets and suites, but for the copy of that test; nothing here is a result.
"""

import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.pipeline import ModelCalls, SuiteEnding, write_suite
from blamingo_auditor.questions import Decision
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.standin import Answer, Said
from blamingo_auditor.suitechecks import (
    CheckState, SuiteFault, SuiteFaultKind, check_absences, check_seal, states_an_absence,
)
from blamingo_auditor.testwriter import listed_files_call


def a_test(name: str, sentence: str, answer: str, body: str, guard: bool = False) -> str:
    marked = "\n    Guards existing behaviour." if guard else ""
    return f'\n\ndef {name}():\n    """{sentence}\n\n    Checks the answer on: {answer}{marked}\n    """\n{body}\n'


def faults_of(source: str, answers: list[Decision]) -> tuple[SuiteFault, ...]:
    result = check_absences({"tests/test_it.py": source}, answers)
    if result.state is CheckState.CouldNotBeChecked:
        raise AssertionError(result.reason)
    return result.faults


def only_absences(test: str) -> SuiteFault:
    return SuiteFault(SuiteFaultKind.AssertsOnlyAbsences, f"tests/test_it.py::{test}", "")


# The test the writer sealed on conan 20208, and the answer it names, as the fixes rerun recorded them.
CONAN_Q1 = Decision(
    "Q1",
    "`conan lock upgrade-config --update-config-requires 'whatever/*' conanfile.py` fails on parsing the conanfile.py "
    "The people of the change settled this otherwise. In their words: \"Changelog: Fix: Make `conan lock "
    "upgrade-config`'s `path` argument point to a `conanconfig.yml` file, not a `conanfile.py`.\"",
)
CONAN_TEST = (
    "import os\n\n\n"
    "def test_ticket_command_does_not_parse_conanfile_py_as_config(workspace, capsys):\n"
    '    """Running upgrade-config with conanfile.py as path no longer fails parsing that recipe as a config file.\n\n'
    "    Checks the answer on: Q1\n"
    '    """\n'
    "    api, _ = workspace\n"
    "    cwd = os.getcwd()\n"
    '    _write(os.path.join(cwd, "conanconfig.yml"), "packages:\\n  - whatever/1.2.3\\n")\n'
    '    _run(api, "lock", "create")\n'
    '    error = ""\n'
    "    try:\n"
    '        _run(api, "lock", "upgrade-config", "--update-config-requires", "whatever/*", "conanfile.py")\n'
    "    except Exception as e:\n"
    "        error = str(e)\n"
    "    captured = capsys.readouterr()\n"
    "    text = error + captured.err + captured.out\n"
    '    assert "mapping values are not allowed here" not in text\n'
    '    conanfile_path = os.path.join(cwd, "conanfile.py")\n'
    '    assert "Error while loading config file {}".format(conanfile_path) not in text\n'
    "\n\n"
    "def _run(api, *args):\n"
    "    Cli(api).run(list(args))\n"
)


class ConanTwentyTwoOhEightTest(unittest.TestCase):
    def test_the_sealed_test_of_conan_20208_asserts_only_absences(self):
        self.assertEqual(
            faults_of(CONAN_TEST, [CONAN_Q1]),
            (only_absences("test_ticket_command_does_not_parse_conanfile_py_as_config"),),
        )

    def test_its_answer_is_not_an_absence_though_it_holds_not_and_names_a_failure(self):
        self.assertFalse(states_an_absence(CONAN_Q1.choice))


class WhatCountsAsAnAbsenceTest(unittest.TestCase):
    R1 = Decision("R1", "Add transfer(amount) to bank.py, which returns the amount moved.")

    def faults(self, body: str) -> tuple[SuiteFault, ...]:
        return faults_of("import pytest\nimport bank\n" + a_test("test_new", "A transfer works.", "R1", body), [self.R1])

    def test_a_test_that_only_calls_the_code_asserts_that_the_call_does_not_fail(self):
        self.assertEqual(self.faults("    bank.transfer(5)"), (only_absences("test_new"),))

    def test_a_test_that_catches_every_exception_and_asserts_nothing_else_is_refused(self):
        body = "    try:\n        bank.transfer(5)\n    except Exception:\n        pass"
        self.assertEqual(self.faults(body), (only_absences("test_new"),))

    def test_a_failure_raised_in_a_handler_asserts_that_an_exception_is_not_raised(self):
        for fail in ("pytest.fail('it raised')", "raise AssertionError('it raised')"):
            body = f"    try:\n        bank.transfer(5)\n    except ValueError:\n        {fail}"
            with self.subTest(fail=fail):
                self.assertEqual(self.faults(body), (only_absences("test_new"),))

    def test_negations_and_methods_that_forbid_are_absences(self):
        for body in (
            "    assert not bank.transfer(5)",
            "    assert 'error' not in bank.log()",
            "    assert not any(line.startswith('E') for line in bank.log())",
            "    assert all(word not in bank.log() for word in ('a', 'b'))",
            "    assert 'a' not in bank.log() and not bank.failed()",
            "    import unittest\n    unittest.TestCase().assertNotIn('error', bank.log())",
            "    import unittest\n    unittest.TestCase().assertFalse(bank.failed())",
            "    from unittest import mock\n    m = mock.Mock()\n    bank.transfer(5, m)\n    m.assert_not_called()",
        ):
            with self.subTest(body=body):
                self.assertEqual(self.faults(body), (only_absences("test_new"),))

    def test_an_assertion_of_an_outcome_beside_the_absences_holds(self):
        for body in (
            "    assert bank.transfer(5) == 5\n    assert 'error' not in bank.log()",
            "    with pytest.raises(ValueError):\n        bank.transfer(-1)",
            "    assert pytest.raises(ValueError, bank.transfer, -1)",
            "    assert 'moved 5' in bank.log()",
            "    assert bank.transfer(5) is not None",
            "    assert bank.transfer(5) != 0",
            "    import unittest\n    unittest.TestCase().assertEqual(bank.transfer(5), 5)",
            "    import numpy\n    numpy.testing.assert_array_equal(bank.transfer([5]), [5])",
            "    try:\n        bank.transfer(-1)\n    except ValueError:\n        pass\n    else:\n        pytest.fail('no error')",
            "    if bank.transfer(5) != 5:\n        raise AssertionError('wrong amount')",
            "    assert bank.transfer(5) == 5 or 'error' not in bank.log()",
            "    client = bank.Client()\n    client.run('transfer -1', assert_error=True)\n    assert 'Missing' not in client.out",
        ):
            with self.subTest(body=body):
                self.assertEqual(self.faults(body), ())

    def test_a_keyword_that_asserts_nothing_is_no_outcome(self):
        body = "    client = bank.Client()\n    client.run('transfer 5', assert_error=False)\n    assert 'E' not in client.out"
        self.assertEqual(self.faults(body), (only_absences("test_new"),))

    def test_assertions_in_a_helper_of_the_file_are_followed(self):
        helper = "\n\ndef _moved(amount):\n    assert bank.transfer(amount) == amount\n"
        source = "import bank\n" + a_test("test_new", "A transfer works.", "R1", "    _moved(5)") + helper
        self.assertEqual(faults_of(source, [self.R1]), ())

        forbids = "\n\ndef _quiet():\n    assert 'error' not in bank.log()\n"
        source = "import bank\n" + a_test("test_new", "A transfer works.", "R1", "    bank.transfer(5)\n    _quiet()") + forbids
        self.assertEqual(faults_of(source, [self.R1]), (only_absences("test_new"),))

    def test_assertions_in_a_method_of_the_tests_class_are_followed(self):
        source = (
            "import bank\n\n\nclass TestTransfer:\n"
            "    def check(self, amount):\n        assert bank.transfer(amount) == amount\n\n"
            "    def test_new(self):\n"
            '        """A transfer works.\n\n        Checks the answer on: R1\n        """\n'
            "        self.check(5)\n"
        )
        self.assertEqual(faults_of(source, [self.R1]), ())

    def test_a_helper_of_the_file_named_assert_is_read_not_taken_by_its_name(self):
        source = (
            "import bank\n\n\nclass TestTransfer:\n"
            "    def assert_quiet(self):\n        assert 'error' not in bank.log()\n\n"
            "    def test_new(self):\n"
            '        """A transfer works.\n\n        Checks the answer on: R1\n        """\n'
            "        bank.transfer(5)\n        self.assert_quiet()\n"
        )
        self.assertEqual(faults_of(source, [self.R1]), (only_absences("TestTransfer::test_new"),))

    def test_a_helper_that_calls_itself_is_read_once(self):
        helper = "\n\ndef _loop(n):\n    if n:\n        _loop(n - 1)\n"
        source = "import bank\n" + a_test("test_new", "A transfer works.", "R1", "    _loop(3)") + helper
        self.assertEqual(faults_of(source, [self.R1]), (only_absences("test_new"),))

    def test_a_guard_may_assert_only_absences(self):
        source = "import bank\n" + a_test("test_quiet", "Nothing is logged.", "R1", "    assert not bank.log()", guard=True)
        self.assertEqual(faults_of(source, [self.R1]), ())


class SentenceThatIsAnAbsenceTest(unittest.TestCase):
    def test_a_test_of_a_sentence_that_says_something_must_not_happen_may_assert_only_that(self):
        answers = [Decision("R1", "Credentials in a requirement URL must not be shown in the output.")]
        source = "import redact\n" + a_test(
            "test_hides_the_secret", "The password is not shown.", "R1",
            '    assert "secret" not in redact.shown("https://user:secret@example.invalid")',
        )
        self.assertEqual(faults_of(source, answers), ())

    def test_the_answer_is_found_by_its_name_as_the_claim_writes_it(self):
        answers = [Decision("Q1", "Retries The people of the change settled it. In their words: \"We never retry.\"")]
        source = "import client\n" + a_test("test_no_retry", "A failed call is not retried.", " q1 ", "    assert not client.retried()")
        self.assertEqual(faults_of(source, answers), ())

    def test_a_test_that_names_no_known_answer_has_no_sentence_to_excuse_it(self):
        answers = [Decision("R1", "Nothing must be logged.")]
        source = "import bank\n" + a_test("test_new", "Nothing is logged.", "R7", "    assert not bank.log()")
        self.assertEqual(faults_of(source, answers), (only_absences("test_new"),))

    def test_what_states_an_absence(self):
        for sentence in (
            "The command must not print the password.",
            "It should not write a lock file.",
            "The cache is never read twice.",
            "The tool no longer warns about it.",
            "A missing file doesn't stop the run.",
            "The value cannot be negative.",
            "It does not raise.",
            "Warnings are not shown when quiet is set.",
            "It stops printing the banner.",
            "The run prints no warning.",
            "Nothing is written to the cache.",
            "The people of the change settled it: drop None values, not set on span",
            "The deprecated flag is removed from the help.",
            "Values given as None are left out.",
        ):
            with self.subTest(sentence=sentence):
                self.assertTrue(states_an_absence(sentence))

    def test_what_does_not_state_an_absence(self):
        for sentence in (
            "Make the `path` argument point to a `conanconfig.yml` file, not a `conanfile.py`.",
            "`conan install` fails with a TypeError when the profile is empty.",
            "Add the option `--no-cache`, which reads every file again.",
            "Use `not_found` as the status of a missing key.",
            "Retries The people of the change settled it as none of the choices on offer. In their words: \"Raise.\"",
            "Calling it with an empty list crashes with an IndexError.",
            "It reads the `conanconfig.yml` next to it, not the recipe.",
            "It prints the totals, and not only the count.",
        ):
            with self.subTest(sentence=sentence):
                self.assertFalse(states_an_absence(sentence))


class AtTheSealTest(unittest.TestCase):
    def test_check_seal_holds_the_check_and_refuses_the_suite_by_it(self):
        source = (
            "import bank\n"
            + a_test("test_new", "A transfer no longer fails.", "R1",
                     "    try:\n        bank.transfer(5)\n    except Exception as e:\n        error = str(e)\n"
                     "    else:\n        error = ''\n    assert 'unsupported' not in error")
            + a_test("test_balance", "The balance is unchanged.", "R1", "    assert bank.balance() == 0", guard=True)
        )
        answers = [Decision("R1", "Add transfer(amount) to bank.py, which returns the amount moved.")]
        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch)
            (base / "bank.py").write_text(
                "def balance():\n    return 0\n\n\ndef transfer(amount):\n    raise ValueError('unsupported')\n"
            )
            report = check_seal(
                {"tests/test_bank.py": source}, "Transfers fail.\n" + answers[0].choice, answers, [], base,
                LocalRunner(), 120.0, runs=2,
            )

        self.assertEqual(report.checks()["absences"].faults, (
            SuiteFault(SuiteFaultKind.AssertsOnlyAbsences, "tests/test_bank.py::test_new", ""),
        ))
        self.assertEqual(
            {name: result.state for name, result in report.checks().items() if result.state is not CheckState.Held},
            {"absences": CheckState.Faults},
        )


TICKET = "Transfers fail with 'unsupported'.\nAdd transfer(amount) to bank.py, which returns the amount moved.\n"
R1 = "Add transfer(amount) to bank.py, which returns the amount moved."
GUARD = a_test("test_balance", "The balance is unchanged.", "R1", "    import bank\n    assert bank.balance() == 0", guard=True)
ONLY_ABSENT = "import pytest\n" + a_test(
    "test_transfer_works", "A transfer no longer fails.", "R1",
    "    import bank\n    error = ''\n    try:\n        bank.transfer(5)\n    except Exception as e:\n"
    "        error = str(e)\n    assert 'unsupported' not in error",
) + GUARD
AN_OUTCOME = "import pytest\n" + a_test(
    "test_transfer_returns_the_amount", "A transfer returns the amount moved.", "R1",
    "    import bank\n    assert bank.transfer(5) == 5",
) + GUARD


class WriterIsToldTest(unittest.TestCase):
    def test_a_suite_refused_for_only_absences_is_written_again_and_the_writer_is_told_why(self):
        replies = {
            "prepare": [{"outside_documents": [], "alternatives": [], "files": ["bank.py"]}],
            "requirements": [{"requirements": [{"sentence": R1, "kind": "Requirement"}]}],
            "reading": [{"decisions": []}] * 3,
            "grouping": [{"groups": []}],
            "writing": [
                {"files": [{"path": "tests/test_bank.py", "source": ONLY_ABSENT}]},
                {"files": [{"path": "tests/test_bank.py", "source": AN_OUTCOME}]},
            ],
        }
        prompts: dict[str, list[str]] = {kind: [] for kind in replies}

        def call(kind: str):
            def ask(prompt: str) -> str:
                prompts[kind].append(prompt)
                return json.dumps(replies[kind].pop(0))

            return ask

        calls = ModelCalls(prepare=call("prepare"), requirements=call("requirements"), reading=call("reading"),
                           grouping=call("grouping"), writing=listed_files_call(call("writing")))

        def nobody_settles(questions) -> list[Answer]:
            return [Answer(Said.Nothing, "", "", ()) for _ in questions]

        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch)
            (base / "bank.py").write_text(
                "def balance():\n    return 0\n\n\ndef transfer(amount):\n    raise ValueError('unsupported')\n"
            )
            result = write_suite(TICKET, "made/up", base, calls, nobody_settles, LocalRunner(), timeout_s=120.0)

        self.assertEqual(result.ending, SuiteEnding.SealableAfterRewrite)
        self.assertEqual(result.attempts[0].outcome.report.checks()["absences"].faults, (
            SuiteFault(SuiteFaultKind.AssertsOnlyAbsences, "tests/test_bank.py::test_transfer_works", ""),
        ))
        self.assertIn("AssertsOnlyAbsences on tests/test_bank.py::test_transfer_works", prompts["writing"][1])
        self.assertIn("whose only assertions are that a text is absent", prompts["writing"][0])


if __name__ == "__main__":
    unittest.main()
