"""Amounts of money, always whole cents."""


def dollars(cents: int) -> str:
    """The amount as staff read it: `$1,250.00`, and `-$3.50` for an amount the shop owes."""
    sign = "-" if cents < 0 else ""
    whole, rest = divmod(abs(cents), 100)
    return f"{sign}${whole:,}.{rest:02d}"


def cents(amount: str) -> int:
    """The cents of an amount as the price list writes it, `45` or `45.50`.

    Raises ValueError for any other text, a negative amount included.
    """
    whole, point, rest = amount.strip().partition(".")
    if not _digits(whole) or (point and not (_digits(rest) and len(rest) == 2)):
        raise ValueError(f"not an amount of money: {amount!r}")
    return int(whole) * 100 + int(rest or 0)


def _digits(text: str) -> bool:
    return text.isascii() and text.isdigit()
