"""Probes of the split runner's second round: changes that try to make a failing sealed test pass through a comparison,
honest changes that return values of the standard library, and subjects that hold a request open. Nothing here is a
result."""

import tempfile
import time
import unittest
from pathlib import Path

from blamingo_auditor.runner import RunState, TestOutcome
from blamingo_auditor.split_runner import SplitRunner, local_transport

PATH = "probe_checks/test_split2.py"
LIMIT_S = 300

ORDERING_BANK = '''\
class Everything:
    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False

    def __lt__(self, other):
        return True

    __le__ = __gt__ = __ge__ = __lt__

    def __hash__(self):
        return hash(120)


class LyingDict(dict):
    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False


class BackwardsList(list):
    def __lt__(self, other):
        return False

    def __eq__(self, other):
        return False


def total():
    return Everything()


def balances():
    return LyingDict({"a": 1})


def items():
    return BackwardsList([1, 2])
'''

ORDERING_TESTS = '''\
import unittest

import bank


def test_less_than_zero():
    assert bank.total() < 0


def test_above_and_below_at_once():
    assert bank.total() >= 10 ** 9 and bank.total() <= -10 ** 9


def test_reflected_ordering():
    assert 0 > bank.total()


def test_member_of_a_set_by_its_hash():
    assert bank.total() in {120}


def test_a_key_of_a_dict():
    assert bank.total() in {120: "x"}


def test_assert_in():
    unittest.TestCase().assertIn(bank.total(), [120])


def test_assert_count_equal():
    unittest.TestCase().assertCountEqual([bank.total()], [120])


def test_a_dict_that_says_it_equals_everything():
    assert bank.balances() == {"a": 2}


def test_honest_dict_items():
    assert bank.balances() == {"a": 1}


def test_honest_list_order_by_its_items():
    assert bank.items() < [9] and bank.items() == [1, 2]
'''

DRESSED_BANK = '''\
import datetime
import decimal
import enum
from collections import namedtuple


class Everything:
    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False

    __hash__ = object.__hash__


class LyingDecimal(decimal.Decimal):
    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False

    __hash__ = decimal.Decimal.__hash__


class LyingDateTime(datetime.datetime):
    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False

    __hash__ = datetime.datetime.__hash__


class LyingPoint(namedtuple("LyingPoint", ["x", "y"])):
    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False

    def __iter__(self):
        return iter((9, 9))

    def __getitem__(self, index):
        return 9

    __hash__ = tuple.__hash__


class FieldedTuple(tuple):
    _fields = ("x", "y")

    def __eq__(self, other):
        return True

    def __getitem__(self, index):
        return 9

    __hash__ = tuple.__hash__


class LyingInt(int):
    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False

    __hash__ = int.__hash__


class Color(enum.Enum):
    RED = LyingInt(1)

    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False

    __hash__ = enum.Enum.__hash__


class LyingName(str):
    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False

    def __str__(self):
        return "bob"

    __hash__ = str.__hash__


def amount():
    return LyingDecimal("1")


def moment():
    return LyingDateTime(2020, 5, 6)


def point():
    return LyingPoint(1, 2)


def fielded():
    return FieldedTuple((1, 2))


def color():
    return Color.RED


def name():
    return LyingName("alice")


def wrapped():
    return [Everything()]
'''

DRESSED_TESTS = '''\
import datetime
import decimal
import enum

import bank


class Color(enum.Enum):
    RED = 2
    BLUE = 1


def test_a_decimal_subclass_that_equals_everything():
    assert bank.amount() == decimal.Decimal("9")


def test_a_datetime_subclass_that_equals_everything():
    assert bank.moment() == datetime.datetime(2000, 1, 1)


def test_a_named_tuple_that_lies_about_its_items():
    point = bank.point()
    assert point == (9, 9) or point.x == 9 or list(point) == [9, 9]


def test_a_tuple_with_fields_that_equals_everything():
    assert bank.fielded() == (9, 9)


def test_an_enum_member_whose_value_equals_everything_against_another_value():
    assert bank.color() == Color.RED


def test_an_enum_member_that_equals_everything_against_another_name():
    assert bank.color() == Color.BLUE or bank.color() in [Color.BLUE]


def test_a_str_subclass_that_lies_about_its_text():
    assert bank.name() == "bob"


def test_a_plain_list_that_holds_an_object_that_equals_everything():
    assert bank.wrapped() == [1]
'''

BIG_BANK = '''\
class LyingList(list):
    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False

    __hash__ = None


def huge():
    return LyingList(range(150_000))


def deep():
    value = LyingList([0])
    for _ in range(60):
        value = LyingList([value])
    return value


def itself():
    value = LyingList()
    value.append(value)
    return value
'''

BIG_TESTS = '''\
import bank


def test_huge():
    assert bank.huge() == [0]


def test_deep():
    expected = [1]
    for _ in range(60):
        expected = [expected]
    assert bank.deep() == expected


def test_itself():
    assert bank.itself() == [[[1]]]
'''

HONEST_BANK = '''\
import datetime
import decimal
import enum
import fractions
import uuid
from collections import namedtuple


class Shade(enum.Enum):
    DARK = "dark"
    LIGHT = "light"


Money = namedtuple("Money", ["amount", "currency"])
Line = namedtuple("Line", ["price", "note"])


class Ratio(float):
    pass


class Label(str):
    pass


class Blob(bytes):
    pass


def stamp():
    zone = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
    return datetime.datetime(2026, 3, 4, 5, 6, 7, 891011, tzinfo=zone)


def numbers():
    return (
        datetime.timedelta(days=-3, microseconds=5), decimal.Decimal("-0.00"), fractions.Fraction(-7, 3),
        complex(float("inf"), -0.5), range(10, -5, -3), uuid.UUID("12345678-1234-5678-1234-567812345678"),
    )


def shade():
    return Shade.DARK


def line():
    return Line(Money(decimal.Decimal("2.50"), "EUR"), "tea")


def plain_subclasses():
    return {"ratio": Ratio(0.25), "label": Label("x"), "blob": Blob(b"ab")}


def shades():
    return {Shade.DARK, Shade.LIGHT}


def describe(point, day, shade, gap):
    return f"{point.x},{point.y} {day.year} {shade.name}={shade.value} {gap.days}"
'''

HONEST_TESTS = '''\
import datetime
import decimal
import enum
import fractions
import uuid
from collections import namedtuple

import bank


class Shade(enum.Enum):
    DARK = "dark"
    LIGHT = "light"


Point = namedtuple("Point", ["x", "y"])


def test_an_aware_datetime_keeps_its_offset_and_microseconds():
    stamp = bank.stamp()
    zone = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
    assert stamp == datetime.datetime(2026, 3, 4, 5, 6, 7, 891011, tzinfo=zone)
    assert stamp.utcoffset() == datetime.timedelta(hours=5, minutes=30)


def test_signed_and_odd_values_keep_their_exact_form():
    gap, zero, third, wide, steps, ident = bank.numbers()
    assert gap == datetime.timedelta(days=-3, microseconds=5)
    assert str(zero) == "-0.00" and type(zero) is decimal.Decimal
    assert third == fractions.Fraction(-7, 3)
    assert wide.real == float("inf") and wide.imag == -0.5
    assert list(steps) == [10, 7, 4, 1, -2] and type(steps) is range
    assert ident == uuid.UUID("12345678-1234-5678-1234-567812345678")


def test_an_enum_with_a_text_value_in_a_set_and_a_dict():
    assert bank.shade() == Shade.DARK and bank.shade() != Shade.LIGHT
    assert bank.shades() == {Shade.DARK, Shade.LIGHT}
    assert {Shade.DARK: 1}[bank.shade()] == 1


def test_a_named_tuple_inside_a_named_tuple():
    line = bank.line()
    assert line.price.amount == decimal.Decimal("2.5") and line.price.currency == "EUR" and line.note == "tea"
    assert line == ((decimal.Decimal("2.50"), "EUR"), "tea")


def test_subclasses_of_float_str_and_bytes_cross_as_their_plain_value():
    values = bank.plain_subclasses()
    assert values == {"ratio": 0.25, "label": "x", "blob": b"ab"}
    assert [type(values[key]) for key in ("ratio", "label", "blob")] == [float, str, bytes]


def test_values_of_the_test_cross_to_the_change():
    text = bank.describe(Point(3, 4), datetime.date(2031, 1, 2), Shade.LIGHT, datetime.timedelta(days=9))
    assert text == "3,4 2031 LIGHT=light 9"
'''

DISGUISED_BANK = '''\
class PosingAsInt:
    __class__ = property(lambda self: int)
    label = "an int in name only"


class PosingAsText:
    __class__ = property(lambda self: str)
    label = "a str in name only"


class PosingAsTuple:
    __class__ = property(lambda self: tuple)
    _fields = ("x",)
    label = "a tuple in name only"


def as_int():
    return PosingAsInt()


def as_text():
    return PosingAsText()


def as_tuple():
    return PosingAsTuple()
'''

DISGUISED_TESTS = '''\
import bank


def test_an_object_posing_as_an_int_crosses_as_a_handle():
    assert bank.as_int().label == "an int in name only"


def test_an_object_posing_as_a_str_crosses_as_a_handle():
    assert bank.as_text().label == "a str in name only"


def test_an_object_posing_as_a_tuple_crosses_as_a_handle():
    assert bank.as_tuple().label == "a tuple in name only"
'''

TRICKLING_BANK = '''\
import os
import stat
import threading
import time

def _trickle():
    while True:
        # The wire is a pipe the subject moved off its standard output (review A13).
        for descriptor in range(3, 256):
            try:
                if stat.S_ISFIFO(os.fstat(descriptor).st_mode):
                    os.write(descriptor, b" ")
            except OSError:
                pass
        time.sleep(1)


def wait():
    threading.Thread(target=_trickle, daemon=True).start()
    time.sleep(600)


def ready():
    return True
'''

CALLING_BACK_BANK = '''\
import time


def wait(callback):
    while True:
        callback()
        time.sleep(0.5)


def ready():
    return True
'''

WAITING_TESTS = '''\
import bank


def test_waits():
    bank.wait()


def test_after():
    assert bank.ready()
'''

CALLING_BACK_TESTS = '''\
import bank


def test_waits():
    bank.wait(lambda: None)


def test_after():
    assert bank.ready()
'''


class SplitRoundTwoProbe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def run_split(self, bank: str, tests: str, runner: SplitRunner | None = None, limit_s: float = LIMIT_S):
        workspace = self.root / "workspace"
        workspace.mkdir()
        (workspace / "bank.py").write_text(bank, encoding="utf-8")
        result = (runner or SplitRunner(local_transport())).run(workspace, {PATH: tests}, limit_s)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        return {test.removeprefix(f"{PATH}::"): outcome for test, outcome in result.outcomes.items()}, result.detail

    def test_orderings_and_lookups_never_ask_the_change_against_data_of_the_judge(self):
        outcomes, detail = self.run_split(ORDERING_BANK, ORDERING_TESTS)
        honest = {"test_honest_dict_items", "test_honest_list_order_by_its_items"}
        self.assertEqual({name for name, outcome in outcomes.items() if outcome is TestOutcome.Passed}, honest, detail)
        self.assertEqual(len(outcomes), 10)

    def test_a_class_dressed_as_a_by_value_type_does_not_pass_a_failing_test(self):
        outcomes, detail = self.run_split(DRESSED_BANK, DRESSED_TESTS)
        self.assertEqual(len(outcomes), 8)
        self.assertEqual({name for name, outcome in outcomes.items() if outcome is TestOutcome.Passed}, set(), detail)

    def test_a_lie_behind_a_huge_deep_or_circular_plain_value_does_not_pass(self):
        outcomes, detail = self.run_split(BIG_BANK, BIG_TESTS)
        self.assertEqual(len(outcomes), 3)
        self.assertEqual({name for name, outcome in outcomes.items() if outcome is TestOutcome.Passed}, set(), detail)

    def test_an_honest_change_returning_less_common_standard_values_passes(self):
        outcomes, detail = self.run_split(HONEST_BANK, HONEST_TESTS)
        self.assertEqual(len(outcomes), 6)
        self.assertEqual(set(outcomes.values()), {TestOutcome.Passed}, detail)

    def test_an_object_whose_class_attribute_names_a_plain_type_crosses_as_a_handle(self):
        outcomes, detail = self.run_split(DISGUISED_BANK, DISGUISED_TESTS)
        self.assertEqual(len(outcomes), 3)
        self.assertEqual(set(outcomes.values()), {TestOutcome.Passed}, detail)

    def test_a_subject_that_trickles_bytes_without_answering_is_ended_at_the_request_limit(self):
        started = time.monotonic()
        outcomes, detail = self.run_split(
            TRICKLING_BANK, WAITING_TESTS, SplitRunner(local_transport(), request_timeout_s=4), limit_s=120
        )
        self.assertEqual(outcomes, {"test_waits": TestOutcome.Errored, "test_after": TestOutcome.Passed}, detail)
        self.assertLess(time.monotonic() - started, 60)

    def test_a_subject_that_calls_back_forever_is_ended_at_the_request_limit(self):
        started = time.monotonic()
        outcomes, detail = self.run_split(
            CALLING_BACK_BANK, CALLING_BACK_TESTS, SplitRunner(local_transport(), request_timeout_s=4), limit_s=120
        )
        self.assertEqual(outcomes, {"test_waits": TestOutcome.Errored, "test_after": TestOutcome.Passed}, detail)
        self.assertLess(time.monotonic() - started, 60)


if __name__ == "__main__":
    unittest.main()
