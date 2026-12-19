def currency() -> str:
    return "EUR"


def fee(total: int) -> int:
    """The shipping fee of an order of this total."""
    raise NotImplementedError("fee")
