from datetime import date

import pytest

from toolhire.bookings import Booking, Diary, NotAvailable


def booking(first: int, last: int, tool_code: str = "DRILL", customer: str = "Ortiz") -> Booking:
    return Booking(tool_code, customer, date(2026, 3, first), date(2026, 3, last))


def test_a_booking_counts_its_first_and_last_day():
    assert booking(2, 2).days == 1
    assert booking(2, 5).days == 4


def test_a_booking_cannot_end_before_it_starts():
    with pytest.raises(ValueError):
        booking(5, 4)


@pytest.mark.parametrize("first, last", [(1, 4), (4, 9), (5, 5), (6, 9)])
def test_a_tool_is_never_out_twice_on_one_day(first, last):
    diary = Diary()
    diary.add(booking(4, 6))
    with pytest.raises(NotAvailable):
        diary.add(booking(first, last, customer="Lindqvist"))
    assert diary.bookings_of("DRILL") == [booking(4, 6)]


def test_a_tool_can_go_out_the_day_after_it_is_back():
    diary = Diary()
    diary.add(booking(4, 6))
    diary.add(booking(7, 8, customer="Lindqvist"))
    diary.add(booking(1, 3, customer="Abara"))
    assert [found.customer for found in diary.bookings_of("DRILL")] == ["Abara", "Ortiz", "Lindqvist"]


def test_out_on_names_the_tools_out_that_day():
    diary = Diary()
    diary.add(booking(4, 6, "MIXER"))
    diary.add(booking(6, 7, "DRILL"))
    assert diary.out_on(date(2026, 3, 6)) == ["DRILL", "MIXER"]
    assert diary.out_on(date(2026, 3, 8)) == []
