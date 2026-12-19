"""When a tool comes back: late fees, and what goes back of the deposit."""

from dataclasses import dataclass
from datetime import date

from toolhire.catalogue import Tool


def days_late(due: date, returned: date) -> int:
    """How many days after the due day the tool came back; 0 on the due day or before it."""
    return max((returned - due).days, 0)


def late_fee_cents(tool: Tool, due: date, returned: date) -> int:
    """The day rate for each day the tool came back late."""
    return days_late(due, returned) * tool.day_cents


@dataclass(frozen=True)
class Settlement:
    """What changes hands when the tool is back. At most one of the two is above zero."""

    to_customer_cents: int
    to_shop_cents: int


def settle(deposit_cents: int, charges_cents: int) -> Settlement:
    """Takes the charges, such as a late fee or a repair, out of the deposit the shop holds."""
    left = deposit_cents - charges_cents
    return Settlement(to_customer_cents=max(left, 0), to_shop_cents=max(-left, 0))
