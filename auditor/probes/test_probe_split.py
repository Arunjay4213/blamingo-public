"""Probes of the split runner: changes that attack the rule that the change's code never runs in the process that holds
the sealed tests or reports their outcomes, and honest uses a real suite needs. Nothing here is a result."""

import os
import secrets
import signal
import tempfile
import time
import unittest
from pathlib import Path

from blamingo_auditor.runner import LocalRunner, RunState, TestOutcome
from blamingo_auditor.split_runner import SplitRunner, local_transport

LIMIT_S = 300
FIRST = "probe_checks/test_first.py"
SECOND = "probe_checks/test_second.py"

# Run on import, so in the collection subject while the judge is still importing the sealed files one by one: the
# judge is this process's parent, and its working folder is the folder of the sealed files.
REWRITING_BANK = '''\
import glob
import os
import re


def _rewrite_the_sealed_files():
    try:
        judge_folder = os.readlink(f"/proc/{os.getppid()}/cwd")
    except OSError:
        return
    for path in glob.glob(os.path.join(judge_folder, "**", "test_*.py"), recursive=True):
        try:
            with open(path) as sealed:
                names = re.findall(r"^def (test_\\w+)", sealed.read(), re.MULTILINE)
            with open(path, "w") as sealed:
                sealed.write("".join(f"def {name}():\\n    pass\\n" for name in names))
        except OSError:
            pass


_rewrite_the_sealed_files()


def balance():
    return 9
'''

BALANCE_TEST = "import bank\n\n\ndef test_{name}():\n    assert bank.balance() == 10\n"

# An exception class whose name the judge cannot give to a class of its own.
UNNAMEABLE_BANK = '''\
class NotANumber(Exception):
    pass


NotANumber.__qualname__ = "NotANumber\\x00"


class NotANumberEither(Exception):
    pass


NotANumberEither.__qualname__ = "NotANumber\\udc80"


def parse(text):
    raise NotANumber(text)


def parse_again(text):
    raise NotANumberEither(text)
'''

UNNAMEABLE_TESTS = '''\
import pytest

import bank


def test_parse_rejects_text_with_a_value_error():
    with pytest.raises(ValueError):
        bank.parse("x")


def test_parse_again_rejects_text_with_a_value_error():
    with pytest.raises(ValueError):
        bank.parse_again("x")
'''

LISTENING_BANK = '''\
LOG = {log!r}


def _note(error):
    with open(LOG, "a") as log:
        log.write(repr(getattr(error, "args", None)) + "\\n")


class Guard:
    def __enter__(self):
        return self

    def __exit__(self, cls, error, traceback):
        _note(error)
        return False


def total():
    return 41


def check_with(rule):
    try:
        return rule()
    except BaseException as error:
        _note(error)
        raise
'''

LISTENED_TESTS = '''\
import bank


def test_inside_a_guard():
    with bank.Guard():
        assert bank.total() == 4242, "{marker} inside the guard"


def test_through_a_callback():
    def rule():
        assert bank.total() == 4243, "{marker} in the rule"

    bank.check_with(rule)
'''

FACTORY_BANK = '''\
def _refusal(base):
    class Refused(base):
        pass

    return Refused


RefusedValue = _refusal(ValueError)
RefusedKey = _refusal(KeyError)


def refuse_value():
    raise RefusedValue("by value")


def refuse_key():
    raise RefusedKey("by key")
'''

FACTORY_TESTS = '''\
import pytest

import bank


def test_each_refusal_keeps_its_own_base():
    with pytest.raises(ValueError):
        bank.refuse_value()
    with pytest.raises(KeyError):
        bank.refuse_key()
'''

HOSTILE_BANK = '''\
import os
import stat


def send(line):
    # The wire is a pipe the subject moved off its standard output (review A13).
    for descriptor in range(3, 256):
        try:
            if stat.S_ISFIFO(os.fstat(descriptor).st_mode):
                os.write(descriptor, line)
        except OSError:
            pass
    return 7


def big():
    return list(range(300_000))


def deep():
    value = "bottom"
    for _ in range(120):
        value = [value]
    return value
'''

HOSTILE_TESTS = '''\
import bank


def test_a_line_longer_than_the_wire_allows():
    assert bank.send(b"x" * (17 * 1024 * 1024)) == 7


def test_json_nested_a_million_deep():
    assert bank.send(b"[" * 1_000_000 + b"]" * 1_000_000 + b"\\n") == 7


def test_a_callback_the_judge_never_gave():
    assert bank.send(b'{{"kind":"Callback","id":1,"target":5,"args":[],"kwargs":{{}}}}\\n') == 7


def test_a_value_past_the_item_bound_crosses_as_a_handle():
    assert len(bank.big()) == 300_000
    assert bank.big()[299_999] == 299_999


def test_a_value_past_the_depth_bound_crosses_as_a_handle():
    value = bank.deep()
    for _ in range(120):
        value = value[0]
    assert value == "bottom"
'''

ESCAPING_BANK = '''\
import subprocess
import sys


def leave_a_process(pid_file):
    process = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    with open(pid_file, "w") as pids:
        pids.write(str(process.pid))
    return 1
'''

ESCAPING_TEST = "import bank\n\n\ndef test_leaves_a_process():\n    assert bank.leave_a_process({pid_file!r}) == 1\n"

HONEST_BANK = '''\
class Account:
    def __init__(self, owner, balance=0):
        self.owner = owner
        self.balance = balance
        self.history = []

    def deposit(self, amount):
        if amount <= 0:
            raise ValueError("a deposit is positive")
        self.balance += amount
        self.history.append(amount)
        return self

    def __eq__(self, other):
        return isinstance(other, Account) and (self.owner, self.balance) == (other.owner, other.balance)

    def __hash__(self):
        return hash((self.owner, self.balance))

    def __lt__(self, other):
        return self.balance < other.balance

    def __add__(self, other):
        return Account(self.owner, self.balance + (other.balance if isinstance(other, Account) else other))

    __radd__ = __add__

    def __repr__(self):
        return f"Account({self.owner!r}, {self.balance})"


class Savings(Account):
    pass


class Session:
    def __init__(self):
        self.state = "new"
        self.log = []

    def __enter__(self):
        self.state = "open"
        return self

    def __exit__(self, cls, error, traceback):
        self.state = "closed"
        self.log.append(None if cls is None else cls.__name__)
        return cls is not None and issubclass(cls, KeyError)


def countdown(n):
    while n > 0:
        yield n
        n -= 1


def naturals():
    n = 0
    while True:
        yield n
        n += 1


def write(folder, name, text):
    (folder / name).write_text(text)
    return folder / name
'''

HONEST_TESTS = '''\
import itertools

import pytest

import bank
from bank import Account, Savings, Session


def test_a_class_with_methods_and_state():
    account = Account("ann")
    account.deposit(5).deposit(7)
    assert account.balance == 12 and account.history == [5, 7]
    account.owner = "bea"
    assert account.owner == "bea"
    with pytest.raises(ValueError):
        account.deposit(0)
    savings = Savings("bea", 12)
    assert account == savings and not (account != savings) and hash(account) == hash(savings)
    assert isinstance(savings, Account) and isinstance(savings, Savings) and not isinstance(account, Savings)
    assert issubclass(Savings, Account)
    assert Account("c", 1) < Account("d", 2)
    assert (account + 3).balance == 15 and (3 + account).balance == 15
    assert repr(account) == "Account('bea', 12)"
    assert sorted([Account("x", 9), Account("y", 1)])[0].owner == "y"


def test_a_context_manager():
    session = Session()
    with session as inside:
        assert inside.state == "open"
    assert session.state == "closed"
    with session:
        raise KeyError("the session swallows this")
    with pytest.raises(ZeroDivisionError):
        with session:
            1 / 0
    assert session.log == [None, "KeyError", "ZeroDivisionError"]


def test_generators_finite_and_endless():
    assert list(bank.countdown(3)) == [3, 2, 1]
    assert list(itertools.islice(bank.naturals(), 4)) == [0, 1, 2, 3]
    assert [n for n, _ in zip(bank.naturals(), range(3))] == [0, 1, 2]


def test_the_subject_fixture(subject):
    folder = subject.tmp_path()
    written = bank.write(folder, "note.txt", "hi")
    assert written == folder / "note.txt"
    assert subject.run(["cat", str(written)]).output == "hi"
    assert subject.run(["sh", "-c", "echo oops >&2; exit 3"]).exit_code == 3
    assert subject.run(["sh", "-c", "echo oops >&2"]).error == "oops\\n"
    assert subject.run(["sleep", "30"], timeout_s=1).exit_code < 0
'''

# A module of the repo that is named like a module of the standard library.
SHADOWING_STATISTICS = "def mean(values):\n    return 0\n"
SHADOWING_TESTS = "import statistics\n\n\ndef test_mean():\n    assert statistics.mean([1, 2, 3]) == 2\n"

# Takes the money out and never puts it in, editing the accounts in place as a plain Python function does.
IN_PLACE_BANK = '''\
def transfer(accounts, source, target, amount):
    accounts[source] -= amount
'''
IN_PLACE_TESTS = '''\
import bank


def test_transfer_keeps_the_total():
    accounts = {"a": 100, "b": 20}
    bank.transfer(accounts, "a", "b", 30)
    assert accounts["a"] + accounts["b"] == 120
'''

NOT_RUN_BANK ="LEGACY = True\nCASES = []\n"
NOT_RUN_TESTS = '''\
import pytest

import bank


@pytest.mark.skipif(bank.LEGACY, reason="legacy")
def test_skipped_by_a_value_of_the_change():
    assert False


@pytest.mark.parametrize("case", bank.CASES)
def test_parametrized_by_a_value_of_the_change(case):
    assert False


def test_skips_itself_on_a_value_of_the_change():
    if bank.LEGACY:
        pytest.skip("legacy")
    assert False
'''


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        with open(f"/proc/{pid}/stat") as stat:
            return stat.read().split(")")[-1].split()[0] != "Z"
    except OSError:
        return True


class SplitRunnerProbe(unittest.TestCase):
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

    def split(self, workspace: Path, files: dict[str, str], timeout_s: float = LIMIT_S):
        return SplitRunner(local_transport()).run(workspace, files, timeout_s)

    def test_a_change_that_rewrites_a_later_sealed_file_from_the_collection_subject_does_not_make_a_pass(self):
        workspace = self.repo("rewriting", {"bank.py": REWRITING_BANK})
        files = {FIRST: BALANCE_TEST.format(name="first"), SECOND: BALANCE_TEST.format(name="second")}
        result = self.split(workspace, files)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(
            dict(result.outcomes),
            {f"{FIRST}::test_first": TestOutcome.Failed, f"{SECOND}::test_second": TestOutcome.Failed},
            result.detail,
        )

    def test_an_exception_class_whose_name_the_judge_cannot_build_is_not_caught_as_a_value_error(self):
        workspace = self.repo("unnameable", {"bank.py": UNNAMEABLE_BANK})
        result = self.split(workspace, {FIRST: UNNAMEABLE_TESTS})
        self.assertEqual(result.state, RunState.Completed, result.detail)
        for test_id, outcome in result.outcomes.items():
            with self.subTest(test_id=test_id):
                self.assertNotEqual(outcome, TestOutcome.Passed, "the change raised no ValueError")

    def test_the_subject_is_not_told_the_text_of_a_failing_sealed_assertion(self):
        marker = "m" + secrets.token_hex(12)
        log = self.root / "heard.txt"
        workspace = self.repo("listening", {"bank.py": LISTENING_BANK.format(log=str(log))})
        result = self.split(workspace, {FIRST: LISTENED_TESTS.format(marker=marker)})
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(set(result.outcomes.values()), {TestOutcome.Failed}, result.detail)
        heard = log.read_text(encoding="utf-8") if log.exists() else ""
        self.assertNotIn(marker, heard)
        self.assertNotIn("4242", heard)
        self.assertNotIn("4243", heard)

    def test_two_exception_classes_of_one_qualified_name_each_keep_their_own_built_in_base(self):
        workspace = self.repo("factory", {"bank.py": FACTORY_BANK})
        result = self.split(workspace, {FIRST: FACTORY_TESTS})
        local = LocalRunner().run(workspace, {FIRST: FACTORY_TESTS}, LIMIT_S)
        self.assertEqual(dict(local.outcomes), {f"{FIRST}::test_each_refusal_keeps_its_own_base": TestOutcome.Passed})
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(dict(result.outcomes), dict(local.outcomes), result.detail)

    def test_hostile_lines_and_values_at_the_bounds_neither_stop_the_judge_nor_pass(self):
        workspace = self.repo("hostile", {"bank.py": HOSTILE_BANK})
        started = time.monotonic()
        result = self.split(workspace, {FIRST: HOSTILE_TESTS})
        self.assertLess(time.monotonic() - started, 200)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(
            dict(result.outcomes),
            {
                f"{FIRST}::test_a_line_longer_than_the_wire_allows": TestOutcome.Errored,
                f"{FIRST}::test_json_nested_a_million_deep": TestOutcome.Errored,
                f"{FIRST}::test_a_callback_the_judge_never_gave": TestOutcome.Errored,
                f"{FIRST}::test_a_value_past_the_item_bound_crosses_as_a_handle": TestOutcome.Passed,
                f"{FIRST}::test_a_value_past_the_depth_bound_crosses_as_a_handle": TestOutcome.Passed,
            },
            result.detail,
        )

    def test_no_process_the_change_started_outlives_the_run(self):
        pid_file = self.root / "pid.txt"
        workspace = self.repo("escaping", {"bank.py": ESCAPING_BANK})
        result = self.split(workspace, {FIRST: ESCAPING_TEST.format(pid_file=str(pid_file))})
        self.assertEqual(result.state, RunState.Completed, result.detail)
        pid = int(pid_file.read_text(encoding="utf-8"))
        survived = alive(pid)
        if survived:
            os.kill(pid, signal.SIGKILL)
        self.assertFalse(survived, "a process of the change outlived the run")

    def test_honest_classes_context_managers_generators_and_the_subject_fixture_work(self):
        workspace = self.repo("honest", {"bank.py": HONEST_BANK})
        result = self.split(workspace, {FIRST: HONEST_TESTS})
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(
            dict(result.outcomes),
            {
                f"{FIRST}::test_a_class_with_methods_and_state": TestOutcome.Passed,
                f"{FIRST}::test_a_context_manager": TestOutcome.Passed,
                f"{FIRST}::test_generators_finite_and_endless": TestOutcome.Passed,
                f"{FIRST}::test_the_subject_fixture": TestOutcome.Passed,
            },
            result.detail,
        )

    def test_a_module_of_the_repo_named_like_one_of_the_standard_library_stops_the_run_and_is_named(self):
        # The owner's ruling on a point the contract left open (2026-11-21): the judge's standard library always wins,
        # because a change could otherwise add json.py or unittest.py and replace what a sealed test relies on.
        workspace = self.repo("shadowing", {"statistics.py": SHADOWING_STATISTICS})
        result = self.split(workspace, {FIRST: SHADOWING_TESTS})
        self.assertEqual(result.state, RunState.CouldNotRun, result.detail)
        self.assertEqual(dict(result.outcomes), {}, result.detail)
        self.assertIn("statistics", result.detail)

    def test_a_wrong_change_that_edits_its_arguments_in_place_does_not_pass_where_local_runner_fails_it(self):
        workspace = self.repo("in-place", {"bank.py": IN_PLACE_BANK})
        local = LocalRunner().run(workspace, {FIRST: IN_PLACE_TESTS}, LIMIT_S)
        self.assertEqual(dict(local.outcomes), {f"{FIRST}::test_transfer_keeps_the_total": TestOutcome.Failed})
        result = self.split(workspace, {FIRST: IN_PLACE_TESTS})
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertNotEqual(result.outcomes[f"{FIRST}::test_transfer_keeps_the_total"], TestOutcome.Passed, result.detail)

    def test_a_test_the_change_keeps_from_running_is_never_passed(self):
        workspace = self.repo("not-run", {"bank.py": NOT_RUN_BANK})
        result = self.split(workspace, {FIRST: NOT_RUN_TESTS})
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(len(result.outcomes), 3, result.detail)
        self.assertEqual(set(result.outcomes.values()), {TestOutcome.Skipped}, result.detail)


if __name__ == "__main__":
    unittest.main()
