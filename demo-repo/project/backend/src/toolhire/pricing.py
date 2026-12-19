"""What a hire costs."""

DAYS_PER_WEEK = 7


def hire_cents(days: int, day_cents: int, week_cents: int) -> int:
    """The price of a hire of `days` days: the week rate for each whole week and the day rate for each day left over,
    which together never cost more than one more week.

    Raises ValueError for less than one day.
    """
    if days < 1:
        raise ValueError("a hire is at least one day")
    weeks, days_left = divmod(days, DAYS_PER_WEEK)
    return weeks * week_cents + min(days_left * day_cents, week_cents)
