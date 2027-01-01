import math
from decimal import Decimal

import pytest

from app.values import mask_account, mask_text, number, price

NO_VALUE = [
    None,
    "",
    " ",
    "nan",
    "N/A",
    math.nan,
    math.inf,
    -math.inf,
    Decimal("NaN"),
    1.7976931348623157e308,
    "1.7976931348623157e308",
    "1.79769313486232E+308",
    Decimal("1.7976931348623157E+308"),
]


@pytest.mark.parametrize("raw", NO_VALUE)
def test_no_value_is_missing_not_a_number(raw):
    assert number(raw) is None
    assert price(raw) is None


def test_zero_is_a_real_number_but_not_a_price():
    assert number(0) == 0.0
    assert number("0.00") == 0.0
    assert number(-1) == -1.0
    assert price(0) is None
    assert price(Decimal("0")) is None
    assert price(-1) is None
    assert price("-1") is None


def test_ordinary_values_come_through():
    assert number("1234.56") == 1234.56
    assert number(Decimal("-3.5")) == -3.5
    assert price(Decimal("101.25")) == 101.25


@pytest.mark.parametrize(
    ("raw", "masked"),
    [
        ("U1234567", "U***4567"),
        ("DU7654321", "DU***4321"),
        ("U12", "U***"),
        ("", "***"),
        ("Joint savings", "***"),
    ],
)
def test_mask_account(raw, masked):
    assert mask_account(raw) == masked


def test_mask_text_hides_every_account_number():
    text = "account updates for U1234567 failed; U7654321, F1112223 and (DU9998887)"
    assert mask_text(text) == (
        "account updates for U***4567 failed; U***4321, F***2223 and (DU***8887)"
    )


def test_mask_text_hides_known_accounts_of_any_shape():
    assert mask_text("total for ACME-LONG-ID is 5", ["ACME-LONG-ID"]) == "total for *** is 5"


def test_mask_text_leaves_option_symbols_and_amounts_alone():
    text = "SPY   261224C00600000 at 1234567.89, order 90000001"
    assert mask_text(text) == text
