"""Which symbols the app follows, and what each one is called at IBKR."""

import re
from pathlib import Path

import pytest
from invented import holding, option

from app.broker.ibkr import BrokerRefused, KnownContract, contract_for
from app.markets.universe import LISTED_NAMES, LISTS, Listed, followed, listed, symbols_in

SAMPLE = Path(__file__).parents[2] / "frontend" / "src" / "sample" / "index.ts"


def test_the_lists_are_the_screens_own():
    [block] = re.findall(r"lists: \(\) => \(\{(.*?)\}\)", SAMPLE.read_text(), re.DOTALL)
    rows = re.findall(r"^\s*(?:'([^']+)'|(\w+)): \[(.*?)\],$", block, re.MULTILINE)
    on_screen = {quoted or bare: re.findall(r"'([^']+)'", row) for quoted, bare, row in rows}
    assert len(on_screen) == 6
    assert list(LISTS.items()) == list(on_screen.items())  # in the same order


def test_everything_in_the_lists_has_a_name_of_its_own():
    """The page leaves out a name that only repeats the ticker."""
    symbols = {symbol for row in LISTS.values() for text in row for symbol in symbols_in(text)}
    assert [s for s in symbols if LISTED_NAMES.get(s, s) in (s, s.partition(".")[0])] == []


@pytest.mark.parametrize(
    "text, symbols",
    [
        ("XLK/SPY", ["XLK", "SPY"]),
        ("US10Y-US2Y", ["US10Y", "US2Y"]),
        ("XIU.TO", ["XIU.TO"]),
        ("BRK.B / MCL.F", ["BRK.B", "MCL.F"]),
        ("QQQ-2*IWM+QQQ", ["QQQ", "IWM"]),
        ("(spy+1.5)^2", ["SPY"]),
    ],
)
def test_the_symbols_in_a_formula(text, symbols):
    assert symbols_in(text) == symbols


def test_what_is_held_comes_first_then_what_it_follows_then_the_lists():
    held = [
        holding(1, "NVDL", 10, 80),
        option(2, "QLD", "C", 50, 1),
        holding(3, "MCL.F", 1, 60, "FUT"),
        holding(4, "XIU.TO", 5, 40, currency="CAD"),
        option(5, "NVDL", "C", 90, -1),
    ]
    symbols = followed(held)
    assert symbols[:7] == ["NVDL", "QLD", "MCL.F", "XIU.TO", "NVDA", "QQQ", "SPY"]
    assert len(symbols) == len(set(symbols))
    assert not any("/" in s for s in symbols)
    assert set(symbols) >= {"US10Y", "US2Y", "USDCAD", "CPER", "IEI"}


def test_a_fund_nobody_has_looked_up_follows_nothing():
    [first, second, *_] = followed([holding(1, "ZZZL", 1, 9, long_name="2X LONG ZZZ DAILY ETF")])
    assert (first, second) == ("ZZZL", "SPY")


def test_a_future_and_a_share_with_one_name_are_two_contracts():
    crude, share = contract_for("CL.F"), contract_for("CL")
    assert (crude.secType, crude.symbol, crude.exchange) == ("CONTFUT", "CL", "NYMEX")
    assert (share.secType, share.symbol, share.exchange) == ("STK", "CL", "SMART")
    assert contract_for("mcl.f") == contract_for("/MCL")
    with pytest.raises(BrokerRefused, match="ZZZ.F"):
        contract_for("ZZZ.F")


def test_the_us_dollar_in_canadian_ones():
    dollar = contract_for("USDCAD")
    assert (dollar.secType, dollar.symbol, dollar.currency) == ("CASH", "USD", "CAD")
    assert dollar.exchange == "IDEALPRO"


def test_everything_in_the_lists_but_yields_has_a_contract():
    for symbol in followed([]):
        if not re.fullmatch(r"US\d+[YR]", symbol):
            assert contract_for(symbol).symbol


def test_the_names_are_the_screens_own():
    prices = (SAMPLE.parent / "prices.ts").read_text()
    on_screen = dict(re.findall(r"^  '?([A-Z0-9.]+)'?: \{ name: '([^']+)'", prices, re.MULTILINE))
    assert set(LISTED_NAMES) == set(followed([]))  # everything in the lists
    on_screen["AMD"] = "Advanced Micro Devices"  # there it only repeats the ticker
    assert {symbol: on_screen[symbol] for symbol in LISTED_NAMES} == LISTED_NAMES


@pytest.mark.parametrize(
    "symbol, known, name, kind",
    [
        ("SPY", KnownContract(1, "STK", long_name="SPDR", stock_type="ETF"), "S&P 500", "Fund"),
        ("ZZZ", KnownContract(1, "STK", long_name="ZZZ BOND ETF", stock_type="ETF"),
         "ZZZ BOND ETF", "Fund"),
        ("ZZZ", KnownContract(1, "STK", long_name="ZED INC", stock_type="COMMON"), "Zed", "Stock"),
        ("MCL.F", KnownContract(1, "CONTFUT"), "Crude oil", "Future"),
        ("USDCAD", KnownContract(1, "CASH"), "US dollar in Canadian dollars", "Currency"),
        ("ZZZ.TO", KnownContract(1, "STK"), "ZZZ", "Stock"),
    ],
)  # fmt: skip
def test_how_a_symbol_is_listed(symbol, known, name, kind):
    assert listed(symbol, known) == Listed(symbol, name, kind, "IBKR")
