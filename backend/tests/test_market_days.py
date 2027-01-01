"""New York's trading days, and the session the clock on screen belongs to."""

from datetime import date, datetime

import pytest

from app.market_days import NEW_YORK, is_trading_day, last_moment, session_day, session_hours


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK)


@pytest.mark.parametrize(
    "day, is_open",
    [
        ("2026-12-25", False),
        ("2026-07-03", False),
        ("2026-04-03", False),
        ("2021-12-31", True),
        ("2025-01-09", False),
    ],
)
def test_trading_days(day, is_open):
    assert is_trading_day(date.fromisoformat(day)) is is_open


@pytest.mark.parametrize(
    "day, hours",
    [
        ("2026-12-28", ("2026-12-28T09:30", "2026-12-28T16:00")),
        ("2026-11-27", ("2026-11-27T09:30", "2026-11-27T13:00")),  # after Thanksgiving
        ("2026-12-25", None),
    ],
)
def test_session_hours(day, hours):
    expected = None if hours is None else (at(hours[0]), at(hours[1]))
    assert session_hours(date.fromisoformat(day)) == expected


@pytest.mark.parametrize(
    "now, day, moment",
    [
        ("2026-12-27T14:00", "2026-12-24", "2026-12-24T13:00"),  # Sunday, after an early close
        ("2026-12-28T09:29", "2026-12-24", "2026-12-24T13:00"),  # before the open
        ("2026-12-28T09:30", "2026-12-28", "2026-12-28T09:30"),
        ("2026-12-28T11:20", "2026-12-28", "2026-12-28T11:20"),
        ("2026-12-28T18:00", "2026-12-28", "2026-12-28T16:00"),
    ],
)
def test_the_latest_session(now, day, moment):
    assert session_day(at(now)) == date.fromisoformat(day)
    assert last_moment(at(now)) == at(moment)


def test_a_time_in_another_zone_is_read_as_new_yorks():
    now = datetime.fromisoformat("2026-12-28T15:00+00:00")  # 10:00 in New York
    assert session_day(now) == date(2026, 12, 28)
    assert last_moment(now) == now
    assert last_moment(now).tzinfo == NEW_YORK
