"""What a price, the day's candle and a quote are."""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.broker.ibkr import DELAYED, OTHER_LOGIN, Bar, ModelGreeks, QuoteValues
from app.market_days import NEW_YORK
from app.markets.quotes import (
    OptionFigures,
    Price,
    Running,
    figures_stand,
    mark_of,
    price_of,
    quote_of,
    todays,
    yield_quote,
)
from invented import option

MONDAY, THURSDAY = date(2026, 12, 28), date(2026, 12, 24)


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK)


def day(text, close, **prices):
    midnight = int(datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp())
    ends = {"open": close, "high": close, "low": close} | prices
    return Bar(midnight, ends["open"], ends["high"], ends["low"], close, 7)


DAYS = [day("2026-12-23", 100.0), day("2026-12-24", 102.0)]
TEN = at("2026-12-28T10:00")


def traded(price, when, **more):
    return QuoteValues(last=price, traded_at=at(when), heard_at=TEN, kind="Delayed", **more)


# a price


def test_the_latest_trade_is_the_price():
    q = traded(103.0, "2026-12-28T09:44", bid=1, ask=2, note=DELAYED)
    assert price_of(q, MONDAY, TEN) == Price(103.0, at("2026-12-28T09:44"), TEN)


@pytest.mark.parametrize(
    "when",
    [
        "2026-12-24T12:59",  # delayed prices begin with the last session's trade
        "2026-12-28T09:15",  # before the open
        "2026-12-28T16:20",  # after the close, on Monday's clock but not in its session
    ],
)
def test_a_trade_from_outside_the_session_is_no_price_of_it(when):
    assert price_of(traded(103.0, when), MONDAY, TEN) is None


def test_a_trade_without_a_time_can_be_an_old_one():
    assert price_of(QuoteValues(last=103.0, kind="Delayed", heard_at=TEN), MONDAY, TEN) is None


@pytest.mark.parametrize(
    "kind, heard, price",
    [
        ("Live", "2026-12-28T09:31", 103.5),
        ("Delayed", "2026-12-28T09:46", 103.5),
        ("Delayed", "2026-12-28T09:44", None),  # it is from before the open
        (None, "2026-12-28T09:44", None),
        ("Delayed, last at close", "2026-12-28T09:59", None),
    ],
)
def test_without_a_trade_it_is_the_middle_of_bid_and_ask(kind, heard, price):
    q = QuoteValues(bid=103.0, ask=104.0, kind=kind, heard_at=at(heard))
    got = price_of(q, MONDAY, TEN)
    assert (got and got.price) == price


def test_a_price_another_login_took_is_not_the_latest():
    q = traded(103.0, "2026-12-28T09:44", note=OTHER_LOGIN)
    assert price_of(q, MONDAY, TEN) is None


# the day's candle


def price(amount, when="2026-12-28T09:44", heard=TEN):
    return Price(amount, at(when), heard)


def test_the_days_candle_is_carried_along():
    running = Running(day("2026-12-28", 103, open=102.5, high=104, low=101), at("2026-12-28T09:50"))
    up = todays(DAYS, running, price(105.0), MONDAY)
    assert (up.open, up.high, up.low, up.close) == (102.5, 105, 101, 105)
    down = todays(DAYS, running, price(100.5), MONDAY)
    assert (down.high, down.low, down.close) == (104, 100.5, 100.5)


def test_a_price_alone_makes_a_candle_whose_open_is_not_known():
    bar = todays(DAYS, None, price(103.0), MONDAY)
    assert (bar.time, bar.open, bar.high, bar.low, bar.close, bar.volume) == (
        day("2026-12-28", 1).time, None, 103, 103, 103, None,
    )  # fmt: skip


@pytest.mark.parametrize(
    "asked, old",
    [
        ("2026-12-28T16:15", price(105.0, "2026-12-28T15:59", at("2026-12-28T17:00"))),
        ("2026-12-28T11:00", price(105.0, heard=at("2026-12-28T10:00"))),  # it had stopped
        ("2026-12-28T11:00", price(105.0, "2026-12-28T10:30", at("2026-12-28T11:01"))),
    ],
)
def test_a_candle_newer_than_the_price_is_left_as_ibkr_sent_it(asked, old):
    running = Running(day("2026-12-28", 103), at(asked))
    assert todays(DAYS, running, old, MONDAY) == running.bar


def test_a_finished_day_is_final():
    days = [*DAYS, day("2026-12-28", 104.0)]
    running = Running(day("2026-12-28", 103), at("2026-12-28T17:00"))
    assert todays(days, running, price(105.0), MONDAY) == days[-1]


def test_nothing_from_another_session_is_todays():
    running = Running(day("2026-12-24", 103), at("2026-12-24T12:00"))
    assert todays(DAYS[:1], running, price(105.0, "2026-12-24T12:00"), MONDAY) is None


# a quote


def quote(days=DAYS, running=None, found=None, now=TEN, session=MONDAY, symbol="SPY", **more):
    q = quote_of(symbol, days, running, found, session, now, **more)
    return q and (q["last"], q["before"], q["stale"])


def test_a_quote_goes_from_the_last_close_to_the_latest_price():
    assert quote(found=price(103.0)) == (103.0, 102.0, False)
    assert quote() == (102.0, 102.0, True)
    assert quote(session=THURSDAY, now=at("2026-12-27T14:00")) == (102.0, 100.0, False)
    assert quote(days=[]) is None


def test_a_price_gets_old_when_nobody_can_say_it_still_stands():
    found = price(103.0)
    assert quote(found=found, now=TEN + timedelta(minutes=3)) == (103.0, 102.0, False)
    assert quote(found=found, now=TEN + timedelta(minutes=4)) == (103.0, 102.0, True)
    assert quote(found=found, is_paused=True)[2]


def test_the_last_price_of_a_session_does_not_get_old_after_it():
    late = at("2026-12-28T21:00")
    for heard, stale in (("2026-12-28T16:15", False), ("2026-12-28T16:14", True)):
        found = price(103.0, "2026-12-28T15:59", at(heard))
        assert quote(found=found, now=late, is_paused=True) == (103.0, 102.0, stale)


def test_a_days_candle_from_the_morning_gets_old():
    running = Running(day("2026-12-28", 103.0), TEN)
    assert quote(running=running, now=TEN + timedelta(minutes=20)) == (103.0, 102.0, False)
    assert quote(running=running, now=TEN + timedelta(minutes=21)) == (103.0, 102.0, True)


def test_two_days_move_is_never_shown_as_one():
    """Thursday's close hasn't come, so Wednesday's is no day before Monday."""
    assert quote(days=DAYS[:1], found=price(103.0)) == (103.0, 100.0, True)


def test_toronto_can_have_been_closed_the_day_before():
    june = [day("2026-06-30", 40.0)]
    session, now = date(2026, 7, 2), at("2026-07-02T10:00")  # Canada Day was the first
    found = price(41.0, "2026-07-02T09:40", now)
    asked = {"days": june, "found": found, "now": now, "session": session, "symbol": "XIU.TO"}
    assert quote(**asked) == (41.0, 40.0, True)  # nobody has asked yet whether a day is missing
    assert quote(**asked, checked=at("2026-07-01T18:00")) == (41.0, 40.0, False)
    assert quote(**asked | {"symbol": "SPY"}, checked=at("2026-07-01T18:00"))[2]


def test_a_day_toronto_traded_alone_does_not_hide_the_sessions_own():
    """July 3, 2026 is a holiday in New York."""
    days = [day("2026-07-01", 39.0), day("2026-07-02", 40.0), day("2026-07-03", 41.0)]
    got = quote(days=days, session=date(2026, 7, 2), now=at("2026-07-04T12:00"), symbol="XIU.TO")
    assert got == (40.0, 39.0, False)


@pytest.mark.parametrize(
    "session, last, stale",
    [
        (MONDAY, "2026-12-24", False),  # Monday's comes in the evening
        (MONDAY, "2026-12-23", True),
        (date(2026, 12, 29), "2026-12-24", True),
    ],
)
def test_a_yield_is_a_session_late(session, last, stale):
    days = [day("2026-12-22", 4.1), day(last, 4.2)]
    assert yield_quote(days, session) == {"last": 4.2, "before": 4.1, "stale": stale}
    assert yield_quote(days[:1], session) is None


# an option after the session


CALL = option(3, "QQQ", "C", 500, 1)
GREEKS = ModelGreeks(0.6, -0.1, 0.21, 520.0)
EVENING = at("2026-12-28T16:20")


def figures(**more):
    q = QuoteValues(**({"heard_at": EVENING, "kind": "Delayed", "greeks": GREEKS} | more))
    m = mark_of(CALL, q, MONDAY)
    assert (m.con_id, m.symbol, m.expiry, m.strike, m.right) == (3, "QQQ", CALL.expiry, 500, "C")
    return m.price, m.implied_vol, m.delta, m.under


def test_an_options_mark():
    today, before = at("2026-12-28T15:45"), at("2026-12-24T12:45")
    assert figures(bid=12, ask=13, last=5, traded_at=today) == (12.5, 0.21, 0.6, 520)
    assert figures(last=5, traded_at=today)[0] == 5
    assert figures(last=5, traded_at=before) == (None, 0.21, 0.6, 520)
    assert figures(bid=12, ask=13, greeks=None) == (12.5, None, None, None)


@pytest.mark.parametrize("old", [{"heard_at": None}, {"heard_at": at("2026-12-28T09:00")},
                                 {"note": OTHER_LOGIN}])  # fmt: skip
def test_an_option_not_heard_of_in_the_session_has_no_figures(old):
    assert figures(bid=12, ask=13, **old) == (None,) * 4


# bid and ask that make no price


@pytest.mark.parametrize(
    "bid, ask, price",
    [
        (99, 101, 100),  # 2% of the middle
        (98.9, 101, None),
        (101, 99, None),
        (-3, 1, None),
        (5, 5, 5),
    ],
)
def test_a_middle_needs_a_bid_and_an_ask_that_agree(bid, ask, price):
    q = QuoteValues(bid=bid, ask=ask, kind="Live", heard_at=TEN)
    got = price_of(q, MONDAY, TEN)
    assert (got and got.price) == price


@pytest.mark.parametrize(
    "bid, ask, price",
    [
        (0.9, 1.1, 1.0),
        (0.1, 0.3, 0.2),  # 0.20 is allowed however cheap it is
        (0.1, 0.31, None),
        (6, 10, 8),  # half of the middle
        (5.9, 10, None),
        (13, 12, None),
        (-2, 0.1, None),
    ],
)
def test_an_options_middle_may_be_wider(bid, ask, price):
    got = figures(bid=bid, ask=ask, last=5, traded_at=at("2026-12-28T11:00"))[0]
    assert got == (price and pytest.approx(price))


def test_an_option_nobody_bids_for_has_half_the_ask():
    assert figures(ask=0.1, no_bid=True)[0] == 0.05
    assert figures(ask=0.3, no_bid=True)[0] is None
    assert figures(ask=0.1)[0] is None  # TWS said nothing about a bid


@pytest.mark.parametrize(
    "kind, heard, counts",
    [
        ("Delayed", "2026-12-28T15:44", False),  # it is from 15:29
        ("Delayed", "2026-12-28T15:45", True),
        ("Live", "2026-12-28T15:29", False),
        ("Live", "2026-12-28T15:30", True),
        ("Delayed", "2026-12-29T08:00", True),  # the app was started the next morning
    ],
)
def test_a_mark_is_from_near_the_close(kind, heard, counts):
    got = figures(bid=12, ask=13, kind=kind, heard_at=at(heard))
    assert got == ((12.5, 0.21, 0.6, 520) if counts else (None,) * 4)


@pytest.mark.parametrize(
    "sides, last, price",
    [
        ({"ask": 0.05}, 5, None),
        ({"ask": 5}, 5, 5),
        ({"bid": 6}, 5, None),
        ({"bid": 5}, 5, 5),
        ({"no_bid": True}, 5, 5),
        ({}, 5, 5),
    ],
)
def test_a_trade_outside_bid_and_ask_is_not_the_mark(sides, last, price):
    assert figures(last=last, traded_at=at("2026-12-28T15:45"), **sides)[0] == price


@pytest.mark.parametrize(
    "heard, sure, now, stands",
    [
        ("2026-12-28T10:00", "2026-12-28T15:00", "2026-12-28T15:03", True),  # quiet
        ("2026-12-28T10:00", "2026-12-28T15:00", "2026-12-28T15:04", False),  # nothing ticks
        ("2026-12-28T10:00", "2026-12-28T15:57", "2026-12-28T20:00", True),  # it stood at the close
        ("2026-12-28T10:00", "2026-12-28T15:56", "2026-12-28T16:00", False),
        ("2026-12-28T10:00", "2026-12-28T10:00", "2026-12-28T16:00", False),  # it doesn't come back
        ("2026-12-24T12:00", "2026-12-24T12:57", "2026-12-27T14:00", True),  # a long weekend
        ("2026-12-24T12:00", "2026-12-24T12:00", "2026-12-28T09:31", False),
        ("2026-12-24T12:00", "2026-12-24T13:00", "2026-12-28T09:44", True),
        ("2026-12-24T12:00", "2026-12-28T09:45", "2026-12-28T09:45", False),
        ("2026-12-28T09:40", "2026-12-28T09:40", "2026-12-28T09:41", True),
        ("2026-12-28T09:44", "2026-12-28T10:00", "2026-12-28T10:00", False),  # from before the open
        ("2026-12-28T09:45", "2026-12-28T10:00", "2026-12-28T10:00", True),
        ("2026-12-23T12:00", "2026-12-23T16:00", "2026-12-27T14:00", False),  # two sessions ago
    ],
)
def test_how_long_an_options_figures_stand(heard, sure, now, stands):
    figures = OptionFigures(0.6, -0.1, 520.0, heard=at(heard), sure=at(sure), is_live=False)
    assert figures_stand(figures, at(now)) == stands


@pytest.mark.parametrize(
    "heard, now, stands",
    [
        ("2026-12-24T12:59", "2026-12-28T09:29", True),
        ("2026-12-24T12:59", "2026-12-28T09:30", False),
        ("2026-12-28T09:30", "2026-12-28T09:31", True),
    ],
)
def test_live_figures_are_of_the_session_from_the_open(heard, now, stands):
    figures = OptionFigures(0.6, -0.1, 520.0, heard=at(heard), sure=at(heard), is_live=True)
    assert figures_stand(figures, at(now)) == stands


@pytest.mark.parametrize(
    "when, price", [("2026-12-28T15:29", None), ("2026-12-28T15:30", 5), ("2026-12-28T16:01", None)]
)
def test_a_trade_makes_a_mark_only_near_the_close(when, price):
    assert figures(last=5, traded_at=at(when))[0] == price


@pytest.mark.parametrize(
    "lost, counts",
    [
        ([], True),
        (["2026-12-28T15:49"], True),  # heard since, so it wasn't its farm
        (["2026-12-28T15:51"], False),
        (["2026-12-28T15:51", "2026-12-28T16:05"], False),
        (["2026-12-28T16:01"], True),  # the session was over
    ],
)
def test_a_farm_lost_before_the_close_leaves_no_mark(lost, counts):
    q = QuoteValues(12, 13, kind="Delayed", heard_at=at("2026-12-28T15:50"), greeks=GREEKS)
    m = mark_of(CALL, q, MONDAY, [at(text) for text in lost])
    assert (m.price, m.delta) == ((12.5, 0.6) if counts else (None, None))
