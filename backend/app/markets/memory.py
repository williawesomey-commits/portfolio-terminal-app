"""What the market reader knows, in memory and in the store. The reader's thread alone uses it."""

import logging
import sqlite3
import threading
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

from app.broker.ibkr import Bar
from app.engine.trades import Holding
from app.market_days import NEW_YORK
from app.markets.dividends import Step
from app.markets.history import FRAMES, clean, last_day
from app.markets.plan import (
    ASKED_WITHIN,
    INTRADAY,
    Chart,
    Notes,
    Watching,
    charts_on,
    in_order,
    is_meant,
    shares_held,
)
from app.markets.shared import Markets
from app.markets.yields import YIELDS
from app.store import Store

log = logging.getLogger(__name__)


class Memory:
    def __init__(
        self,
        markets: Markets,
        store: Store,
        now: Callable[[], datetime],
        ending: threading.Event,
    ) -> None:
        self._markets = markets
        self._store = store
        self._now = now
        self._ending = ending
        self._is_read = False  # the store, once
        self._store_failed = False

        # As they were when this turn began, because other threads can change them at any time.
        self.watching = Watching()
        self.holdings: tuple[Holding, ...] = ()

        self.notes = Notes()
        self.charts: tuple[Chart, ...] = ()
        self.bars: dict[Chart, list[Bar]] = {}  # as IBKR sent them, and as they are stored
        self._followed: tuple[date, list[str]] | None = None  # as last noted in the store

    def recall(self, watching: Watching) -> None:
        """Bring in what the store has of anything newly followed, with or without TWS."""
        self.watching, self.holdings = watching, self._markets.holdings() or ()
        if not self._is_read:
            self._is_read = True
            _, stored = self.ask_store(self._store.contracts)
            for symbol, (known, day) in (stored or {}).items():
                self.notes.contracts[symbol], self.notes.looked_up[symbol] = known, day
            _, steps = self.ask_store(self._store.steps)
            for symbol, (found, at) in (steps or {}).items():
                self.notes.asked[symbol, "steps"] = at
                self._markets.step_down(symbol, found, at)
            _, asked = self.ask_store(self._store.asked_since, self._now() - ASKED_WITHIN)
            self.notes.candles_asked = asked or []
            self.tell_known()
        self._forget_others()
        self.charts = charts_on(self.charts, watching)
        symbols = in_order(self.watching, self.holdings)
        charts = [chart for chart in self.charts if chart[0] in symbols]
        for symbol, frame in [*((s, "Day") for s in symbols), *charts]:
            if (symbol, frame) not in self.bars:
                _, bars = self.ask_store(self._store.bars, symbol, frame)
                self.bars[symbol, frame] = bars or []
                if bars:
                    self.show(symbol, frame)
        today = self._now().astimezone(NEW_YORK).date()
        if self._followed != (today, symbols):
            self._followed = today, symbols
            self.ask_store(self._store.note_followed, [*symbols, *YIELDS], today)

    def _forget_others(self) -> None:
        """Let go of what is known by a symbol that means another share now, or two at once."""
        held = shares_held(self.watching, self.holdings)
        unclear = {symbol for symbol, con_id in held.items() if con_id is None}
        known = self.notes.contracts
        for symbol in {*in_order(self.watching, self.holdings), *unclear}:
            is_other = symbol in known and not is_meant(symbol, known[symbol], held)
            if not is_other and not (symbol in unclear and (symbol, "Day") in self.bars):
                continue
            known.pop(symbol, None)
            for noted in (self.notes.looked_up, self.notes.kept_until, self.notes.refused):
                noted.pop(symbol, None)
            for noted in (self.notes.newest, self.notes.asked, self.notes.not_before):
                for key in [key for key in noted if key[0] == symbol]:
                    del noted[key]
            for frame in FRAMES:
                self.bars.pop((symbol, frame), None)
                self.ask_store(self._store.keep_bars, symbol, frame, [])
            self.ask_store(self._store.forget_steps, symbol)
            self._markets.forget(symbol)
            self.tell_known()

    def show(self, symbol: str, frame: str, checked: datetime | None = None) -> None:
        """Hand over what is kept, checked, and note how far it goes."""
        kept = self.bars[symbol, frame]
        self._markets.keep(symbol, frame, *clean(kept, symbol, frame), checked)
        if frame == "Day":
            self.notes.kept_until[symbol] = last_day(kept)
        elif kept:
            self.notes.newest[symbol, frame] = kept[-1].time

    def keep(self, symbol: str, frame: str, bars: list[Bar]) -> None:
        if bars != self.bars.get((symbol, frame)):
            self.bars[symbol, frame] = bars
            self.ask_store(self._store.keep_bars, symbol, frame, bars)

    def keep_steps(self, symbol: str, steps: list[Step], asked: datetime) -> None:
        self.notes.asked[symbol, "steps"] = asked
        self.ask_store(self._store.keep_steps, symbol, steps, asked)
        self._markets.step_down(symbol, steps, asked)

    def tell_known(self) -> None:
        refused = {symbol: why for symbol, (_, why) in self.notes.refused.items()}
        self._markets.know(self.notes.contracts, refused)

    def ask_store(self, method: Callable[..., Any], *given: object) -> tuple[bool, Any]:
        """Whether it worked, and its answer. A failure, as with a full disk, is said once, and what
        is in memory goes on."""
        try:
            return True, method(*given)
        except sqlite3.Error as error:
            if not self._store_failed and not self._ending.is_set():
                log.error("The app can't keep prices in its data file (%s).", type(error).__name__)
            self._store_failed = True
            return False, None

    def start_again(self, symbol: str) -> None:
        """IBKR has changed the past, as after a split. Until all of it has come again there is no
        price, as the old closes and the new prices don't go together."""
        self.bars[symbol, "Day"] = []
        self.notes.kept_until[symbol] = None
        self.notes.asked.pop((symbol, "Day"), None)
        self._markets.keep(symbol, "Day", [])
        for frame in INTRADAY:
            chart = symbol, frame
            self.ask_store(self._store.keep_bars, symbol, frame, [])
            self.notes.newest.pop(chart, None)
            self.notes.asked.pop(chart, None)
            if chart in self.bars:
                self.bars[chart] = []
                self._markets.keep(symbol, frame, [])
