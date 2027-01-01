"""What the open pages want candles of, and what they are told. Nothing here waits for TWS."""

import json
import re
import threading
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Sequence

from app.broker.ibkr import Bar
from app.markets.history import FRAMES
from app.markets.plan import INTRADAY, Chart, Watching, currency_of, shares_held
from app.markets.shared import Markets
from app.markets.universe import followed
from app.markets.yields import YIELDS
from app.values import mask_text

# Seconds after which a page isn't coming back from a lost connection. A reload has a new name.
STREAM_IS_GONE = 60
PAGE_IS_GONE = 180  # seconds; an open page says once a minute what it shows
MOST_WATCHED = 200  # tickers, and lists of candles, on one page
MOST_BYTES = 20_000

# As in frontend/src/charts/formula.ts.
_SYMBOL = re.compile(r"[A-Z][A-Z0-9]*(\.[A-Z0-9]+)*")
_FRAMES = {*FRAMES, "Week"}


def is_chart(symbol: object, frame: object) -> bool:
    return _is_symbol(symbol) and isinstance(frame, str) and frame in _FRAMES


def _is_symbol(x: object) -> bool:
    return isinstance(x, str) and len(x) <= 20 and _SYMBOL.fullmatch(x) is not None


def is_page(x: object) -> bool:
    return isinstance(x, str) and len(x) <= 40


def read_watching(body: bytes) -> tuple[str, Watching] | None:
    """The page's own name, if it has one, and what it shows. None if this is anything else."""
    try:
        match json.loads(body):
            case {"symbols": [*symbols], "bars": [*bars], **rest}:
                page = rest.get("page", "")
            case _:
                return None
    except (ValueError, RecursionError):
        return None
    is_good = (
        is_page(page)
        and max(len(symbols), len(bars)) <= MOST_WATCHED
        and all(_is_symbol(s) for s in symbols)
        and all(isinstance(b, list) and len(b) == 2 and is_chart(*b) for b in bars)
    )
    return (page, Watching(tuple(symbols), tuple((s, f) for s, f in bars))) if is_good else None


class Pages:
    """What every open page shows, so that a second one doesn't stop the first one's candles."""

    def __init__(
        self,
        now: Callable[[], float],
        watch: Callable[[Watching], None],
        after: Callable[[float, Callable[[], None]], None],
    ) -> None:
        """`watch` is told what all of them show, and `after` does something so much later."""
        self._now, self._watch, self._after = now, watch, after
        self._lock = threading.Lock()
        self._pages: dict[str, tuple[float, Watching]] = {}
        self._streams: Counter[str] = Counter()
        self._ended: dict[str, object] = {}  # when its last stream did, as a mark of its own

    def show(self, page: str, watching: Watching) -> None:
        """The page that has just spoken comes last."""
        now = self._now()
        with self._lock:
            self._pages.pop(page, None)
            self._pages = {p: x for p, x in self._pages.items() if now - x[0] < PAGE_IS_GONE}
            self._pages[page] = now, watching
            self._tell()

    def open(self, page: str) -> None:
        with self._lock:
            self._streams[page] += 1
            self._ended.pop(page, None)

    def close(self, page: str) -> None:
        """Its stream has ended. Unless it opens another in time, nothing is followed for it."""
        with self._lock:
            self._streams[page] -= 1
            if self._streams[page] > 0:
                return
            del self._streams[page]
            end = self._ended[page] = object()
        self._after(STREAM_IS_GONE, lambda: self._drop(page, end))

    def _drop(self, page: str, end: object) -> None:
        with self._lock:
            if self._ended.get(page) is not end:
                return
            del self._ended[page]
            if self._pages.pop(page, None):
                self._tell()

    def _tell(self) -> None:
        """With the lock held, so that an older one never comes last."""
        shown = [w for _, w in self._pages.values()]
        symbols = tuple(dict.fromkeys(s for w in shown for s in w.symbols))
        self._watch(Watching(symbols, tuple(dict.fromkeys(b for w in shown for b in w.bars))))

    def charts(self) -> set[Chart]:
        with self._lock:
            return {chart for _, w in self._pages.values() for chart in w.bars}


def for_reader(watching: Watching, markets: Markets) -> Watching:
    """Without the days of what is followed anyway. Every list on a board needs those, and as a
    chart each would be asked for again every minute. A share held in another currency would also
    lose its price, because its name on a board means the US one. So it has no intraday chart."""
    anyway = {*followed(markets.holdings() or ())}
    foreign = _foreign(markets)
    return Watching(
        tuple(s for s in watching.symbols if s not in anyway),
        tuple((s, f)
            for s, f in watching.bars
            if (s not in foreign if f in INTRADAY else s not in anyway)
        ),
    )


def _foreign(markets: Markets) -> dict[str, str]:
    """The shares held in a currency that their name alone doesn't mean, and which one."""
    return {
        h.symbol: h.currency
        for h in markets.holdings() or ()
        if h.kind == "STK" and h.currency != currency_of(h.symbol)
    }


def answer(
    markets: Markets, symbol: str, frame: str, end: tuple[Sequence[Bar], bool] | None = None
) -> dict:
    """`dividends` is what they took off the closes, and whether none is missing.
    `coming` is true when there are none yet. `end` is what moved, and whether that is the
    whole list. A page joins what isn't to what it has."""
    problem, is_coming = _state(markets, symbol, frame)
    bars, is_whole = end or (markets.bars(symbol, frame) or (), True)
    steps, is_sure = markets.steps(symbol)
    has_any = bars or markets.bars(symbol, "Day" if frame == "Week" else frame)
    return {
        "symbol": symbol,
        "frame": frame,
        "bars": [[b.time, b.open, b.high, b.low, b.close, b.volume] for b in bars],
        "dividends": {"steps": steps, "sure": is_sure},
        "problem": problem,
        "coming": is_coming and not has_any,
        "whole": is_whole,
    }


def _state(markets: Markets, symbol: str, frame: str) -> tuple[str | None, bool]:
    """What is wrong with these candles, and whether they can still come."""
    if symbol in YIELDS and frame in INTRADAY:
        return "Yields come once a day", False
    if symbol in markets.refused():
        # Some futures aren't asked about, because the app doesn't know their exchange.
        whose = "The app doesn't know" if symbol.endswith(".F") else "IBKR has no"
        return f"{whose} {symbol}", False
    if shares_held(Watching(), markets.holdings() or ()).get(symbol, 0) is None:
        return f"{symbol} is two different shares here", False
    if frame in INTRADAY and (currency := _foreign(markets).get(symbol)):
        return f"{symbol} is held in {currency}, so only days", False
    problem = markets.trouble(symbol, frame)
    return problem and mask_text(problem), True


class Moves:
    """What one page's stream says about candles: those that move, a dividend that came off them,
    and what becomes wrong."""

    def __init__(self, markets: Markets, charts: Callable[[], Collection[Chart]]) -> None:
        self._markets, self._charts = markets, charts
        self._seen, _ = markets.changed(0, ())
        self._said: dict[Chart, tuple[str | None, bool]] = {}

    def new(self) -> Iterator[dict]:
        charts = self._charts()
        before = self._seen
        self._seen, moved = self._markets.changed(before, charts)
        ends = {(symbol, frame): end for symbol, frame, *end in moved}
        for chart in charts:
            problem, _ = _state(self._markets, *chart)
            _, is_sure = self._markets.steps(chart[0])
            # Until a chart is first looked at, the page has only what it asked for itself.
            was = self._said.get(chart, (None, is_sure))
            self._said[chart] = problem, is_sure
            is_new = was != (problem, is_sure) or self._markets.stepped(chart[0]) > before
            if chart in ends or is_new:
                yield answer(self._markets, *chart, ends.get(chart, ((), False)))
