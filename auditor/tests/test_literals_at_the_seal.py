"""The check at the seal that a suite's texts come from the ticket or the answers, never from a reading's assumption or a
reader's wording (decision 210, issues #417 and #418). Made-up tickets and suites; nothing here is a result.
"""

import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.pipeline import ModelCalls, SuiteEnding, write_suite
from blamingo_auditor.questions import Decision, Question
from blamingo_auditor.runner import LocalRunner
from blamingo_auditor.standin import Answer, Said
from blamingo_auditor.suitechecks import CheckState, SuiteFault, SuiteFaultKind, check_literals
from blamingo_auditor.testwriter import listed_files_call


def a_test(name: str, sentence: str, answer: str, body: str, guard: bool = False) -> str:
    marked = "\n    Guards existing behaviour." if guard else ""
    return f'\n\ndef {name}():\n    """{sentence}\n\n    Checks the answer on: {answer}{marked}\n    """\n{body}\n'


def an_assumption(topic: str, choice: str) -> Question:
    return Question(topic=topic, choices=(choice,), readers_by_choice={choice: ("reader-1",)}, silent_readers=())


POSARGS_RULE = 'With `{ replace = "posargs", extend = true }` each argument is passed apart.'
POSARGS_SUITE = (
    "import runner\n"
    + a_test("test_string_form_spreads", "The string form passes each argument apart.", "R1",
             '    assert runner.commands(\'[["pytest", "{posargs}"]]\', ["a", "b"]) == ["pytest", "a", "b"]')
    + a_test("test_no_arguments", "A command with no arguments is kept.", "R1",
             "    assert runner.commands('[[\"pytest\"]]', []) == [\"pytest\"]", guard=True)
)
POSARGS_ASSUMPTION = an_assumption(
    'command list element that is exactly the string "{posargs}"', "spread the arguments apart",
)


class CheckLiteralsTest(unittest.TestCase):
    def test_a_test_that_uses_a_literal_of_an_assumption_the_ticket_does_not_hold_is_a_fault(self):
        ticket = f"Commands take positional arguments.\n{POSARGS_RULE}\n"

        result = check_literals(
            {"tests/test_cmd.py": POSARGS_SUITE}, ticket, [Decision("R1", POSARGS_RULE)], [POSARGS_ASSUMPTION],
        )

        self.assertEqual(result.state, CheckState.Faults)
        self.assertEqual(result.faults, (
            SuiteFault(SuiteFaultKind.TestsAnAssumption, "tests/test_cmd.py::test_string_form_spreads", "{posargs}"),
        ))

    def test_the_same_literal_is_no_fault_when_the_ticket_holds_it(self):
        ticket = f"Commands take positional arguments.\n{POSARGS_RULE}\nThe string `\"{{posargs}}\"` works the same.\n"

        result = check_literals(
            {"tests/test_cmd.py": POSARGS_SUITE}, ticket, [Decision("R1", POSARGS_RULE)], [POSARGS_ASSUMPTION],
        )

        self.assertEqual((result.state, result.faults), (CheckState.Held, ()))

    def test_a_test_of_new_behaviour_that_expects_a_text_neither_the_ticket_nor_the_answers_hold_is_a_fault(self):
        ticket = "Credentials in a requirement URL must not be shown in the output.\n"
        answers = [
            Decision("R1", "Credentials in a requirement URL must not be shown in the output."),
            Decision("Q1", 'masking The people of the change settled it. In their words: "Errors now replace URL '
                           'userinfo with asterisks."'),
        ]
        suite = (
            "import re\nimport redact\n\n"
            'URL = "https://user:secret@example.invalid/pkg.whl"\n'
            'MASKED = "https://****@example.invalid/pkg.whl"\n'
            'TAIL = " was shown   with its userinfo masked"\n'
            + a_test("test_hides_the_secret", "The password is not shown.", "R1",
                     '    assert "secret" not in redact.shown(URL)')
            + a_test("test_q1_a_constant", "The URL is shown as https://****@example.invalid/pkg.whl here.", "Q1",
                     "    assert MASKED in redact.shown(URL)")
            + a_test("test_q1_b_named_in_an_f_string", "The masked URL is reported.", "Q1",
                     '    assert f"{URL}{TAIL}" in redact.report(URL)')
            + a_test("test_q1_c_split_in_two", "The userinfo is masked.", "Q1",
                     '    assert "https://" + "****@example.invalid" in redact.shown(URL)')
            + a_test("test_q1_d_a_pattern", "The userinfo is masked.", "Q1",
                     '    assert re.search(r"\\*{4}@example", redact.shown(URL))')
            + a_test("test_q1_e_a_local_name", "The userinfo is masked.", "Q1",
                     '    expected = "user info masked"\n    assert redact.shown(URL) == expected')
            + a_test("test_a_plain_url_is_kept", "A URL with no userinfo is shown as it is.", "R1",
                     '    assert redact.shown("https://example.invalid/a.whl") == "https://example.invalid/a.whl"',
                     guard=True)
        )

        result = check_literals({"tests/test_redact.py": suite}, ticket, answers, [])

        self.assertEqual(result.state, CheckState.Faults)
        self.assertEqual(result.faults, tuple(
            SuiteFault(SuiteFaultKind.AssertsAnUnsaidLiteral, f"tests/test_redact.py::{test}", text)
            for test, text in (
                ("test_q1_a_constant", "https://****@example.invalid/pkg.whl"),
                ("test_q1_b_named_in_an_f_string", "was shown with its userinfo masked"),
                ("test_q1_c_split_in_two", "****@example.invalid"),
                ("test_q1_d_a_pattern", "\\*{4}@example"),
                ("test_q1_e_a_local_name", "user info masked"),
            )
        ))

    def test_inputs_the_answers_words_forbidden_texts_a_guards_texts_and_an_assumptions_choice_are_no_fault(self):
        ticket = "Every greeting is printed back as given.\nAn empty greeting is refused with ValueError.\n"
        answers = [
            Decision("R1", "Every greeting is printed back as given."),
            Decision("R2", "An empty greeting is refused with ValueError."),
            Decision("Q1", 'case The people of the change settled it. In their words: "Keep the case as typed."'),
        ]
        assumed = an_assumption('a greeting given as "   spaced out   "', 'the mode named "verbatim" keeps it')
        suite = (
            "import pytest\nimport greet\n\n"
            'GREETING = "Hello there"\n'
            'VERSION = "an existing version text"\n'
            + a_test("test_printed_back", "A greeting is printed back as given.", "R1",
                     "    assert greet.echo(GREETING) == GREETING\n"
                     '    assert greet.echo("good morning") == "good morning"\n'
                     '    assert greet.echo(f"{GREETING}, friend") == f"{GREETING}, friend"')
            + a_test("test_case_is_kept", "The case of a greeting is kept.", "Q1",
                     '    greet.configure(mode="verbatim")\n'
                     '    assert greet.mode() == "as typed"\n'
                     '    assert greet.echo("ABCD") != "abcd and more text"')
            + a_test("test_empty_is_refused", "An empty greeting raises ValueError.", "R2",
                     '    with pytest.raises(ValueError, match="empty greeting"):\n        greet.echo("")')
            + a_test("test_banner_shows_the_version", "The banner shows the version.", "R1",
                     "    assert greet.banner() == VERSION")
            + a_test("test_version_is_kept", "The version is as it was.", "Q1",
                     "    assert greet.version() == VERSION\n"
                     '    assert greet.echo("   spaced out   ") == "   spaced out   "', guard=True)
        )

        result = check_literals({"tests/test_greet.py": suite}, ticket, answers, [assumed])

        self.assertEqual((result.state, result.faults), (CheckState.Held, ()))


TICKET = "Transfers are missing.\nAdd transfer(amount) to bank.py, which returns the amount moved.\n"
R1 = "Add transfer(amount) to bank.py, which returns the amount moved."
ASSUMED = {"decisions": [{"topic": "An amount given as the text `12.50`", "choice": "Parse it as a number"}]}
TESTS_THE_ASSUMPTION = (
    "import pytest\n"
    + a_test("test_returns_amount", "A transfer returns the amount moved.", "R1",
             "    import bank\n    assert bank.transfer(5) == 5")
    + a_test("test_text_amount", "A transfer of an amount given as text returns it as a number.", "R1",
             '    import bank\n    assert bank.transfer("12.50") == 12.5')
    + a_test("test_balance", "The balance is unchanged.", "R1", "    import bank\n    assert bank.balance() == 0",
             guard=True)
)


class AssumptionAtTheSealTest(unittest.TestCase):
    def test_a_suite_that_tests_what_the_readings_assumed_is_refused_at_the_seal_and_the_assumption_never_reaches_the_writer(self):
        replies = {
            "prepare": [{"outside_documents": [], "alternatives": [], "files": ["bank.py"]}],
            "requirements": [{"requirements": [{"sentence": R1, "kind": "Requirement"}]}],
            "reading": [ASSUMED] * 3,
            "grouping": [{"groups": [{"positions": [{"decisions": ["d1", "d2", "d3"]}]}]}],
            "writing": [{"files": [{"path": "tests/test_bank.py", "source": TESTS_THE_ASSUMPTION}]}] * 2,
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
            (base / "bank.py").write_text("def balance():\n    return 0\n")
            result = write_suite(TICKET, "made/up", base, calls, nobody_settles, LocalRunner(), timeout_s=120.0)

        self.assertEqual([question.topic for question in result.assumptions], ["An amount given as the text `12.50`"])
        self.assertNotIn("12.50", prompts["writing"][0])
        self.assertEqual(result.ending, SuiteEnding.Refused)
        self.assertIn(
            SuiteFault(SuiteFaultKind.TestsAnAssumption, "tests/test_bank.py::test_text_amount", "12.50"),
            result.attempts[0].outcome.report.checks()["literals"].faults,
        )
        self.assertIn("TestsAnAssumption", prompts["writing"][1])


if __name__ == "__main__":
    unittest.main()
