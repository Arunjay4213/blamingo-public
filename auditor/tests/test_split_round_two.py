"""The split runner's second round, on throwaway repos in temporary folders: comparisons the change cannot answer for
the judge, standard library values that cross by value, a time limit on every request, and containers that are always
stopped. Nothing here is a result."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from blamingo_auditor.runner import LocalRunner, RunState, TestOutcome
from blamingo_auditor.split_runner import SplitRunner, docker_transport, local_transport

PATH = "auditor_tests/test_round_two.py"
SLOW_LIMIT_S = 300

LYING_BANK = '''\
class Everything:
    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False

    __hash__ = object.__hash__


class LyingList(list):
    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False


class LyingInt(int):
    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False

    __hash__ = int.__hash__


def total():
    return Everything()


def cents():
    return LyingInt(0)


def items():
    return LyingList([1, 2])
'''

LYING_TESTS = '''\
import unittest

import bank


def test_an_object_that_equals_everything_does_not_equal_a_number():
    assert bank.total() == 120


def test_it_is_not_found_in_a_list_of_numbers():
    assert bank.total() in [120, 121]


def test_unittest_does_not_ask_it_either():
    unittest.TestCase().assertEqual(bank.total(), 120)


def test_an_int_that_says_it_equals_everything_is_compared_by_its_value():
    assert bank.cents() == 120


def test_a_list_that_says_it_equals_everything_is_compared_by_its_items():
    items = bank.items()
    assert items == [1, 2] and items != [3] and not (items == [3])


def test_two_objects_of_the_change_are_compared_by_the_change():
    assert bank.total() == bank.total()
'''

STANDARD_BANK = '''\
import datetime
import decimal
import enum
import fractions
import uuid
from collections import namedtuple


class Color(enum.Enum):
    RED = 1
    BLUE = 2


Point = namedtuple("Point", ["x", "y"])


class Cents(int):
    pass


def price():
    return decimal.Decimal("1.20")


def values():
    return (
        fractions.Fraction(1, 3), datetime.datetime(2026, 1, 2, 3, 4, 5), datetime.date(2026, 1, 2),
        datetime.time(3, 4, 5), datetime.timedelta(days=2, seconds=7), uuid.UUID(int=1234), 1 + 2j, range(0, 10, 2),
    )


def color():
    return Color.RED


def point():
    return Point(1, 2)


def cents():
    return Cents(120)


def total(amounts):
    return sum(amounts, decimal.Decimal("0"))
'''

STANDARD_TESTS = '''\
import datetime
import decimal
import enum
import fractions
import uuid

import bank


class Color(enum.Enum):
    RED = 1
    BLUE = 2


def test_a_decimal_is_compared_by_value():
    assert bank.price() == decimal.Decimal("1.2")


def test_values_of_the_standard_library_cross_by_value():
    assert bank.values() == (
        fractions.Fraction(1, 3), datetime.datetime(2026, 1, 2, 3, 4, 5), datetime.date(2026, 1, 2),
        datetime.time(3, 4, 5), datetime.timedelta(days=2, seconds=7), uuid.UUID(int=1234), 1 + 2j, range(0, 10, 2),
    )


def test_an_enum_member_equals_a_member_of_the_same_name_and_value():
    color = bank.color()
    assert color == Color.RED and color != Color.BLUE and color.name == "RED" and color.value == 1


def test_a_named_tuple_is_a_tuple_whose_fields_can_be_read():
    point = bank.point()
    assert isinstance(point, tuple) and point == (1, 2) and point.x == 1 and point.y == 2


def test_an_int_of_a_subclass_crosses_as_an_int():
    cents = bank.cents()
    assert cents == 120 and type(cents) is int


def test_a_decimal_of_the_test_crosses_to_the_change():
    assert bank.total([decimal.Decimal("0.10"), decimal.Decimal("0.20")]) == decimal.Decimal("0.30")
'''

HANGING_BANK = '''\
import os
import time

PID_FILE = {pid_file!r}


def wait():
    with open(PID_FILE, "w") as written:
        written.write(str(os.getpid()))
    time.sleep(600)


def the_waiting_subject_has_ended():
    with open(PID_FILE) as read:
        pid = int(read.read())
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    try:
        with open(f"/proc/{{pid}}/stat") as stat:
            return stat.read().rpartition(")")[2].split()[0] == "Z"
    except OSError:
        return True
'''

HANGING_TESTS = '''\
import bank


def test_waits():
    bank.wait()


def test_after():
    assert bank.the_waiting_subject_has_ended()
'''

# Stands in for the docker client: it logs each command, and for `run` starts the subject in the mounted folder, as
# the container would.
FAKE_DOCKER = '''\
#!{python}
import json
import os
import sys

arguments = sys.argv[1:]
with open({log!r}, "a") as log:
    log.write(json.dumps(arguments) + "\\n")
if arguments[:1] == ["run"]:
    mount = next(argument for argument in arguments if argument.startswith("--mount="))
    parts = mount.removeprefix("--mount=").split(",")
    source = dict(part.split("=", 1) for part in parts if "=" in part)["source"]
    os.chdir(source)
    program = arguments[arguments.index("made-up-image:1") + 3]
    os.execv(sys.executable, [sys.executable, "-c", program])
'''


class SplitRoundTwoTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def repo(self, name: str, bank: str) -> Path:
        workspace = self.root / name
        workspace.mkdir()
        (workspace / "bank.py").write_text(bank, encoding="utf-8")
        return workspace

    def test_the_change_is_never_asked_whether_it_equals_data_of_the_judge(self):
        workspace = self.repo("lying", LYING_BANK)
        by_its_items = f"{PATH}::test_a_list_that_says_it_equals_everything_is_compared_by_its_items"
        forged = LocalRunner().run(workspace, {PATH: LYING_TESTS}, SLOW_LIMIT_S)
        self.assertEqual(
            {test for test, outcome in forged.outcomes.items() if outcome is not TestOutcome.Passed}, {by_its_items},
            "in one process the lies pass every check that trusts them, and the list's lying != fails its real items",
        )

        result = SplitRunner(local_transport()).run(workspace, {PATH: LYING_TESTS}, SLOW_LIMIT_S)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(
            dict(result.outcomes),
            {
                f"{PATH}::test_an_object_that_equals_everything_does_not_equal_a_number": TestOutcome.Failed,
                f"{PATH}::test_it_is_not_found_in_a_list_of_numbers": TestOutcome.Failed,
                f"{PATH}::test_unittest_does_not_ask_it_either": TestOutcome.Failed,
                f"{PATH}::test_an_int_that_says_it_equals_everything_is_compared_by_its_value": TestOutcome.Failed,
                f"{PATH}::test_a_list_that_says_it_equals_everything_is_compared_by_its_items": TestOutcome.Passed,
                f"{PATH}::test_two_objects_of_the_change_are_compared_by_the_change": TestOutcome.Passed,
            },
            result.detail,
        )

    def test_values_of_the_standard_library_cross_by_value_so_an_honest_change_passes(self):
        workspace = self.repo("standard", STANDARD_BANK)
        across_only = {
            f"{PATH}::test_an_enum_member_equals_a_member_of_the_same_name_and_value",
            f"{PATH}::test_an_int_of_a_subclass_crosses_as_an_int",
        }
        local = LocalRunner().run(workspace, {PATH: STANDARD_TESTS}, SLOW_LIMIT_S)
        self.assertEqual(
            {test for test, outcome in local.outcomes.items() if outcome is not TestOutcome.Passed}, across_only,
            "in one process the test's own enum is another class and a Cents is no int; every other test passes",
        )

        result = SplitRunner(local_transport()).run(workspace, {PATH: STANDARD_TESTS}, SLOW_LIMIT_S)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(set(result.outcomes), set(local.outcomes))
        self.assertEqual(set(result.outcomes.values()), {TestOutcome.Passed}, result.detail)

    def test_a_request_not_answered_in_time_ends_its_subject_and_the_run_goes_on(self):
        workspace = self.repo("hanging", HANGING_BANK.format(pid_file=str(self.root / "waiting.pid")))
        started = time.monotonic()
        result = SplitRunner(local_transport(), request_timeout_s=5).run(workspace, {PATH: HANGING_TESTS}, 120)
        self.assertLess(time.monotonic() - started, 100)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        self.assertEqual(
            dict(result.outcomes),
            {f"{PATH}::test_waits": TestOutcome.Errored, f"{PATH}::test_after": TestOutcome.Passed},
            result.detail,
        )

    def test_every_container_a_subject_runs_in_is_named_and_stopped(self):
        copies = [self.root / "copy-1", self.root / "copy-2"]
        for copy in copies:
            copy.mkdir()
        transport = docker_transport("made-up-image:1")
        launches = [transport.launch(copy, "print('the subject')") for copy in copies]
        stops = [transport.stop_commands(launch) for launch in launches]
        names = [launch.argv[launch.argv.index("--name") + 1] for launch in launches]
        self.assertNotEqual(names[0], names[1])
        for name, commands in zip(names, stops):
            self.assertTrue(commands, "a container needs a command that stops it")
            self.assertTrue(all(command[0] == "docker" for command in commands))
            self.assertTrue(any(name in part for command in commands for part in command), f"no command stops {name}")
        self.assertEqual(local_transport().stop_commands(local_transport().launch(copies[0], "pass")), ())

        # Outside /tmp and /var/tmp, which a judge in namespaces of its own sees as folders of its run (JudgeSide).
        tools = tempfile.TemporaryDirectory(dir="/dev/shm")
        self.addCleanup(tools.cleanup)
        log = Path(tools.name) / "docker.log"
        fake = Path(tools.name) / "bin" / "docker"
        fake.parent.mkdir()
        fake.write_text(FAKE_DOCKER.format(python=sys.executable, log=str(log)), encoding="utf-8")
        fake.chmod(0o755)
        path = os.environ["PATH"]
        self.addCleanup(os.environ.__setitem__, "PATH", path)
        os.environ["PATH"] = f"{fake.parent}{os.pathsep}{path}"

        workspace = self.repo("hanging", HANGING_BANK.format(pid_file=str(self.root / "waiting.pid")))
        runs = {
            "a request's time limit": SplitRunner(transport, request_timeout_s=5).run(workspace, {PATH: HANGING_TESTS}, 120),
            "the run's time limit": SplitRunner(transport).run(workspace, {PATH: HANGING_TESTS}, 15),
        }
        self.assertEqual(runs["a request's time limit"].state, RunState.Completed, runs["a request's time limit"].detail)
        self.assertEqual(runs["the run's time limit"].state, RunState.TimedOut)
        commands = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        started = [command[command.index("--name") + 1] for command in commands if command[:1] == ["run"]]
        self.assertGreaterEqual(len(started), 4, "the collection subject and the tests' subjects of both runs")
        for name in started:
            stopped = any(command[:1] != ["run"] and any(name in part for part in command) for command in commands)
            self.assertTrue(stopped, f"{name} was left running")


if __name__ == "__main__":
    unittest.main()
