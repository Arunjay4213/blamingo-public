"""What a correct change does that the split runner's wire once could not carry (review A13, A14, A15): a child process
that writes to its inherited standard output or reads its standard input, an attribute the change sets on its own
exception, and a variable a sealed test sets or removes in its environment. Each form passes under the split runner as
it does in one process. Made-up module; nothing here is a result."""

import tempfile
import unittest
from pathlib import Path

from blamingo_auditor.runner import LocalRunner, RunState, TestOutcome
from blamingo_auditor.split_runner import SplitRunner, docker_transport, local_transport
from tests.test_import_paths import BASE_IMAGE, docker_has

PATH = "auditor_tests/test_bank.py"
LIMIT_S = 300

BANK = '''\
import os
import subprocess
import sys

# Writes a line that is not the wire's on every descriptor it inherited but standard error.
SCRIBBLER = (
    "import os\\n"
    "for descriptor in [0, 1, *range(3, 256)]:\\n"
    "    try:\\n"
    "        os.write(descriptor, b'not the wire\\\\n')\\n"
    "    except OSError:\\n"
    "        pass\\n"
)


class Account:
    def __init__(self, name):
        self.name = name


class InsufficientFunds(Exception):
    def __init__(self, needed):
        super().__init__(f"need {needed} more")
        self.needed = needed
        self.account = Account("main")


def withdraw(balance, amount):
    if amount > balance:
        raise InsufficientFunds(amount - balance)
    return balance - amount


def build_version():
    subprocess.run(["echo", "building"], check=True)
    return "1.0"


def shell_out():
    return os.system("echo hello")


def child_input():
    return subprocess.run(["cat"], stdout=subprocess.PIPE, timeout=30).stdout


def own_write_below_python():
    os.write(1, b"not the wire\\n")
    return True


def child_writes_on_every_descriptor():
    subprocess.run([sys.executable, "-I", "-c", SCRIBBLER], close_fds=False, check=True)
    return True


def mode():
    return os.environ.get("BANK_MODE", "prod")


def variable(name):
    return os.environ.get(name)
'''

TESTS = '''\
import os

import pytest

import bank


def test_a_child_that_prints_to_its_inherited_output():
    assert bank.build_version() == "1.0"


def test_a_shell_command_that_prints():
    assert bank.shell_out() == 0


def test_a_child_that_reads_its_inherited_input():
    assert bank.child_input() == b""


def test_an_attribute_the_change_sets_on_its_exception():
    with pytest.raises(bank.InsufficientFunds) as caught:
        bank.withdraw(1, 5)
    assert caught.value.needed == 4
    assert caught.value.account.name == "main"
    assert caught.value.args == ("need 4 more",)
    assert str(caught.value) == "need 4 more"


def test_an_attribute_the_exception_lacks():
    with pytest.raises(bank.InsufficientFunds) as caught:
        bank.withdraw(1, 5)
    assert not hasattr(caught.value, "missing")
    with pytest.raises(AttributeError):
        caught.value.missing


def test_a_variable_the_test_sets(monkeypatch):
    monkeypatch.setenv("BANK_MODE", "test")
    assert bank.mode() == "test"


def test_a_variable_the_test_removes(monkeypatch):
    monkeypatch.setenv("BANK_MODE", "test")
    assert bank.mode() == "test"
    monkeypatch.delenv("BANK_MODE")
    assert bank.mode() == "prod"


@pytest.fixture
def test_mode(monkeypatch):
    monkeypatch.setenv("BANK_MODE", "test")


def test_a_variable_a_fixture_sets(test_mode):
    assert bank.mode() == "test"


def test_a_variable_set_in_os_environ():
    os.environ["BANK_REGION"] = "eu"
    try:
        assert bank.variable("BANK_REGION") == "eu"
    finally:
        del os.environ["BANK_REGION"]


def test_a_variable_set_in_an_earlier_test_and_undone_is_gone():
    assert bank.mode() == "prod"
    assert bank.variable("BANK_REGION") is None
'''

# Below Python's own streams, which one process captures with pytest's: only the split runner gives them a meaning.
SPLIT_ONLY_TESTS = '''\
import bank


def test_the_change_s_own_write_on_its_standard_output():
    assert bank.own_write_below_python()


def test_a_child_cannot_write_on_the_wire():
    assert bank.child_writes_on_every_descriptor()


def test_the_code_never_sees_the_name_of_the_test():
    assert bank.variable("PYTEST_CURRENT_TEST") is None
'''


class SplitLimitsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workspace = Path(folder.name) / "workspace"
        self.workspace.mkdir()
        (self.workspace / "bank.py").write_text(BANK, encoding="utf-8")

    def assert_all_pass(self, result, count: int) -> None:
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(len(result.outcomes), count, result.detail)
        self.assertEqual(
            {test: outcome for test, outcome in result.outcomes.items() if outcome is not TestOutcome.Passed}, {},
            result.detail,
        )

    def test_every_form_passes_under_the_split_runner_as_it_does_in_one_process(self):
        local = LocalRunner().run(self.workspace, {PATH: TESTS}, LIMIT_S)
        split = SplitRunner(local_transport(), request_timeout_s=10).run(self.workspace, {PATH: TESTS}, LIMIT_S)
        self.assert_all_pass(local, 10)
        self.assertEqual(dict(split.outcomes), dict(local.outcomes), split.detail)

    def test_nothing_the_change_or_its_children_write_below_python_reaches_the_wire(self):
        split = SplitRunner(local_transport(), request_timeout_s=10).run(
            self.workspace, {PATH: SPLIT_ONLY_TESTS}, LIMIT_S,
        )
        self.assert_all_pass(split, 3)

    def test_the_same_holds_in_a_container(self):
        if not docker_has(BASE_IMAGE):
            raise AssertionError(f"This test needs docker and the image {BASE_IMAGE}: docker pull {BASE_IMAGE}")
        transport = docker_transport(BASE_IMAGE, "/usr/local/bin/python")
        files = {PATH: TESTS, "auditor_tests/test_below_python.py": SPLIT_ONLY_TESTS}
        self.assert_all_pass(SplitRunner(transport, request_timeout_s=20).run(self.workspace, files, LIMIT_S), 13)


if __name__ == "__main__":
    unittest.main()
