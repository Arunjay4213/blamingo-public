"""The diary: who has which tool, on which days."""

from dataclasses import dataclass
from datetime import date


class NotAvailable(Exception):
    """The tool is already out on one of the days asked for."""


@dataclass(frozen=True)
class Booking:
    """One tool out to one customer, from the first day to the last, both included."""

    tool_code: str
    customer: str
    first_day: date
    last_day: date

    def __post_init__(self):
        if self.last_day < self.first_day:
            raise ValueError("a booking cannot end before it starts")

    @property
    def days(self) -> int:
        return (self.last_day - self.first_day).days + 1

    def is_out_on(self, day: date) -> bool:
        return self.first_day <= day <= self.last_day

    def overlaps(self, other: "Booking") -> bool:
        """Whether both need the same tool on the same day."""
        return (
            self.tool_code == other.tool_code
            and self.first_day <= other.last_day
            and other.first_day <= self.last_day
        )


class Diary:
    """The shop's bookings. It never holds two that overlap."""

    def __init__(self):
        self._bookings: list[Booking] = []

    def add(self, booking: Booking) -> None:
        """Raises NotAvailable, and adds nothing, when the tool is already out on one of its days."""
        if any(booking.overlaps(other) for other in self._bookings):
            raise NotAvailable("not available")
        self._bookings.append(booking)

    def bookings_of(self, tool_code: str) -> list[Booking]:
        """The tool's bookings, the earliest first."""
        return sorted(
            (booking for booking in self._bookings if booking.tool_code == tool_code),
            key=lambda booking: booking.first_day,
        )

    def out_on(self, day: date) -> list[str]:
        """The codes of the tools out on the day, in alphabetical order."""
        return sorted(booking.tool_code for booking in self._bookings if booking.is_out_on(day))
