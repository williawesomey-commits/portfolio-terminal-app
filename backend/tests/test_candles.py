"""Checking, joining and asking for candles."""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.broker.ibkr import Bar
from app.market_days import NEW_YORK
from app.markets.history import (
    CHECK_SPLIT,
    ask_for,
    clean,
    finished,
    last_day,
    merge,
    was_rewritten,
    weekly,
)


def stamp(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp())


def bar(when, close, open=None, high=None, low=None, volume=100.0):
    """A candle that opens at its close unless told otherwise."""
    open = close if open is None else open
    ends = [x for x in (open, close) if x is not None] or [None]
    return Bar(stamp(when), open, high or max(ends), low or min(ends), close, volume)


def days(*closes, start="2026-12-14"):
    """Daily candles on consecutive days, which must stay inside one week."""
    first = date.fromisoformat(start)
    return [bar((first + timedelta(k)).isoformat(), c) for k, c in enumerate(closes)]


# checking


def test_a_made_up_bar_on_a_closed_day_is_dropped():
    good = [bar("2026-12-24", 100), bar("2026-12-28", 101)]
    flat = bar("2026-12-25", 100, volume=0.0)
    assert clean([good[0], flat, good[1]], "SPY", "Day") == (good, None)


def test_a_bar_with_no_close_is_dropped():
    first, none, last = days(100, None, 101)
    assert clean([first, none, last], "SPY", "Day") == ([first, last], None)


@pytest.mark.parametrize("symbol", ["XIU.TO", "USDCAD"])
def test_other_markets_keep_their_bars_on_a_us_holiday(symbol):
    thanksgiving = [bar("2026-11-25", 40), bar("2026-11-26", 40.1), bar("2026-11-27", 40.2)]
    assert clean(thanksgiving, symbol, "Day") == (thanksgiving, None)
    assert len(clean(thanksgiving, "SPY", "Day")[0]) == 2


def test_empty_candles_after_an_early_close_are_dropped():
    def five(when, volume):
        there = datetime.fromisoformat(f"{when}").replace(tzinfo=NEW_YORK)
        return Bar(int(there.timestamp()), 40, 40, 40, 40, volume)

    last, quiet = five("2026-12-24T12:55", 900.0), five("2026-12-24T11:00", 0.0)
    after = [five("2026-12-24T13:00", 0.0), five("2026-12-24T13:25", 0.0)]
    for symbol in ("XIU.TO", "SPY"):
        assert clean([quiet, last, *after], symbol, "5m") == ([quiet, last], None)
    for symbol in ("USDCAD", "MNQ.F"):
        assert clean([quiet, last, *after], symbol, "5m")[0] == [quiet, last, *after]
    # A trade is a trade, an unknown volume isn't none, and a whole day has none of this.
    late, unknown = five("2026-12-24T13:00", 5.0), five("2026-12-24T13:05", None)
    assert clean([last, late, unknown], "XIU.TO", "5m")[0] == [last, late, unknown]
    whole = [five("2026-12-23T15:55", 0.0), five("2026-12-23T16:00", 0.0)]
    assert clean(whole, "XIU.TO", "5m")[0] == whole


def test_the_closed_day_rule_is_for_daily_bars():
    # The second is 7 pm in New York on December 24, but midnight UTC as a daily one is.
    inside_a_day = [bar("2026-12-24T23:00", 100), bar("2026-12-25", 100)]
    assert clean(inside_a_day, "SPY", "1h") == (inside_a_day, None)


@pytest.mark.parametrize(
    "opened", [50.5, 33, 25, 20, 10, 200, 300, 400, 500, 1000, 47.1, 52.9]
)
def test_a_jump_like_a_split_hides_what_came_before(opened):
    before, after = days(99, 100), days(opened * 1.2, opened, start="2026-12-16")
    after[0] = bar("2026-12-16", opened * 1.2, open=opened)
    assert clean([*before, *after], "KO", "Day") == (after, "Check for a split")


@pytest.mark.parametrize("opened", [82, 75, 66.7, 62, 55, 46.5, 125, 150, 175])
def test_a_real_move_stays(opened):
    real = days(99, 100, opened)
    assert clean(real, "KO", "Day") == (real, None)


@pytest.mark.parametrize(
    "symbol, before_it, before, day, opened",
    [
        ("VIXY", "2024-08-02", 61.88, "2024-08-05", 89.40),
        ("NVDL", "2023-05-24", 2.966, "2023-05-25", 4.222),
        ("ZZZZ", "2025-10-20", 100, "2025-10-21", 157),
        ("SOXL", "2026-11-20", 30.88, "2026-11-23", 44.82),
    ],
)
def test_jumps_of_about_a_half_stay(symbol, before_it, before, day, opened):
    real = [bar(before_it, before), bar(day, opened)]
    assert clean(real, symbol, "Day") == (real, None)


def test_a_candle_size_the_app_does_not_know_is_refused():
    with pytest.raises(ValueError, match="1 day"):
        clean(days(1, 2), "SPY", "1 day")  # IBKR's name for it, not the app's


def test_a_fall_during_the_day_is_no_split():
    real = [bar("2026-12-14", 100), bar("2026-12-15", 50, open=99), bar("2026-12-16", 50)]
    assert clean(real, "KO", "Day") == (real, None)


def test_only_what_follows_the_last_split_stays():
    assert clean(days(100, 50, 51, 17), "KO", "Day") == (days(17, start="2026-12-17"), CHECK_SPLIT)


def test_a_split_is_seen_across_bars_that_are_dropped():
    first, none, last = days(100, None, 50)
    assert clean([first, none, last], "KO", "Day") == ([last], CHECK_SPLIT)


def test_a_bar_with_no_open_is_kept():
    first, last = days(100, 101)
    last = Bar(last.time, None, None, None, 101, None)
    assert clean([first, last], "KO", "Day") == ([first, last], None)


def test_nothing_is_wrong_with_no_candles():
    assert (clean([], "SPY", "Day"), weekly([]), merge([], [])) == (([], None), [], [])


# weeks


def test_a_week_is_stamped_with_its_monday():
    christmas = [
        bar("2026-12-21", 101, open=100, high=103, low=99),
        bar("2026-12-22", 104, open=101, high=105, low=100),
        bar("2026-12-23", 102, open=104, high=104.5, low=97),
        bar("2026-12-24", 103, open=102, high=103.5, low=101.5),
    ]
    after = bar("2026-12-28", 110)
    assert weekly([*christmas, after]) == [
        Bar(stamp("2026-12-21"), 100, 105, 97, 103, 400.0),
        Bar(stamp("2026-12-28"), 110, 110, 110, 110, 100.0),
    ]


def test_a_week_that_starts_on_a_holiday_still_has_its_monday():
    [week] = weekly([bar("2026-09-08", 5), bar("2026-09-11", 6)])  # after Labor Day
    assert (week.time, week.open, week.close) == (stamp("2026-09-07"), 5, 6)


def test_what_is_missing_in_a_week_is_not_zero():
    first = Bar(stamp("2026-12-21"), None, None, None, 1.38, None)
    second = Bar(stamp("2026-12-22"), 1.39, 1.40, 1.37, 1.385, None)
    assert weekly([first]) == [first]
    assert weekly([first, second]) == [Bar(first.time, 1.39, 1.40, 1.37, 1.385, None)]
    assert weekly([bar("2026-12-21", 5), first])[0].volume is None  # not known in full


# joining


def test_the_new_candle_wins():
    kept, new = days(1, 2, 3), days(30, 4, start="2026-12-16")
    assert merge(kept, new) == [*days(1, 2), *new]
    assert merge(new, kept) == [*kept, new[1]]


# the overlap


def test_a_mismatch_in_the_overlap_means_fetching_it_all_again():
    kept = days(100, 102, 104)
    assert not was_rewritten(kept, days(102, 104, 105, start="2026-12-15"))
    assert not was_rewritten(kept, days(102.5, 104, 105, start="2026-12-15"))  # under 0.5%
    assert was_rewritten(kept, days(103.02, 104, 105, start="2026-12-15"))  # 1%
    assert was_rewritten(kept, days(51, 52, 52.5, start="2026-12-15"))  # a split


def test_the_last_kept_day_is_compared_too():
    assert not was_rewritten(days(100, 102), days(102, 104, start="2026-12-15"))
    assert was_rewritten(days(100, 102), days(51, 52, start="2026-12-15"))


def test_an_overlap_that_can_not_be_compared_does_not_pass():
    kept = days(100, 102, 104)
    assert was_rewritten(kept, days(105, 106, start="2026-12-17"))
    assert was_rewritten(kept, days(None, 105, start="2026-12-16"))


def test_with_nothing_kept_or_nothing_new_there_is_no_mismatch():
    assert not was_rewritten([], days(1, 2)) and not was_rewritten(days(1, 2), [])


# finished days


def new_york(text):
    return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK)


@pytest.mark.parametrize(
    "asked_at, whole",
    [
        ("2026-12-18T11:00", False),
        ("2026-12-18T16:10", False),  # without a subscription, the last minutes are missing
        ("2026-12-18T17:10", False),  # a currency and a future have only just closed
        ("2026-12-18T18:00", True),
        ("2026-12-19T09:00", True),
    ],
)
def test_a_day_is_finished_once_every_market_has_closed(asked_at, whole):
    thursday, friday = days(100, 101, start="2026-12-17")
    expected = [thursday, friday] if whole else [thursday]
    assert finished([thursday, friday], new_york(asked_at)) == expected
    assert finished([thursday, friday], new_york(asked_at).astimezone(UTC)) == expected


def test_a_currencys_next_day_starts_the_evening_before():
    friday, monday = bar("2026-12-18", 1.38), bar("2026-12-21", 1.39)
    assert finished([friday, monday], new_york("2026-12-20T19:00")) == [friday]


def test_the_last_day_kept():
    assert last_day([]) is None
    assert last_day(days(100, 101)) == date(2026, 12, 15)
    assert last_day(days(100, None)) == date(2026, 12, 14)  # no close, so still wanted


@pytest.mark.parametrize("symbol", ["SPY", "XIU.TO", "USDCAD", "MCL.F"])
def test_a_candle_fetched_mid_session_is_asked_for_again(symbol):
    """Friday's, fetched at 11:00, then wanted that evening, on Saturday and on Sunday."""
    fetched = days(100, 101, start="2026-12-17")
    kept = finished(fetched, new_york("2026-12-18T11:00"))
    for today in (18, 19, 20):
        assert ask_for(last_day(kept), date(2026, 12, today), symbol) == "3 D"
    kept = finished(fetched, new_york("2026-12-18T18:30"))
    for today in (18, 19, 20):
        assert ask_for(last_day(kept), date(2026, 12, today), symbol) is None


# asking


@pytest.mark.parametrize(
    "kept_until, today, ask",
    [
        (None, "2026-12-28", "5 Y"),
        ("2026-12-23", "2026-12-28", "5 D"),
        ("2026-12-24", "2026-12-28", "4 D"),  # the 25th counts, though it adds nothing
        ("2026-12-28", "2026-12-28", None),
        ("2026-12-24", "2026-12-27", None),  # a holiday and a weekend
        ("2025-06-02", "2026-12-28", "5 Y"),
    ],
)
def test_how_much_to_ask_for(kept_until, today, ask):
    kept = kept_until and date.fromisoformat(kept_until)
    assert ask_for(kept, date.fromisoformat(today), "SPY") == ask


@pytest.mark.parametrize(
    "symbol, ask", [("XIU.TO", "3 D"), ("USDCAD", "3 D"), ("SPY", None), ("MCL.F", None)]
)
def test_other_markets_do_not_wait_on_a_us_holiday(symbol, ask):
    thanksgiving = date(2026, 11, 26)
    assert ask_for(date(2026, 11, 25), thanksgiving, symbol) == ask
    assert ask_for(date(2026, 11, 27), date(2026, 11, 29), symbol) is None  # a weekend


@pytest.mark.parametrize("symbol", ["SPY", "XIU.TO", "USDCAD", "MCL.F"])
@pytest.mark.parametrize("newest", [date(2026, 12, 29), date(2026, 12, 30)])
def test_what_is_asked_for_always_reaches_the_last_kept_day(symbol, newest):
    """In the evening a currency and a future already have a candle dated tomorrow."""
    today = date(2026, 12, 29)
    back = [newest - timedelta(n) for n in range(400)]
    weekdays = [day for day in back if day.weekday() < 5]
    for kept_until in [day for day in weekdays if day < today][:200]:
        ask = ask_for(kept_until, today, symbol)
        assert kept_until in weekdays[: int(ask.split()[0])]


def test_an_evening_fetch_of_a_currency_is_no_rewrite():
    """Monday is kept, and on Tuesday at 19:00 the newest candle is Wednesday's."""
    ibkr = days(1.36, 1.37, 1.38, start="2026-12-14")
    kept = ibkr[:1]
    ask = ask_for(last_day(kept), date(2026, 12, 15), "USDCAD")
    assert not was_rewritten(kept, ibkr[-int(ask.split()[0]) :])
