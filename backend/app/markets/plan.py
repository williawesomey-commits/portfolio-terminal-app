"""What to ask IBKR for next, and which prices to follow. Pure: the reader carries it out."""

from collections.abc import Collection, Container, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Literal

from app.broker.ibkr import CURRENCIES, MAX_WATCHED, KnownContract
from app.engine.funds import FUNDS
from app.engine.trades import Holding
from app.market_days import CLOSES, NEW_YORK, OPENS, SATURDAY, session_day, session_hours
from app.markets.dividends import last_check
from app.markets.history import ALL, FRAMES, ask_for, finished_at, last_weekday
from app.markets.quotes import HELD_BACK
from app.markets.universe import followed
from app.markets.yields import YIELDS

INTRADAY = tuple(frame for frame in FRAMES if frame != "Day")
MOST_CHARTS = 10  # intraday ones kept up to date at once
AGAIN = timedelta(seconds=60)
RUNNING_AGAIN = timedelta(minutes=15)  # the day's candle, where no chart shows it
RECENT, RECENT_NAME = timedelta(hours=2), "7200 S"
# IBKR allows about 60 requests for intraday candles in ten minutes, counting other programs' too.
MOST_ASKED, ASKED_WITHIN = 50, timedelta(minutes=10)
RENEW_FUTURE, RENEW = timedelta(days=1), timedelta(days=30)

Chart = tuple[str, str]  # symbol and frame


@dataclass(frozen=True)
class Watching:
    """What the open board shows."""

    symbols: tuple[str, ...] = ()
    bars: tuple[Chart, ...] = ()


@dataclass(frozen=True)
class Ask:
    what: Literal["contract", "days", "candles", "steps", "dividend"]
    symbol: str
    frame: str = ""
    duration: str = ""


@dataclass
class Notes:
    """What is known and what has been asked for. Times are when it was asked. By symbol, or by
    symbol and frame, where a coming dividend's frame is "dividend" and the past ones' "steps"."""

    contracts: dict[str, KnownContract] = field(default_factory=dict)
    looked_up: dict[str, date] = field(default_factory=dict)
    kept_until: dict[str, date | None] = field(default_factory=dict)  # finished days
    newest: dict[Chart, int] = field(default_factory=dict)  # the last intraday candle's time
    asked: dict[Chart, datetime] = field(default_factory=dict)  # and answered
    not_before: dict[Chart, datetime] = field(default_factory=dict)  # after a failure
    refused: dict[str, tuple[date, str]] = field(default_factory=dict)  # by IBKR, for that day
    look_ups_from: datetime | None = None  # after one that wasn't answered
    candles_asked: list[datetime] = field(default_factory=list)
    to_check: Collection[str] = ()  # their price looks split against the history


def charts_on(before: Sequence[Chart], watching: Watching) -> tuple[Chart, ...]:
    """The intraday charts on the board, the one watched longest first. All of them, because one
    left out here would come back in the next turn as a new one."""
    wanted = [chart for chart in watching.bars if chart[1] in INTRADAY]
    staying = [chart for chart in before if chart in wanted]
    return tuple(dict.fromkeys([*staying, *wanted]))


def in_order(watching: Watching, holdings: Sequence[Holding]) -> list[str]:
    """Every symbol IBKR is asked about: those charted, those held, the lists, then the rest. None
    that means two shares at once."""
    charted = [symbol for symbol, _ in watching.bars]
    symbols = dict.fromkeys([*charted, *followed(holdings), *watching.symbols])
    held = shares_held(watching, holdings)
    return [s for s in symbols if s not in YIELDS and held.get(s, 0) is not None]


def shares_held(watching: Watching, holdings: Sequence[Holding]) -> dict[str, int | None]:
    """The contract id behind each symbol held as a share. None where the symbol could mean another
    share too, so that it must have no price at all.

    A symbol on the board or in the lists means the US or the Toronto one, by its currency.
    """
    behind = {FUNDS[h.symbol].follows for h in holdings if h.symbol in FUNDS}
    charted = {symbol for symbol, _ in watching.bars}
    elsewhere = charted | behind | {*watching.symbols, *followed(())}
    found: dict[str, int | None] = {}
    for h in holdings:
        if h.kind == "STK":
            is_plain = h.currency == currency_of(h.symbol) or h.symbol not in elsewhere
            con_id = h.con_id if is_plain else None
            found[h.symbol] = con_id if found.get(h.symbol, con_id) == con_id else None
    for h in holdings:
        if h.kind != "STK" and h.currency != currency_of(h.symbol):
            found.setdefault(h.symbol, None)
    return found


def is_meant(symbol: str, known: KnownContract, held: Mapping[str, int | None]) -> bool:
    """Whether this contract is the one the symbol stands for now."""
    if symbol in held:
        return known.con_id == held[symbol]
    return known.kind != "STK" or known.currency == currency_of(symbol)


def currency_of(symbol: str) -> str:
    """As contract_for() reads it."""
    return "CAD" if symbol.endswith(".TO") or symbol in CURRENCIES else "USD"


def to_stream(
    watching: Watching, holdings: Sequence[Holding], known: Container[str]
) -> list[str | int]:
    """The prices to follow, never more than TWS allows: held options by id, then the symbols on the
    screen, those held and the lists. Of these only what is `known`, so nothing waits here."""
    options = [h.con_id for h in holdings if h.is_option]
    held = [h.symbol for h in holdings]
    symbols = [*(s for s, _ in watching.bars), *watching.symbols, *held, *followed(holdings)]
    wanted = [s for s in symbols if s in known and s not in YIELDS]
    return list(dict.fromkeys([*options, *wanted]))[:MAX_WATCHED]


def next_ask(
    notes: Notes,
    charts: Sequence[Chart],
    watching: Watching,
    holdings: Sequence[Holding],
    now: datetime,
) -> Ask | None:
    """The one thing to ask for now, or None."""
    today = now.astimezone(NEW_YORK).date()
    held = shares_held(watching, holdings)
    for ask in _wanted(notes, charts, watching, holdings, now):
        if held.get(ask.symbol, 0) is None:
            continue
        if ask.symbol in notes.refused and notes.refused[ask.symbol][0] == today:
            continue
        if ask.what != "contract" and ask.symbol not in notes.contracts:
            ask = Ask("contract", ask.symbol)
        if ask.what == "contract" and notes.look_ups_from and now < notes.look_ups_from:
            continue
        wait = notes.not_before.get((ask.symbol, ask.frame or ask.what))
        if wait is None or now >= wait:
            return ask
    return None


def _wanted(
    notes: Notes,
    charts: Sequence[Chart],
    watching: Watching,
    holdings: Sequence[Holding],
    now: datetime,
) -> Iterator[Ask]:
    """The most urgent first."""
    today = now.astimezone(NEW_YORK).date()
    for symbol in notes.to_check:
        kept_until = notes.kept_until.get(symbol)
        yield Ask("days", symbol, "Day", ask_for(kept_until, today, symbol) or ALL)
    if _may_ask_candles(notes.candles_asked, now):
        never = datetime.min.replace(tzinfo=now.tzinfo)
        newest_charts = charts[-MOST_CHARTS:]  # an eleventh drops the one watched longest
        for symbol, frame in sorted(newest_charts, key=lambda c: notes.asked.get(c, never)):
            newest, asked = notes.newest.get((symbol, frame)), notes.asked.get((symbol, frame))
            if duration := candles_due(symbol, frame, newest, asked, now):
                yield Ask("candles", symbol, frame, duration)

    symbols = in_order(watching, holdings)
    daily = {symbol for symbol, frame in watching.bars if frame not in INTRADAY}
    for symbol in symbols:
        kept, asked = notes.kept_until.get(symbol), notes.asked.get((symbol, "Day"))
        if duration := days_due(symbol, kept, asked, now, symbol in daily):
            yield Ask("days", symbol, "Day", duration)

    for symbol in symbols:
        looked_up = notes.looked_up.get(symbol)
        # A future's nearest month changes, and a ticker can pass to another company.
        renew = RENEW_FUTURE if symbol.endswith(".F") else RENEW
        if looked_up is None or today - looked_up >= renew:
            yield Ask("contract", symbol)
    since = last_check(now)
    for symbol in symbols:
        asked = notes.asked.get((symbol, "steps"))
        if has_dividends(notes.contracts.get(symbol)) and (asked is None or asked < since):
            yield Ask("steps", symbol, "steps", ALL)
    # Last, because one can take long to come.
    for symbol in dict.fromkeys(h.symbol for h in holdings if h.kind == "STK"):
        asked = notes.asked.get((symbol, "dividend"))
        if asked is None or asked.astimezone(NEW_YORK).date() < today:
            yield Ask("dividend", symbol, "dividend")


def has_dividends(known: KnownContract | None) -> bool:
    """Whether it can pay any. IBKR has no such series for a currency or a future."""
    return known is not None and known.kind == "STK"


def _may_ask_candles(times: Sequence[datetime], now: datetime) -> bool:
    return sum(now - at < ASKED_WITHIN for at in times) < MOST_ASKED


def candles_due(
    symbol: str, frame: str, newest: int | None, asked: datetime | None, now: datetime
) -> str | None:
    """How much to ask for of an intraday chart: the last two hours when those join on to `newest`,
    the time of its last candle, or else all of it. None when nothing new can have come."""
    if asked is not None and (now - asked < AGAIN or not _can_have_moved(symbol, asked, now)):
        return None
    has_no_gap = newest is not None and now.timestamp() - newest < RECENT.total_seconds()
    return RECENT_NAME if has_no_gap else FRAMES[frame][0]


def _can_have_moved(symbol: str, asked: datetime, now: datetime) -> bool:
    """Whether there can be candles that weren't there when it was asked for."""
    there = now.astimezone(NEW_YORK)
    if symbol.endswith(".F") or symbol in CURRENCIES:  # nearly round the clock
        return there.weekday() < SATURDAY or asked < finished_at(last_weekday(there.date()))
    if symbol.endswith(".TO") and session_hours(there.date()) is None:
        if there.weekday() < SATURDAY and OPENS <= there.time() <= CLOSES:
            return True  # Toronto can be open while New York is closed
    _, closes = session_hours(session_day(now))
    return asked < closes + HELD_BACK


def days_due(
    symbol: str, kept_until: date | None, asked: datetime | None, now: datetime, on_chart: bool
) -> str | None:
    """How much daily history to ask for. None when nothing new can have come."""
    today = now.astimezone(NEW_YORK).date()
    duration = ask_for(kept_until, today, symbol)
    if duration is None or asked is None:
        return duration
    finished = last_weekday(today)
    if now < finished_at(finished):
        finished = last_weekday(finished - timedelta(1))
    if asked < finished_at(finished):
        return duration
    # The day's own candle, once its session has begun.
    hours = session_hours(today)
    is_running = hours is not None and now >= hours[0]
    wait = AGAIN if on_chart else RUNNING_AGAIN
    return duration if is_running and now - asked >= wait else None


def marks_due(
    options: Sequence[Holding], streaming_since: datetime | None, now: datetime
) -> bool:
    """Whether a session's option prices can be saved: its last ones have come, and TWS has had a
    minute to send them."""
    _, closes = session_hours(session_day(now))
    return bool(
        options
        and now >= closes + HELD_BACK
        and streaming_since is not None
        and now - streaming_since >= AGAIN
    )
