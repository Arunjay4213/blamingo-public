"""Probes of the rules of a suite written from requirements (part D of #337), by a reviewer who did not write them, on
inputs the frozen tests do not use.

No model is called. Nothing here is a result.
"""

import tempfile
import unittest
from pathlib import Path

from blamingo_auditor import suitechecks
from blamingo_auditor.questions import Decision
from blamingo_auditor.runner import RunResult, RunState, TestOutcome
from blamingo_auditor.suitechecks import (
    REFUSAL_OUTPUT_CHARS, CheckState, SuiteChecksState, SuiteFault, SuiteFaultKind, check_claims, check_names,
    check_seal, check_sentences, refusal_text,
)
from blamingo_auditor.testwriter import Basis, SettledQuestion, WriterAnswer, tests_of, writer_answers
from blamingo_auditor.ticketread import Requirement, RequirementKind

TICKET = "Add withdraw(amount) to wallet.py. An amount over the balance is refused."
ANSWERS = (Decision("R1", "Add withdraw(amount) to wallet.py."), Decision("R2", "An amount over the balance is refused."))
GUARD = suitechecks.GUARDS_EXISTING_BEHAVIOUR


def test_source(name: str, claim_lines: list[str], body: str = "    assert 1", indent: str = "") -> str:
    claim = "\n".join(f"{indent}    {line}" for line in claim_lines)
    return (
        f'\n\n{indent}def {name}({"self" if indent else ""}):\n{indent}    """The wallet keeps its money.\n\n{claim}\n'
        f'{indent}    """\n{body}\n'
    )


def kinds(result) -> set:
    return {fault.kind for fault in result.faults}


class ScriptedRunner:
    def __init__(self, results):
        self.results = list(results)
        self.calls = 0

    def run(self, workspace, test_files, timeout_s):
        self.calls += 1
        return self.results[self.calls - 1]


class SealRulesProbe(unittest.TestCase):
    def test_a_claim_of_the_ticket_written_another_way_never_leaves_the_seal_clean(self):
        """Contract: in a suite written from requirements every test names the requirement or the settled question it
        checks; NamesNoSentence for `Checks the ticket.` and the claim faults for any other form."""
        variants = {
            "no full stop": ["Checks the ticket"],
            "lower case": ["checks the ticket."],
            "a topic that is the ticket": ["Checks the answer on: the ticket"],
            "beside a named answer": ["Checks the answer on: R1", "Checks the ticket."],
        }
        for label, lines in variants.items():
            files = {"tests/test_wallet.py": test_source("test_new", lines)
                     + test_source("test_guard", ["Checks the answer on: R2", GUARD])
                     + test_source("test_two", ["Checks the answer on: R1"])}
            with self.subTest(label):
                found = kinds(check_claims(files, ANSWERS)) | kinds(check_sentences(files, []))
                self.assertTrue(found, f"a test that names no sentence ({label}) left the checks clean")

        in_a_class = {"tests/test_wallet.py": "class TestWallet:"
                      + test_source("test_new", ["   Checks the ticket.   "], "        assert 1", indent="    ")
                      + test_source("test_guard", ["Checks the answer on: R1", GUARD], "        assert 1", indent="    ")}
        self.assertEqual(check_sentences(in_a_class, []).faults,
                         (SuiteFault(SuiteFaultKind.NamesNoSentence, "tests/test_wallet.py::TestWallet::test_new", ""),))

    def test_every_test_file_needs_its_own_guard_and_a_file_without_tests_needs_none(self):
        """Contract: NoGuardInFile is a test file with at least one test and no guard."""
        files = {
            "tests/test_a.py": test_source("test_new_a", ["Checks the answer on: R1"]),
            "tests/test_b.py": test_source("test_guard_b", ["Checks the answer on: R1", GUARD])
            + test_source("test_new_b", ["Checks the answer on: R2"]),
            "tests/test_c.py": "class TestC:"
            + test_source("test_new_c", ["Checks the answer on: R2"], "        assert 1", indent="    "),
            "tests/helpers.py": "def make_wallet():\n    return {}\n",
            "tests/test_d.py": "class TestD:"
            + test_source("test_guard_d", ["Checks the answer on: R2", GUARD], "        assert 1", indent="    ")
            + test_source("test_new_d", ["Checks the answer on: R1"]),
        }
        result = check_sentences(files, [])
        self.assertEqual(result.faults, (
            SuiteFault(SuiteFaultKind.NoGuardInFile, "tests/test_a.py", ""),
            SuiteFault(SuiteFaultKind.NoGuardInFile, "tests/test_c.py", ""),
        ))

    def test_a_suite_of_guards_only_across_files_and_classes_is_one_fault_with_its_count(self):
        """Contract: OnlyGuards, a suite with at least one test and no test of new behaviour; its subject is empty and
        its detail the number of tests."""
        files = {
            "tests/test_a.py": test_source("test_one", ["Checks the answer on: R1", GUARD]),
            "tests/test_b.py": "class TestB:"
            + test_source("test_two", ["Checks the answer on: R2", GUARD], "        assert 1", indent="    ")
            + test_source("test_three", [GUARD, "Checks the answer on: R1"], "        assert 1", indent="    "),
        }
        self.assertEqual(check_sentences(files, []).faults, (SuiteFault(SuiteFaultKind.OnlyGuards, "", "3"),))
        self.assertEqual(check_sentences({"tests/conftest.py": "import pytest\n"}, []).state, CheckState.CouldNotBeChecked)

    def test_a_literal_of_an_unsettled_example_is_found_in_every_form_of_a_string_literal(self):
        """Contract: TestsAnUnsettledExample, a string literal of a test file, other than a docstring, that contains a
        literal of an unsettled example (between backticks, single or double quotes, at least MIN_LITERAL_CHARS)."""
        examples = ['It could print "over the limit" or so.', "Don't print 'not enough money' to the user."]
        source = (
            "import pytest\n"
            + test_source("test_joined", ["Checks the answer on: R2"], "    assert 'over the ' 'limit' != ''")
            + test_source("test_fstring", ["Checks the answer on: R2"], "    x = 1\n    assert f'over the limit {x}'")
            + test_source("test_triple", ["Checks the answer on: R2"], "    assert '''not enough money'''")
            + '\n\n@pytest.mark.parametrize("text", ["we say: not enough money!"])'
            + test_source("test_param", ["Checks the answer on: R2"], "    assert text").replace("test_param()", "test_param(text)", 1)
            + "class TestK:" + test_source("test_method", ["Checks the answer on: R2"], "        assert 'over the limit'", indent="    ")
            + test_source("test_guard", ["Checks the answer on: R1", GUARD])
            + '\n\ndef helper():\n    """over the limit, as a docstring, is not a literal of a test."""\n    return 1\n'
        )
        result = check_sentences({"tests/test_wallet.py": source}, examples)
        found = {(fault.subject.removeprefix("tests/test_wallet.py::"), fault.detail) for fault in result.faults}
        self.assertEqual(found, {
            ("test_joined", "over the limit"),
            ("test_fstring", "over the limit"),
            ("test_triple", "not enough money"),
            ("test_param", "not enough money"),
            ("TestK::test_method", "over the limit"),
        })
        self.assertTrue(all(fault.kind is SuiteFaultKind.TestsAnUnsettledExample for fault in result.faults))

    def test_the_import_roots_read_a_package_under_src_and_nothing_that_is_not_in_the_repo(self):
        """Contract of `check_names`: `.` is read when it is a root; another root only when it holds a package; a module
        is that of the first root read that has it; a module under no root read is UnknownModule."""
        tests = {"tests/test_w.py": "import ghost\nfrom acme.money import missing\nfrom acme.money import pay\n"
                 "from shop import top_name\nfrom shop import src_name\n"
                 + test_source("test_new", ["Checks the answer on: R1"])}
        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch)
            (base / "src" / "acme" / "money").mkdir(parents=True)
            (base / "src" / "acme" / "__init__.py").write_text("")
            (base / "src" / "acme" / "money" / "__init__.py").write_text("def pay():\n    return 1\n")
            (base / "src" / "shop").mkdir()
            (base / "src" / "shop" / "__init__.py").write_text("src_name = 1\n")
            (base / "shop.py").write_text("top_name = 1\n")
            (base / "lib").mkdir()
            (base / "lib" / "app.py").write_text("def run():\n    return 1\n")

            by_default = check_names(tests, "Add a refund.", [], base)
            src_only = check_names({"tests/test_w.py": "import shop\nfrom shop import top_name\n"}, "x", [], base,
                                   import_roots=("src",))
            lib_without_packages = check_names({"tests/test_w.py": "import app\n"}, "x", [], base,
                                               import_roots=(".", "lib"))

        self.assertEqual(set(by_default.faults), {
            SuiteFault(SuiteFaultKind.UnknownModule, "tests/test_w.py", "ghost"),
            SuiteFault(SuiteFaultKind.UnknownName, "tests/test_w.py", "acme.money.missing"),
            SuiteFault(SuiteFaultKind.UnknownName, "tests/test_w.py", "shop.src_name"),
        })
        self.assertEqual(src_only.faults, (SuiteFault(SuiteFaultKind.UnknownName, "tests/test_w.py", "shop.top_name"),))
        self.assertEqual(lib_without_packages.faults, (SuiteFault(SuiteFaultKind.UnknownModule, "tests/test_w.py", "app"),))

    def test_a_root_outside_the_base_workspace_lets_no_module_of_another_tree_through(self):
        """Contract of `check_names`: any root other than `.` is read only when it is a folder of the base workspace
        that holds a package, and a module is in the base workspace only when it is found under a root that is read."""
        tests = {"tests/test_w.py": "from neighbour import secret\n" + test_source("test_new", ["Checks the answer on: R1"])}
        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch) / "base"
            base.mkdir()
            (base / "wallet.py").write_text("def balance():\n    return 0\n")
            (Path(scratch) / "neighbour").mkdir()
            (Path(scratch) / "neighbour" / "__init__.py").write_text("secret = 1\n")

            result = check_names(tests, "Add a refund.", [], base, import_roots=(".", ".."))

        self.assertEqual(result.faults, (SuiteFault(SuiteFaultKind.UnknownModule, "tests/test_w.py", "neighbour"),))

    def test_the_seal_runs_as_check_suite_does_keeps_the_first_runs_output_and_tells_the_writer_every_fault(self):
        """Contract: check_seal calls `runner.run` as `check_suite` does and never more, keeps the end of the first
        run's detail, and its state is of the five results; refusal_text names every fault with its check, kind,
        subject and detail."""
        files = {"tests/test_wallet.py": "import wallet\nfrom wallet import nowhere\n"
                 + test_source("test_new", ["Checks the ticket."])
                 + test_source("test_two", ["Checks the answer on: R1"])}
        first = "FIRST-RUN-START" + "y" * REFUSAL_OUTPUT_CHARS + "FIRST-RUN-END"
        outcomes = {"tests/test_wallet.py::test_new": TestOutcome.Failed, "tests/test_wallet.py::test_two": TestOutcome.Passed}
        runner = ScriptedRunner([RunResult(RunState.Completed, outcomes, first)]
                                + [RunResult(RunState.Completed, outcomes, "LATER-RUN")] * 2)
        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch)
            (base / "wallet.py").write_text("def balance():\n    return 0\n")
            report = check_seal(files, TICKET, ANSWERS, [], base, runner, 60.0, runs=3)

        self.assertEqual(runner.calls, 3)
        self.assertTrue(report.base_output.endswith("FIRST-RUN-END"))
        self.assertNotIn("FIRST-RUN-START", report.base_output)
        self.assertEqual(report.state, SuiteChecksState.FaultsFound)
        self.assertEqual(kinds(report.sentences), {SuiteFaultKind.NamesNoSentence, SuiteFaultKind.NoGuardInFile})
        told = refusal_text(report, report.base_output)
        for part in ("NamesNoSentence", "NoGuardInFile", "UnknownName", "wallet.nowhere", "PassesBeforeChange",
                     "tests/test_wallet.py::test_two", "AnswerNotNamed", "R2", "FIRST-RUN-END"):
            self.assertIn(part, told)

    def test_writer_answers_and_tests_of_with_other_inputs(self):
        """Contract: requirements of the kind Requirement are R1, R2, ... in order, settled questions Q1, ...; an
        Example is neither; a test with exactly one `Checks the answer on:` line naming an answer has its basis, any
        other test is Unnamed."""
        given = writer_answers(
            [Requirement("First example.", RequirementKind.Example), Requirement("Only rule.", RequirementKind.Requirement)],
            [SettledQuestion("cap", "100", "We  cap\nit at a hundred."), SettledQuestion("fee", "none", "No fee.")],
        )
        self.assertEqual([(a.name, a.basis) for a in given], [("R1", Basis.Stated), ("Q1", Basis.Answered), ("Q2", Basis.Answered)])
        self.assertIn("We cap it at a hundred.", given[1].text)
        self.assertEqual(writer_answers([], []), ())

        answers = (WriterAnswer("R1", "Only rule.", Basis.Stated), WriterAnswer("Q2", "fee: none", Basis.Answered))
        source = (test_source("test_lower", ["Checks the answer on:   q2  "])
                  + test_source("test_two_lines", ["Checks the answer on: R1", "Checks the answer on: Q2"])
                  + test_source("test_guard", [GUARD, "Checks the answer on: r1"]))
        found = tests_of({"b/test_z.py": source, "a/test_y.py": test_source("test_first", ["Checks the answer on: R1"])}, answers)
        self.assertEqual([(t.test_id, t.answer, t.basis, t.role) for t in found], [
            ("a/test_y.py::test_first", "R1", Basis.Stated, suitechecks.Role.NewBehaviour),
            ("b/test_z.py::test_lower", "Q2", Basis.Answered, suitechecks.Role.NewBehaviour),
            ("b/test_z.py::test_two_lines", "", Basis.Unnamed, suitechecks.Role.NewBehaviour),
            ("b/test_z.py::test_guard", "R1", Basis.Stated, suitechecks.Role.Guard),
        ])


if __name__ == "__main__":
    unittest.main()
