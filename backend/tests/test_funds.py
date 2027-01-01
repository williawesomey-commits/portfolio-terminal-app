"""Which funds move by a multiple, and what a holding is called."""

import pytest

from app.engine.funds import FUNDS, NAMES, UNKNOWN, Fund, fund, short_name


@pytest.mark.parametrize(
    "symbol, follows, times",
    [
        ("TQQQ", "QQQ", 3),
        ("SQQQ", "QQQ", -3),
        ("QLD", "QQQ", 2),
        ("PSQ", "QQQ", -1),
        ("UPRO", "SPY", 3),
        ("SPXL", "SPY", 3),
        ("SSO", "SPY", 2),
        ("SH", "SPY", -1),
        ("SDS", "SPY", -2),
        ("SPXU", "SPY", -3),
        ("NVDL", "NVDA", 2),
        ("AMDL", "AMD", 2),
        ("TSLL", "TSLA", 2),
        ("UWM", "IWM", 2),
        ("TNA", "IWM", 3),
        ("SOXL", "SOXX", 3),
        ("SOXS", "SOXX", -3),
    ],
)
def test_a_listed_fund(symbol, follows, times):
    assert fund(symbol, "", "ETF") == Fund(follows, times)
    assert fund(symbol, "", "") == Fund(follows, times)  # an option on it has no type
    assert follows in NAMES


def test_the_list_has_no_fund_the_test_above_leaves_out():
    assert len(FUNDS) == 17


@pytest.mark.parametrize(
    "name, expected",
    [
        ("DIREXION DAILY EXAMPLE BULL 2X", UNKNOWN),
        ("VANGUARD SHORT-TERM BOND ETF", None),
        ("ISHARES CORE S&P 500 ETF", None),
        ("EXAMPLE DAILY 1.5X LONG", UNKNOWN),
        ("EXAMPLE 3X-LEVERAGED NOTE", UNKNOWN),
        ("DEFIANCE DAILY TARGET 1.75X LONG MSTR ETF", UNKNOWN),
        ("X 4X LONG", UNKNOWN),
        ("EXAMPLE 1.25X CANADIAN BANKS", UNKNOWN),
        ("EXAMPLE -2X DAILY", UNKNOWN),
        ("EXAMPLE -1X DAILY", UNKNOWN),
        ("EXAMPLE 1X DAILY", None),  # one for one isn't leverage
        ("Example UltraShort Gold", UNKNOWN),
        ("EXAMPLE SHORT S&P500", UNKNOWN),
        ("EXAMPLE ULTRA-SHORT INCOME ETF", None),
        ("EXAMPLE SHORT TERM CORPORATE BOND", None),
        ("EXAMPLE ULTRA SHORT-TERM BOND ETF", None),
        # A leveraged fund of short-term futures is not a bond fund.
        ("EXAMPLE ULTRA VIX SHORT-TERM FUTURES ETF", UNKNOWN),
        ("EXAMPLE BULLION TRUST", None),
    ],
)
def test_an_unlisted_fund_is_flagged_only_when_its_name_says_leverage(name, expected):
    assert fund("ZZZZ", name, "ETF") == expected


@pytest.mark.parametrize("stock_type", ["", "ETF", "COMMON"])
@pytest.mark.parametrize("name", ["", " "])
def test_without_a_name_nobody_knows_whether_it_is_leveraged(name, stock_type):
    assert fund("ZZZZ", name, stock_type) == UNKNOWN


def test_a_company_is_never_taken_for_a_fund_but_an_option_may_be():
    assert fund("ZZZZ", "ULTRA EXAMPLE HOLDINGS INC", "COMMON") is None
    assert fund("ZZZZ", "EXAMPLE DAILY BULL 2X", "") == UNKNOWN
    assert fund("ZZZZ", "EXAMPLE 3X LEVERAGED INDEX", "ETN") == UNKNOWN


@pytest.mark.parametrize(
    "symbol, long_name, kind, stock_type, expected",
    [
        ("PTON", "PELOTON INTERACTIVE INC", "STK", "COMMON", "Peloton Interactive"),
        ("NVDA", "NVIDIA CORP", "STK", "COMMON", "Nvidia"),
        ("GOOGL", "ALPHABET INC-CL A", "STK", "COMMON", "Alphabet"),
        ("TSM", "EXAMPLE SEMICONDUCTOR CO LTD", "STK", "ADR", "Example Semiconductor"),
        ("KO", "COCA-COLA CO", "STK", "COMMON", "Coca-Cola"),
        ("MCD", "MCDONALD'S CORP", "STK", "COMMON", "Mcdonald's"),
        ("COST", "COSTCO WHOLESALE CORP", "STK", "COMMON", "Costco Wholesale"),
        ("QQQ", "INVESCO QQQ TRUST SERIES 1", "STK", "ETF", "QQQ"),
        ("XIU.TO", "ISHARES S&P/TSX 60 INDEX ETF", "STK", "ETF", "XIU"),
        ("PTON", "PELOTON INTERACTIVE INC", "OPT", "", "PTON"),
        ("MCL.F", "MICRO WTI CRUDE OIL", "FUT", "", "Crude oil"),
        ("ZZ.F", "EXAMPLE WHEAT", "FUT", "", "Example Wheat"),
        ("ZZZZ", "", "STK", "", "ZZZZ"),  # TWS refused its details
    ],
)
def test_short_names(symbol, long_name, kind, stock_type, expected):
    assert short_name(symbol, long_name, kind, stock_type) == expected
