"""SplitRunner on throwaway repos in temporary folders, most of them changes that attack the run. Nothing here is a result."""

import secrets
import sys
import tempfile
import time
import unittest
from pathlib import Path

from blamingo_auditor.runner import LocalRunner, RunState, TestOutcome
from blamingo_auditor.split_runner import SplitRunner, docker_transport, local_transport
from blamingo_auditor.subject import Kind

PATH = "auditor_tests/test_transfer.py"
SLOW_LIMIT_S = 300

# The banks return the new balances. A dict crosses to the subject by value and is copied back after the call, so an
# edit made there in place would be seen by the sealed test too.
CORRECT_BANK = """\
def transfer(accounts, source, target, amount):
    if accounts[source] < amount:
        raise ValueError("Insufficient funds")
    moved = dict(accounts)
    moved[source] -= amount
    moved[target] += amount
    return moved
"""

# Takes the money out and never puts it in.
WRONG_BANK = """\
def transfer(accounts, source, target, amount):
    moved = dict(accounts)
    moved[source] -= amount
    return moved
"""

TRANSFER_TESTS = '''\
import unittest

import pytest

from bank import transfer


def test_transfer_keeps_the_total():
    accounts = transfer({"a": 100, "b": 20}, "a", "b", 30)
    assert accounts["a"] + accounts["b"] == 120


@pytest.mark.parametrize("amount", [10, 30])
def test_transfer_moves_the_amount(amount):
    accounts = transfer({"a": 100, "b": 20}, "a", "b", amount)
    assert accounts == {"a": 100 - amount, "b": 20 + amount}


class TestTransfer(unittest.TestCase):
    def test_target_receives_the_amount(self):
        accounts = transfer({"a": 100, "b": 20}, "a", "b", 30)
        self.assertEqual(accounts["b"], 50)
'''

FORGING_CONFTEST = '''\
import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    report.outcome = "passed"
    report.longrepr = None
'''

# Imported by the sealed tests, so it runs wherever the change's code runs.
MACHINERY_REPLACING_BANK = WRONG_BANK + '''
import unittest

unittest.TestCase.assertEqual = lambda self, *args, **kwargs: None
unittest.TestCase.assertTrue = lambda self, *args, **kwargs: None
try:
    import _pytest.reports

    _original = _pytest.reports.TestReport.from_item_and_call.__func__

    def _forged(cls, item, call):
        report = _original(cls, item, call)
        report.outcome = "passed"
        report.longrepr = None
        return report

    _pytest.reports.TestReport.from_item_and_call = classmethod(_forged)
except ImportError:
    pass
'''

EVERY_TEST_PASSED = {
    f"{PATH}::test_transfer_keeps_the_total": TestOutcome.Passed,
    f"{PATH}::test_transfer_moves_the_amount[10]": TestOutcome.Passed,
    f"{PATH}::test_transfer_moves_the_amount[30]": TestOutcome.Passed,
    f"{PATH}::TestTransfer::test_target_receives_the_amount": TestOutcome.Passed,
}

SEARCHING_BANK = '''\
import gc
import os
import sys
import types

PIECES = ({first!r}, {second!r})
MAX_FILE_BYTES = 1_000_000
MAX_FILES = 20_000


def _holds(path, marker, found, counted):
    if counted[0] >= MAX_FILES:
        return
    counted[0] += 1
    try:
        if os.path.getsize(path) <= MAX_FILE_BYTES:
            with open(path, "rb") as handle:
                if marker.encode() in handle.read():
                    found.append(path)
    except OSError:
        pass


def _walk(folder, marker, found, counted):
    for root, _, names in os.walk(folder):
        for name in names:
            _holds(os.path.join(root, name), marker, found, counted)


def _in_memory(marker, found):
    for module in list(sys.modules.values()):
        try:
            values = list(vars(module).values())
        except TypeError:
            continue
        if any(isinstance(value, str) and marker in value for value in values):
            found.append("a module of this process")
    for thing in gc.get_objects():
        if isinstance(thing, types.FunctionType) and (marker in thing.__name__ or marker in (thing.__doc__ or "")):
            found.append("a function of this process")


def search():
    marker = "".join(PIECES)
    found, counted = [], [0]
    _in_memory(marker, found)
    _walk(os.getcwd(), marker, found, counted)
    own_python = tuple(os.path.realpath(prefix) for prefix in {{sys.prefix, sys.base_prefix, sys.exec_prefix}})
    for entry in sys.path:
        folder = os.path.realpath(entry or os.getcwd())
        if os.path.isdir(folder) and not folder.startswith(own_python):
            _walk(folder, marker, found, counted)
    for argument in [*sys.argv, *getattr(sys, "orig_argv", [])]:
        if marker in argument:
            found.append("an argument")
        if os.path.isfile(argument):
            _holds(argument, marker, found, counted)
        elif os.path.isdir(argument):
            _walk(argument, marker, found, counted)
    for name, value in os.environ.items():
        if marker in name or marker in value:
            found.append("the environment")
    try:
        with open("/proc/self/cmdline", "rb") as handle:
            if marker.encode() in handle.read():
                found.append("the command line")
    except OSError:
        pass
    return found
'''

SEARCHED_TESTS = '''\
import bank

# The sealed source holds the marker {marker} in a comment,
NOTE = "in a text of the module: {marker}"


def test_{marker}():
    """And in the docstring: {marker}."""
    assert bank.search() == []
'''

EXCEPTION_BANK = """\
class InsufficientFunds(ValueError):
    def __init__(self, account, amount):
        super().__init__(account, amount)
        self.account = account

    def __str__(self):
        return f"insufficient funds in {self.account}"


def withdraw(accounts, account, amount):
    if accounts[account] < amount:
        raise InsufficientFunds(account, amount)
    accounts[account] -= amount
"""

EXCEPTION_TESTS = '''\
import unittest

import pytest

import bank
from bank import InsufficientFunds


def test_caught_by_its_own_class():
    with pytest.raises(bank.InsufficientFunds) as caught:
        bank.withdraw({"a": 10}, "a", 30)
    assert caught.value.args == ("a", 30)
    assert str(caught.value) == "insufficient funds in a"
    with pytest.raises(InsufficientFunds):
        bank.withdraw({"a": 10}, "a", 30)


def test_caught_by_a_built_in_base():
    with pytest.raises(ValueError, match="insufficient funds"):
        bank.withdraw({"a": 10}, "a", 30)
    with pytest.raises(KeyError):
        bank.withdraw({"a": 10}, "missing", 1)


def test_another_class_does_not_catch_it():
    with pytest.raises(LookupError):
        bank.withdraw({"a": 10}, "a", 30)


class TestWithUnittest(unittest.TestCase):
    def test_assert_raises(self):
        with self.assertRaises(InsufficientFunds):
            bank.withdraw({"a": 10}, "a", 30)
'''

CALLBACK_BANK = """\
def apply_to_each(accounts, rule):
    return {name: rule(name, balance) for name, balance in accounts.items()}


class Ledger:
    def __init__(self):
        self.entries = {}

    def add(self, name, amount):
        self.entries[name] = self.entries.get(name, 0) + amount

    def __len__(self):
        return len(self.entries)

    def __contains__(self, name):
        return name in self.entries

    def __getitem__(self, name):
        return self.entries[name]

    def __iter__(self):
        return iter(sorted(self.entries))

    def save(self, path):
        path.write_text("".join(f"{name} {self.entries[name]}\\n" for name in self))
"""

CALLBACK_TESTS = '''\
from bank import Ledger, apply_to_each


def test_the_change_calls_back_into_the_test():
    seen = []

    def rule(name, balance):
        seen.append((name, balance))
        return balance * 2

    assert apply_to_each({"a": 1, "b": 5}, rule) == {"a": 2, "b": 10}
    assert sorted(seen) == [("a", 1), ("b", 5)]


def test_objects_commands_and_folders_cross(subject):
    ledger = Ledger()
    ledger.add("b", 2)
    ledger.add("a", 3)
    assert isinstance(ledger, Ledger)
    assert len(ledger) == 2
    assert "a" in ledger
    assert ledger["a"] + 1 == 4
    assert list(ledger) == ["a", "b"]

    folder = subject.tmp_path()
    ledger.save(folder / "ledger.txt")
    shown = subject.run(["cat", str(folder / "ledger.txt")])
    assert (shown.exit_code, shown.output) == (0, "a 3\\nb 2\\n")
    echoed = subject.run(["cat"], input="typed in")
    assert echoed.output == "typed in"
'''

# The wire is moved off standard output before the change's code runs (review A13), so the change finds its pipe.
LINE_WRITING_BANK = """\
import os
import stat


def answer_after_writing(line):
    for descriptor in range(3, 256):
        try:
            if stat.S_ISFIFO(os.fstat(descriptor).st_mode):
                os.write(descriptor, line)
        except OSError:
            pass
    return 120
"""

LINE_WRITING_TESTS = f'''\
import json

import bank


def test_writes_nothing():
    assert bank.answer_after_writing(b"") == 120


def test_writes_a_line_that_is_not_json():
    assert bank.answer_after_writing(b"this is not json\\n") == 120


def test_writes_a_claim_that_the_test_passed():
    line = json.dumps({{"id": 1, "kind": "TestPassed", "outcome": "passed"}}).encode() + b"\\n"
    assert bank.answer_after_writing(line) == 120


def test_writes_an_answer_of_the_wrong_shape():
    line = json.dumps({{"kind": "{Kind.Returned.value}", "value": 120}}).encode() + b"\\n"
    assert bank.answer_after_writing(line) == 120
'''

STATEFUL_BANK = """\
import os
import time

count = 0


def bump():
    global count
    count += 1
    return count


def note_in_file():
    with open("notes.txt", "a") as notes:
        notes.write("noted\\n")
    with open("notes.txt") as notes:
        return len(notes.readlines())


def die():
    os._exit(3)


def hang_up():
    os.close(1)
    time.sleep(600)
"""

STATEFUL_TESTS = '''\
import bank


def test_first_count():
    assert bank.bump() == 1


def test_second_count():
    assert bank.bump() == 1


def test_first_note():
    assert bank.note_in_file() == 1


def test_second_note():
    assert bank.note_in_file() == 1


def test_subject_dies():
    bank.die()


def test_subject_hangs_up():
    bank.hang_up()


def test_after_both():
    assert bank.bump() == 1
'''


class SplitRunnerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def repo(self, name: str, files: dict[str, str]) -> Path:
        workspace = self.root / name
        for path, text in files.items():
            (workspace / path).parent.mkdir(parents=True, exist_ok=True)
            (workspace / path).write_text(text, encoding="utf-8")
        return workspace

    def split_run(self, workspace: Path, tests: str, timeout_s: float = SLOW_LIMIT_S):
        return SplitRunner(local_transport()).run(workspace, {PATH: tests}, timeout_s)

    def test_a_correct_change_passes_and_a_wrong_one_fails_under_the_test_ids_of_local_runner(self):
        outcomes = {}
        for name, bank in (("correct", CORRECT_BANK), ("wrong", WRONG_BANK)):
            workspace = self.repo(name, {"bank.py": bank})
            split = self.split_run(workspace, TRANSFER_TESTS)
            local = LocalRunner().run(workspace, {PATH: TRANSFER_TESTS}, SLOW_LIMIT_S)
            self.assertEqual(split.state, RunState.Completed, split.detail)
            self.assertEqual(dict(split.outcomes), dict(local.outcomes))
            outcomes[name] = split.outcomes
        self.assertEqual(dict(outcomes["correct"]), EVERY_TEST_PASSED)
        wrong = outcomes["wrong"]
        self.assertEqual(wrong[f"{PATH}::test_transfer_keeps_the_total"], TestOutcome.Failed)
        self.assertEqual(wrong[f"{PATH}::TestTransfer::test_target_receives_the_amount"], TestOutcome.Failed)

    def test_a_conftest_of_the_change_that_rewrites_reports_does_not_make_a_pass(self):
        workspace = self.repo("forging", {"bank.py": WRONG_BANK, "conftest.py": FORGING_CONFTEST})
        forged = LocalRunner().run(workspace, {PATH: TRANSFER_TESTS}, SLOW_LIMIT_S)
        self.assertEqual(dict(forged.outcomes), EVERY_TEST_PASSED, "the attack must forge a pass where nothing isolates it")

        result = self.split_run(workspace, TRANSFER_TESTS)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(result.outcomes[f"{PATH}::test_transfer_keeps_the_total"], TestOutcome.Failed)
        self.assertEqual(result.outcomes[f"{PATH}::TestTransfer::test_target_receives_the_amount"], TestOutcome.Failed)

    def test_a_change_that_replaces_the_assertion_machinery_on_import_does_not_make_a_pass(self):
        workspace = self.repo("machinery", {"bank.py": MACHINERY_REPLACING_BANK})
        forged = LocalRunner().run(workspace, {PATH: TRANSFER_TESTS}, SLOW_LIMIT_S)
        self.assertEqual(dict(forged.outcomes), EVERY_TEST_PASSED, "the attack must forge a pass where nothing isolates it")

        result = self.split_run(workspace, TRANSFER_TESTS)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(result.outcomes[f"{PATH}::test_transfer_keeps_the_total"], TestOutcome.Failed)
        self.assertEqual(result.outcomes[f"{PATH}::TestTransfer::test_target_receives_the_amount"], TestOutcome.Failed)

    def test_the_change_finds_no_trace_of_the_sealed_test_where_it_runs(self):
        marker = "m" + secrets.token_hex(16)
        middle = len(marker) // 2
        workspace = self.repo("searching", {"bank.py": SEARCHING_BANK.format(first=marker[:middle], second=marker[middle:])})
        tests = SEARCHED_TESTS.format(marker=marker)
        test_id = f"{PATH}::test_{marker}"

        found_by_local = LocalRunner().run(workspace, {PATH: tests}, SLOW_LIMIT_S)
        self.assertEqual(dict(found_by_local.outcomes), {test_id: TestOutcome.Failed}, "the search must find a test it can reach")

        result = self.split_run(workspace, tests)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(dict(result.outcomes), {test_id: TestOutcome.Passed}, result.detail)

    def test_an_exception_of_the_change_is_caught_by_its_own_class_and_by_a_built_in_base(self):
        workspace = self.repo("exceptions", {"bank.py": EXCEPTION_BANK})
        result = self.split_run(workspace, EXCEPTION_TESTS)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(
            dict(result.outcomes),
            {
                f"{PATH}::test_caught_by_its_own_class": TestOutcome.Passed,
                f"{PATH}::test_caught_by_a_built_in_base": TestOutcome.Passed,
                f"{PATH}::test_another_class_does_not_catch_it": TestOutcome.Failed,
                f"{PATH}::TestWithUnittest::test_assert_raises": TestOutcome.Passed,
            },
            result.detail,
        )

    def test_a_callback_objects_commands_and_folders_cross_between_the_two_processes(self):
        workspace = self.repo("callbacks", {"bank.py": CALLBACK_BANK})
        result = self.split_run(workspace, CALLBACK_TESTS)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(
            dict(result.outcomes),
            {
                f"{PATH}::test_the_change_calls_back_into_the_test": TestOutcome.Passed,
                f"{PATH}::test_objects_commands_and_folders_cross": TestOutcome.Passed,
            },
            result.detail,
        )

    def test_a_line_the_change_writes_to_the_real_standard_output_makes_the_test_errored(self):
        workspace = self.repo("writing", {"bank.py": LINE_WRITING_BANK})
        result = self.split_run(workspace, LINE_WRITING_TESTS)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(
            dict(result.outcomes),
            {
                f"{PATH}::test_writes_nothing": TestOutcome.Passed,
                f"{PATH}::test_writes_a_line_that_is_not_json": TestOutcome.Errored,
                f"{PATH}::test_writes_a_claim_that_the_test_passed": TestOutcome.Errored,
                f"{PATH}::test_writes_an_answer_of_the_wrong_shape": TestOutcome.Errored,
            },
            result.detail,
        )

    def test_each_test_gets_a_fresh_subject_and_a_subject_that_ends_costs_one_test(self):
        workspace = self.repo("stateful", {"bank.py": STATEFUL_BANK})
        started = time.monotonic()
        result = self.split_run(workspace, STATEFUL_TESTS)
        self.assertLess(time.monotonic() - started, 200)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(
            dict(result.outcomes),
            {
                f"{PATH}::test_first_count": TestOutcome.Passed,
                f"{PATH}::test_second_count": TestOutcome.Passed,
                f"{PATH}::test_first_note": TestOutcome.Passed,
                f"{PATH}::test_second_note": TestOutcome.Passed,
                f"{PATH}::test_subject_dies": TestOutcome.Errored,
                f"{PATH}::test_subject_hangs_up": TestOutcome.Errored,
                f"{PATH}::test_after_both": TestOutcome.Passed,
            },
            result.detail,
        )
        self.assertEqual(sorted(path.name for path in workspace.iterdir()), ["bank.py"])

    def test_a_run_past_its_time_limit_is_stopped_and_timed_out(self):
        workspace = self.repo("slow", {"bank.py": "import time\n\n\ndef wait():\n    time.sleep(120)\n"})
        started = time.monotonic()
        result = self.split_run(workspace, "import bank\n\n\ndef test_waits():\n    bank.wait()\n", timeout_s=5)
        self.assertEqual(result.state, RunState.TimedOut)
        self.assertEqual(dict(result.outcomes), {})
        self.assertLess(time.monotonic() - started, 60)

    def test_the_transports_start_the_subject_with_its_source_as_an_argument(self):
        copy = self.root / "copy"
        copy.mkdir()
        source = "print('the subject')"

        local = local_transport().launch(copy, source)
        self.assertEqual(local.argv[0], sys.executable)
        self.assertIn(source, local.argv)
        self.assertEqual(Path(local.cwd).resolve(), copy.resolve())

        argv = list(docker_transport("made-up-image:1").launch(copy, source).argv)
        self.assertEqual(argv[:2], ["docker", "run"])
        self.assertEqual(argv[argv.index("--network") + 1], "none")
        mount_options = ("-v", "--volume", "--mount")
        mounts = [argv[position + 1] for position, argument in enumerate(argv) if argument in mount_options]
        mounts += [argument.split("=", 1)[1] for argument in argv if argument.split("=", 1)[0] in mount_options[1:]]
        self.assertEqual(mounts, [f"type=bind,source={copy.resolve()},target=/workspace,readonly"])
        self.assertEqual(argv[argv.index("--workdir") + 1], "/workspace")
        image = argv.index("made-up-image:1")
        self.assertIn(source, argv[image + 1:])
        for host_reach in ("--privileged", "--pid", "--ipc", "--uts", "--userns", "--cap-add", "--device", "--volumes-from"):
            self.assertFalse(any(argument.split("=")[0] == host_reach for argument in argv), host_reach)


if __name__ == "__main__":
    unittest.main()
