def currency() -> str:
    return "EUR"


def fee(total: int) -> int:
    """The shipping fee of an order of this total."""
    if total < 0:
        raise ValueError("negative total")
    if total >= 100:
        return 0
    return 5
