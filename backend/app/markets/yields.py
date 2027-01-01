"""US Treasury yields, daily, from its par yield curve and par real yield curve. In percent."""

import csv
import math
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.broker.ibkr import Bar
from app.market_days import NEW_YORK

BASE = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "daily-treasury-rates.csv/"
)
USER_AGENT = "yield-reader/1.0"
MOST_BYTES = 1_000_000  # a year is about 20 thousand

# Each file, and what it calls the columns that are read. The two spell "year" differently.
_FILES = {
    "daily_treasury_yield_curve": {"2 Yr": "US2Y", "10 Yr": "US10Y"},
    "daily_treasury_real_yield_curve": {"10 YR": "US10R"},
}
YIELDS = tuple(name for columns in _FILES.values() for name in columns.values())
_OFFLINE = "The app couldn't reach the Treasury, so check your internet and try again."
_BROKEN = "The Treasury's yields aren't readable right now, so try again later."


class YieldError(Exception):
    """The yields couldn't be fetched or read. One plain sentence."""


def _download(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=60) as reply:
        body = reply.read(MOST_BYTES + 1)
        # A read with a limit doesn't complain when the connection drops partway.
        if len(body) <= MOST_BYTES and reply.length:
            raise OSError("cut short")
        return body


def fetch(
    year: int, get: Callable[[str], bytes] = _download, today: date | None = None
) -> dict[str, list[tuple[date, float]]]:
    """One year of US2Y, US10Y and US10R, the oldest first.

    A year whose first yields aren't out yet comes back empty, so in the first days of January ask
    for last year too, or late December is missed. `today` is New York's.
    """
    this_year = (today or datetime.now(NEW_YORK).date()).year
    found = {}
    for kind, columns in _FILES.items():
        url = f"{BASE}{year}/all?type={kind}&field_tdr_date_value={year}&page&_format=csv"
        try:
            body = get(url)
        except HTTPError as error:
            if error.code != 404 or year < this_year:
                raise YieldError(_BROKEN) from None
            found.update({name: [] for name in columns.values()})
            continue
        except Exception:
            raise YieldError(_OFFLINE) from None
        found.update(_read(body, columns, year))
    return found


def _read(
    body: bytes, columns: dict[str, str], year: int
) -> dict[str, list[tuple[date, float]]]:
    """An empty cell or line is left out. Anything else that is wrong refuses the whole file."""
    if len(body) > MOST_BYTES:
        raise YieldError(_BROKEN)
    found = {name: [] for name in columns.values()}
    try:
        lines = body.decode("utf-8-sig").splitlines()
        header, *rows = csv.reader(line for line in lines if line.strip())
        at = {name: header.index(column) for column, name in columns.items()}
        dated = header.index("Date")
        seen = set()
        for row in rows:
            if len(row) != len(header):
                raise ValueError("a line of the wrong length")
            day = datetime.strptime(row[dated], "%m/%d/%Y").date()
            if day.year != year or day in seen:
                raise ValueError("a day of another year, or one that is there twice")
            seen.add(day)
            for name, place in at.items():
                if not row[place]:
                    continue
                value = float(row[place])
                if not math.isfinite(value):
                    raise ValueError("not a number")
                found[name].append((day, value))
    except (ValueError, csv.Error):
        raise YieldError(_BROKEN) from None
    return {name: sorted(values) for name, values in found.items()}


def as_bars(rows: Sequence[tuple[date, float]]) -> list[Bar]:
    """Daily candles, the oldest first. A yield is one figure a day, so all four prices are it."""
    return [
        Bar(int(datetime(d.year, d.month, d.day, tzinfo=UTC).timestamp()), v, v, v, v, None)
        for d, v in sorted(rows)
    ]
