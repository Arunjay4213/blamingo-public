"""The price list: what the shop hires out, and for how much."""

import csv
import io
from dataclasses import dataclass

from toolhire import money

COLUMNS = ["code", "name", "day", "week", "deposit"]


@dataclass(frozen=True)
class Tool:
    code: str
    name: str
    day_cents: int
    week_cents: int
    deposit_cents: int


def read_price_list(text: str) -> dict[str, Tool]:
    """The tools of a price list in CSV, by their code.

    The first line names the columns `code,name,day,week,deposit`; the last three are amounts such as `45.50`.
    Raises ValueError, naming the line, for a price list it cannot read and for a code listed twice.
    """
    rows = csv.reader(io.StringIO(text))
    if next(rows, None) != COLUMNS:
        raise ValueError(f"line 1: the columns must be {','.join(COLUMNS)}")
    tools: dict[str, Tool] = {}
    for row in rows:
        if not row:
            continue
        line = rows.line_num
        if len(row) != len(COLUMNS):
            raise ValueError(f"line {line}: {len(row)} columns, not {len(COLUMNS)}")
        code, name, *amounts = (cell.strip() for cell in row)
        if code in tools:
            raise ValueError(f"line {line}: the code {code} is listed twice")
        try:
            day, week, deposit = (money.cents(amount) for amount in amounts)
        except ValueError as error:
            raise ValueError(f"line {line}: {error}") from None
        tools[code] = Tool(code, name, day, week, deposit)
    return tools
