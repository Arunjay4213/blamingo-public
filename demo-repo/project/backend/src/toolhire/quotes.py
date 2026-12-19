"""The quote staff read out over the phone."""

from datetime import date

from toolhire import pricing
from toolhire.bookings import Booking
from toolhire.catalogue import Tool
from toolhire.money import dollars


def quote(tool: Tool, customer: str, first_day: date, last_day: date) -> str:
    booking = Booking(tool.code, customer, first_day, last_day)
    hire = pricing.hire_cents(booking.days, tool.day_cents, tool.week_cents)
    days = "1 day" if booking.days == 1 else f"{booking.days} days"
    return "\n".join([
        f"{tool.name} for {customer}, {first_day.isoformat()} to {last_day.isoformat()}",
        f"Hire, {days}: {dollars(hire)}",
        f"Deposit: {dollars(tool.deposit_cents)}",
        f"To pay today: {dollars(hire + tool.deposit_cents)}",
    ])
