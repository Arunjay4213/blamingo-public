"""The check of names at the seal and a module the ticket names (issue #492): a module is named only by its whole
dotted name or a file path the ticket writes for it under an import root, never by its last part alone, and a name a
test takes from a named module that is not in the base workspace is checked like any other. Made-up workspaces;
nothing here is a result."""

import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.suitechecks import CheckState, SuiteFault, SuiteFaultKind, check_names

PATH = "auditor_tests/test_task.py"


def a_test(imports: str, body: str) -> str:
    return f'{imports}\n\n\ndef test_run_task():\n    """RunTask starts the task.\n\n    Checks the ticket.\n    """\n{body}\n'


def faults(*found: tuple[SuiteFaultKind, str]) -> set[SuiteFault]:
    return {SuiteFault(kind, PATH, detail) for kind, detail in found}


class ModuleNamedByTheTicketTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name) / "base"
        self.write("bank/__init__.py", "def balance(accounts, name):\n    return accounts[name]\n")

    def write(self, relative: str, text: str) -> None:
        path = self.base / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def check(self, source: str, ticket: str):
        return check_names({PATH: source}, ticket, [], self.base)

    def test_a_word_that_is_only_the_last_part_of_a_module_does_not_name_it(self):
        self.write("plugins/zope/ext/a.py", "def public():\n    return 1\n")
        source = a_test("from zope.ext.a import _hidden", "    assert _hidden() == 1")
        result = self.check(source, "RunTask with a capacity provider runs the task.")
        self.assertEqual(result.state, CheckState.Faults)
        self.assertEqual(set(result.faults), faults((SuiteFaultKind.UnknownModule, "zope.ext.a")))

    def test_the_end_of_a_longer_dotted_name_does_not_name_a_module(self):
        source = a_test("import ecs.models", "    assert ecs.models.Task")
        result = self.check(source, "RunTask in moto.ecs.models must start the task.")
        self.assertEqual(set(result.faults), faults((SuiteFaultKind.UnknownModule, "ecs.models")))

    def test_a_path_under_a_folder_that_is_not_an_import_root_names_no_module_by_its_tail(self):
        source = a_test("from zope.ext.a import public", "    assert public() == 1")
        result = self.check(source, "Add public() to plugins/zope/ext/a.py.")
        self.assertEqual(set(result.faults), faults((SuiteFaultKind.UnknownModule, "zope.ext.a")))

    def test_the_whole_dotted_name_or_a_path_the_ticket_writes_names_a_new_module(self):
        source = a_test("from bank.ledger import record", "    assert record('a') is None")
        for ticket in (
            "Add record(entry) to a new module bank.ledger.",
            "Add record(entry) to bank/ledger.py.",
            "Add record(entry) to `bank/ledger/__init__.py`.",
            "Add record(entry) to a new file in bank/ledger/.",
        ):
            with self.subTest(ticket=ticket):
                self.assertEqual(self.check(source, ticket).state, CheckState.Held)

    def test_a_path_under_the_src_root_names_its_module(self):
        self.write("src/shop/__init__.py", "")
        self.write("src/shop/cart.py", "def total(items):\n    return sum(items)\n")
        source = a_test("from shop.orders import place", "    assert place([]) is None")
        self.assertEqual(self.check(source, "Add place(items) to src/shop/orders.py.").state, CheckState.Held)

    def test_a_name_a_test_takes_from_a_named_module_not_in_the_base_workspace_is_checked(self):
        ticket = "Add record(entry) to bank/ledger.py."
        cases = {
            "from": a_test("from bank.ledger import record, _hidden", "    assert record and _hidden"),
            "import": a_test("import bank.ledger", "    assert bank.ledger.record and bank.ledger._hidden"),
            "alias": a_test("import bank.ledger as ledger", "    assert ledger.record and ledger._hidden"),
            "text": a_test(
                "from unittest import mock\n\nimport bank.ledger",
                '    with mock.patch("bank.ledger._hidden"):\n        assert bank.ledger.record',
            ),
        }
        for form, source in cases.items():
            with self.subTest(form=form):
                result = self.check(source, ticket)
                self.assertEqual(set(result.faults), faults((SuiteFaultKind.UnknownName, "bank.ledger._hidden")))

    def test_a_new_module_a_helper_of_the_suite_imports_is_followed_in_the_file_that_takes_it_from_the_helper(self):
        helper = "auditor_tests/helper.py"
        files = {
            helper: "import bank.ledger\n",
            PATH: a_test("from auditor_tests.helper import bank", "    assert bank.ledger.record and bank.ledger._hidden"),
        }
        result = check_names(files, "Add record(entry) to bank/ledger.py.", [], self.base)
        self.assertEqual(set(result.faults), faults((SuiteFaultKind.UnknownName, "bank.ledger._hidden")))

    def test_a_dotted_name_the_ticket_writes_for_a_function_is_not_taken_for_a_module(self):
        source = a_test("from bank import transfer", "    assert transfer({'a': 1}, 'a', 'a', 1) is None")
        result = self.check(source, "Add bank.transfer(accounts, source, target, amount).")
        self.assertEqual(result.state, CheckState.Held)

    def test_a_new_top_level_module_named_whole_has_its_names_checked(self):
        source = a_test("import ledger", "    assert ledger.record and ledger.audit")
        result = self.check(source, "Add a module ledger with record(entry).")
        self.assertEqual(set(result.faults), faults((SuiteFaultKind.UnknownName, "ledger.audit")))


if __name__ == "__main__":
    unittest.main()
