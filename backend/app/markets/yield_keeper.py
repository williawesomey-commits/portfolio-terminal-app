"""Keeps US yields up to date, in a thread of its own: the Treasury can take minutes to answer."""

import logging
import sqlite3
import threading
import traceback
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from app.market_days import NEW_YORK
from app.markets.history import finished_at, last_day, last_weekday, merge
from app.markets.shared import Markets
from app.markets.yields import YIELDS, YieldError, as_bars, fetch
from app.store import Store

log = logging.getLogger(__name__)

YEARS = 6
OUT_BY = 10  # January, when a new year's first yields must be there
LOOK_EVERY = 60  # seconds
TRY_AGAIN = timedelta(hours=1)
NOT_OUT = "The Treasury has no yields for this year yet, so the app will look again."


def years_to_ask(kept_until: date | None, today: date) -> list[int]:
    """Six years the first time, and then those that can have days not kept yet."""
    first = today.year - YEARS + 1 if kept_until is None else kept_until.year
    if today.month == 1 and today.day < OUT_BY:
        first = min(first, today.year - 1)  # late December can still be missing
    return list(range(min(first, today.year), today.year + 1))


def due(fetched: datetime | None, now: datetime, kept_until: date | None) -> bool:
    """Not since the app started, or not since the latest 18:00 in New York. When the Treasury is
    late with a weekday, every hour that evening. The bond market has holidays of its own, so at
    midnight that ends."""
    if fetched is None:
        return True
    today = now.astimezone(NEW_YORK).date()
    ready = finished_at(today)
    if now < ready:
        return fetched < finished_at(today - timedelta(1))
    is_missing = today == last_weekday(today) and (kept_until is None or kept_until < today)
    return fetched < ready or (is_missing and now - fetched >= TRY_AGAIN)


class YieldKeeper(threading.Thread):
    def __init__(
        self,
        markets: Markets,
        store: Store,
        fetch: Callable[..., dict[str, list[tuple[date, float]]]] = fetch,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        super().__init__(name="yield keeper", daemon=True)
        self._markets = markets
        self._store = store
        self._fetch = fetch
        self._now = now
        self._ending = threading.Event()
        self._is_shown = False
        self._fetched: datetime | None = None
        self._kept_until: date | None = None  # the last day that all of them have
        self._try_at: datetime | None = None
        self._said: str | None = None  # why the last try failed

    def stop(self) -> None:
        """Nothing is kept after this, even if a year is on its way."""
        self._ending.set()

    def run(self) -> None:
        while not self._ending.is_set():
            self.step()
            self._ending.wait(LOOK_EVERY)

    def step(self) -> None:
        """Fetch what is due. A failure keeps what is stored, and is tried again an hour later."""
        now = self._now()
        if self._try_at is not None and now < self._try_at:
            return
        try:
            if not self._is_shown:
                self._show()
            if due(self._fetched, now, self._kept_until):
                self._ask(now)
            self._try_at = self._said = None
        except YieldError as error:
            self._say(str(error))
        except sqlite3.Error as error:
            self._say(f"The app can't use its data file ({type(error).__name__}).")
        except Exception as error:
            place = traceback.extract_tb(error.__traceback__)[-1]
            self._say(f"{type(error).__name__} at {place.filename}:{place.lineno}")

    def _show(self) -> None:
        for symbol in YIELDS:
            if bars := self._store.bars(symbol, "Day"):
                self._markets.keep(symbol, "Day", bars)
        self._is_shown = True

    def _ask(self, now: datetime) -> None:
        """All the years or none, so that no gap is left between them."""
        today = now.astimezone(NEW_YORK).date()
        kept = {symbol: self._store.bars(symbol, "Day") for symbol in YIELDS}
        ends = [last_day(bars) for bars in kept.values()]
        found = {symbol: [] for symbol in YIELDS}
        for year in years_to_ask(None if None in ends else min(ends), today):
            got = self._fetch(year, today=today)
            if self._ending.is_set():
                return
            is_early = (today.month, today.day) < (1, OUT_BY)
            if year == today.year and not is_early and not all(got[s] for s in YIELDS):
                raise YieldError(NOT_OUT)
            for symbol in YIELDS:
                found[symbol] += got[symbol]
        for symbol in YIELDS:
            bars = merge(kept[symbol], as_bars(found[symbol]))
            if bars != kept[symbol]:
                self._store.keep_bars(symbol, "Day", bars)
            if bars:
                self._markets.keep(symbol, "Day", bars)
            kept[symbol] = bars
        ends = [last_day(bars) for bars in kept.values()]
        self._fetched, self._kept_until = now, None if None in ends else min(ends)

    def _say(self, why: str) -> None:
        """Once for each reason."""
        self._try_at = self._now() + TRY_AGAIN
        if why != self._said and not self._ending.is_set():
            log.error("The yields weren't fetched. %s", why)
        self._said = why
