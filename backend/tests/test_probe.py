import json
import os
import re
import socket
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import create_autospec

import pytest
from ib_async import CommissionReport, Contract, Execution, Fill, PortfolioItem, Position

import invented
from app import live, probe, record, secrets
from app.broker import flex
from app.broker.flex import FlexAccount, FlexError, Flow
from app.broker.ibkr import (
    CLOSED,
    DELAYED,
    NEEDS_SUBSCRIPTION,
    OTHER_LOGIN,
    TOO_SLOW,
    Bar,
    Broker,
    BrokerRefused,
    BrokerUnavailable,
    GreekValues,
    PnLValues,
    QuoteValues,
    TwsSettings,
)
from app.engine.book import build

FIXTURES = Path(__file__).parent / "fixtures"
ACCOUNTS = ["U1000001", "U1000002"]
STARTED = date(2001, 5, 14)


def item(symbol, account, **fields):
    contract = Contract(conId=len(symbol) + 1, symbol=symbol, secType="STK", currency="CAD")
    return PortfolioItem(contract, Decimal(10), account=account, **fields)


def fill(client_id=0, when=None):
    execution = Execution(
        execId="1", time=when or datetime.now(UTC), acctNumber=ACCOUNTS[0], clientId=client_id
    )
    return Fill(Contract(symbol="AAAA"), execution, CommissionReport(), execution.time)


def daily(first: date, n=3):
    midnight = datetime(first.year, first.month, first.day, tzinfo=UTC)
    return [
        Bar(int((midnight + timedelta(days=i)).timestamp()), 1.0, 1.0, 1.0, 1.0, 5.0)
        for i in range(n)
    ]


class Market:
    """Time that passes only while the broker listens, and SPY's candles in it."""

    def __init__(self, hour=11, minute=0, day=23):
        self.time = datetime(2026, 12, day, hour, minute, 20, tzinfo=probe.NEW_YORK)
        self.late = timedelta(seconds=2)  # how long after a minute starts its candle comes
        self.stops_at = None  # after this, no more candles

    def now(self):
        return self.time

    def listen(self, seconds):
        self.time += timedelta(seconds=seconds)

    def candles(self, *_):
        come = min(self.time, self.stops_at or self.time) - self.late
        newest = int(come.timestamp()) // 60 * 60
        return [Bar(newest + 60 * i, 1.0, 1.0, 1.0, 1.0, 5.0) for i in range(-3, 1)]


@pytest.fixture
def market():
    return Market()


@pytest.fixture
def broker(market, monkeypatch):
    monkeypatch.setattr(probe, "_now", market.now)
    b = create_autospec(Broker, instance=True)
    b.connect.return_value = 7496
    b.tws_settings.return_value = TwsSettings(True, 17, True, True, "restart", "11:45 PM")
    b.history_is_delayed = False
    b.accounts.return_value = list(ACCOUNTS)
    b.account_values.side_effect = lambda a: {
        ("NetLiquidation", "CAD"): "1000.50" if a == ACCOUNTS[0] else "200",
        ("Cushion", ""): "0.85",
        ("UnrealizedPnL", "BASE"): "-2.00",
        ("AccountReady", ""): "true",
    }
    held = {ACCOUNTS[0]: [item("XIC", ACCOUNTS[0], marketPrice=Decimal("41.25"))], ACCOUNTS[1]: []}
    b.portfolio.side_effect = held.__getitem__
    b.positions.return_value = [
        Position(ACCOUNTS[0], held[ACCOUNTS[0]][0].contract, Decimal(10), Decimal(40))
    ]
    b.pnl.return_value = PnLValues(1.0, -2.0, None)
    b.fills.return_value = [fill()]
    b.quote.return_value = QuoteValues(
        bid=1, ask=2, last=1.5, kind="Live", next_dividend_date=date(2027, 3, 1), next_dividend=0.5
    )
    b.option_sample.return_value = GreekValues(
        "SPY", date(2027, 1, 15), 100, "C", 0.5, 0.2, None, None, None, 101
    )
    b.earliest.return_value = STARTED
    b.bars.side_effect = lambda c, duration, size, *a, **k: daily(STARTED)
    b.listen.side_effect = market.listen
    hold(b, invented.ACCOUNTS)
    prices(b)
    b.kept_bars.side_effect = market.candles
    b.bars_note.return_value = None
    return b


def hold(broker, *readings):
    """TWS's facts about both accounts, one reading after another. The last one goes on."""
    asked = dict.fromkeys(ACCOUNTS, 0)

    def facts(account):
        both = readings[min(asked[account], len(readings) - 1)]
        asked[account] += 1
        return answer(both[ACCOUNTS.index(account)])

    broker.facts.side_effect = facts


def prices(broker, **others):
    """A delayed price for all 33, but for these."""
    watching, usual = {}, QuoteValues(last=1.0, kind="Delayed", note=DELAYED)
    broker.watch.side_effect = lambda contracts, *_: (watching.clear(), watching.update(contracts))
    broker.watched.side_effect = lambda: {
        name: others.get(name.replace(".", "_"), usual) for name in watching
    }


class Reports:
    """Stands in for the two saved Flex reports."""

    def __init__(self, activity=None, confirms=None):
        self._activity = activity or flex.parse((FIXTURES / "flex_activity.xml").read_bytes())
        self._confirms = confirms or flex.parse((FIXTURES / "flex_confirms.xml").read_bytes())

    def activity(self):
        if isinstance(self._activity, Exception):
            raise self._activity
        return self._activity

    def confirms(self):
        return self._confirms


def answer(given):
    if isinstance(given, Exception):
        raise given
    return given


def by_key(checks):
    assert len({c.key for c in checks}) == len(checks)
    return {c.key: c for c in checks}


def results(broker, reports=None, symbols=("SPY",)):
    return by_key(probe.run(broker, reports or Reports(), list(symbols)))


def test_every_condition_is_checked(broker):
    checks = results(broker, symbols=("SPY", "/MNQ"))
    assert list(checks) == [
        "settings", "accounts", "positions", "fills", "pnl", "margin", "options", "quotes",
        "history:SPY", "history:/MNQ", "no-subscription", "dividends", "toronto",
        "day-adds-up", "many-quotes", "moving-bars",
        "flex-deposits", "flex-spread", "flex-confirms",
    ]
    failed = [c for c in checks.values() if c.status == "FAIL"]
    assert failed == []


def test_one_failing_check_never_stops_the_rest(broker):
    broker.pnl.side_effect = RuntimeError(f"surprise about {ACCOUNTS[0]}")
    broker.option_sample.side_effect = BrokerRefused("TWS did not answer in time.")
    checks = results(broker)
    assert checks["pnl"].status == checks["options"].status == "FAIL"
    assert "RuntimeError" in checks["pnl"].detail
    assert checks["options"].detail == "TWS did not answer in time."
    assert checks["quotes"].status == "PASS" and checks["flex-confirms"].status == "INFO"


def test_everything_failing_still_reports_everything():
    broken = create_autospec(Broker, instance=True)
    for name in ("tws_settings", "accounts", "account_values", "portfolio", "positions", "pnl", "fills", "quote",
                 "option_sample", "bars", "earliest", "listen", "follow_profit", "facts", "watch",
                 "watched", "keep_bars", "kept_bars", "bars_note", "drop_bars"):
        getattr(broken, name).side_effect = BrokerUnavailable("The connection was lost.")
    checks = results(broken, Reports(activity=FlexError("Expired.")))
    assert len(checks) == 18
    assert checks["accounts"].status == "FAIL"


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"read_only": False}, "Read-Only API is off"),
        ({"read_only": None}, "Read-Only API didn't arrive, so check that it is on."),
        ({"master_client_id": 1}, "Master API client ID is 1, not 17"),
        ({"master_client_id": None}, "Master API client ID didn't arrive, so check that it is 17."),
        ({"daily_pnl": False}, "Prepare DailyPnL when downloading positions\" isn't on"),
        ({"daily_pnl": None}, "positions\" didn't arrive, so check that it is on."),
        ({"localhost_only": False}, "other computers could connect"),
        ({"localhost_only": None}, "localhost only\" didn't arrive, so check that it is on."),
    ],
)
def test_a_wrong_tws_setting_fails_and_is_named(broker, change, says):
    broker.tws_settings.return_value = replace(broker.tws_settings.return_value, **change)
    check = results(broker)["settings"]
    assert check.status == "FAIL" and says in check.detail and "part A" in check.detail


def test_right_tws_settings_pass(broker):
    assert results(broker)["settings"].status == "PASS"


@pytest.mark.parametrize(
    ("end_of_day", "says"),
    [
        ("logoff", "logs off at 11:45 PM"),
        ("LogOff", "logs off at 11:45 PM"),
        ("shutdown", 'end-of-day setting is "shutdown", so check that it is Auto Restart'),
        (None, "end-of-day setting didn't arrive, so check that it is Auto Restart"),
    ],
)
def test_anything_but_a_restart_is_mentioned_but_does_not_fail(broker, end_of_day, says):
    settings = replace(broker.tws_settings.return_value, end_of_day=end_of_day)
    broker.tws_settings.return_value = settings
    check = results(broker)["settings"]
    assert check.status == "INFO" and says in check.detail


def test_a_daily_logoff_is_mentioned_beside_a_wrong_setting(broker):
    settings = replace(broker.tws_settings.return_value, read_only=False, end_of_day="logoff")
    broker.tws_settings.return_value = settings
    check = results(broker)["settings"]
    assert check.status == "FAIL" and "logs off at 11:45 PM" in check.detail


def test_total_value_is_left_for_the_user_to_compare(broker):
    check = results(broker)["accounts"]
    assert check.status == "INFO"
    assert "1,200.50 CAD" in check.detail and "IBKR Desktop" in check.detail


def test_a_missing_account_value_is_never_counted_as_zero(broker):
    broker.account_values.side_effect = lambda a: (
        {("NetLiquidation", "CAD"): "1000.50"} if a == ACCOUNTS[0] else {}
    )
    check = results(broker)["accounts"]
    assert check.status == "FAIL"
    assert "total" not in check.detail.lower()


def test_accounts_in_different_currencies_are_not_added_up(broker):
    broker.account_values.side_effect = lambda a: {
        ("NetLiquidation", "CAD" if a == ACCOUNTS[0] else "USD"): "10"
    }
    assert "different currencies" in results(broker)["accounts"].detail


def test_positions_that_disagree_fail(broker):
    broker.positions.return_value = []
    assert results(broker)["positions"].status == "FAIL"


@pytest.mark.parametrize(
    ("fills", "status", "says"),
    [
        ([fill(0), fill(0), fill(17)], "INFO", "2 from client number 0"),
        ([fill(5)], "INFO", "1 from client number 5"),
        ([fill(0)], "INFO", "only counts if Read-Only was on"),
        ([], "INFO", "Master API client ID is 17"),
        ([], "INFO", "last 7 days"),
    ],
)
def test_fills_are_reported_without_assuming(broker, fills, status, says):
    broker.fills.return_value = fills
    check = results(broker)["fills"]
    assert check.status == status and says in check.detail


def test_refused_fills_fail_with_the_reason(broker):
    broker.fills.side_effect = BrokerRefused("TWS refused this because its Read-Only setting is on.")
    assert results(broker)["fills"] == probe.Check(
        "fills",
        "Trades seen in read-only mode",
        "FAIL",
        "TWS refused this because its Read-Only setting is on.",
    )


def unrealised_in_window(broker, value, net="1000"):
    window = {} if value is None else {("UnrealizedPnL", "BASE"): value}
    broker.account_values.side_effect = lambda _: {("NetLiquidation", "CAD"): net} | window


@pytest.mark.parametrize(("sent", "window"), [(0.0, "30.00"), (40.0, "-30.00")])
def test_pnl_that_disagrees_with_the_account_window_fails(broker, sent, window):
    """TWS's first answer can be zero, or have the wrong sign."""
    unrealised_in_window(broker, window)
    broker.pnl.return_value = PnLValues(1.0, sent, None)
    check = results(broker)["pnl"]
    assert check.status == "FAIL" and "disagree" in check.detail
    assert f"{sent:,.2f} and {window}" in check.detail


def test_pnl_may_move_a_little_between_the_two_figures(broker):
    unrealised_in_window(broker, "-30.00")
    broker.pnl.return_value = PnLValues(1.0, -20.0, None)
    assert results(broker)["pnl"].status == "PASS"


def test_the_allowed_gap_grows_with_the_account(broker):
    """0.2% of its value, as for account values."""
    broker.pnl.return_value = PnLValues(1.0, 300.0, None)
    unrealised_in_window(broker, "450", net="100000")
    check = results(broker)["pnl"]
    assert check.status == "PASS" and "within 150.00 of" in check.detail
    unrealised_in_window(broker, "450", net="50000")
    assert results(broker)["pnl"].status == "FAIL"


@pytest.mark.parametrize(("sent", "window"), [(0.0, "150"), (40.0, "-30"), (-95.0, "95")])
def test_a_false_zero_or_wrong_sign_fails_in_a_large_account_too(broker, sent, window):
    unrealised_in_window(broker, window, net="100000")
    broker.pnl.return_value = PnLValues(1.0, sent, None)
    assert results(broker)["pnl"].status == "FAIL"


def test_an_empty_account_passes(broker):
    unrealised_in_window(broker, "0.00")
    broker.pnl.return_value = PnLValues(0.0, 0.0, 0.0)
    assert results(broker)["pnl"].status == "PASS"


GOOD, WRONG = PnLValues(1.0, -2.0, None), PnLValues(1.0, 400.0, None)


@pytest.mark.parametrize(
    ("first", "second", "says"),
    [
        (WRONG, GOOD, ["U***0001 400.00 and -2.00"]),
        (GOOD, WRONG, ["U***0002 400.00 and -2.00"]),
        (PnLValues(None, -2.0, None), GOOD, ["U***0001 day missing", "Prepare DailyPnL"]),
        (GOOD, PnLValues(1.0, None, None), ["unrealised missing", "Prepare DailyPnL"]),
        (PnLValues(None, None, None), WRONG, ["Prepare DailyPnL", "U***0002 400.00 and -2.00"]),
        (PnLValues(None, 400.0, None), GOOD, ["Prepare DailyPnL", "U***0001 400.00 and -2.00"]),
    ],
)
def test_one_bad_account_fails_and_every_problem_is_named(broker, first, second, says):
    broker.pnl.side_effect = lambda a: first if a == ACCOUNTS[0] else second
    check = results(broker)["pnl"]
    assert check.status == "FAIL"
    assert all(text in check.detail for text in says)


def test_a_disagreement_shows_even_if_another_account_is_unchecked(broker):
    full = {("NetLiquidation", "CAD"): "1000", ("UnrealizedPnL", "BASE"): "-2.00"}
    broker.account_values.side_effect = lambda a: full if a == ACCOUNTS[0] else {}
    broker.pnl.return_value = WRONG
    check = results(broker)["pnl"]
    assert check.status == "FAIL"
    assert "disagree" in check.detail and "couldn't be checked" in check.detail


@pytest.mark.parametrize(
    "values",
    [
        {("NetLiquidation", "CAD"): "1000", ("UnrealizedPnL", "USD"): "-2.00"},
        {("UnrealizedPnL", "BASE"): "-2.00"},
    ],
)
def test_only_the_total_in_the_accounts_own_currency_is_compared(broker, values):
    broker.account_values.side_effect = lambda _: values
    assert results(broker)["pnl"].status == "INFO"


def test_pnl_that_cannot_be_checked_is_not_a_pass(broker):
    unrealised_in_window(broker, None)
    check = results(broker)["pnl"]
    assert check.status == "INFO" and "couldn't be checked" in check.detail


def test_missing_pnl_names_the_setting(broker):
    broker.pnl.return_value = PnLValues(None, None, None)
    check = results(broker)["pnl"]
    assert check.status == "FAIL"
    assert "missing" in check.detail and "Prepare DailyPnL" in check.detail


def test_margin_falls_back_to_excess_liquidity(broker):
    broker.account_values.side_effect = lambda _: {
        ("NetLiquidation", "CAD"): "200", ("ExcessLiquidity", "CAD"): "50",
    }
    check = results(broker)["margin"]
    assert check.status == "PASS" and "25.0%" in check.detail


def test_delayed_quotes_are_not_live(broker):
    quotes = {"SPY": QuoteValues(last=1.0, kind="Live"), "QQQ": QuoteValues(last=1.0, kind="Delayed")}
    broker.quote.side_effect = lambda c, ticks="": quotes.get(c.symbol, QuoteValues())
    check = results(broker, symbols=("SPY", "QQQ", "GLD"))["quotes"]
    assert check.status == "FAIL"
    assert "Live: SPY" in check.detail and "Delayed: QQQ" in check.detail and "GLD" in check.detail


@pytest.mark.parametrize(
    ("quote", "says"),
    [
        (QuoteValues(close=8.0, kind="Live"), "Only the previous close: SPY"),
        (QuoteValues(bid=7.9, close=8.0, kind="Live"), "Only a bid or an ask: SPY"),
        (QuoteValues(kind="Live"), "No price: SPY"),
    ],
)
def test_a_live_label_without_a_current_price_is_not_live(broker, quote, says):
    broker.quote.return_value = quote
    check = results(broker)["quotes"]
    assert check.status == "FAIL" and says in check.detail and "Live" not in check.detail


def test_a_bid_and_an_ask_are_live_without_a_trade(broker):
    broker.quote.return_value = QuoteValues(bid=7.9, ask=8.1, kind="Live")
    assert results(broker)["quotes"].status == "PASS"


def test_feeds_the_plan_calls_optional_do_not_fail_the_check(broker):
    delayed = {"MNQ", "XIC"}
    broker.quote.side_effect = lambda c, ticks="": QuoteValues(
        last=1.0, kind="Delayed" if c.symbol in delayed else "Live"
    )
    check = results(broker, symbols=("SPY", "/MNQ", "XIC.TO"))["quotes"]
    assert check.status == "INFO"
    assert "Delayed: /MNQ, XIC.TO" in check.detail and "optional" in check.detail


def test_a_missing_optional_feed_does_not_excuse_a_needed_one(broker):
    broker.quote.return_value = QuoteValues(last=1.0, kind="Delayed")
    check = results(broker, symbols=("SPY", "/MNQ"))["quotes"]
    assert check.status == "FAIL" and "optional" not in check.detail


@pytest.mark.parametrize(
    "reason",
    [
        BrokerRefused(TOO_SLOW),
        BrokerRefused("IBKR does not recognise this symbol.", 200),
        BrokerRefused(OTHER_LOGIN, 10197),
        QuoteValues(last=1.0, kind="Delayed", note=OTHER_LOGIN),
        QuoteValues(close=1.0, kind="Live"),
        QuoteValues(),
    ],
)
def test_an_optional_symbol_is_only_excused_for_a_missing_feed(broker, reason):
    broker.quote.side_effect = lambda c, ticks="": answer(
        reason if c.symbol == "MNQ" else QuoteValues(last=1.0, kind="Live")
    )
    check = results(broker, symbols=("SPY", "/MNQ"))["quotes"]
    assert check.status == "FAIL" and "optional" not in check.detail


@pytest.mark.parametrize(
    "reason",
    [
        BrokerRefused(NEEDS_SUBSCRIPTION, 354),
        QuoteValues(close=1.0, kind="Delayed", note=DELAYED),
        QuoteValues(last=1.0, kind="Delayed", note=NEEDS_SUBSCRIPTION),
        QuoteValues(note=DELAYED),
        QuoteValues(kind="Delayed"),
    ],
)
def test_every_sign_of_a_missing_optional_feed_is_excused(broker, reason):
    broker.quote.side_effect = lambda c, ticks="": answer(
        reason if c.symbol == "XIC" else QuoteValues(last=1.0, kind="Live")
    )
    check = results(broker, symbols=("SPY", "XIC.TO"))["quotes"]
    assert check.status == "INFO" and "optional" in check.detail


@pytest.mark.parametrize(
    "quote", [QuoteValues(), QuoteValues(kind="Delayed"), QuoteValues(note=DELAYED)]
)
def test_silence_from_tws_is_explained(broker, quote):
    broker.quote.return_value = quote
    checks = results(broker)
    assert checks["quotes"].status == "FAIL"
    assert "Where there is no price, TWS sent none." in checks["quotes"].detail
    assert "TWS sent no price." in checks["no-subscription"].detail
    for detail in (checks["quotes"].detail, checks["no-subscription"].detail):
        assert "usual outside US market hours" in detail
        assert "is sending delayed" not in detail


def test_history_says_when_the_newest_prices_are_left_out(broker):
    assert "15 minutes" not in results(broker)["history:SPY"].detail
    broker.history_is_delayed = True
    check = results(broker)["history:SPY"]
    assert check.status == "PASS" and "newest 15 minutes" in check.detail


def test_history_without_a_known_start_asks_for_40_years_and_says_so(broker):
    """IBKR won't say when IEF starts. It accepted 40 years and refused 56."""
    broker.earliest.side_effect = BrokerRefused("Query failed")
    broker.history_is_delayed = True
    check = results(broker)["history:SPY"]
    assert broker.bars.call_args_list[0].args[1] == "40 Y"
    assert check.status == "PASS" and "the app asked for 40 years" in check.detail
    assert "newest 15 minutes" in check.detail


def test_a_known_start_over_40_years_ago_is_asked_for_in_full(broker):
    """KO starts in 1980, and IBKR accepts requests that long for it."""
    today = date.today()
    started = today - timedelta(days=46 * 365 + 100)
    broker.earliest.return_value = started
    broker.bars.side_effect = lambda c, duration, *a, **k: daily(
        max(started, today - timedelta(days=365 * int(duration.split()[0])))
    )
    check = results(broker)["history:SPY"]
    assert broker.bars.call_args_list[0].args[1] == "47 Y"
    assert check.status == "PASS" and f"from {started}" in check.detail


def test_history_asks_far_enough_back(broker):
    results(broker)
    durations = [c.args[1:3] for c in broker.bars.call_args_list if c.args[0].symbol == "SPY"]
    years = int(durations[0][0].split()[0])
    assert timedelta(days=365 * years) >= date.today() - STARTED
    assert durations[0][1] == "1 day" and durations[1][1] == "5 mins"


def test_history_that_starts_late_fails(broker):
    broker.bars.side_effect = lambda *a, **k: daily(date(2015, 1, 5))
    check = results(broker)["history:SPY"]
    assert check.status == "FAIL"
    assert "2001-05-14" in check.detail and "2015-01-05" in check.detail


def test_history_without_a_known_start_still_loads(broker):
    broker.earliest.side_effect = BrokerRefused("IBKR does not recognise this symbol.")
    assert results(broker)["history:SPY"].status == "PASS"


def test_empty_history_fails(broker):
    broker.bars.side_effect = lambda c, duration, size, *a, **k: [] if "min" in size else daily(STARTED)
    assert results(broker)["history:SPY"].status == "FAIL"


def test_a_missing_dividend_date_gives_the_reason(broker):
    broker.quote.return_value = QuoteValues(last=1.0, kind="Delayed", note="Not with delayed prices.")
    check = results(broker)["dividends"]
    assert check.status == "FAIL"
    assert "KO: no date arrived. Not with delayed prices." in check.detail


def test_the_unsubscribed_symbol_reports_both_answers(broker):
    broker.quote.side_effect = BrokerRefused("No price.")
    check = results(broker)["no-subscription"]
    assert check.status == "INFO"
    assert "No price." in check.detail and "3 daily bars" in check.detail


def test_toronto_not_held_is_skipped_and_unpriced_fails(broker):
    broker.portfolio.side_effect = lambda _: []
    assert results(broker)["toronto"].status == "SKIP"
    broker.portfolio.side_effect = lambda a: [item("XIC", a, marketPrice=Decimal(0))]
    assert results(broker)["toronto"].status == "FAIL"


# the questions for an open market


def test_a_day_that_adds_up_passes_and_prints_no_amount(broker):
    check = results(broker)["day-adds-up"]
    assert check.status == "PASS"
    assert "60 of 60 readings had every figure" in check.detail
    for name in ("margin", "TFSA", "Together"):
        assert f"{name}: day 0.00%, value 0.00%" in check.detail
    assert "shut" not in check.detail
    assert broker.facts.call_count >= 120
    assert_private(check.detail)


def assert_private(detail):
    """No account, holding, amount or count of holdings."""
    assert not re.search(r"U\*|U\d|QLD|PTON|QQQ|XIU|holdings? [0-9]|[0-9] holding", detail)
    amounts = {str(n) for n in (11_120, 9_707, 20_827, 168, 188, 3_000, 1_700)}
    assert not amounts & set(re.findall(r"\d+", detail.replace(",", "")))


@pytest.mark.parametrize(
    "book",
    [
        invented.ACCOUNTS,
        invented.with_net("U7654321", 9_726),
        invented.with_net("U7654321", 9_728),
        invented.with_net("U1234567", 11_220),
        invented.with_day("U7654321", 39),
        invented.with_day("U7654321", 41),
        invented.with_day("U1234567", 100),
        invented.changed("U1234567", day=1_000, closed_today=True),
        invented.changed("U1234567", net=12_000, closed_today=True),
    ],
)
def test_the_check_and_the_board_agree_on_what_adds_up(broker, book):
    hold(broker, book)
    doubts = build(book, invented.TODAY).account["doubts"]
    assert results(broker)["day-adds-up"].status == ("FAIL" if doubts else "PASS")


def test_a_gap_that_stays_is_told_from_one_that_comes_and_goes(broker):
    out = invented.with_day("U1234567", 168 + 111.2)  # 1% of its value
    hold(broker, out)
    check = results(broker)["day-adds-up"]
    assert check.status == "FAIL"
    assert "margin: day 1.00%, value 0.00%" in check.detail
    assert "margin's day was out in all 60 readings, so the gap stays." in check.detail
    fine = invented.ACCOUNTS
    hold(broker, *[fine] * 11, *[out] * 5, *[fine] * 4, out, fine)
    check = results(broker)["day-adds-up"]
    assert check.status == "PASS"  # none lasted as long as the board waits
    assert "margin: day 0.00% to 1.00%" in check.detail
    assert "margin's day was out in 6 of 60 readings, 5 in a row at most" in check.detail
    assert "comes and goes" in check.detail
    assert_private(check.detail)


MARGIN_OUT = invented.with_day("U1234567", 168 + 111.2)
TFSA_OUT = invented.with_net("U7654321", 9_807)
NO_VALUE = invented.with_holding(1, value=None, price=None)
NO_DAY = invented.with_holding(1, day=None)
FINE = invented.ACCOUNTS


def test_a_gap_that_lasts_as_long_as_the_board_waits_fails(broker):
    assert probe.DOUBT_LASTS is live.DOUBT_LASTS and live.DOUBT_LASTS.seconds == 30
    hold(broker, FINE, *[MARGIN_OUT] * 29, FINE)
    check = results(broker)["day-adds-up"]
    assert check.status == "PASS"
    assert "29 of 60 readings were out or missed a figure" in check.detail
    assert "29 in a row at most, for 29 seconds" in check.detail
    hold(broker, FINE, *[MARGIN_OUT] * 30, FINE)
    check = results(broker)["day-adds-up"]
    assert check.status == "FAIL" and "30 in a row at most, for 30 seconds" in check.detail
    assert "waits 30 seconds before it marks a doubt, and this lasted" in check.detail
    assert_private(check.detail)


def test_how_long_a_gap_lasts_goes_by_the_clock_not_the_count(broker, market):
    """A reading takes longer than a second when TWS is slow."""
    broker.listen.side_effect = lambda seconds: market.listen(seconds * 3)
    hold(broker, FINE, *[MARGIN_OUT] * 10, FINE)
    check = results(broker)["day-adds-up"]
    assert check.status == "FAIL" and "10 in a row at most, for 30 seconds" in check.detail


def test_gaps_that_take_turns_are_one_long_gap_as_on_the_board(broker):
    hold(broker, FINE, *[MARGIN_OUT] * 10, *[NO_VALUE] * 10, *[TFSA_OUT] * 10, FINE)
    assert results(broker)["day-adds-up"].status == "FAIL"


def test_one_reading_out_of_step_passes_and_is_still_told(broker):
    hold(broker, FINE, MARGIN_OUT, FINE)
    check = results(broker)["day-adds-up"]
    assert check.status == "PASS"
    assert "1 of 60 readings were out or missed a figure, 1 in a row at most, for 1 second." in (
        check.detail
    )
    assert "margin's day was out in 1 of 60 readings" in check.detail


@pytest.mark.parametrize("wrong", [MARGIN_OUT, NO_VALUE, NO_DAY, (None, FINE[1])])
def test_an_account_out_in_more_than_half_the_readings_fails(broker, wrong):
    hold(broker, *[wrong, FINE] * 30)
    assert results(broker)["day-adds-up"].status == "PASS"
    hold(broker, *[wrong, FINE] * 29, wrong)
    check = results(broker)["day-adds-up"]
    assert check.status == "FAIL"
    assert "More than half of the margin account's readings" in check.detail


CLOSED_ONE = invented.changed("U1234567", day=168 + 140, closed_today=True)
CLOSED_SAID = "margin: a holding was closed today, so its day can't be checked."


def test_an_account_that_closed_a_holding_today_is_checked_by_its_value_alone(broker):
    hold(broker, CLOSED_ONE)
    check = results(broker)["day-adds-up"]
    assert check.status == "PASS" and CLOSED_SAID in check.detail
    assert "60 of 60 readings had every figure" in check.detail
    assert "margin: day not checked, value 0.00%" in check.detail
    assert "TFSA: day 0.00%, value 0.00%" in check.detail
    assert "Together: day not checked, value 0.00%" in check.detail
    assert "Missing" not in check.detail and "never came" not in check.detail
    assert_private(check.detail)
    [margin, tfsa] = CLOSED_ONE
    for wrong in ((replace(margin, net=12_000), tfsa), (margin, replace(tfsa, day=95))):
        hold(broker, wrong)
        assert results(broker)["day-adds-up"].status == "FAIL"


def test_only_the_readings_after_it_was_closed_are_left_out(broker):
    hold(broker, *[MARGIN_OUT] * 29, CLOSED_ONE)
    check = results(broker)["day-adds-up"]
    assert check.status == "PASS" and CLOSED_SAID in check.detail
    assert "margin's day was out in all 29 readings" in check.detail
    hold(broker, *[MARGIN_OUT] * 30, CLOSED_ONE)
    assert results(broker)["day-adds-up"].status == "FAIL"


def test_a_figure_that_did_not_come_is_missing_though_a_holding_was_closed(broker):
    [margin, tfsa] = CLOSED_ONE
    hold(broker, (replace(margin, day=None), tfsa))
    check = results(broker)["day-adds-up"]
    assert check.status == "FAIL" and "Missing: margin's day in 60" in check.detail


def test_nothing_is_said_of_a_closed_holding_when_none_was(broker):
    assert "closed" not in results(broker)["day-adds-up"].detail


def test_a_missing_value_for_half_a_minute_fails_as_the_board_doubts_it(broker):
    assert build(NO_VALUE, invented.TODAY).account["doubts"] == ["value"]
    hold(broker, *[NO_VALUE] * 30, FINE)
    assert results(broker)["day-adds-up"].status == "FAIL"
    hold(broker, *[FINE] * 30, NO_VALUE)
    assert results(broker)["day-adds-up"].status == "FAIL"


def test_accounts_out_in_opposite_ways_cancel_out_together_and_still_fail(broker):
    margin, tfsa = invented.ACCOUNTS
    hold(broker, (replace(margin, day=margin.day + 97.07), replace(tfsa, day=tfsa.day - 97.07)))
    check = results(broker)["day-adds-up"]
    assert check.status == "FAIL"
    assert "TFSA: day 1.00%" in check.detail and "Together: day 0.00%" in check.detail


def test_a_reading_without_every_figure_is_counted_as_that(broker):
    whole, no_day = invented.ACCOUNTS, invented.with_holding(1, day=None)
    refused = (BrokerRefused(TOO_SLOW), whole[1])
    hold(broker, whole, no_day, (None, whole[1]), refused, whole)
    check = results(broker)["day-adds-up"]
    assert check.status == "PASS"
    assert "57 of 60 readings had every figure" in check.detail
    assert "Missing: margin's day in 3, margin's value in 2." in check.detail


def test_figures_that_hardly_ever_came_are_not_a_pass(broker):
    hold(broker, invented.with_holding(1, day=None))
    check = results(broker)["day-adds-up"]
    assert check.status == "FAIL" and "0 of 60 readings" in check.detail
    assert "margin: day never came" in check.detail


def test_a_refusal_every_time_gives_its_reason_and_ends(broker):
    broker.facts.side_effect = BrokerRefused("One plain reason.")
    check = results(broker)["day-adds-up"]
    assert (check.status, check.detail) == ("FAIL", "One plain reason.")
    assert broker.facts.call_count < 10


def test_an_account_worth_nothing_does_not_show_its_gap(broker):
    margin, tfsa = invented.ACCOUNTS
    hold(broker, (margin, replace(tfsa, net=0, cash=0, accrued=0, day=15, holdings=())))
    check = results(broker)["day-adds-up"]
    assert check.status == "PASS" and "TFSA: day over 100%" in check.detail
    assert "1500" not in check.detail.replace(",", "")


def test_the_day_is_checked_with_the_market_shut_too_and_says_so(broker, market):
    market.time = Market(day=27).time
    check = results(broker)["day-adds-up"]
    assert check.status == "PASS" and "The US market was shut" in check.detail


def test_the_33_are_the_shares_and_funds_in_the_made_up_lists():
    source = (Path(__file__).parents[2] / "frontend/src/sample/index.ts").read_text()
    lists = source[source.index("lists: ()") :]
    listed = re.split(r"[/-]", "/".join(re.findall(r"'([A-Z0-9./-]+)'", lists)))
    others = {"US2Y", "US10Y", "US10R", "USDCAD"}  # yields and a currency
    assert set(probe.LISTED_SYMBOLS) == set(listed) - others
    assert len(probe.LISTED_SYMBOLS) == len(set(probe.LISTED_SYMBOLS)) == 33


def test_many_prices_at_once_are_counted_by_kind(broker, market):
    prices(broker, XIU_TO=QuoteValues(bid=1, ask=2, kind="Live"))
    check = results(broker)["many-quotes"]
    assert check.status == "PASS"
    assert check.detail == (
        "33 of 33 had a current price after 15 seconds. Delayed: 32. Live: 1 (XIU.TO)."
    )
    first, last = (list(call.args[0]) for call in broker.watch.call_args_list)
    assert first == list(probe.LISTED_SYMBOLS) and last == []


def all_33(broker, **quote):
    prices(broker, **{s.replace(".", "_"): QuoteValues(**quote) for s in probe.LISTED_SYMBOLS})


@pytest.mark.parametrize("kind", ["Last at close", "Delayed, last at close", None])
def test_prices_frozen_at_the_close_are_not_current(broker, kind):
    all_33(broker, last=1.0, bid=1.0, ask=1.0, kind=kind)
    check = results(broker)["many-quotes"]
    assert check.status == "FAIL" and check.detail.startswith("0 of 33 had a current price")
    assert f"{kind or 'Unlabelled'}: 33" in check.detail


@pytest.mark.parametrize("kind", ["Live", "Delayed"])
def test_prices_that_go_to_another_login_are_not_current_and_say_so(broker, kind):
    all_33(broker, last=1.0, kind=kind, note=OTHER_LOGIN)
    check = results(broker)["many-quotes"]
    assert check.status == "FAIL" and check.detail.startswith("0 of 33 had a current price")
    assert check.detail.count(OTHER_LOGIN) == 1


PARTLY = QuoteValues(last=1.0, kind="Live", note=NEEDS_SUBSCRIPTION)


def test_a_moving_price_counts_though_part_of_it_needs_a_subscription(broker):
    """TWS says so with codes 10090 and 10091, and goes on sending the price."""
    prices(broker, SPY=PARTLY, QQQ=replace(PARTLY, kind="Delayed"))
    check = results(broker)["many-quotes"]
    assert check.status == "PASS" and check.detail.startswith("33 of 33 had a current price")
    assert check.detail.count(NEEDS_SUBSCRIPTION) == 1


@pytest.mark.parametrize(
    "quote",
    [
        replace(PARTLY, last=None, close=1.0),
        replace(PARTLY, last=None, bid=1.0),
        replace(PARTLY, kind="Last at close"),
        replace(PARTLY, kind=None),
        QuoteValues(note=NEEDS_SUBSCRIPTION),
        replace(PARTLY, note=OTHER_LOGIN),
    ],
)
def test_a_subscription_note_makes_no_old_price_count(broker, quote):
    prices(broker, SPY=quote)
    check = results(broker)["many-quotes"]
    assert check.status == "FAIL" and check.detail.startswith("32 of 33 had a current price")
    assert check.detail.count(quote.note) == 1


def test_delayed_prices_just_after_the_open_say_nothing_yet(broker, market):
    market.time = Market(hour=9, minute=31).time
    check = results(broker)["many-quotes"]
    assert check.status == "SKIP" and "after 9:50" in check.detail


@pytest.mark.parametrize(("kind", "status"), [("Delayed", "SKIP"), ("Live", "PASS")])
def test_a_delayed_price_with_a_note_is_too_early_as_well(broker, market, kind, status):
    market.time = Market(hour=9, minute=31).time
    all_33(broker, last=1.0, kind=kind, note=NEEDS_SUBSCRIPTION)
    assert results(broker)["many-quotes"].status == status


def test_live_prices_just_after_the_open_pass(broker, market):
    market.time = Market(hour=9, minute=31).time
    all_33(broker, last=1.0, kind="Live")
    assert results(broker)["many-quotes"].status == "PASS"


def test_another_login_is_a_failure_just_after_the_open_too(broker, market):
    market.time = Market(hour=9, minute=31).time
    all_33(broker, last=1.0, kind="Live", note=OTHER_LOGIN)
    check = results(broker)["many-quotes"]
    assert check.status == "FAIL" and OTHER_LOGIN in check.detail


def test_prices_that_did_not_come_fail_and_are_named(broker):
    prices(
        broker, TLT=QuoteValues(close=5, kind="Delayed"), IWM=QuoteValues(note=NEEDS_SUBSCRIPTION)
    )
    check = results(broker)["many-quotes"]
    assert check.status == "FAIL"
    assert "31 of 33" in check.detail and "None for IWM, TLT." in check.detail
    assert NEEDS_SUBSCRIPTION in check.detail


def test_toronto_without_its_feed_does_not_fail_many_prices(broker):
    prices(broker, XIU_TO=QuoteValues(note=NEEDS_SUBSCRIPTION))
    check = results(broker)["many-quotes"]
    assert check.status == "INFO" and "optional" in check.detail


def test_candles_that_go_on_moving_pass_with_their_age(broker, market):
    check = results(broker)["moving-bars"]
    assert check.status == "PASS"
    assert "started 3 times in 210 seconds" in check.detail
    assert "58 seconds before its minute ended" in check.detail
    asked = broker.keep_bars.call_args.args
    assert (asked[0], asked[1].symbol, asked[3]) == ("SPY", "SPY", "1 min")
    broker.drop_bars.assert_called_with("SPY", "1 min")


@pytest.mark.parametrize(
    ("late", "status", "says"),
    [
        (60 + 20, "PASS", "20 seconds after its minute ended"),
        (60 + 120, "FAIL", "120 seconds after its minute ended"),
        (15 * 60 + 5, "PASS", "15-minute delay"),
        (30 * 60, "FAIL", "1,740 seconds after"),
    ],
)
def test_candles_may_be_90_seconds_late_or_that_after_the_delay(broker, market, late, status, says):
    # The candles are listened for from a second before a minute starts.
    market.time = Market(hour=12).time.replace(second=54)
    market.late = timedelta(seconds=late)
    check = results(broker)["moving-bars"]
    assert check.status == status and says in check.detail


def test_candles_that_stand_still_fail(broker, market):
    market.stops_at = market.time
    check = results(broker)["moving-bars"]
    assert check.status == "FAIL" and check.detail == "No new candle came in 210 seconds."


@pytest.mark.parametrize("status", ["FAIL", "SKIP"])
def test_the_reason_tws_gives_for_no_new_candle_is_shown(broker, market, status):
    if status == "SKIP":
        market.time = Market(hour=9, minute=35).time
    market.stops_at = market.time
    broker.bars_note.return_value = OTHER_LOGIN
    check = results(broker)["moving-bars"]
    assert check.status == status and OTHER_LOGIN in check.detail


def candles_at(broker, market, *minutes):
    """An old candle, then one for each (minute it is for, second it comes), from the first look."""
    began = []

    def kept(*_):
        began.append(market.time)
        first = began[0].replace(second=0)
        come = [m for m, second in minutes if market.time >= began[0] + timedelta(seconds=second)]
        return [
            Bar(int((first + timedelta(minutes=m)).timestamp()), 1.0, 1.0, 1.0, 1.0, 5.0)
            for m in (-16, *come)
        ]

    broker.kept_bars.side_effect = kept


@pytest.mark.parametrize(
    ("minutes", "count"),
    [
        ([(0, 3)], 0),  # the minute already running, then nothing
        ([(0, 3), (1, 37)], 1),  # and one after it, then nothing
        ([(1, 37)], 1),
        ([(-15, 3), (0, 6), (1, 37)], 1),  # old ones filled in don't count for a live feed
        ([(-15, 3), (-14, 40)], 1),  # the same, 15 minutes late
    ],
)
def test_a_candle_already_running_and_one_new_one_are_not_enough(broker, market, minutes, count):
    candles_at(broker, market, *minutes)
    check = results(broker)["moving-bars"]
    assert check.status == "FAIL"
    assert f"{count} candle{'' if count == 1 else 's'} began" in check.detail


@pytest.mark.parametrize("behind", [0, 15])
def test_two_that_began_while_listening_are_enough(broker, market, behind):
    candles_at(broker, market, (-behind, 3), (1 - behind, 37), (2 - behind, 97))
    check = results(broker)["moving-bars"]
    assert check.status == "PASS" and "started 2 times" in check.detail


def test_refused_candles_do_not_spoil_the_many_prices(broker):
    broker.keep_bars.side_effect = BrokerRefused(NEEDS_SUBSCRIPTION, 162)
    checks = results(broker)
    assert checks["many-quotes"].status == "PASS"
    candles = checks["moving-bars"]
    assert (candles.status, candles.detail) == ("FAIL", NEEDS_SUBSCRIPTION)


def test_candles_that_are_stopped_do_not_spoil_the_many_prices(broker):
    broker.kept_bars.side_effect = BrokerRefused(NEEDS_SUBSCRIPTION, 354)
    checks = results(broker)
    assert checks["many-quotes"].status == "PASS"
    candles = checks["moving-bars"]
    assert (candles.status, candles.detail) == ("FAIL", NEEDS_SUBSCRIPTION)


def test_many_prices_that_break_do_not_spoil_the_candles(broker):
    broker.watch.side_effect = RuntimeError("surprise")
    checks = results(broker)
    assert (checks["many-quotes"].status, checks["moving-bars"].status) == ("FAIL", "PASS")


@pytest.mark.parametrize(
    "when", [{"day": 27}, {"day": 25}, {"hour": 9, "minute": 27}, {"day": 24, "hour": 13}]
)
def test_a_shut_market_skips_what_it_cannot_answer(broker, market, when):
    market.time = Market(**when).time
    checks = results(broker)
    for key in ("many-quotes", "moving-bars"):
        assert checks[key].status == "SKIP" and "market is shut" in checks[key].detail
    broker.watch.assert_not_called()
    broker.keep_bars.assert_not_called()


def test_candles_are_skipped_when_the_market_shuts_before_the_end(broker, market):
    market.time = Market(hour=15, minute=57).time  # the day's check takes the first minute
    checks = results(broker)
    assert (checks["many-quotes"].status, checks["moving-bars"].status) == ("PASS", "SKIP")
    broker.drop_bars.assert_called_with("SPY", "1 min")


def test_the_first_minutes_of_the_day_are_too_early_for_delayed_prices(broker, market):
    """They are still from before the open, so silence says nothing yet."""
    market.time = market.stops_at = Market(hour=9, minute=35).time
    prices(broker, TLT=QuoteValues(kind="Delayed"))
    checks = results(broker)
    for key in ("many-quotes", "moving-bars"):
        assert checks[key].status == "SKIP" and "after 9:50" in checks[key].detail


def test_each_wait_is_said_before_it_starts(broker, tmp_path, capsys):
    probe.main(["--skip-flex", "--symbols", "SPY"], make_broker=lambda: broker, out_dir=tmp_path)
    shown = capsys.readouterr().out
    lines = r"^(WAIT|PASS)  (?:.*? (\d+) seconds|Day and|Many|Candles)"
    said = re.findall(lines, shown, re.MULTILINE)
    assert said == [
        ("WAIT", "60"), ("PASS", ""), ("WAIT", "15"), ("PASS", ""), ("WAIT", "195"), ("PASS", ""),
    ]  # fmt: skip


# Flex


def test_deposits_explain_the_jumps(broker):
    check = results(broker)["flex-deposits"]
    assert check.status == "PASS"
    assert "2026-02-04" in check.detail and "2,100.00" in check.detail


def valued(*totals, flows=(), account=ACCOUNTS[0], first=3):
    """An account worth these totals on days in a row, and (day, amount, kind) for its flows."""
    return FlexAccount(
        account,
        "CAD",
        [(date(2026, 2, first + i), Decimal(str(total))) for i, total in enumerate(totals)],
        [Flow(date(2026, 2, d), Decimal(a), kind) for d, a, kind in flows],
        [],
    )


def deposits(broker, *activity):
    """The deposits check, when TWS lists only the accounts in the report."""
    broker.accounts.return_value = [a.account for a in activity]
    return results(broker, Reports(activity=list(activity)))["flex-deposits"]


def test_an_account_the_report_leaves_out_fails(broker):
    only_one = [valued(1000, 2000, flows=[(4, 1000, "deposit")])]
    check = results(broker, Reports(activity=only_one))["flex-deposits"]
    assert check.status == "FAIL" and "leaves out U***0002" in check.detail


def test_an_account_without_daily_values_fails(broker):
    check = deposits(
        broker,
        valued(1000, 2000, flows=[(4, 1000, "deposit")]),
        valued(account=ACCOUNTS[1]),
    )
    assert check.status == "FAIL" and "no daily values for U***0002" in check.detail


def test_the_dates_covered_are_given_for_each_account(broker):
    check = deposits(
        broker,
        valued(1000, 2000, flows=[(4, 1000, "deposit")]),
        valued(5, 5, 5, account=ACCOUNTS[1], first=9),
    )
    assert check.status == "PASS"
    assert "U***0001 covers 2026-02-03 to 2026-02-04" in check.detail
    assert "U***0002 covers 2026-02-09 to 2026-02-11" in check.detail


def test_accounts_that_cannot_be_compared_are_not_a_pass(broker):
    broker.accounts.side_effect = BrokerUnavailable("The connection was lost.")
    activity = [valued(1000, 2000, flows=[(4, 1000, "deposit")])]
    check = results(broker, Reports(activity=activity))["flex-deposits"]
    assert check.status == "INFO" and "TWS didn't list" in check.detail


def test_a_jump_that_does_not_match_the_money_that_day_fails(broker):
    check = deposits(broker, valued(1000, 2000, flows=[(4, 400, "deposit")]))
    assert check.status == "FAIL"
    assert "value changed 1,000.00, money in or out 400.00 (doesn't match)" in check.detail


@pytest.mark.parametrize("totals", [(1000, 840), (1000, 2000)])
def test_a_jump_with_no_money_near_it_is_for_the_user_to_judge(broker, totals):
    check = deposits(broker, valued(*totals))
    assert check.status == "INFO"
    assert "no money is listed near it" in check.detail


def test_a_market_move_beside_a_trivial_flow_is_for_the_user_to_judge(broker):
    check = deposits(broker, valued(1000, 800, flows=[(4, 10, "deposit")]))
    assert check.status == "INFO" and "nothing listed near it matches" in check.detail


def test_changes_too_small_to_matter_are_left_out(broker):
    check = deposits(broker, valued(0, "0.01", "0.02", 15))
    assert check.status == "INFO"
    assert "0.01" not in check.detail
    assert "nothing to explain" in check.detail and "under 20.00" in check.detail


@pytest.mark.parametrize(
    ("totals", "dated"),
    [((1000, 2000, 2000), 5), ((1000, 1000, 2000), 4), ((1000, 2000), 3), ((1000, 2000), 5)],
)
def test_a_deposit_dated_a_day_off_is_pointed_out(broker, totals, dated):
    check = deposits(broker, valued(*totals, flows=[(dated, 1000, "deposit")]))
    assert check.status == "INFO"
    assert f"a deposit of 1,000.00 dated 2026-02-0{dated} fits it" in check.detail


def test_a_position_that_left_a_day_off_reads_as_a_transfer(broker):
    check = deposits(broker, valued(2000, 1000, 1000, flows=[(5, -1000, "position out")]))
    assert "a transfer of 1,000.00 dated 2026-02-05 fits it" in check.detail


def test_a_neighbouring_deposit_is_not_used_twice(broker):
    """Two jumps and one deposit: the second jump is not explained by the first one's money."""
    check = deposits(broker, valued(1000, 2000, 3000, flows=[(4, 1000, "deposit")]))
    assert check.status == "INFO"
    assert "fits it" not in check.detail and "no money is listed near it" not in check.detail
    assert "2026-02-05: value changed 1,000.00, money in or out 0.00 (nothing" in check.detail


def test_a_large_deposit_does_not_explain_a_small_jump_beside_it(broker):
    check = deposits(broker, valued(1000, 1200, 11200, flows=[(5, 10000, "deposit")]))
    assert check.status == "INFO" and "fits it" not in check.detail


def test_the_same_amount_twice_in_a_day_is_pointed_out(broker):
    twice = [(4, 1000, "deposit"), (4, 1000, "transfer")]
    both_real = deposits(broker, valued(1000, 3000, flows=twice))
    assert both_real.status == "INFO"
    assert "1,000.00 is listed 2 times on 2026-02-04 (deposit, transfer)" in both_real.detail
    one_repeated = deposits(broker, valued(1000, 2000, flows=twice))
    assert one_repeated.status == "FAIL" and "listed 2 times" in one_repeated.detail
    # Also when it's too small to make the value jump.
    assert "listed 2 times" in deposits(broker, valued(90000, 92000, flows=twice)).detail


def test_a_position_moved_out_is_pointed_out(broker):
    check = deposits(broker, valued(9000, 9500, flows=[(4, -500, "position out")]))
    assert check.status == "INFO"
    assert "worth 500.00 moved out on 2026-02-04" in check.detail and "short" in check.detail


def test_a_spread_by_order_number_passes(broker):
    check = results(broker)["flex-spread"]
    assert check.status == "PASS" and "BBBB" in check.detail


def test_a_spread_only_matched_by_minute_is_not_a_pass(broker):
    xml = (FIXTURES / "flex_activity.xml").read_bytes().replace(b'ibOrderID="502"', b'ibOrderID=""')
    assert results(broker, Reports(activity=flex.parse(xml)))["flex-spread"].status == "INFO"


def test_a_confirmation_minutes_after_the_trade_passes(broker):
    midnight = datetime.now(probe.NEW_YORK).replace(hour=0, minute=0, second=0, microsecond=0)
    traded = max(datetime.now(UTC) - timedelta(minutes=5), midnight)  # still today just after it
    broker.fills.return_value = [fill(when=traded)]
    row = flex.parse((FIXTURES / "flex_confirms.xml").read_bytes())
    row[0].trades[:] = [
        flex.FlexTrade(traded, "AAAA", "AAAA", "STK", Decimal(1), Decimal(1), "1", "")
    ]
    assert results(broker, Reports(confirms=row))["flex-confirms"].status == "PASS"


def test_an_earlier_days_trade_is_not_missing_from_todays_confirmations(broker):
    """TWS sends a week of trades, but the confirmations report only covers today."""
    broker.fills.return_value = [fill(when=datetime.now(UTC) - timedelta(days=2))]
    row = flex.parse((FIXTURES / "flex_confirms.xml").read_bytes())
    row[0].trades.clear()
    check = results(broker, Reports(confirms=row[:1]))["flex-confirms"]
    assert check.status == "INFO"
    assert "isn't in the report yet" not in check.detail
    assert "Run this again within 15 minutes of a trade" in check.detail


def test_no_flex_is_skipped(broker):
    checks = by_key(probe.run(broker, None, ["SPY"]))
    assert {checks[k].status for k in ("flex-deposits", "flex-spread", "flex-confirms")} == {"SKIP"}


@pytest.fixture
def keychain(monkeypatch):
    saved: dict[str, str] = {}
    monkeypatch.setattr(secrets.keyring, "get_password", lambda _service, name: saved.get(name))
    return saved


def test_nothing_saved_means_no_reports(keychain):
    assert probe.saved_flex() is None


def test_saved_reports_are_fetched_with_the_saved_token(keychain, monkeypatch):
    keychain |= {secrets.FLEX_TOKEN: "not-a-real-token", secrets.ACTIVITY_QUERY: "123"}
    asked = []

    def get(url, params):
        asked.append((url.rsplit("/", 1)[1], params["t"], params["q"]))
        if url.endswith("SendRequest"):
            return b"<FlexStatementResponse><ReferenceCode>9</ReferenceCode></FlexStatementResponse>"
        return (FIXTURES / "flex_activity.xml").read_bytes()

    monkeypatch.setattr(
        record, "FlexClient", lambda token: flex.FlexClient(token, get=get, sleep=lambda _: None)
    )
    reports = probe.saved_flex()
    assert [a.account for a in reports.activity()] == ACCOUNTS
    assert asked == [
        ("SendRequest", "not-a-real-token", "123"),
        ("GetStatement", "not-a-real-token", "9"),
    ]
    with pytest.raises(FlexError, match="No query ID is saved for trade confirmations"):
        reports.confirms()


def test_a_report_is_only_fetched_once_even_when_it_fails():
    client = create_autospec(flex.FlexClient, instance=True)
    client.fetch.side_effect = FlexError("Expired.")
    reports = probe.FlexReports(client, "1", "2")
    for _ in range(2):
        with pytest.raises(FlexError, match="Expired"):
            reports.activity()
    client.fetch.assert_called_once_with("1")


# running it


def test_main_masks_accounts_on_screen_and_on_disk(broker, tmp_path, capsys):
    broker.option_sample.side_effect = RuntimeError(f"{ACCOUNTS[1]} and DU7654321")
    code = probe.main(
        ["--symbols", "SPY"],
        make_broker=lambda: broker,
        load_flex=Reports,
        out_dir=tmp_path / "a" / "probe",
    )
    assert code == 1
    (saved,) = (tmp_path / "a" / "probe").iterdir()
    shown = capsys.readouterr().out
    for text in (shown, saved.read_text()):
        assert "U***0001" in text and "DU***4321" in text
        assert not any(a in text for a in [*ACCOUNTS, "DU7654321", "1000001", "1000002"])
    report = json.loads(saved.read_text())
    assert report["port"] == 7496
    assert {"key", "title", "status", "detail"} == set(report["checks"][0])
    assert saved.stat().st_mode & 0o077 == 0
    broker.disconnect.assert_called_once()


def test_main_passes_when_nothing_failed(broker, tmp_path):
    assert probe.main(
        ["--skip-flex"], make_broker=lambda: broker, load_flex=pytest.fail, out_dir=tmp_path
    ) == 0


def test_main_uses_the_port_it_is_given(broker, tmp_path):
    probe.main(["--port", "7500", "--skip-flex", "--symbols", "SPY"],
               make_broker=lambda: broker, out_dir=tmp_path)
    broker.connect.assert_called_once_with(ports=(7500,))


def test_held_shares_are_added_to_the_usual_symbols(broker):
    assert probe.symbols_to_check(broker)[-1] == "XIC.TO"
    broker.positions.side_effect = BrokerRefused("no")
    assert probe.symbols_to_check(broker) == list(probe.USUAL_SYMBOLS)


def test_tws_closed_is_one_sentence_and_exit_code_2(broker, tmp_path, capsys):
    broker.connect.side_effect = BrokerUnavailable(CLOSED)
    code = probe.main([], make_broker=lambda: broker, load_flex=pytest.fail, out_dir=tmp_path / "x")
    out = capsys.readouterr()
    assert code == 2
    assert out.out == CLOSED + "\n" and out.err == ""
    assert not (tmp_path / "x").exists()


def test_the_real_command_with_nothing_listening():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    done = subprocess.run(
        [sys.executable, "-m", "app.probe", "--port", str(port)],
        cwd=Path(__file__).parents[1], capture_output=True, text=True, timeout=60,
        env={**os.environ, "PYTHONDEVMODE": "1"},
    )
    assert (done.returncode, done.stdout, done.stderr) == (2, CLOSED + "\n", "")
