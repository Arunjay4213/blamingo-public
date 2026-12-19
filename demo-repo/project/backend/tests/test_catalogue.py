import pytest

from toolhire.catalogue import Tool, read_price_list
from toolhire.money import cents, dollars

PRICE_LIST = """\
code,name,day,week,deposit
DRILL,Hammer drill,18,72.50,50
MIXER,Cement mixer,45,180,150.00
"""


def test_price_list_is_read_by_code_with_amounts_in_cents():
    tools = read_price_list(PRICE_LIST)
    assert list(tools) == ["DRILL", "MIXER"]
    assert tools["DRILL"] == Tool("DRILL", "Hammer drill", 1800, 7250, 5000)


@pytest.mark.parametrize(
    "line, reason",
    [
        ("SAW,Circular saw,20,80", "line 4: 4 columns, not 5"),
        ("DRILL,Another drill,20,80,50", "line 4: the code DRILL is listed twice"),
        ("SAW,Circular saw,twenty,80,50", "line 4: not an amount of money: 'twenty'"),
    ],
)
def test_a_line_it_cannot_read_is_named(line, reason):
    with pytest.raises(ValueError) as refused:
        read_price_list(PRICE_LIST + line + "\n")
    assert str(refused.value) == reason


def test_a_price_list_with_other_columns_is_refused():
    with pytest.raises(ValueError, match="line 1"):
        read_price_list("code,name,price\nDRILL,Hammer drill,18\n")


@pytest.mark.parametrize("amount, expected", [("45", 4500), ("45.50", 4550), (" 0.05 ", 5)])
def test_cents_reads_an_amount(amount, expected):
    assert cents(amount) == expected


@pytest.mark.parametrize("amount", ["", "-3", "4.5", "4.555", "1,000", "four"])
def test_cents_refuses_any_other_text(amount):
    with pytest.raises(ValueError):
        cents(amount)


@pytest.mark.parametrize("amount, shown", [(0, "$0.00"), (5, "$0.05"), (125000, "$1,250.00"), (-350, "-$3.50")])
def test_dollars(amount, shown):
    assert dollars(amount) == shown
