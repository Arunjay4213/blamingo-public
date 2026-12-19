from datetime import date

import pytest

from toolhire.catalogue import Tool
from toolhire.pricing import hire_cents
from toolhire.quotes import quote
from toolhire.returns import Settlement, days_late, late_fee_cents, settle

DRILL = Tool("DRILL", "Hammer drill", day_cents=1800, week_cents=7200, deposit_cents=5000)


@pytest.mark.parametrize(
    "days, expected",
    [(1, 1800), (3, 5400), (4, 7200), (5, 7200), (7, 7200), (8, 9000), (13, 14400), (14, 14400)],
)
def test_hire_is_weeks_then_days_and_the_days_never_cost_more_than_a_week(days, expected):
    assert hire_cents(days, DRILL.day_cents, DRILL.week_cents) == expected


def test_a_hire_is_at_least_one_day():
    with pytest.raises(ValueError):
        hire_cents(0, 1800, 7200)


def test_a_tool_back_on_time_or_early_is_not_late():
    assert days_late(date(2026, 3, 6), date(2026, 3, 6)) == 0
    assert days_late(date(2026, 3, 6), date(2026, 3, 2)) == 0
    assert late_fee_cents(DRILL, date(2026, 3, 6), date(2026, 3, 6)) == 0


def test_each_day_late_costs_the_day_rate():
    assert late_fee_cents(DRILL, date(2026, 3, 6), date(2026, 3, 7)) == 1800
    assert late_fee_cents(DRILL, date(2026, 2, 27), date(2026, 3, 2)) == 5400


@pytest.mark.parametrize(
    "charges, expected",
    [(0, Settlement(5000, 0)), (1800, Settlement(3200, 0)), (5000, Settlement(0, 0)), (6100, Settlement(0, 1100))],
)
def test_charges_come_out_of_the_deposit(charges, expected):
    assert settle(5000, charges) == expected


def test_quote():
    assert quote(DRILL, "Ortiz", date(2026, 3, 2), date(2026, 3, 4)) == (
        "Hammer drill for Ortiz, 2026-03-02 to 2026-03-04\n"
        "Hire, 3 days: $54.00\n"
        "Deposit: $50.00\n"
        "To pay today: $104.00"
    )


def test_quote_for_one_day():
    assert "Hire, 1 day: $18.00" in quote(DRILL, "Ortiz", date(2026, 3, 2), date(2026, 3, 2))
