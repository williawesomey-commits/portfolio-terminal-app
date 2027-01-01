"""The market reader's turns, and the two readers together. No test connects to anything."""

import logging
import threading
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from unittest.mock import create_autospec

import pytest

import invented
from app.broker.ibkr import (
    CLOSED,
    CUT_OFF,
    IN_USE,
    OTHER_LOGIN,
    TOO_SLOW,
    Bar,
    Broker,
    BrokerRefused,
    BrokerUnavailable,
    KnownContract,
    ModelGreeks,
    QuoteValues,
)
from app.engine.book import build
from app.live import AccountReader, Hub
from app.market_days import NEW_YORK
from app.markets.plan import MOST_ASKED
from app.markets.reader import SLEPT, WENT_WRONG, MarketReader, Markets, Watching
from app.markets.shared import CONNECTING, SILENT
from app.snapshot import assemble
from app.store import Store
from test_live import Clock, give

HELD = [h for account in invented.ACCOUNTS for h in account.holdings]
GREEKS = ModelGreeks(0.6, -0.1, 0.21, 520.0)


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK)


def day(text, close, **prices):
    midnight = int(datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp())
    ends = {"open": close, "high": close, "low": close} | prices
    return Bar(midnight, ends["open"], ends["high"], ends["low"], close, 7)


def candle(text, close):
    return Bar(int(at(text).timestamp()), close, close, close, close, 7)


DAYS = [day("2026-12-23", 100.0), day("2026-12-24", 102.0)]


class Tws:
    """A fake Broker that knows every symbol, and what it was asked."""

    def __init__(self, clock):
        self.clock = clock
        self.days, self.candles, self.prices, self.fails = {}, {}, {}, {}
        self.adjusted = {}  # the days with dividends taken off, where they aren't the same
        self.asked, self.following, self.ticks = [], {}, {}
        self.ids = {}
        self.greeks, self.note = GREEKS, None
        self.dividend, self.dividend_after = None, 0  # and how many seconds IBKR takes
        self.only_at_listing = False  # nothing is said of dividends anywhere else
        self.no_price_with_dividends = False
        self.since = {}  # when each stream was asked for as it is now
        self.silent_since, self.last_tick = None, {}  # of everything, and by name
        self.currencies = {}  # of a held share, by symbol
        self.broker = create_autospec(Broker, instance=True)
        self.broker.look_up.side_effect = self.look_up
        self.broker.bars.side_effect = self.bars
        self.broker.watch.side_effect = self.watch
        self.broker.watched.side_effect = self.watched
        self.broker.quote.side_effect = AssertionError("it holds the turn")
        self.broker.farms_whole_since = lambda: self.farms
        self.farms = datetime.min.replace(tzinfo=UTC)
        self.broker.farms_lost_at = lambda: self.farms_lost
        self.farms_lost = ()

    def _name(self, contract):
        return self.ids.get(contract.conId) or contract.symbol

    def _maybe_fail(self, what, symbol):
        self.asked.append((what, symbol))
        if error := self.fails.get((what, symbol)):
            raise error

    def look_up(self, contract):
        symbol, currency = contract.symbol, contract.currency
        if contract.conId:  # a share held
            symbol = {1: "QLD", 2: "PTON", 4: "XIU"}.get(contract.conId, "ZZZ")
            currency = self.currencies.get(symbol, "CAD" if symbol == "XIU" else "USD")
        self._maybe_fail("contract", symbol)
        con_id = contract.conId or 1000 + len(self.ids)
        self.ids[con_id] = symbol
        return KnownContract(
            con_id, contract.secType, symbol, currency, primary="ARCA", stock_type="ETF"
        )

    def bars(self, contract, duration, size, what=None):
        symbol = self._name(contract)
        if what is not None:
            self._maybe_fail(what, symbol)
            return self.adjusted.get(symbol, self.days.get(symbol, DAYS))
        self._maybe_fail("days" if size == "1 day" else f"candles {duration}", symbol)
        found = self.days if size == "1 day" else self.candles
        return found.get(symbol, DAYS if size == "1 day" else [])

    def watch(self, contracts, ticks=None):
        was = {n: (c.conId, c.exchange, self.ticks.get(n)) for n, c in self.following.items()}
        self.following, self.ticks = dict(contracts), dict(ticks or {})
        for name, c in contracts.items():
            if (c.conId, c.exchange, self.ticks.get(name)) != was.get(name):
                self.since[name] = self.clock()
                if name in self.ticks:
                    self.asked.append((f"456 {c.exchange}", name))

    def with_dividend(self, name, q):
        """TWS answers only a stream that was asked for with this figure."""
        if name not in self.ticks:
            return q
        if self.no_price_with_dividends:
            q = QuoteValues()
        is_late = (self.clock() - self.since[name]).total_seconds() < self.dividend_after
        if is_late or (self.only_at_listing and self.following[name].exchange == "SMART"):
            return q
        when, amount = self.dividend or (None, None)
        return replace(q, next_dividend_date=when, next_dividend=amount, has_dividends=True)

    def watched(self):
        found = {}
        for name in self.following:
            now = self.last_tick.get(name) or self.silent_since or self.clock()
            if name in self.prices:
                price = self.prices[name] + (self.following[name].exchange == "ARCA")
                late = now - timedelta(minutes=15)  # as if each tick were a trade
                q = QuoteValues(last=price, traded_at=late, heard_at=now, kind="Delayed")
            elif isinstance(name, int):
                q = QuoteValues(12, 13, kind="Delayed", heard_at=now, greeks=self.greeks)
            else:
                q = QuoteValues()
            if self.note:
                q = QuoteValues(last=q.last, traded_at=q.traded_at, heard_at=now, note=self.note)
            found[name] = self.with_dividend(name, q)
        return found


class Rig:
    def __init__(self, store, text="2026-12-28T10:00", watching=Watching(), held=()):
        self.clock = Clock(text)
        self.store, self.tws = store, Tws(self.clock)
        self.markets = Markets(self.clock)
        self.markets.hold(held)
        self.made = 0
        self.reader = MarketReader(
            self.markets, store, self.make, now=self.clock, monotonic=self.clock.awake
        )
        self.reader.watch(watching)

    def make(self):
        self.made += 1
        return self.tws.broker

    def turns(self, count=1):
        for _ in range(count):
            self.reader.step()

    def settle(self):
        """Until there is nothing to ask for."""
        for _ in range(400):
            self.reader.step()
            if not self.reader._is_busy:
                return
        raise AssertionError("it never came to rest")


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "t.sqlite")
    yield store
    store.close()


@pytest.fixture
def markets(store):
    """Markets at some time, with two days stored and these prices followed."""

    def at_time(now, ticks=None):
        store.keep_bars("SPY", "Day", DAYS)
        rig = Rig(store, now)
        rig.tws.prices = ticks or {}
        if ticks:
            rig.settle()
        else:
            rig.reader._memory.recall(Watching())  # before TWS has said anything
        return rig.markets

    return at_time


# the brief's


def test_sunday_shows_the_last_session(markets):
    quote = markets(now="2026-12-27T14:00").quotes()["SPY"]
    assert quote == {"last": 102.0, "before": 100.0, "stale": False}


def test_monday_before_a_price_is_stale(markets):
    quote = markets(now="2026-12-28T09:31").quotes()["SPY"]
    assert quote == {"last": 102.0, "before": 102.0, "stale": True}


def test_a_price_moves_todays_candle(markets):
    m = markets(now="2026-12-28T10:00", ticks={"SPY": 103.0})
    assert m.quotes()["SPY"] == {"last": 103.0, "before": 102.0, "stale": False}
    assert m.bars("SPY", "Day")[-1].close == 103.0 == m.bars("SPY", "Week")[-1].close


# connecting


def test_it_has_a_connection_of_its_own(store):
    rig = Rig(store)
    rig.turns()
    rig.tws.broker.connect.assert_called_once_with(client_id=18)


@pytest.mark.parametrize("problem", [CUT_OFF, IN_USE.format(client_id=18)])
def test_a_lost_link_is_tried_again_and_the_prices_get_old(store, problem, caplog):
    rig = Rig(store)
    rig.tws.prices = {"SPY": 103.0}
    rig.settle()
    assert rig.markets.paused() is None
    rig.tws.broker.listen.side_effect = BrokerUnavailable(problem)
    with caplog.at_level(logging.ERROR):
        rig.turns()
        rig.clock.forward(1)
        rig.turns()
        assert rig.made == 1
        rig.clock.forward(15)
        rig.turns()
    assert rig.made == 2
    assert len(caplog.records) == 1  # said once
    assert rig.markets.paused() == problem
    assert rig.markets.quotes()["SPY"] == {"last": 103.0, "before": 102.0, "stale": True}

    rig.tws.broker.listen.side_effect = None
    rig.clock.forward(15)
    rig.turns(2)
    assert rig.markets.paused() is None
    assert not rig.markets.quotes()["SPY"]["stale"]


def test_a_fault_says_only_its_type_and_place(store, caplog):
    rig = Rig(store)
    rig.tws.broker.watched.side_effect = ValueError("QLD 100")
    with caplog.at_level(logging.ERROR):
        rig.turns()
    assert "ValueError" in caplog.text and "QLD" not in caplog.text
    assert rig.markets.paused() == WENT_WRONG


def test_after_a_sleep_it_connects_again(store):
    rig = Rig(store)
    rig.settle()
    rig.clock.sleep(3600)
    rig.turns()
    assert rig.markets.paused() == SLEPT
    rig.clock.forward(15)
    rig.turns()
    assert rig.made == 2


def test_a_price_another_login_took_is_old_and_asked_for_again(store):
    rig = Rig(store)
    rig.tws.prices = {"SPY": 103.0}
    rig.settle()
    rig.tws.note = OTHER_LOGIN
    rig.turns()
    assert rig.markets.paused() == OTHER_LOGIN
    assert rig.markets.quotes()["SPY"] == {"last": 103.0, "before": 102.0, "stale": True}
    watch = rig.tws.broker.watch
    watch.reset_mock()
    rig.turns(5)
    assert sum(call.args == ({},) for call in watch.call_args_list) == 1  # not at every turn


# look-ups


def test_a_refused_symbol_is_not_asked_again_that_day(store):
    rig = Rig(store, watching=Watching(symbols=("ZZZ",)))
    rig.tws.fails["contract", "ZZZ"] = BrokerRefused("IBKR has no such symbol.", 200)
    rig.settle()
    assert rig.markets.refused() == {"ZZZ": "IBKR has no such symbol."}
    rig.clock.forward(3600)
    rig.settle()
    assert rig.tws.asked.count(("contract", "ZZZ")) == 1
    rig.clock.set("2026-12-29T10:00")
    rig.turns()  # it has slept
    rig.clock.forward(20)
    rig.settle()
    assert rig.tws.asked.count(("contract", "ZZZ")) == 2


def test_the_apps_own_refusal_is_one_too(store):
    rig = Rig(store, watching=Watching(symbols=("ZZZ.F",)))
    rig.settle()
    assert "ZZZ.F" in rig.markets.refused()


def test_a_look_up_that_hangs_is_not_a_refusal_and_holds_up_no_price(store):
    for symbol in ("SPY", "QQQ"):
        store.keep_contract(symbol, KnownContract(5, "STK", symbol, "USD"), date(2026, 12, 28))
    rig = Rig(store)
    rig.tws.prices = {"SPY": 103.0}
    rig.tws.broker.look_up.side_effect = BrokerRefused(TOO_SLOW)
    rig.tws.ids = {5: "SPY"}
    rig.settle()
    assert rig.markets.refused() == {}
    assert rig.markets.paused() is None
    assert rig.markets.quotes()["SPY"]["last"] == 103.0
    assert rig.tws.broker.look_up.call_count == 1
    rig.clock.forward(59)
    rig.settle()
    assert rig.tws.broker.look_up.call_count == 1
    rig.clock.forward(1)
    rig.settle()
    assert rig.tws.broker.look_up.call_count == 2  # another symbol this time
    first, second = (call.args[0].symbol for call in rig.tws.broker.look_up.call_args_list)
    assert first != second


def test_contracts_are_remembered(store):
    Rig(store).settle()
    again = Rig(store)
    again.tws.ids = {k.con_id: s for s, (k, _) in store.contracts().items()}
    again.settle()
    assert not [ask for ask in again.tws.asked if ask[0] == "contract"]


# candles


def test_only_finished_days_are_stored(store):
    rig = Rig(store)
    rig.tws.days["SPY"] = [*DAYS, day("2026-12-28", 104.0)]
    rig.tws.prices = {"QQQ": 103.0}  # prices do come, but none of SPY yet
    rig.settle()
    assert store.bars("SPY", "Day") == DAYS
    assert rig.markets.bars("SPY", "Day")[-1].close == 104.0
    assert rig.markets.quotes()["SPY"] == {"last": 104.0, "before": 102.0, "stale": False}


def test_a_rewritten_past_is_fetched_whole_and_its_intraday_cleared(store):
    store.keep_bars("SPY", "Day", DAYS)
    store.keep_bars("SPY", "1h", [candle("2026-12-24T10:00", 100.0)])
    rig = Rig(store)
    halves = [day("2026-12-23", 50.0), day("2026-12-24", 51.0)]
    rig.tws.days["SPY"] = halves
    rig.settle()
    durations = [
        call.args[1] for call in rig.tws.broker.bars.call_args_list if call.args[0].symbol == "SPY"
    ]
    # Once for what is missing, once for all of it, and then both series for its dividends.
    assert durations == ["4 D", "5 Y", "5 Y", "5 Y"]
    assert store.bars("SPY", "Day") == halves
    assert store.bars("SPY", "1h") == []


def test_a_watched_chart_is_whole_first_and_then_two_hours(store):
    rig = Rig(store, watching=Watching(bars=(("SPY", "5m"),)))
    rig.tws.candles["SPY"] = [candle("2026-12-28T09:30", 100.0), candle("2026-12-28T09:40", 101.0)]
    rig.settle()
    rig.clock.forward(60)
    rig.tws.candles["SPY"] = [candle("2026-12-28T09:40", 109.0), candle("2026-12-28T09:45", 102.0)]
    rig.settle()
    asked = [what for what, symbol in rig.tws.asked if symbol == "SPY" and "candles" in what]
    assert asked == ["candles 12 D", "candles 7200 S"]
    # The first of the two hours can be half a candle, so the whole one from before stays.
    assert [b.close for b in rig.markets.bars("SPY", "5m")] == [100.0, 101.0, 102.0]
    assert store.bars("SPY", "5m") == rig.markets.bars("SPY", "5m")


def test_an_eleventh_chart_is_dropped(store):
    charts = tuple((symbol, "5m") for symbol in ("SPY", "QQQ", "IWM", "RSP", "VT", "EEM", "GLD",
                                                 "USO", "TLT", "XLK"))  # fmt: skip
    rig = Rig(store, watching=Watching(bars=charts))
    rig.turns()
    rig.reader.watch(Watching(bars=(*charts, ("LQD", "5m"))))
    rig.settle()
    asked = {symbol for what, symbol in rig.tws.asked if "candles" in what}
    assert "LQD" in asked and "SPY" not in asked


def test_a_refused_chart_waits_an_hour_and_keeps_its_candles(store):
    kept = [candle("2026-12-28T09:30", 1.0)]
    store.keep_bars("SPY", "5m", kept)
    rig = Rig(store, watching=Watching(bars=(("SPY", "5m"),)))
    rig.tws.fails["candles 7200 S", "SPY"] = BrokerRefused("Too many requests.", 162)
    rig.settle()
    rig.clock.forward(300)
    rig.settle()
    assert rig.tws.asked.count(("candles 7200 S", "SPY")) == 1
    assert rig.markets.bars("SPY", "5m") == kept
    assert rig.markets.trouble("SPY", "5m") == "Too many requests."


def test_what_changed(store):
    rig = Rig(store, watching=Watching(bars=(("SPY", "Day"),)))
    rig.tws.prices = {"SPY": 103.0}
    rig.settle()
    seen, first = rig.markets.changed(0)
    assert {(s, f) for s, f, *_ in first} >= {("SPY", "Day"), ("SPY", "Week")}
    assert rig.markets.changed(seen) == (seen, [])
    rig.tws.prices = {"SPY": 104.0}
    rig.turns()
    _, moved = rig.markets.changed(seen)
    assert not any(is_whole for *_, is_whole in moved)
    moved = {(s, f): bars for s, f, bars, _ in moved}
    assert [b.close for b in moved["SPY", "Day"]] == [104.0]
    assert [b.close for b in moved["SPY", "Week"]] == [104.0]
    only = {("SPY", "Week"), ("SPY", "5m"), ("ZZZ", "Day")}
    number, found = rig.markets.changed(seen, only)
    assert [(s, f) for s, f, *_ in found] == [("SPY", "Week")]
    assert rig.markets.changed(seen, set()) == (number, [])


def test_what_is_listed_says_whose_it_is(store):
    rig = Rig(store)
    rig.settle()
    rig.markets.keep("US10Y", "Day", DAYS)
    today = date(2026, 12, 28)
    snapshot = assemble(
        build((), today), [], [], rig.clock(), today, "live", markets=rig.markets
    )
    sources = {x["symbol"]: x["from"] for x in snapshot["listed"]}
    assert (sources["SPY"], sources["US10Y"]) == ("IBKR", "US Treasury")


def test_a_store_that_fails_stops_no_price(store, caplog):
    rig = Rig(store)
    rig.tws.prices = {"SPY": 103.0}
    store.close()
    with caplog.at_level(logging.ERROR):
        rig.settle()
    assert rig.markets.quotes()["SPY"]["last"] == 103.0
    assert len(caplog.records) == 1


# options and dividends


def test_option_figures(store):
    rig = Rig(store, held=HELD)
    rig.settle()
    assert rig.markets.greeks() == {3: (0.6, -0.1, 520.0)}
    rig.reader._pause(CUT_OFF)
    rig.clock.forward(3 * 60)
    assert rig.markets.greeks()
    rig.clock.forward(1)
    assert rig.markets.greeks() == {}


def test_a_delta_that_has_not_come_is_not_one(store):
    rig = Rig(store, held=HELD)
    rig.tws.greeks = ModelGreeks(None, -0.1, 0.2, 520.0)
    rig.settle()
    assert rig.markets.greeks() == {}


def test_option_marks_are_saved_once_a_day(store):
    rig = Rig(store, "2026-12-28T16:13", held=HELD)
    rig.settle()
    monday = date(2026, 12, 28)
    assert store.option_marks(monday) == []
    rig.clock.forward(120)
    rig.turns()
    [mark] = store.option_marks(monday)
    assert (mark.con_id, mark.price, mark.implied_vol, mark.delta, mark.under) == (
        3, 12.5, 0.21, 0.6, 520.0,
    )  # fmt: skip
    rig.tws.greeks = None
    rig.clock.forward(60)
    rig.turns()
    assert store.option_marks(monday) == [mark]

    later = Rig(store, "2026-12-28T20:00", held=HELD)  # the app was started again
    later.tws.greeks = None
    later.settle()
    later.clock.forward(60)
    later.turns()
    assert store.option_marks(monday) == [mark]


def test_a_day_without_an_option_price_is_saved_as_missing(store):
    rig = Rig(store, "2026-12-28T16:13", held=HELD)
    rig.tws.watched = dict
    rig.tws.broker.watched.side_effect = lambda: {3: QuoteValues()}
    rig.settle()
    rig.clock.forward(120)
    rig.turns()
    [mark] = store.option_marks(date(2026, 12, 28))
    assert (mark.price, mark.implied_vol, mark.delta, mark.under) == (None,) * 4


def dividends_asked(rig):
    return [ask for ask in rig.tws.asked if ask[0].startswith("456")]


def seconds(rig, count):
    """As many turns, one a second, as when there is nothing to ask for."""
    for _ in range(count):
        rig.clock.forward(1)
        rig.turns()


def holding_shares(store, *con_ids, **more):
    """At rest, with only these held, so that only their dividends are asked for."""
    rig = Rig(store, held=[h for h in HELD if h.con_id in con_ids])
    rig.tws.prices = {"SPY": 103.0, "QLD": 55.0, "PTON": 8.0}
    for name, value in more.items():
        setattr(rig.tws, name, value)
    rig.settle()
    return rig


def test_dividends_are_asked_for_once_a_day(store):
    rig = holding_shares(store, 1, 2, 4, dividend=(date(2027, 1, 15), 0.25))
    seconds(rig, 10)
    asked = [("456 SMART", "QLD"), ("456 SMART", "PTON"), ("456 SMART", "XIU.TO")]
    assert dividends_asked(rig) == asked
    assert set(rig.markets.dividends()) == {"QLD", "PTON", "XIU.TO"}
    assert rig.markets.dividends()["QLD"] == (date(2027, 1, 15), 0.25)
    assert "QLD" in rig.tws.following and not rig.tws.ticks  # as before it was asked
    rig.clock.forward(3600)
    rig.settle()
    seconds(rig, 10)
    assert dividends_asked(rig) == asked
    rig.reader._awake_at = at("2026-12-29T10:00"), rig.clock.awake() + 23 * 3600
    rig.clock.set("2026-12-29T10:00")
    seconds(rig, 1)
    rig.settle()
    seconds(rig, 10)
    assert len(dividends_asked(rig)) == 6


def test_a_late_dividend_holds_nothing_up_and_is_taken(store):
    rig = holding_shares(store, 1, dividend=(date(2027, 1, 15), 0.25), dividend_after=8)
    seconds(rig, 3)
    assert dividends_asked(rig) == [("456 SMART", "QLD")] and rig.markets.dividends() == {}
    rig.reader.watch(Watching(symbols=("ZZZ",), bars=(("GLD", "5m"),)))
    rig.settle()  # all of this in no time
    assert {("contract", "ZZZ"), ("candles 12 D", "GLD")} <= set(rig.tws.asked)
    assert rig.markets.dividends() == {}
    rig.tws.prices["QLD"] = 56.0  # which goes on meanwhile
    seconds(rig, 1)
    assert rig.markets.quotes()["QLD"]["last"] == 56.0
    seconds(rig, 6)
    assert rig.markets.dividends() == {"QLD": (date(2027, 1, 15), 0.25)}
    assert dividends_asked(rig) == [("456 SMART", "QLD")]


def test_a_dividend_that_never_comes_is_asked_for_again_later_that_day(store):
    rig = holding_shares(store, 1, dividend_after=1e9)
    rig.markets.pay("QLD", (date(2027, 1, 15), 0.25))  # yesterday's
    seconds(rig, 70)
    # The listing exchange can have it, but its price isn't the share's, so not for long.
    assert dividends_asked(rig) == [("456 SMART", "QLD"), ("456 ARCA", "QLD")]
    assert not rig.tws.ticks
    assert rig.markets.dividends() == {"QLD": (date(2027, 1, 15), 0.25)}
    rig.tws.dividend, rig.tws.dividend_after = (date(2027, 1, 20), 0.3), 0
    rig.clock.forward(2 * 3600)
    rig.settle()
    seconds(rig, 5)
    assert len(dividends_asked(rig)) == 2
    rig.clock.forward(3600)
    rig.settle()
    seconds(rig, 5)
    assert rig.markets.dividends() == {"QLD": (date(2027, 1, 20), 0.3)}


def test_the_listing_exchange_is_asked_for_two_seconds_at_most(store):
    rig = holding_shares(store, 1, dividend_after=1e9)
    seconds(rig, 58)
    let_go = 0
    for _ in range(10):
        seconds(rig, 1)
        let_go += rig.tws.following["QLD"].exchange == "ARCA"
        assert rig.markets.quotes()["QLD"] == {"last": 55.0, "before": 102.0, "stale": False}
    assert let_go == 2  # turns: it is followed again in the third


def test_a_dividend_only_the_listing_exchange_has(store):
    rig = holding_shares(store, 1, dividend=(date(2027, 1, 15), 0.25), only_at_listing=True)
    seconds(rig, 63)
    assert rig.markets.dividends() == {"QLD": (date(2027, 1, 15), 0.25)}
    assert rig.tws.following["QLD"].exchange == "SMART"


def test_an_answer_without_a_date_takes_yesterdays_away(store):
    rig = holding_shares(store, 1)
    rig.markets.pay("QLD", (date(2027, 1, 15), 0.25))
    seconds(rig, 3)
    assert dividends_asked(rig) == [("456 SMART", "QLD"), ("456 ARCA", "QLD")]
    assert rig.markets.dividends() == {}
    rig.clock.forward(6 * 3600)
    rig.settle()
    seconds(rig, 5)
    assert len(dividends_asked(rig)) == 2  # that was the day's answer


def test_a_price_that_does_not_come_with_the_dividend_is_asked_for_without_it(store):
    rig = holding_shares(store, 1, no_price_with_dividends=True, dividend_after=1e9)
    assert rig.tws.ticks == {"QLD": "456"}
    seconds(rig, 1)
    assert rig.tws.ticks == {"QLD": "456"}
    seconds(rig, 1)
    assert not rig.tws.ticks and "QLD" in rig.tws.following
    seconds(rig, 60)
    assert dividends_asked(rig) == [("456 SMART", "QLD")]


def test_a_slow_request_never_begins_while_a_price_is_let_go_of(store):
    rig = holding_shares(store, 1)
    rig.tws.dividend_after = 1e9
    seconds(rig, 59)
    while rig.tws.following["QLD"].exchange != "ARCA":
        seconds(rig, 1)
    exchanges = []
    look_up = rig.tws.look_up

    def noted(contract):
        exchanges.append(rig.tws.following["QLD"].exchange)
        return look_up(contract)

    rig.tws.broker.look_up.side_effect = noted
    rig.reader.watch(Watching(symbols=("ZZZ",)))
    rig.turns(2)
    assert exchanges == ["SMART"]


def test_a_dividend_asked_for_when_the_link_was_lost_is_asked_for_again(store):
    rig = holding_shares(store, 1, dividend_after=5, dividend=(date(2027, 1, 15), 0.25))
    seconds(rig, 1)
    rig.reader._pause(CUT_OFF)
    rig.clock.forward(20)
    rig.settle()
    seconds(rig, 7)
    assert rig.markets.dividends()["QLD"] == (date(2027, 1, 15), 0.25)


@pytest.mark.parametrize(
    "text, is_running",
    [
        ("2026-12-28T09:29", False),
        ("2026-12-28T09:30", True),
        ("2026-12-28T16:14", True),  # the last quarter of an hour is still coming
        ("2026-12-28T16:15", False),
        ("2026-12-24T13:14", True),  # closes at 1:00 pm
        ("2026-12-24T13:15", False),
        ("2026-12-27T12:00", False),
    ],
)
def test_prices_run_until_the_last_late_one(text, is_running):
    assert Markets(Clock(text)).is_running() is is_running


def test_late_prices_are_told_apart_from_the_account(store):
    rig = Rig(store)
    first = shown(rig, rig.markets)[0]
    assert (first["prices"]["delayed"], first["prices"]["clock"]) == (False, None)
    rig.tws.prices = {"SPY": 103.0}
    rig.settle()
    snapshot, _ = shown(rig, rig.markets)
    assert (snapshot["link"], snapshot["clock"]) == ("live", "10:00 am")
    assert snapshot["prices"] == {
        "problem": None, "pricedOn": "2026-12-28", "clock": "10:00 am", "delayed": True,
            "running": True,
    }  # fmt: skip


# with the account


def account_with(rig, hub, markets):
    broker = create_autospec(Broker, instance=True)
    broker.accounts.return_value = [a.account for a in invented.ACCOUNTS]
    give(broker, invented.ACCOUNTS)
    reader = AccountReader(
        hub, rig.store, lambda: broker, now=rig.clock, monotonic=rig.clock.awake, markets=markets
    )
    return reader, broker


def shown(rig, markets):
    hub = Hub()
    reader, broker = account_with(rig, hub, markets)
    reader.step()
    return hub.latest()[1], broker


def test_the_owners_figures_are_the_same_with_and_without_markets(store):
    rig = Rig(store)
    rig.tws.prices = {"SPY": 103.0, "QLD": 55.0}
    without, _ = shown(rig, None)
    first, broker = shown(rig, rig.markets)  # tells it what is held
    rig.settle()
    given, _ = shown(rig, rig.markets)
    assert rig.markets.greeks()  # so there is something to differ by

    new = {"lists", "quotes", "listed", "prices"}
    assert {k: v for k, v in first.items() if k not in new} == {
        k: v for k, v in without.items() if k not in new
    }
    # Value, cash, day, gain, margin, cushion and all the rest but the exposure.
    exposure = {"exposure", "exposures", "uncounted"}
    account = {k for k in without["account"] if given["account"][k] != without["account"][k]}
    assert account == exposure
    assert given["account"]["uncounted"] == []
    # The largest exposure comes first, so their order can change with it.
    positions = [{p["id"]: p for p in x["positions"]} for x in (without, given)]
    assert positions[0].keys() == positions[1].keys()
    for name, before in positions[0].items():
        after = positions[1][name]
        assert {k for k in before if before[k] != after[k]} <= {"exposure", "legs"}
        for one, other in zip(before["legs"], after["legs"], strict=True):
            assert {k for k in one if one[k] != other[k]} <= {"exposure", "option"}
    assert given["history"] == without["history"]
    # Nothing about prices is asked on the account's connection.
    for name in ("watch", "watched", "quote", "bars", "look_up"):
        getattr(broker, name).assert_not_called()


def test_exposure_changes_only_by_the_options_delta():
    facts = invented.ACCOUNTS
    filled = invented.with_holding(3, delta=0.6, theta=-0.1, under=520.0)
    today = date(2026, 12, 28)
    assert build(filled, today).account["value"] == build(facts, today).account["value"]
    legs = [leg for p in build(filled, today).positions for leg in p["legs"]]
    decays = [leg["option"]["decay"] for leg in legs if leg.get("option")]
    assert decays == [pytest.approx(-0.1 * 100 * 1.4)]  # one contract of 100, in Canadian dollars


def test_a_paused_market_link_leaves_the_account_live(store):
    rig = Rig(store)
    rig.tws.broker.connect.side_effect = BrokerUnavailable(IN_USE.format(client_id=18))
    rig.turns()
    snapshot, _ = shown(rig, rig.markets)
    assert snapshot["link"] == "live" and snapshot["problem"] is None
    assert "18" in snapshot["prices"]["problem"]
    assert snapshot["prices"]["clock"] is None  # none has come yet


def test_a_paused_account_leaves_the_prices_coming(store):
    rig, hub = Rig(store), Hub()
    rig.tws.prices = {"SPY": 103.0}
    reader, broker = account_with(rig, hub, rig.markets)
    reader.step()
    rig.settle()
    reader.step()
    assert not hub.latest()[1]["quotes"]["SPY"]["stale"]
    broker.listen.side_effect = BrokerUnavailable(CUT_OFF)
    reader.step()
    assert hub.latest()[1]["link"] == "paused"
    assert hub.latest()[1]["quotes"]["SPY"]["stale"]  # that picture stands still
    rig.tws.prices = {"SPY": 104.0}
    rig.turns()
    assert rig.markets.quotes()["SPY"] == {"last": 104.0, "before": 102.0, "stale": False}


def test_markets_that_break_leave_the_account_as_it_was(store, caplog):
    broken = create_autospec(Markets, instance=True)
    for name in ("hold", "greeks", "quotes", "is_delayed", "dividends"):
        getattr(broken, name).side_effect = RuntimeError("QLD")
    rig = Rig(store)
    with caplog.at_level(logging.ERROR):
        snapshot, _ = shown(rig, broken)
    assert snapshot == shown(rig, None)[0]
    assert len(caplog.records) == 1 and "QLD" not in caplog.text


def test_the_account_goes_on_while_a_history_request_hangs(store):
    rig, hub = Rig(store), Hub()
    account, broker = account_with(rig, hub, rig.markets)
    account.step()
    asked, answer = threading.Event(), threading.Event()

    def hang(*_):
        asked.set()
        answer.wait(10)
        return DAYS

    rig.tws.broker.bars.side_effect = hang
    rig.reader.start()
    try:
        assert asked.wait(5)
        seen = hub.latest()[0]
        give(broker, invented.with_day("U1234567", 169))
        account.step()
        number, snapshot = hub.latest()
        assert number > seen
        assert snapshot["account"]["day"] == 189
        assert not answer.is_set()
    finally:
        rig.reader.stop()
        answer.set()
        rig.reader.join(5)
    assert not rig.reader.is_alive()
    rig.tws.broker.disconnect.assert_called()


def test_a_name_that_does_not_come_is_remembered(store):
    rig = Rig(store)
    complete, _ = shown(rig, None)
    hub = Hub()
    reader, broker = account_with(rig, hub, None)
    give(broker, invented.with_holding(1, long_name="", stock_type=""))
    reader.step()
    assert hub.latest()[1]["account"] == complete["account"]
    assert store.names()[1] == ("PROSHARES ULTRA QQQ", "ETF")  # not lost to the empty one


def test_a_dividend_is_among_the_dates(store):
    rig = Rig(store)
    rig.markets.pay("QLD", (date(2027, 1, 15), 0.25))
    rig.markets.pay("PTON", (date(2027, 6, 15), 0.25))  # more than 92 days away
    snapshot, _ = shown(rig, rig.markets)
    found = [d for d in snapshot["dates"] if d["what"] == "Goes ex-dividend"]
    assert [d["date"] for d in found] == ["2027-01-15"]


# a stream that goes silent


def test_a_stream_that_goes_silent_gets_old(store):
    rig = Rig(store)
    rig.tws.prices = {"SPY": 103.0}
    rig.settle()
    rig.tws.silent_since = rig.clock()
    rig.clock.forward(180)
    rig.turns()
    assert not rig.markets.quotes()["SPY"]["stale"]
    rig.clock.forward(60)
    rig.turns()
    assert rig.markets.quotes()["SPY"] == {"last": 103.0, "before": 102.0, "stale": True}


def test_a_quiet_price_stands_while_others_move(store):
    rig = Rig(store)
    rig.tws.prices = {"SPY": 103.0, "GLD": 104.0}
    rig.settle()
    rig.tws.last_tick["GLD"] = rig.clock()
    rig.clock.forward(3600)
    rig.turns()
    assert not rig.markets.quotes()["GLD"]["stale"]


def test_a_quiet_price_does_not_stand_once_a_farm_was_lost(store):
    rig = Rig(store)
    rig.tws.prices = {"SPY": 103.0, "GLD": 104.0}
    rig.settle()
    rig.tws.last_tick["GLD"] = rig.clock()
    rig.tws.farms = None  # one of them, and nobody says whose prices it had
    rig.clock.forward(240)
    rig.turns()
    quotes = rig.markets.quotes()
    assert (quotes["SPY"]["stale"], quotes["GLD"]["stale"]) == (False, True)
    rig.tws.farms = rig.clock()  # back, but nothing was heard of GLD since
    rig.clock.forward(60)
    rig.turns()
    assert rig.markets.quotes()["GLD"]["stale"]
    rig.tws.last_tick["GLD"] = rig.clock()
    rig.clock.forward(3600)
    rig.turns()
    assert not rig.markets.quotes()["GLD"]["stale"]


def test_a_quiet_option_keeps_its_figures_until_the_next_session(store):
    rig = Rig(store, "2026-12-28T10:00", held=HELD)
    rig.tws.prices = {"SPY": 103.0}
    rig.settle()
    rig.tws.last_tick[3] = rig.clock()

    def figures(text):
        rig.clock.set(text)
        rig.reader._awake_at = rig.clock(), rig.clock.awake()
        rig.turns()
        return bool(rig.markets.greeks())

    assert figures("2026-12-28T12:00") and figures("2026-12-28T15:59")
    assert figures("2026-12-28T17:00")
    # But that isn't the closing price.
    assert [(m.price, m.delta) for m in store.option_marks(date(2026, 12, 28))] == [(None, None)]
    assert figures("2026-12-29T09:44")
    assert not figures("2026-12-29T09:45")


def test_a_silent_or_lost_stream_takes_an_options_figures_with_it(store):
    rig = Rig(store, held=HELD)
    rig.tws.prices = {"SPY": 103.0}
    rig.settle()
    rig.tws.last_tick[3] = rig.clock()
    rig.tws.farms = None
    rig.clock.forward(240)
    rig.turns()
    assert rig.markets.greeks() == {}
    rig.tws.farms = datetime.min.replace(tzinfo=UTC)
    rig.turns()
    assert rig.markets.greeks()
    rig.tws.silent_since = rig.clock()
    rig.clock.forward(240)
    rig.turns()
    assert rig.markets.greeks() == {}


def test_a_delta_from_the_close_stands_until_the_next_session(store):
    rig = Rig(store, "2026-12-28T16:14", held=HELD)
    rig.settle()
    rig.tws.silent_since = rig.clock()
    rig.clock.forward(3600)
    rig.turns()
    assert rig.markets.greeks()
    assert [m.delta for m in store.option_marks(date(2026, 12, 28))] == [0.6]
    rig.clock.set("2026-12-29T09:44")
    assert rig.markets.greeks()
    rig.clock.set("2026-12-29T09:45")
    assert rig.markets.greeks() == {}


# a pause ends only when a price comes


def empty_tickers(rig):
    rig.tws.broker.watched.side_effect = lambda: {n: QuoteValues() for n in rig.tws.following}


def test_during_another_login_the_prices_never_seem_to_come_again(store):
    rig = Rig(store)
    rig.tws.prices = {"SPY": 103.0}
    rig.settle()
    heard = rig.clock()
    rig.tws.note = OTHER_LOGIN
    rig.clock.forward(60)
    rig.turns()
    empty_tickers(rig)  # asked for again, and TWS hasn't refused yet
    rig.clock.forward(60)
    rig.turns(2)
    assert (rig.markets.paused(), rig.markets.heard()) == (OTHER_LOGIN, heard)
    assert rig.markets.is_delayed()
    rig.tws.note = None
    rig.tws.broker.watched.side_effect = rig.tws.watched
    rig.turns()
    assert rig.markets.paused() is None


def test_connected_is_not_yet_a_price(store):
    rig = Rig(store)
    empty_tickers(rig)
    rig.settle()
    assert (rig.markets.paused(), rig.markets.heard()) == (CONNECTING, None)
    rig.tws.broker.watched.side_effect = rig.tws.watched
    rig.tws.prices = {"SPY": 103.0}
    rig.turns()
    assert rig.markets.paused() is None


# IBKR's limit


def test_a_restart_does_not_forget_what_was_asked(store):
    symbols = ("SPY", "QQQ", "IWM", "RSP", "VT", "EEM", "GLD", "USO", "TLT", "XLK")
    board = Watching(bars=tuple((s, f) for s in symbols for f in ("5m",)))
    asked = 0
    for start in range(8):
        rig = Rig(store, f"2026-12-28T10:0{start}", watching=board)
        rig.tws.ids = {k.con_id: s for s, (k, _) in store.contracts().items()}
        rig.settle()
        asked += sum("candles" in what for what, _ in rig.tws.asked)
    assert asked == MOST_ASKED


# look-ups that fail


def test_only_no_such_symbol_refuses_one(store):
    rig = Rig(store, watching=Watching(symbols=("ZZZ",)))
    rig.tws.fails["contract", "ZZZ"] = BrokerRefused("Too many requests.", 322)
    rig.settle()
    assert rig.markets.refused() == {}
    rig.clock.forward(300)
    rig.settle()
    assert rig.tws.asked.count(("contract", "ZZZ")) == 2


@pytest.mark.parametrize("code", [200, 322, None])
def test_a_renewal_that_fails_keeps_the_contract(store, code):
    old = KnownContract(5, "STK", "SPY", "USD"), date(2026, 11, 1)
    store.keep_contract("SPY", *old)
    rig = Rig(store)
    rig.tws.ids = {5: "SPY"}
    rig.tws.prices = {"SPY": 103.0}
    rig.tws.fails["contract", "SPY"] = BrokerRefused("No.", code)
    for _ in range(3):
        rig.settle()
        rig.clock.forward(61)
    assert ("contract", "SPY") in rig.tws.asked
    assert rig.markets.refused() == {}
    assert store.contracts()["SPY"] == old
    assert rig.tws.following["SPY"].conId == 5
    assert not rig.markets.quotes()["SPY"]["stale"]


# a share held is asked for by its id


def euro(con_id=9, symbol="ZZZ"):
    return invented.holding(con_id, symbol, 10, 7, currency="EUR", stock_type="COMMON")


def test_a_held_share_is_asked_for_by_its_id(store):
    rig = Rig(store, held=[*HELD, euro()])
    rig.tws.currencies["ZZZ"] = "EUR"
    rig.settle()
    rig.turns()
    assert {s: rig.tws.following[s].conId for s in ("QLD", "PTON", "XIU.TO", "ZZZ")} == {
        "QLD": 1, "PTON": 2, "XIU.TO": 4, "ZZZ": 9,
    }  # fmt: skip


def test_a_remembered_contract_of_another_share_is_not_used(store):
    """Its ticker was watched before the share of that name was bought."""
    store.keep_contract("ZZZ", KnownContract(5, "STK", "ZZZ", "USD"), date(2026, 12, 27))
    store.keep_bars("ZZZ", "Day", [day("2026-12-23", 50.0), day("2026-12-24", 51.0)])
    rig = Rig(store, held=[euro()])
    rig.tws.currencies["ZZZ"] = "EUR"
    rig.tws.fails["contract", "ZZZ"] = BrokerRefused(TOO_SLOW)
    rig.settle()
    assert "ZZZ" not in rig.markets.quotes() and "ZZZ" not in rig.tws.following
    rig.tws.fails.clear()
    rig.clock.forward(300)
    rig.settle()
    rig.turns()
    assert rig.tws.following["ZZZ"].conId == 9
    assert store.bars("ZZZ", "Day") == DAYS


@pytest.mark.parametrize("as_chart", [True, False])
def test_two_shares_of_one_name_have_no_price(store, as_chart):
    """The board means the one in New York, and the holding is another."""
    rig = Rig(store, held=[euro()])
    rig.tws.currencies["ZZZ"] = "EUR"
    rig.tws.prices = {"ZZZ": 103.0}
    rig.settle()
    rig.turns()
    assert rig.markets.quotes()["ZZZ"]["last"] == 103.0
    board = Watching(bars=(("ZZZ", "Day"),)) if as_chart else Watching(symbols=("ZZZ",))
    rig.reader.watch(board)
    rig.settle()
    assert "ZZZ" not in rig.markets.quotes() and "ZZZ" not in rig.tws.following
    assert rig.markets.bars("ZZZ", "Day") is None


def test_two_holdings_of_one_name_have_no_price(store):
    rig = Rig(store, held=[euro(9), euro(10)])
    rig.settle()
    assert "ZZZ" not in rig.markets.quotes()


def test_after_a_sale_the_name_means_the_us_share_again(store):
    rig = Rig(store, held=[euro()], watching=Watching())
    rig.tws.currencies["ZZZ"] = "EUR"
    rig.settle()
    rig.markets.hold([])
    rig.reader.watch(Watching(symbols=("ZZZ",)))
    rig.settle()
    rig.turns()
    assert rig.tws.following["ZZZ"].currency == "USD"


# what dividends took off


EX_DAY = day("2026-12-24", 0).time


def steps_asked(rig):
    return [symbol for what, symbol in rig.tws.asked if what == "ADJUSTED_LAST"]


def test_what_a_dividend_took_off_is_known_beside_the_price(store):
    rig = Rig(store)
    rig.tws.prices = {"SPY": 103.0}
    rig.tws.adjusted["SPY"] = [day("2026-12-23", 98.0), day("2026-12-24", 102.0)]
    assert rig.markets.steps("SPY") == ((), False)
    rig.settle()
    assert rig.markets.steps("SPY") == (((EX_DAY, pytest.approx(0.98)),), True)
    assert rig.markets.steps("GLD") == ((), True)
    assert rig.markets.steps("USDCAD") == rig.markets.steps("US10Y") == ((), True)
    assert "USD" not in steps_asked(rig)
    # The price, its candles and its day are those that were traded.
    assert rig.markets.quotes()["SPY"] == {"last": 103.0, "before": 102.0, "stale": False}
    assert [b.close for b in rig.markets.bars("SPY", "Day")] == [100.0, 102.0, 103.0]
    again = Rig(store, "2026-12-28T10:30")
    again.turns()
    assert again.markets.steps("SPY") == rig.markets.steps("SPY")
    again.settle()
    assert "SPY" not in steps_asked(again)


def test_a_share_that_goes_without_its_dividend_today_is_known_today(store):
    rig = Rig(store, "2026-12-28T09:40")
    rig.tws.days["SPY"] = rig.tws.adjusted["SPY"] = [*DAYS, day("2026-12-28", 101.0)]
    rig.settle()
    assert rig.markets.steps("SPY") == ((), True)
    rig.tws.adjusted["SPY"] = [
        day("2026-12-23", 99.0), day("2026-12-24", 100.98), day("2026-12-28", 101.0)
    ]  # fmt: skip
    rig.clock.set("2026-12-28T09:50")
    assert rig.markets.steps("SPY") == ((), False)  # not yet asked since the open
    rig.settle()
    today = day("2026-12-28", 0).time
    assert rig.markets.steps("SPY") == (((today, pytest.approx(0.99)),), True)


@pytest.mark.parametrize("code", [162, 200])
def test_without_the_dividends_the_price_goes_on(store, code):
    rig = Rig(store)
    rig.tws.prices = {"SPY": 103.0}
    rig.tws.fails["ADJUSTED_LAST", "SPY"] = BrokerRefused("No data", code)
    rig.settle()
    assert rig.markets.steps("SPY") == ((), False)
    assert rig.markets.quotes()["SPY"]["last"] == 103.0
    assert "SPY" not in rig.markets.refused()
    assert rig.markets.trouble("SPY", "Day") is None
    assert steps_asked(rig).count("SPY") == 1
    rig.tws.fails.clear()
    rig.clock.forward(3600)
    rig.settle()
    assert rig.markets.steps("SPY") == ((), True)


def test_an_answer_that_makes_no_sense_takes_nothing_away(store):
    steps = [(EX_DAY, 0.98)]
    store.keep_steps("SPY", steps, at("2026-12-24T19:00"))
    rig = Rig(store)
    rig.tws.prices = {"SPY": 103.0}
    rig.tws.adjusted["SPY"] = [day("2026-12-23", 50.0), day("2026-12-24", 102.0)]
    rig.settle()
    assert rig.markets.steps("SPY") == (tuple(steps), False)


def test_without_tws_no_dividend_is_in_doubt_until_a_newer_price_is_there(store):
    store.keep_bars("SPY", "Day", DAYS)
    store.keep_steps("SPY", [(EX_DAY, 0.98)], at("2026-12-24T11:00"))
    rig = Rig(store)
    rig.reader._memory.recall(Watching())  # and TWS has said nothing
    assert rig.markets.steps("SPY") == (((EX_DAY, 0.98),), True)
    rig.markets.keep("SPY", "Day", [*DAYS, day("2026-12-28", 101.0)])
    assert rig.markets.steps("SPY") == (((EX_DAY, 0.98),), False)


def test_another_share_by_the_same_name_has_dividends_of_its_own(store):
    store.keep_contract("ZZZ", KnownContract(5, "STK", "ZZZ", "USD"), date(2026, 12, 28))
    store.keep_steps("ZZZ", [(EX_DAY, 0.98)], at("2026-12-28T09:50"))
    rig = Rig(store, held=[euro()])
    rig.turns()
    assert store.steps().get("ZZZ") is None or store.steps()["ZZZ"][0] == []


# a split


def test_a_split_does_not_show_as_a_fall(store):
    store.keep_bars("SPY", "Day", DAYS)
    store.keep_contract("SPY", KnownContract(5, "STK", "SPY", "USD"), date(2026, 12, 28))
    rig = Rig(store)
    rig.tws.ids = {5: "SPY"}
    rig.tws.prices = {"SPY": 51.0}
    rig.tws.fails[("days", "SPY")] = BrokerRefused(TOO_SLOW)
    rig.turns(2)
    assert rig.markets.quotes()["SPY"] == {"last": 102.0, "before": 102.0, "stale": True}
    assert rig.markets.bars("SPY", "Day") == DAYS
    assert [a for a in rig.tws.asked if a[0] != "contract"][0] == ("days", "SPY")

    rig.tws.fails.clear()
    rig.tws.days["SPY"] = [day("2026-12-23", 50.0), day("2026-12-24", 51.0)]
    rig.clock.forward(300)
    rig.settle()
    assert rig.markets.quotes()["SPY"] == {"last": 51.0, "before": 51.0, "stale": False}


@pytest.mark.parametrize("price, new", [(68.0, 68.0), (81.6, 81.6), (5.1, 5.1)])
def test_an_unusual_split_does_not_show_as_a_fall_either(store, price, new):
    """3 for 2, 5 for 4 and 20 for 1, on the morning they happen."""
    store.keep_bars("SPY", "Day", DAYS)
    store.keep_contract("SPY", KnownContract(5, "STK", "SPY", "USD"), date(2026, 12, 28))
    rig = Rig(store)
    rig.tws.ids = {5: "SPY"}
    rig.tws.prices = {"SPY": price}
    rig.tws.days["SPY"] = [day("2026-12-23", new / 1.02), day("2026-12-24", new)]
    seen = []
    for _ in range(5):
        rig.turns()
        seen.append(rig.markets.quotes().get("SPY"))
    assert all(q is None or q["stale"] or q["before"] == new for q in seen)
    rig.settle()
    assert rig.markets.quotes()["SPY"] == {"last": price, "before": new, "stale": False}


def test_a_big_move_is_not_hidden_for_long_when_ibkr_refuses(store):
    store.keep_bars("SPY", "Day", DAYS)
    rig = Rig(store)
    rig.tws.prices = {"SPY": 83.0}
    rig.tws.fails[("days", "SPY")] = BrokerRefused("No data", 162)
    rig.settle()
    assert rig.markets.quotes()["SPY"]["stale"]
    rig.tws.fails.clear()
    rig.clock.forward(300)
    rig.settle()
    assert rig.markets.quotes()["SPY"] == {"last": 83.0, "before": 102.0, "stale": False}


def test_a_real_halving_shows_once_the_history_agrees(store):
    store.keep_bars("SPY", "Day", DAYS)
    rig = Rig(store)
    rig.tws.prices = {"SPY": 51.0}
    rig.settle()
    assert rig.markets.quotes()["SPY"] == {"last": 51.0, "before": 102.0, "stale": False}


def test_a_stored_chart_of_an_unclear_name_is_not_shown(store):
    store.keep_bars("ZZZ", "5m", [candle("2026-12-28T09:30", 50.0)])
    rig = Rig(store, held=[euro()], watching=Watching(bars=(("ZZZ", "5m"),)))
    rig.settle()
    assert rig.markets.bars("ZZZ", "5m") is None


def test_a_share_just_bought_never_shows_the_price_of_its_namesake(store):
    rig = Rig(store, watching=Watching(symbols=("ZZZ",)))
    rig.tws.prices = {"ZZZ": 103.0}
    rig.settle()
    rig.turns()
    assert rig.markets.quotes()["ZZZ"]["last"] == 103.0
    rig.markets.hold([euro()])  # and the market reader hasn't had a turn since
    assert "ZZZ" not in rig.markets.quotes()


def test_holdings_that_change_in_the_middle_of_a_turn_stop_no_price(store, monkeypatch):
    rig = Rig(store, held=HELD)
    rig.tws.prices = {"SPY": 103.0}
    rig.settle()
    sold = iter([(), HELD] * 500)
    monkeypatch.setattr(rig.markets, "holdings", lambda: next(sold))
    for _ in range(4):
        rig.clock.forward(1)
        rig.turns()
        assert rig.markets.paused() is None


def at_time(rig, text):
    rig.clock.set(text)
    rig.reader._awake_at = rig.clock(), rig.clock.awake()
    rig.turns()
    return bool(rig.markets.greeks())


@pytest.mark.parametrize("lost", ["farm", "link"])
def test_figures_that_were_lost_do_not_come_back_at_the_close(store, lost):
    rig = Rig(store, held=HELD)
    rig.tws.prices = {"SPY": 103.0}
    rig.settle()
    rig.tws.last_tick[3] = rig.clock()
    if lost == "farm":
        rig.tws.farms = None
    else:
        rig.tws.broker.connect.side_effect = BrokerUnavailable(CUT_OFF)
        rig.reader._pause(CUT_OFF)
    assert not at_time(rig, "2026-12-28T11:00")
    assert not at_time(rig, "2026-12-28T16:00") and not at_time(rig, "2026-12-29T09:31")


def test_figures_heard_again_after_the_close_count_again(store):
    rig = Rig(store, held=HELD)
    rig.tws.prices = {"SPY": 103.0}
    rig.settle()
    rig.tws.last_tick[3], rig.tws.farms = rig.clock(), None
    assert not at_time(rig, "2026-12-28T16:05")
    rig.tws.last_tick[3] = at("2026-12-28T16:06")
    assert at_time(rig, "2026-12-28T16:06") and at_time(rig, "2026-12-28T20:00")


def test_a_farm_lost_after_the_close_takes_nothing(store):
    rig = Rig(store, held=HELD)
    rig.tws.prices = {"SPY": 103.0}
    rig.settle()
    rig.tws.last_tick[3] = rig.clock()
    assert at_time(rig, "2026-12-28T15:59")
    assert at_time(rig, "2026-12-28T16:00")
    rig.tws.farms = None
    assert at_time(rig, "2026-12-28T20:00") and at_time(rig, "2026-12-29T09:44")
    assert not at_time(rig, "2026-12-29T09:45")


def test_another_streams_tick_after_the_close_brings_no_old_figures_back(store):
    rig = Rig(store, held=HELD)
    rig.tws.prices = {"SPY": 103.0}
    rig.settle()
    rig.tws.last_tick[3] = rig.tws.silent_since = rig.clock()  # and TWS says nothing about it
    for text in ("11:00", "15:59", "16:00", "16:29"):
        assert not at_time(rig, f"2026-12-28T{text}")
    rig.tws.last_tick["SPY"] = at("2026-12-28T16:30")
    assert not at_time(rig, "2026-12-28T16:30") and not at_time(rig, "2026-12-28T20:00")
    rig.tws.last_tick[3] = at("2026-12-28T20:01")  # its own does
    assert at_time(rig, "2026-12-28T20:01") and at_time(rig, "2026-12-29T09:44")


def test_a_farm_lost_before_the_close_is_told_to_the_mark(store):
    rig = Rig(store, "2026-12-28T15:50", held=HELD)
    rig.settle()
    rig.tws.last_tick[3] = rig.clock()
    rig.tws.farms_lost = (at("2026-12-28T15:55"),)
    at_time(rig, "2026-12-28T16:20")
    [mark] = store.option_marks(date(2026, 12, 28))
    assert (mark.price, mark.delta) == (None, None)


# silence that TWS says nothing about


def going_on(store, text="2026-12-28T10:00"):
    rig = Rig(store, text)
    rig.tws.prices = {"SPY": 103.0, "USDCAD": 1.38}
    rig.settle()
    rig.reader._awake_at = rig.clock(), rig.clock.awake()
    return rig


@pytest.mark.parametrize("still_ticking", [(), ("USDCAD",), ("MCL.F",)])
def test_prices_that_go_silent_are_said_to_have_stopped(store, still_ticking):
    rig = going_on(store)
    rig.reader.watch(Watching(symbols=("MCL.F",)))
    rig.tws.prices["MCL.F"] = 60.0
    rig.settle()
    rig.turns()
    for name in rig.tws.following:
        if name not in still_ticking:
            rig.tws.last_tick[name] = rig.clock()
    at_time(rig, "2026-12-28T10:03")
    assert rig.markets.paused() is None
    at_time(rig, "2026-12-28T10:30")
    assert rig.markets.paused() == SILENT
    prices = shown(rig, rig.markets)[0]["prices"]
    # The time is the last US price's, whatever else goes on.
    assert (prices["problem"], prices["clock"]) == (SILENT, "10:00 am")
    assert rig.markets._problem is None  # what still ticks isn't old
    rig.tws.last_tick.clear()
    at_time(rig, "2026-12-28T10:31")
    assert (rig.markets.paused(), rig.markets.heard()) == (None, rig.clock())


def test_an_ordinary_morning_is_no_silence(store):
    """Nothing before the open, and the first late prices come at 9:45."""
    rig = going_on(store, "2026-12-24T12:59")
    rig.tws.silent_since = rig.clock()
    for text in ("28T06:00", "28T09:29", "28T09:30", "28T09:35", "28T09:45", "28T09:48"):
        at_time(rig, f"2026-12-{text}")
        assert rig.markets.paused() is None, text
    at_time(rig, "2026-12-28T09:49")
    assert rig.markets.paused() == SILENT


@pytest.mark.parametrize("text", ["28T16:15", "28T20:00", "25T11:00", "27T12:00"])
def test_nothing_is_missing_while_the_market_is_closed(store, text):
    rig = going_on(store, "2026-12-24T12:59")
    rig.tws.silent_since = rig.clock()
    at_time(rig, f"2026-12-{text}")
    assert rig.markets.paused() is None


def test_the_first_moments_after_a_connect_are_no_silence(store):
    rig = going_on(store)
    rig.reader._pause(CUT_OFF)
    rig.clock.set("2026-12-28T12:00")
    del rig.tws.prices["SPY"]  # only the currency has come yet
    rig.turns(2)
    assert rig.markets.paused() is None
    at_time(rig, "2026-12-28T12:03")
    assert rig.markets.paused() is None
    at_time(rig, "2026-12-28T12:04")
    assert rig.markets.paused() == SILENT


# a picture that stands still


def test_when_both_readers_lose_tws_the_prices_are_said_to_have_stopped(store):
    rig, hub = going_on(store), Hub()
    reader, broker = account_with(rig, hub, rig.markets)
    reader.step()
    assert hub.latest()[1]["prices"]["problem"] is None
    lost = BrokerUnavailable(CUT_OFF)
    broker.listen.side_effect = rig.tws.broker.listen.side_effect = lost
    rig.turns()
    reader.step()
    snapshot = hub.latest()[1]
    assert (snapshot["link"], snapshot["prices"]["problem"]) == ("paused", CUT_OFF)


def test_the_stored_picture_of_yesterday_says_that_its_prices_have_stopped(store):
    rig = going_on(store)
    shown(rig, rig.markets)
    assert store.last_snapshot()["prices"]["problem"] is None
    rig.clock.set("2026-12-29T08:00")
    hub = Hub()
    reader, broker = account_with(rig, hub, Markets(rig.clock))
    broker.connect.side_effect = BrokerUnavailable(CLOSED)
    reader.step()
    prices = hub.latest()[1]["prices"]
    assert (prices["problem"], prices["pricedOn"]) == (CLOSED, "2026-12-28")
