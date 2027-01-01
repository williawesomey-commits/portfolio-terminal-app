"""What dividends took off the price, from IBKR's two daily series."""

from datetime import UTC, datetime

import pytest

from app.broker.ibkr import Bar
from app.market_days import NEW_YORK
from app.markets.dividends import last_check, steps_between


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK)


def stamp(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp())


def series(**closes):
    """Closes by day, as d21=100.0 for December 21, 2026."""
    return [
        Bar(stamp(f"2026-12-{name[1:]}"), None, None, None, close, None)
        for name, close in closes.items()
    ]


EVENING = at("2026-12-24T19:00")
PLAIN = series(d21=100.0, d22=98.0, d23=99.0, d24=101.0)


def test_a_dividend_is_a_step_on_its_ex_day():
    adjusted = series(d21=98.0, d22=98.0, d23=99.0, d24=101.0)
    assert steps_between(PLAIN, adjusted, EVENING) == [(stamp("2026-12-22"), pytest.approx(0.98))]


def test_two_dividends_are_two_steps_and_each_is_its_own():
    adjusted = series(d21=100 * 0.98 * 0.9, d22=98 * 0.9, d23=99.0, d24=101.0)
    assert steps_between(PLAIN, adjusted, EVENING) == [
        (stamp("2026-12-22"), pytest.approx(0.98)),
        (stamp("2026-12-23"), pytest.approx(0.9)),
    ]


def test_no_dividend_is_no_step_and_neither_is_the_noise_ibkr_sends():
    assert steps_between(PLAIN, PLAIN, EVENING) == []
    noisy = [Bar(b.time, None, None, None, b.close * (1 - 2e-6 * (k % 2)), None)
             for k, b in enumerate(PLAIN)]  # fmt: skip
    assert steps_between(PLAIN, noisy, EVENING) == []


def test_a_very_small_dividend_counts():
    adjusted = series(d21=100 * (1 - 3e-5), d22=98.0, d23=99.0, d24=101.0)
    assert len(steps_between(PLAIN, adjusted, EVENING)) == 1


def test_todays_ex_day_is_seen_while_today_still_moves():
    # The two answers are half a second apart, so today's own closes don't have to agree.
    adjusted = series(d21=99.0, d22=97.02, d23=98.01, d24=101.4)
    [(day, step)] = steps_between(PLAIN, adjusted, at("2026-12-24T11:00"))
    assert day == stamp("2026-12-24") and step == pytest.approx(0.99)


def test_a_dividend_taken_off_before_its_day_comes_counts_for_every_day_there_is():
    adjusted = series(d21=99.0, d22=97.02, d23=98.01, d24=99.99)
    [(day, step)] = steps_between(PLAIN, adjusted, EVENING)
    assert day == stamp("2026-12-25") and step == pytest.approx(0.99)


def test_after_a_long_weekend_it_belongs_to_the_day_it_is_seen_on():
    """With no candle of Monday yet, and not to Friday's holiday, which is in the week before."""
    adjusted = series(d21=99.0, d22=97.02, d23=98.01, d24=99.99)
    [(day, _)] = steps_between(PLAIN, adjusted, at("2026-12-28T09:46"))
    assert day == stamp("2026-12-28")


@pytest.mark.parametrize(
    "adjusted",
    [
        [],
        PLAIN[:1],
        PLAIN[2:],  # days are missing
        series(d21=100.0, d22=97.0, d23=99.0, d24=101.0),  # it falls again
        series(d21=101.0, d22=98.98, d23=99.99, d24=102.01),  # above the price
        series(d21=50.0, d22=98.0, d23=99.0, d24=101.0),  # one of them isn't split yet
        series(d21=0.0, d22=98.0, d23=99.0, d24=101.0),
    ],
)
def test_series_that_do_not_belong_together_say_nothing(adjusted):
    assert steps_between(PLAIN, adjusted, EVENING) is None


@pytest.mark.parametrize(
    ("now", "since"),
    [
        ("2026-12-28T08:00", "2026-12-25T18:00"),  # Monday morning: since Friday was over
        ("2026-12-28T09:40", "2026-12-25T18:00"),  # no late price of today has come
        ("2026-12-28T09:45", "2026-12-28T09:45"),
        ("2026-12-28T17:59", "2026-12-28T09:45"),
        ("2026-12-28T18:00", "2026-12-28T18:00"),
        ("2026-12-27T12:00", "2026-12-25T18:00"),
        ("2026-11-26T10:00", "2026-11-26T09:45"),  # Thanksgiving, but Toronto trades
        ("2026-11-26T18:30", "2026-11-26T18:00"),
    ],
)
def test_ibkr_is_asked_after_the_open_and_after_the_day(now, since):
    assert last_check(at(now)) == at(since)
