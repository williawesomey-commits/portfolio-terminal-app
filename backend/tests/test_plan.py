"""What to ask IBKR for next."""

from datetime import UTC, date, datetime, timedelta

import pytest

import invented
from app.broker.ibkr import MAX_WATCHED, KnownContract
from app.market_days import NEW_YORK
from app.markets.plan import (
    MOST_ASKED,
    RECENT_NAME,
    Ask,
    Notes,
    Watching,
    candles_due,
    charts_on,
    days_due,
    in_order,
    marks_due,
    next_ask,
    to_stream,
)

HELD = [h for account in invented.ACCOUNTS for h in account.holdings]
TUESDAY = date(2026, 12, 29)


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK)


TEN = at("2026-12-29T10:00")


def notes_for(symbols, now=TEN, **more):
    """Everything known and asked for a moment ago."""
    recently = now - timedelta(seconds=10)
    return Notes(
        contracts={s: KnownContract(1, "STK") for s in symbols},
        looked_up={s: now.date() for s in symbols},
        kept_until={s: date(2026, 12, 28) for s in symbols},
        asked={(s, what): recently for s in symbols for what in ("Day", "steps", "dividend")},
        **more,
    )


# charts


def test_an_eleventh_chart_drops_the_one_watched_longest_ago():
    ten = tuple((f"S{n}", "5m") for n in range(10))
    assert charts_on((), Watching(bars=ten)) == ten
    board = Watching(bars=(("NEW", "1m"), *ten))
    charts = ten
    notes = notes_for(in_order(board, HELD))
    asked = set()
    for minute in range(3):  # and it doesn't come back in the next turn
        charts = charts_on(charts, board)
        assert charts == (*ten, ("NEW", "1m"))
        now = TEN + timedelta(minutes=minute)
        while (found := next_ask(notes, charts, board, HELD, now)) and found.what == "candles":
            asked.add(found.symbol)
            notes.asked[found.symbol, found.frame] = now
    assert asked == {"NEW", *(f"S{n}" for n in range(1, 10))}


def test_a_chart_no_longer_on_the_board_is_dropped_and_days_are_not_intraday():
    board = Watching(bars=(("SPY", "Day"), ("QQQ", "1h"), ("QQQ", "1h"), ("IWM", "Week")))
    assert charts_on((("SPY", "5m"),), board) == (("QQQ", "1h"),)


def test_an_intraday_chart_is_asked_for_every_minute():
    newest = int((TEN - timedelta(minutes=16)).timestamp())
    seconds = timedelta(seconds=1)
    assert candles_due("SPY", "5m", None, None, TEN) == "12 D"
    assert candles_due("SPY", "5m", newest, TEN - 59 * seconds, TEN) is None
    assert candles_due("SPY", "5m", newest, TEN - 60 * seconds, TEN) == RECENT_NAME
    # Two hours wouldn't join on to it.
    assert candles_due("SPY", "5m", newest - 7200, TEN - 60 * seconds, TEN) == "12 D"


@pytest.mark.parametrize(
    "symbol, asked, now, is_due",
    [
        ("SPY", "2026-12-28T16:14", "2026-12-28T19:00", True),
        ("SPY", "2026-12-28T16:15", "2026-12-28T19:00", False),
        ("SPY", "2026-12-28T16:15", "2026-12-29T09:31", True),
        ("MCL.F", "2026-12-28T16:15", "2026-12-28T19:00", True),
        ("MCL.F", "2026-12-26T10:00", "2026-12-27T10:00", False),  # a weekend
        ("USDCAD", "2026-12-25T17:00", "2026-12-26T10:00", True),
        ("XIU.TO", "2026-07-02T17:00", "2026-07-03T11:00", True),  # a holiday in New York only
        ("SPY", "2026-07-02T17:00", "2026-07-03T11:00", False),
    ],
)
def test_nothing_is_asked_for_while_nothing_trades(symbol, asked, now, is_due):
    now = at(now)
    newest = int(now.timestamp()) - 60
    assert (candles_due(symbol, "5m", newest, at(asked), now) is not None) == is_due


# daily history


@pytest.mark.parametrize(
    "kept, asked, now, on_chart, is_due",
    [
        (None, None, "2026-12-29T10:00", False, True),
        ("2026-12-28", None, "2026-12-29T09:00", False, True),  # never asked by this run
        ("2026-12-28", "2026-12-29T09:46", "2026-12-29T10:00", False, False),
        ("2026-12-28", "2026-12-29T09:45", "2026-12-29T10:00", False, True),
        ("2026-12-28", "2026-12-29T09:59", "2026-12-29T10:00", True, True),
        ("2026-12-28", "2026-12-29T09:46", "2026-12-29T09:46:59", True, False),
        ("2026-12-28", "2026-12-29T17:59", "2026-12-29T18:00", False, True),  # now it's final
        ("2026-12-29", "2026-12-29T18:00", "2026-12-29T21:00", True, False),
        ("2026-12-24", "2026-12-24T18:00", "2026-12-27T12:00", True, False),  # a long weekend
    ],
)
def test_when_daily_history_is_due(kept, asked, now, on_chart, is_due):
    kept, asked = kept and date.fromisoformat(kept), asked and at(asked)
    assert (days_due("SPY", kept, asked, at(now), on_chart) is not None) == is_due


# the order


def test_charts_then_holdings_then_lists_then_the_rest():
    board = Watching(symbols=("ZZZ", "US10Y"), bars=(("PTON", "5m"), ("GLD", "Day")))
    symbols = in_order(board, HELD)
    assert symbols[:2] == ["PTON", "GLD"]
    assert symbols.index("QLD") < symbols.index("SPY") < symbols.index("ZZZ")
    assert not {"US2Y", "US10Y", "US10R"} & set(symbols)  # IBKR has no part in those


def test_the_order_of_asking():
    board = Watching(symbols=("ZZZ",), bars=(("GLD", "5m"), ("GLD", "Day")))
    notes = notes_for(in_order(board, HELD))
    seen = []

    def ask():
        return next_ask(notes, (("GLD", "5m"),), board, HELD, TEN)

    notes.asked = {}
    while (found := ask()) is not None:
        seen.append((found.what, found.symbol))
        notes.asked[found.symbol, found.frame] = TEN
        notes.newest[found.symbol, found.frame] = int(TEN.timestamp())
    assert seen[:2] == [("candles", "GLD"), ("days", "GLD")]
    days = [symbol for what, symbol in seen if what == "days"]
    assert days == in_order(board, HELD)
    assert seen[-3:] == [("dividend", "QLD"), ("dividend", "PTON"), ("dividend", "XIU.TO")]


def test_dividends_wait_until_nothing_else_is_wanted():
    board = Watching(symbols=("ZZZ",))
    notes = notes_for(in_order(board, HELD))
    del notes.asked["QLD", "dividend"]
    notes.looked_up["ZZZ"] = TUESDAY - timedelta(30)
    assert next_ask(notes, (), board, HELD, TEN) == Ask("contract", "ZZZ")
    notes.looked_up["ZZZ"] = TUESDAY
    assert next_ask(notes, (), board, HELD, TEN) == Ask("dividend", "QLD", "dividend")


def test_the_steps_dividends_left_are_asked_for_twice_a_day_after_all_that_moves():
    board = Watching(symbols=("ZZZ",))
    notes = notes_for(in_order(board, HELD))
    del notes.asked["QLD", "dividend"]
    notes.asked["SPY", "steps"] = at("2026-12-29T09:44")
    notes.asked["ZZZ", "steps"] = at("2026-12-29T09:45")
    assert next_ask(notes, (), board, HELD, TEN) == Ask("steps", "SPY", "steps", "5 Y")
    notes.asked["SPY", "Day"] = TEN - timedelta(hours=1)
    assert next_ask(notes, (), board, HELD, TEN).what == "days"
    notes.asked["SPY", "Day"] = TEN
    notes.asked["SPY", "steps"] = TEN
    assert next_ask(notes, (), board, HELD, TEN).what == "dividend"


@pytest.mark.parametrize("kind", ["CASH", "CONTFUT"])
def test_what_pays_no_dividend_is_never_asked_for_them(kind):
    notes = notes_for(in_order(Watching(), HELD))
    del notes.asked["GLD", "steps"]
    assert next_ask(notes, (), Watching(), HELD, TEN).what == "steps"
    notes.contracts["GLD"] = KnownContract(1, kind)
    assert next_ask(notes, (), Watching(), HELD, TEN) is None


def test_a_symbol_is_looked_up_before_anything_else_is_asked_of_it():
    board = Watching(bars=(("GLD", "5m"),))
    notes = notes_for(in_order(board, HELD))
    del notes.contracts["GLD"]
    charts = (("GLD", "5m"),)
    assert next_ask(notes, charts, board, HELD, TEN) == Ask("contract", "GLD")

    notes.look_ups_from = TEN + timedelta(seconds=1)  # one has just hung, and so may the next
    notes.asked.pop(("SPY", "Day"))
    assert next_ask(notes, charts, board, HELD, TEN).symbol == "SPY"  # known, so it goes on


def test_a_refused_symbol_is_left_alone_that_day():
    notes = notes_for(in_order(Watching(), HELD))
    del notes.contracts["GLD"], notes.asked["GLD", "Day"]
    notes.refused["GLD"] = TUESDAY, "No such symbol"
    assert next_ask(notes, (), Watching(), HELD, TEN) is None
    assert next_ask(notes, (), Watching(), HELD, TEN + timedelta(days=1)) is not None


def test_a_failed_request_waits_and_the_others_go_on():
    notes = notes_for(in_order(Watching(), HELD))
    del notes.asked["QLD", "Day"], notes.asked["SPY", "Day"]
    notes.not_before["QLD", "Day"] = TEN + timedelta(minutes=5)
    assert next_ask(notes, (), Watching(), HELD, TEN).symbol == "SPY"


def test_contracts_are_renewed():
    board = Watching(symbols=("MCL.F",))
    notes = notes_for(in_order(board, HELD))
    assert next_ask(notes, (), board, HELD, TEN) is None
    notes.looked_up |= {"SPY": TUESDAY - timedelta(29), "MCL.F": TUESDAY - timedelta(1)}
    assert next_ask(notes, (), board, HELD, TEN) == Ask("contract", "MCL.F")
    notes.looked_up |= {"SPY": TUESDAY - timedelta(30), "MCL.F": TUESDAY}
    assert next_ask(notes, (), board, HELD, TEN) == Ask("contract", "SPY")


def test_intraday_requests_never_pass_ibkrs_limit():
    board = Watching(bars=(("GLD", "5m"),))
    charts = charts_on((), board)
    notes = notes_for(in_order(board, HELD))
    notes.candles_asked = [TEN - timedelta(minutes=9)] * MOST_ASKED
    assert next_ask(notes, charts, board, HELD, TEN) is None
    later = TEN + timedelta(minutes=1)
    assert next_ask(notes, charts, board, HELD, later).what == "candles"


def test_the_chart_asked_longest_ago_goes_first():
    board = Watching(bars=(("GLD", "5m"), ("SPY", "5m")))
    notes = notes_for(in_order(board, HELD))
    notes.asked["GLD", "5m"] = TEN - timedelta(minutes=2)
    notes.asked["SPY", "5m"] = TEN - timedelta(minutes=3)
    assert next_ask(notes, charts_on((), board), board, HELD, TEN).symbol == "SPY"


# prices and options


def test_when_there_are_too_many_prices_the_lists_give_way():
    many = tuple(f"S{n}" for n in range(50))
    board = Watching(symbols=many, bars=(("GLD", "5m"),))
    wanted = to_stream(board, HELD, {*in_order(board, HELD)})
    assert wanted[:3] == [3, "GLD", "S0"]  # the option held, then what is on the screen
    assert len(wanted) == MAX_WATCHED
    assert {*many, "QLD", "PTON", "XIU.TO"} < set(wanted)
    assert "XLC" not in wanted
    assert to_stream(board, HELD, {"SPY"}) == [3, "SPY"]  # the rest isn't looked up yet


@pytest.mark.parametrize(
    "now, since, is_due",
    [
        ("2026-12-28T16:14", "2026-12-28T10:00", False),
        ("2026-12-28T16:15", "2026-12-28T10:00", True),
        ("2026-12-28T20:00", "2026-12-28T19:59:30", False),
        ("2026-12-28T20:00", None, False),
        ("2026-12-24T13:15", "2026-12-24T10:00", True),  # an early close
    ],
)
def test_when_option_prices_are_saved(now, since, is_due):
    options = [h for h in HELD if h.is_option]
    since = since and at(since).astimezone(UTC)
    assert marks_due(options, since, at(now)) == is_due
    assert not marks_due([], since, at(now))
