"""What the market reader has found so far. Safe between threads, and nothing here ever waits for
TWS or the store, so the account reader can ask it at any time."""

import threading
from collections import deque
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from app.broker.ibkr import Bar, KnownContract
from app.engine.trades import Holding
from app.market_days import last_moment, session_day, session_hours
from app.markets.dividends import Step, first_check, last_check
from app.markets.history import day_of, weekly
from app.markets.plan import has_dividends
from app.markets.quotes import (
    HELD_BACK,
    STANDS,
    OptionFigures,
    Price,
    Running,
    carried_on,
    figures_stand,
    may_be_a_split,
    quote_of,
    todays,
    yield_quote,
)
from app.markets.universe import LISTED_NAMES, LISTS, Listed, listed
from app.markets.yields import YIELDS

ALL = 0
CONNECTING = "The app is connecting to TWS for prices."
SILENT = "TWS has sent no US price for more than three minutes."

Greeks = tuple[float, float | None, float]


@dataclass
class _Series:
    """One list of candles, and when each part of it last changed."""

    bars: list[Bar] = field(default_factory=list)
    problem: str | None = None
    # The number of a change, and the time of the first candle it touched. ALL if any is gone.
    moves: deque[tuple[int, int]] = field(default_factory=lambda: deque(maxlen=100))


class Markets:
    def __init__(self, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._now = now
        self._lock = threading.Lock()
        self._number = 0
        self._series: dict[tuple[str, str], _Series] = {}  # "Day" is the finished days
        self._running: dict[str, Running] = {}
        self._prices: dict[str, Price] = {}
        self._checked: dict[str, datetime] = {}  # when more days were last asked for
        self._greeks: dict[int, OptionFigures] = {}
        self._dividends: dict[str, tuple[date, float | None]] = {}
        self._steps: dict[str, tuple[tuple[Step, ...], datetime]] = {}  # and when IBKR gave them
        self._stepped: dict[str, int] = {}  # the number of the change that brought them
        self._refused: dict[str, str] = {}
        self._contracts: dict[str, KnownContract] = {}
        self._is_delayed = False
        self._holdings: tuple[Holding, ...] | None = None
        self._problem: str | None = CONNECTING
        self._heard: datetime | None = None  # when TWS last sent a price
        self._heard_us: datetime | None = None  # and one of a US share or fund
        self._since: datetime | None = None  # when the last pause ended

    # for whoever shows it

    def quotes(self) -> dict[str, dict]:
        """As Quote in source.ts. A symbol without any close isn't there."""
        now = self._now()
        session = session_day(now)
        found = {}
        with self._lock:
            for (symbol, frame), series in self._series.items():
                if frame != "Day" or self._is_of_another(symbol):
                    continue
                if symbol in YIELDS:
                    quote = yield_quote(series.bars, session)
                else:
                    quote = quote_of(
                        symbol,
                        series.bars,
                        self._running.get(symbol),
                        self._price(symbol),
                        session,
                        now,
                        self._checked.get(symbol),
                        self._problem is not None,
                    )
                if quote is not None:
                    found[symbol] = quote
        return found

    def bars(self, symbol: str, frame: str) -> list[Bar] | None:
        """The oldest first, or None when there are none yet."""
        with self._lock:
            return self._bars(symbol, frame) or None

    def trouble(self, symbol: str, frame: str) -> str | None:
        """What is wrong with these candles, in a few words."""
        with self._lock:
            series = self._series.get((symbol, "Day" if frame == "Week" else frame))
            return series.problem if series else None

    def greeks(self) -> dict[int, Greeks]:
        """Delta, theta and the underlying's price by con_id, while they are still the latest."""
        now = self._now()
        with self._lock:
            return {
                con_id: (g.delta, g.theta, g.under)
                for con_id, g in self._greeks.items()
                if figures_stand(g, now)
            }

    def dividends(self) -> dict[str, tuple[date, float | None]]:
        """The next ex-dividend day of what is held, and the amount when IBKR gives it."""
        with self._lock:
            return dict(self._dividends)

    def steps(self, symbol: str) -> tuple[tuple[Step, ...], bool]:
        """What dividends took off its price, the oldest first, and whether that is all of them:
        IBKR was asked since the newest price there is, or it is nothing that pays any."""
        now = self._now()
        with self._lock:
            known = self._contracts.get(symbol)
            if symbol in YIELDS or (known is not None and not has_dividends(known)):
                return (), True
            steps, asked = self._steps.get(symbol, ((), None))
            if asked is None:
                return steps, False
            days = self._bars(symbol, "Day")
            # Without a newer price, as while TWS is closed, no dividend can have come off one.
            is_covered = bool(days) and asked >= first_check(day_of(days[-1]))
            return steps, is_covered or asked >= last_check(now)

    def stepped(self, symbol: str) -> int:
        """The number of the change that brought its steps, as in changed()."""
        with self._lock:
            return self._stepped.get(symbol, 0)

    def refused(self) -> dict[str, str]:
        """The symbols IBKR doesn't know, and why."""
        with self._lock:
            return dict(self._refused)

    def changed(
        self, seen: int, only: Collection[tuple[str, str]] | None = None
    ) -> tuple[int, list[tuple[str, str, list[Bar], bool]]]:
        """The candles that moved since `seen`: symbol, frame, and the end of the list from the
        first one that did, or all of it and True when what was there before no longer holds. With
        the number to ask with next time. `only` some of them, if given."""
        with self._lock:
            found = []
            for (symbol, frame), series in self._series.items():
                names = (frame, "Week") if frame == "Day" else (frame,)
                if only is not None:
                    names = [name for name in names if (symbol, name) in only]
                since = names and [start for number, start in series.moves if number > seen]
                if not since:
                    continue
                forgotten = len(series.moves) == series.moves.maxlen and series.moves[0][0] > seen
                start = ALL if forgotten else min(since)
                for name in names:
                    # A week's candle begins up to six days before the day that moved it.
                    first = start - 6 * 86_400 if name == "Week" else start
                    bars = [b for b in self._bars(symbol, frame) if b.time >= first]
                    if name == "Week":  # the first may be only the end of its week
                        bars = [b for b in weekly(bars) if b.time >= first]
                    found.append((symbol, name, bars, start == ALL))
            return self._number, found

    def listed(self) -> list[Listed]:
        """What IBKR has looked up, and the yields there are."""
        with self._lock:
            yields = [s for s in YIELDS if (s, "Day") in self._series]
            known = list(self._contracts.items())
        rates = [Listed(s, LISTED_NAMES[s], "Rate", "US Treasury") for s in yields]
        return [listed(symbol, contract) for symbol, contract in known] + rates

    def lists(self) -> dict[str, list[str]]:
        return {name: list(symbols) for name, symbols in LISTS.items()}

    def is_delayed(self) -> bool:
        """Whether any US share or fund that is followed comes 15 minutes late."""
        with self._lock:
            return self._is_delayed

    def is_running(self) -> bool:
        """Whether a US session is open, or the last of its late prices are still to come."""
        now = self._now()
        _, closes = session_hours(session_day(now))
        return now < closes + HELD_BACK

    def heard(self) -> datetime | None:
        """The last moment of a session at which prices came. None before any has."""
        with self._lock:
            heard = self._heard_us if self._is_silent() else self._heard
            return heard and last_moment(heard)

    def paused(self) -> str | None:
        """Why no prices are coming. None while they are."""
        with self._lock:
            return self._problem or (SILENT if self._is_silent() else None)

    def _is_silent(self) -> bool:
        """Whether US prices have stopped without a word from TWS. A currency or a future can go on
        when those have, so only US shares count. The first late ones come 15 minutes after the
        open, and nothing has to come after the last of them."""
        now = self._now()
        opens, closes = session_hours(session_day(now))
        if self._problem is not None or now >= closes + HELD_BACK:
            return False
        began = (opens + HELD_BACK, self._since, self._heard_us)
        return now - max(at for at in began if at) > STANDS

    def to_check(self) -> list[str]:
        """The symbols whose price looks split. It isn't shown until their days are asked for."""
        with self._lock:
            return [symbol for symbol in self._prices if self._price(symbol) is None]

    def holdings(self) -> tuple[Holding, ...] | None:
        """What the account reader last found. None before it has."""
        with self._lock:
            return self._holdings

    def _bars(self, symbol: str, frame: str) -> list[Bar]:
        if frame == "Week":
            return weekly(self._bars(symbol, "Day"))
        series = self._series.get((symbol, frame))
        if series is None:
            return []
        if frame != "Day" or symbol in YIELDS:
            return list(series.bars)
        today = self._today(symbol)
        if today is None or (series.bars and series.bars[-1].time >= today.time):
            return list(series.bars)
        return [*series.bars, today]

    def _is_of_another(self, symbol: str) -> bool:
        """Whether a share held by this name isn't the one these prices are of. The market reader
        sees to it in its next turn."""
        held = {h.con_id for h in self._holdings or () if (h.symbol, h.kind) == (symbol, "STK")}
        known = self._contracts.get(symbol)
        return bool(held and known) and held != {known.con_id}

    def _days(self, symbol: str) -> Sequence[Bar]:
        series = self._series.get((symbol, "Day"))
        return series.bars if series else ()

    def _price(self, symbol: str) -> Price | None:
        price, checked = self._prices.get(symbol), self._checked.get(symbol)
        session = session_day(self._now())
        if price and may_be_a_split(self._days(symbol), price, session, checked):
            return None
        return price

    def _today(self, symbol: str) -> Bar | None:
        running, price = self._running.get(symbol), self._price(symbol)
        return todays(self._days(symbol), running, price, session_day(self._now()))

    # for the readers

    def hold(self, holdings: Sequence[Holding]) -> None:
        with self._lock:
            self._holdings = tuple(holdings)

    def keep(
        self,
        symbol: str,
        frame: str,
        bars: Sequence[Bar],
        problem: str | None = None,
        checked: datetime | None = None,
    ) -> None:
        """All the candles of this kind, checked and in order. For "Day", the finished ones."""
        with self._lock:
            before = self._bars(symbol, frame)
            series = self._series.setdefault((symbol, frame), _Series())
            series.bars, series.problem = list(bars), problem
            if checked is not None:
                self._checked[symbol] = checked
            self._note_moves(symbol, frame, before, self._bars(symbol, frame))

    def run_on(self, symbol: str, running: Running) -> None:
        """The day's own candle, as IBKR has it so far."""
        with self._lock:
            before = self._today(symbol)
            self._running[symbol] = running
            self._note_moves(symbol, "Day", [before], [self._today(symbol)])

    def hear(
        self,
        prices: dict[str, Price],
        greeks: dict[int, OptionFigures],
        is_delayed: bool,
        heard: datetime,
        heard_us: datetime | None,
    ) -> None:
        """The latest of what is followed, and when TWS last sent any of it, and any of a US share.
        What isn't in it stays as it was, and gets old."""
        with self._lock:
            if self._heard is None or heard > self._heard:  # only something new ends a pause
                if self._problem is not None:
                    self._since = heard
                self._problem, self._heard = None, heard
            self._heard_us = heard_us or self._heard_us
            self._is_delayed = is_delayed
            for symbol, price in prices.items():
                before = self._today(symbol)
                self._prices[symbol] = price
                self._note_moves(symbol, "Day", [before], [self._today(symbol)])
            now = self._now()
            for con_id, figures in greeks.items():
                self._greeks[con_id] = carried_on(self._greeks.get(con_id), figures, now)

    def forget(self, symbol: str) -> None:
        """The symbol means another share now."""
        with self._lock:
            for frame in [frame for name, frame in self._series if name == symbol]:
                before = self._bars(symbol, frame)
                self._series[symbol, frame].bars = []
                self._series[symbol, frame].problem = None
                self._note_moves(symbol, frame, before, [])
            for known in (self._running, self._prices, self._checked, self._dividends, self._steps):
                known.pop(symbol, None)

    def pay(self, symbol: str, dividend: tuple[date, float | None] | None) -> None:
        with self._lock:
            self._dividends.pop(symbol, None)
            if dividend is not None:
                self._dividends[symbol] = dividend

    def step_down(self, symbol: str, steps: Sequence[Step], asked: datetime) -> None:
        """What dividends took off its price, as IBKR had it when asked."""
        with self._lock:
            self._steps[symbol] = tuple(steps), asked
            self._number += 1
            self._stepped[symbol] = self._number

    def know(self, contracts: dict[str, KnownContract], refused: dict[str, str]) -> None:
        with self._lock:
            self._contracts, self._refused = dict(contracts), dict(refused)

    def say(self, symbol: str, frame: str, problem: str) -> None:
        """Why no more of these candles come. Those there are stay."""
        with self._lock:
            self._series.setdefault((symbol, frame), _Series()).problem = problem

    def pause(self, problem: str) -> None:
        with self._lock:
            self._problem = problem

    def _note_moves(
        self, symbol: str, frame: str, before: Sequence[Bar | None], after: Sequence[Bar | None]
    ) -> None:
        """Note the first candle that isn't as it was. A page keeps what comes before that one, so
        when it mustn't, the whole list is noted: after one is gone, or where there was no list."""
        old, new = ({bar.time: bar for bar in bars if bar} for bars in (before, after))
        first = next((time for time, bar in new.items() if old.get(time) != bar), None)
        start = min(new, default=ALL)
        # Only the oldest can go without a word, as long as what is left is as it was.
        if any(time not in new and (time > start or first == start) for time in old) or not before:
            first = ALL if old or new else None
        if first is not None:
            self._number += 1
            moves = self._series.setdefault((symbol, frame), _Series()).moves
            if moves and moves[-1][1] == first:
                moves.pop()  # the last candle moves all day, and once is enough to know
            moves.append((self._number, first))
