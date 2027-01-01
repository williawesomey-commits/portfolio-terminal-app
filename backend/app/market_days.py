"""New York's trading days and sessions, by the rules in frontend/src/charts/calendar.ts."""

from datetime import date, datetime, time, timedelta
from functools import cache
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")

# Regular hours in New York.
OPENS = time(9, 30)
CLOSES = time(16)
CLOSES_EARLY = time(13)

# Whole-day closures that follow no rule, back to 1980, where the oldest price history starts.
EXTRA_CLOSURES = frozenset(
    date.fromisoformat(day)
    for day in (
        "1980-11-04",  # Election Day, for the last time
        "1985-09-27",  # Hurricane Gloria
        "1994-04-27",  # President Nixon
        "2001-09-11",  # September 11, reopening on the 17th
        "2001-09-12",
        "2001-09-13",
        "2001-09-14",
        "2004-06-11",  # President Reagan
        "2007-01-02",  # President Ford
        "2012-10-29",  # Hurricane Sandy
        "2012-10-30",
        "2018-12-05",  # President Bush
        "2025-01-09",  # President Carter
    )
)

MONDAY, THURSDAY, SATURDAY, SUNDAY = 0, 3, 5, 6


def _nth_weekday(year: int, month: int, weekday: int, nth: int) -> date:
    first = date(year, month, 1)
    return first + timedelta((weekday - first.weekday()) % 7 + (nth - 1) * 7)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    """Not for December, which no holiday needs."""
    last = date(year, month + 1, 1) - timedelta(1)
    return last - timedelta((last.weekday() - weekday) % 7)


def _easter(year: int) -> date:
    """Easter Sunday, by the anonymous Gregorian method."""
    a = year % 19
    b, c = divmod(year, 100)
    g = (8 * b + 13) // 25
    h = (19 * a + b - b // 4 - g + 15) % 30
    ell = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month, day = divmod(h + ell - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _observed(day: date) -> date:
    """A holiday on a Saturday is taken the Friday before, on a Sunday the Monday after."""
    if day.weekday() == SATURDAY:
        return day - timedelta(1)
    if day.weekday() == SUNDAY:
        return day + timedelta(1)
    return day


@cache
def _holidays(year: int) -> frozenset[date]:
    new_year = date(year, 1, 1)
    days = [
        # A Saturday New Year's Day is not moved to the Friday, which belongs to the old year.
        new_year + timedelta(1) if new_year.weekday() == SUNDAY else new_year,
        _nth_weekday(year, 2, MONDAY, 3),  # Presidents' Day
        _easter(year) - timedelta(2),  # Good Friday
        _last_weekday(year, 5, MONDAY),  # Memorial Day
        _observed(date(year, 7, 4)),
        _nth_weekday(year, 9, MONDAY, 1),  # Labor Day
        _nth_weekday(year, 11, THURSDAY, 4),  # Thanksgiving
        _observed(date(year, 12, 25)),
    ]
    if year >= 1998:
        days.append(_nth_weekday(year, 1, MONDAY, 3))  # Martin Luther King Jr. Day
    if year >= 2022:
        days.append(_observed(date(year, 6, 19)))  # Juneteenth
    return frozenset(days)


def is_trading_day(day: date) -> bool:
    weekend = day.weekday() >= SATURDAY
    return not weekend and day not in _holidays(day.year) and day not in EXTRA_CLOSURES


def _closes_early(day: date) -> bool:
    """For a trading day: July 3, the day after Thanksgiving and Christmas Eve."""
    after_thanksgiving = _nth_weekday(day.year, 11, THURSDAY, 4) + timedelta(1)
    return (day.month, day.day) in ((7, 3), (12, 24)) or day == after_thanksgiving


def session_hours(day: date) -> tuple[datetime, datetime] | None:
    """The regular session's open and close in New York, or None on a closed day."""
    if not is_trading_day(day):
        return None
    closes = CLOSES_EARLY if _closes_early(day) else CLOSES
    return datetime.combine(day, OPENS, NEW_YORK), datetime.combine(day, closes, NEW_YORK)


def is_open(now: datetime) -> bool:
    """Whether the regular session is on. `now` must say its time zone."""
    hours = session_hours(now.astimezone(NEW_YORK).date())
    return hours is not None and hours[0] <= now < hours[1]


def session_day(now: datetime) -> date:
    """The latest day whose regular session has opened. `now` must say its time zone."""
    day = now.astimezone(NEW_YORK).date()
    while (hours := session_hours(day)) is None or now < hours[0]:
        day -= timedelta(1)
    return day


def last_moment(now: datetime) -> datetime:
    """`now` while a session is open, else the latest close."""
    _, close = session_hours(session_day(now))
    return min(now.astimezone(NEW_YORK), close)
