"""The rules of a suite written from requirements (decision 210): what the writer is given and told, and what the checks
at the seal refuse without a run, on made-up tests. Nothing here is a result."""

import json
import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import suitechecks
from blamingo_auditor.suitechecks import (
    REFUSAL_OUTPUT_CHARS, CheckResult, CheckState, SealReport, SuiteChecksState, SuiteFault, SuiteFaultKind, SuiteReport,
    check_names, check_sentences, refusal_text,
)
from blamingo_auditor.testwriter import (
    REQUIREMENT_RULES, Basis, SettledQuestion, TestsRefused, WriterAnswer, requirements_writing_prompt, tests_of,
    write_tests_for_requirements, writer_answers,
)
from blamingo_auditor.ticketread import Requirement, RequirementKind

TICKET = "Add transfer(amount) to bank.py, which returns the amount moved. A negative amount is refused with ValueError."
R1 = "Add transfer(amount) to bank.py, which returns the amount moved."
R2 = "A negative amount is refused with ValueError."
HELD = CheckResult(CheckState.Held, (), "")


def a_test(name: str, sentence: str, claim: str, body: str = "    assert True") -> str:
    return f'\n\ndef {name}():\n    """{sentence}\n\n    {claim}\n    """\n{body}\n'


def names(answer: str) -> str:
    return f"{suitechecks.CHECKS_THE_ANSWER_ON} {answer}"


def guards(answer: str) -> str:
    return f"{names(answer)}\n    {suitechecks.GUARDS_EXISTING_BEHAVIOUR}"


class WriterAnswersTest(unittest.TestCase):
    def test_requirements_are_r_answers_settled_questions_are_q_answers_and_an_example_is_neither(self):
        given = writer_answers(
            [
                Requirement(R1, RequirementKind.Requirement),
                Requirement("The message could be e.g. 'negative amount'.", RequirementKind.Example),
                Requirement(R2, RequirementKind.Requirement),
            ],
            [SettledQuestion("zero amount", "refused", "A zero amount should fail.")],
        )

        self.assertEqual([(answer.name, answer.basis) for answer in given],
                         [("R1", Basis.Stated), ("R2", Basis.Stated), ("Q1", Basis.Answered)])
        self.assertEqual((given[0].text, given[1].text), (R1, R2))
        for part in ("zero amount", "refused", "A zero amount should fail."):
            self.assertIn(part, given[2].text)
        self.assertEqual((given[0].decision.topic, given[0].decision.choice), ("R1", R1))

    def test_the_writer_is_told_the_rules_and_a_requirement_with_no_test_refuses_its_suite(self):
        answers = writer_answers([Requirement(R1, RequirementKind.Requirement), Requirement(R2, RequirementKind.Requirement)], [])
        prompt = requirements_writing_prompt(TICKET, answers, "The repo is made/up.")
        self.assertIn(REQUIREMENT_RULES, prompt)
        for part in (TICKET, R1, R2, "R1", "R2", "The repo is made/up."):
            self.assertIn(part, prompt)

        only_r1 = "import bank\n" + a_test(
            "test_returns_the_amount", "A transfer returns the amount moved.", names("R1"),
            "    assert bank.transfer(5) == 5",
        )
        prompts: list[str] = []

        def ask(asked: str) -> str:
            prompts.append(asked)
            return json.dumps({"files": {"tests/test_bank.py": only_r1}})

        with self.assertRaises(TestsRefused) as refused:
            write_tests_for_requirements(TICKET, answers, "The repo is made/up.", ask)
        self.assertIn(SuiteFault(SuiteFaultKind.AnswerNotNamed, "R2", ""), refused.exception.claim_faults)
        self.assertIn(REQUIREMENT_RULES, prompts[0])

    def test_each_test_has_the_basis_of_the_answer_it_names(self):
        answers = (WriterAnswer("R1", R1, Basis.Stated), WriterAnswer("Q1", "zero amount: refused", Basis.Answered))
        source = (
            a_test("test_new", "A transfer returns the amount.", names("R1"))
            + a_test("test_guard", "The balance is as it was.", guards("r1"))
            + a_test("test_zero", "A zero amount is refused.", names("Q1"))
            + a_test("test_ticket", "Something of the ticket.", suitechecks.CHECKS_THE_TICKET)
            + a_test("test_unknown", "Something else.", names("R9"))
        )

        found = tests_of({"tests/test_bank.py": source}, answers)

        self.assertEqual(
            [(test.test_id, test.answer, test.role, test.basis) for test in found],
            [
                ("tests/test_bank.py::test_new", "R1", suitechecks.Role.NewBehaviour, Basis.Stated),
                ("tests/test_bank.py::test_guard", "R1", suitechecks.Role.Guard, Basis.Stated),
                ("tests/test_bank.py::test_zero", "Q1", suitechecks.Role.NewBehaviour, Basis.Answered),
                ("tests/test_bank.py::test_ticket", "", suitechecks.Role.NewBehaviour, Basis.Unnamed),
                ("tests/test_bank.py::test_unknown", "", suitechecks.Role.NewBehaviour, Basis.Unnamed),
            ],
        )
        self.assertEqual(found[0].behaviour, "A transfer returns the amount.")


class SentencesTest(unittest.TestCase):
    def test_a_test_of_the_ticket_a_file_without_a_guard_and_a_suite_of_guards_only_are_each_a_named_fault(self):
        broken = {
            "tests/test_a.py": a_test("test_ticket", "A transfer works.", suitechecks.CHECKS_THE_TICKET)
            + a_test("test_guard", "The balance is as it was.", guards("R1")),
            "tests/test_b.py": a_test("test_new", "A transfer returns the amount.", names("R1")),
        }
        result = check_sentences(broken, [])
        self.assertEqual(result.state, CheckState.Faults)
        self.assertEqual(set(result.faults), {
            SuiteFault(SuiteFaultKind.NamesNoSentence, "tests/test_a.py::test_ticket", ""),
            SuiteFault(SuiteFaultKind.NoGuardInFile, "tests/test_b.py", ""),
        })

        only_guards = {"tests/test_a.py": a_test("test_one", "The balance is as it was.", guards("R1"))
                       + a_test("test_two", "The history is as it was.", guards("R2"))}
        self.assertEqual(check_sentences(only_guards, []).faults, (SuiteFault(SuiteFaultKind.OnlyGuards, "", "2"),))

        sound = {"tests/test_a.py": a_test("test_new", "A transfer returns the amount.", names("R1"))
                 + a_test("test_guard", "The balance is as it was.", guards("R1"))}
        self.assertEqual(check_sentences(sound, []), HELD)

    def test_a_literal_of_an_example_nobody_settled_is_a_fault_where_a_test_holds_it(self):
        example = "The message could be e.g. `negative amount` or 'bad'."
        source = (
            'MESSAGE = "the negative amount given"\n'
            + a_test("test_message", "A negative amount says why.", names("R2"),
                          '    assert "negative amount" in str(ValueError("negative amount"))')
            + a_test("test_short", "A short word.", names("R2"), '    assert "bad" != "good"')
            + a_test("test_guard", "The balance is as it was.", guards("R2"))
        )
        files = {"tests/test_bank.py": source}

        result = check_sentences(files, [example])
        self.assertEqual(set(result.faults), {
            SuiteFault(SuiteFaultKind.TestsAnUnsettledExample, "tests/test_bank.py::test_message", "negative amount"),
            SuiteFault(SuiteFaultKind.TestsAnUnsettledExample, "tests/test_bank.py", "negative amount"),
        })
        self.assertEqual(check_sentences(files, []), HELD)


class ImportRootsTest(unittest.TestCase):
    def test_a_package_kept_under_src_is_read_and_its_names_are_checked(self):
        files = {"tests/test_shop.py": "from shop import total\nfrom shop import missing\n"
                 + a_test("test_total", "The total adds the items.", names("R1"))}
        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch)
            (base / "src" / "shop").mkdir(parents=True)
            (base / "src" / "shop" / "__init__.py").write_text("def total(items):\n    return sum(items)\n")

            by_default = check_names(files, "Add a discount.", [], base)
            from_the_top_only = check_names(files, "Add a discount.", [], base, import_roots=(".",))

        self.assertEqual(by_default.faults, (SuiteFault(SuiteFaultKind.UnknownName, "tests/test_shop.py", "shop.missing"),))
        self.assertEqual(from_the_top_only.faults, (SuiteFault(SuiteFaultKind.UnknownModule, "tests/test_shop.py", "shop"),))


class RefusalTextTest(unittest.TestCase):
    def test_the_writer_is_told_every_fault_and_the_end_of_pytests_output(self):
        report = SealReport(
            suite=SuiteReport(
                claims=CheckResult(CheckState.Faults, (SuiteFault(SuiteFaultKind.AnswerNotNamed, "R2", ""),), ""),
                names=HELD,
                checks_something=CheckResult(CheckState.CouldNotBeChecked, (), "The run was CouldNotRun: made-up-reason"),
                steady=HELD,
            ),
            sentences=CheckResult(CheckState.Faults, (SuiteFault(SuiteFaultKind.NoGuardInFile, "tests/test_a.py", ""),), ""),
            base_output="",
        )
        output = "START-OF-THE-OUTPUT" + "x" * (2 * REFUSAL_OUTPUT_CHARS) + "END-OF-THE-OUTPUT"

        told = refusal_text(report, output)

        self.assertEqual(report.state, SuiteChecksState.CouldNotBeChecked)
        for part in ("AnswerNotNamed", "R2", "NoGuardInFile", "tests/test_a.py", "made-up-reason", "END-OF-THE-OUTPUT"):
            self.assertIn(part, told)
        self.assertNotIn("START-OF-THE-OUTPUT", told)


if __name__ == "__main__":
    unittest.main()
