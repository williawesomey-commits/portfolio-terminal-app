"""What a price, the day's own candle and a quote are. Pure.

An old price never passes for a new one: each carries when it is from, and when it was last heard
to stand.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta

from app.broker.ibkr import OTHER_LOGIN, Bar, QuoteValues
from app.engine.trades import Holding
from app.market_days import is_trading_day, session_day, session_hours
from app.markets.history import (
    day_of,
    finished_at,
    has_own_holidays,
    last_weekday,
)
from app.store import OptionMark

HELD_BACK = timedelta(minutes=15)  # by IBKR, without a subscription
BIG_GAP = 0.15  # smaller than any usual split: 5 for 4 is a fall of 0.2
STANDS = timedelta(minutes=3)  # one slow request can hold up the prices for one
RUNNING_STANDS = timedelta(minutes=20)  # a day's candle is asked for every 15
NEAR_THE_CLOSE = timedelta(minutes=30)

WIDEST = 0.02  # between bid and ask, as a share of their middle
WIDEST_OPTION, WIDEST_CHEAP_OPTION = 0.5, 0.20  # a share of the middle, or an amount


@dataclass(frozen=True)
class Price:
    price: float
    at: datetime  # when it is from
    heard: datetime  # when it was last sure to be the latest


@dataclass(frozen=True)
class Running:
    """The day's own candle, as IBKR had it when it was asked."""

    bar: Bar
    asked: datetime


@dataclass(frozen=True)
class OptionFigures:
    delta: float
    theta: float | None
    under: float
    heard: datetime  # when TWS last sent anything about the option
    sure: datetime  # when they were last sure to be the latest, from last_sure()
    is_live: bool


def last_sure(
    q: QuoteValues, any_heard: datetime | None, farms_since: datetime | None
) -> datetime | None:
    """When this was last sure to be the latest price.

    A share can be quiet while others move, so it stands for as long as anything is heard. Not if a
    farm was lost since it last moved: `farms_since` is as Broker.farms_whole_since().
    """
    if q.heard_at is None or any_heard is None:
        return q.heard_at
    is_sure = farms_since is not None and q.heard_at >= farms_since
    return max(q.heard_at, any_heard) if is_sure else q.heard_at


def price_of(q: QuoteValues, session: date, heard: datetime | None) -> Price | None:
    """Its price if that is from this session: the latest trade, or else the middle of bid and ask.
    `heard` is from last_sure().

    A trade that IBKR gives no time for can be yesterday's, so it doesn't count.
    """
    if heard is None:
        return None
    if q.note == OTHER_LOGIN:
        return None  # it stays as it was, and no more come
    if q.last is not None and q.traded_at is not None and _is_in(session, q.traded_at):
        return Price(q.last, q.traded_at, heard)
    middle = _middle(q)
    if middle is None or q.kind in ("Last at close", "Delayed, last at close"):
        return None
    # Until the first trade of the day, and for a currency, which has no trades.
    at = _from_when(q)
    return Price(middle, at, heard) if at and _is_in(session, at) else None


def _from_when(q: QuoteValues) -> datetime | None:
    """When its bid, ask and greeks are from, at the latest."""
    if q.heard_at is None:
        return None
    return q.heard_at if q.kind == "Live" else q.heard_at - HELD_BACK


def _middle(q: QuoteValues) -> float | None:
    """Of bid and ask, unless they are too far apart to say what it is worth."""
    if None in (q.bid, q.ask) or not 0 < q.bid <= q.ask:
        return None
    middle = (q.bid + q.ask) / 2
    return middle if _gap(q.bid, q.ask) <= WIDEST * middle else None


def _option_middle(bid: float, ask: float) -> float | None:
    if bid < 0 or ask <= 0 or bid > ask:
        return None
    middle = (bid + ask) / 2
    return middle if _gap(bid, ask) <= max(WIDEST_CHEAP_OPTION, WIDEST_OPTION * middle) else None


def _gap(bid: float, ask: float) -> float:
    return round(ask - bid, 6)  # 1.1 less 0.9 is a hair over 0.2


def figures_of(q: QuoteValues, sure: datetime | None) -> OptionFigures | None:
    g = q.greeks
    if g is None or sure is None or None in (g.delta, g.under) or q.note == OTHER_LOGIN:
        return None
    return OptionFigures(g.delta, g.theta, g.under, q.heard_at, sure, q.kind == "Live")


def figures_stand(figures: OptionFigures, now: datetime) -> bool:
    """Whether they still count. An option can be quiet for hours, so in the session they do as a
    quiet share's price does. After it, those that still did at the close go on until the next."""
    session = _session_of(figures, now)
    _, closes = session_hours(session)
    if now >= closes:
        return _stood_at_the_close(figures, session)
    return figures.heard >= _begins(session, figures.is_live) and now - figures.sure <= STANDS


def _stood_at_the_close(figures: OptionFigures, session: date) -> bool:
    _, closes = session_hours(session)
    is_from_it = figures.heard >= _begins(session, figures.is_live)
    return is_from_it and figures.sure >= closes - STANDS


def carried_on(before: OptionFigures | None, new: OptionFigures, now: datetime) -> OptionFigures:
    """The new ones. Once the session is over, those that stood at its close go on whatever is lost,
    and for others only the option's own tick counts, not that of another price."""
    session = _session_of(new, now)
    _, closes = session_hours(session)
    if now < closes:
        return new
    if before is not None and _stood_at_the_close(before, session):
        return replace(new, sure=max(before.sure, new.sure))
    return replace(new, sure=new.heard)


def _session_of(figures: OptionFigures, now: datetime) -> date:
    """The latest session that figures of this kind can be from. For its first 15 minutes, delayed
    ones are from before it."""
    session = session_day(now)
    return session if now >= _begins(session, figures.is_live) else _session_before(session)


def _begins(session: date, is_live: bool) -> datetime:
    opens, _ = session_hours(session)
    return opens if is_live else opens + HELD_BACK


def mark_of(
    h: Holding, q: QuoteValues, session: date, farms_lost: Sequence[datetime] = ()
) -> OptionMark:
    """An option after the session: the middle of bid and ask, or without both a trade from near the
    close, unless it is outside the one there is.

    All is missing if its figures aren't from near the close or later, or if a farm was lost between
    them and the close. `farms_lost` is from Broker.farms_lost_at().
    """
    mark = OptionMark(h.con_id, h.symbol, h.expiry, h.strike, h.right, None, None, None, None)
    _, closes = session_hours(session)
    near = closes - NEAR_THE_CLOSE
    at = _from_when(q)
    if q.note == OTHER_LOGIN or at is None or at < near:
        return mark
    if any(q.heard_at < lost < closes for lost in farms_lost):
        return mark
    price = None
    bid = 0 if q.no_bid else q.bid
    if bid is not None and q.ask is not None:
        price = _option_middle(bid, q.ask)
    elif q.last is not None and q.traded_at is not None and near <= q.traded_at <= closes:
        is_outside = (bid is not None and q.last < bid) or (q.ask is not None and q.last > q.ask)
        price = None if is_outside else q.last
    if q.greeks is None:
        return replace(mark, price=price)
    g = q.greeks
    return replace(mark, price=price, implied_vol=g.implied_vol, delta=g.delta, under=g.under)


def _is_in(session: date, at: datetime) -> bool:
    opens, closes = session_hours(session)
    return opens <= at <= closes


def is_over(session: date, asked: datetime) -> bool:
    """Whether the session's last prices had come by then, 15 minutes held back or not."""
    _, closes = session_hours(session)
    return asked >= closes + HELD_BACK


def is_current(session: date, heard: datetime, now: datetime, stands: timedelta) -> bool:
    """Whether what was heard then is still the latest. After the session nothing newer comes."""
    return is_over(session, heard) or now - heard <= stands


def may_be_a_split(
    days: Sequence[Bar], price: Price, session: date, checked: datetime | None
) -> bool:
    """Whether the price is so far from the last close that it may be split, and IBKR hasn't been
    asked since the session began whether that close still holds. `checked` is as in quote_of()."""
    opens, _ = session_hours(session)
    before = next((b.close for b in reversed(days[-10:]) if day_of(b) < session), None)
    if before is None or not _is_in(session, price.at) or (checked and checked >= opens):
        return False
    return abs(price.price / before - 1) >= BIG_GAP


def todays(
    days: Sequence[Bar], running: Running | None, price: Price | None, session: date
) -> Bar | None:
    """The session's candle, carried along by the latest price. None when nothing is from it."""
    if final := next((b for b in reversed(days[-10:]) if day_of(b) == session), None):
        return final
    if running is not None and day_of(running.bar) != session:
        running = None
    if price is not None and not _is_in(session, price.at):
        price = None
    if running is None:
        if price is None:
            return None
        start = int(datetime(session.year, session.month, session.day, tzinfo=UTC).timestamp())
        # Its open isn't known until the candle itself comes.
        return Bar(start, None, price.price, price.price, price.price, None)
    bar = running.bar
    # What IBKR answered then was at most 15 minutes old.
    is_older = price and (price.heard < running.asked or price.at < running.asked - HELD_BACK)
    if price is None or is_older or is_over(session, running.asked):
        return bar
    now = price.price
    high, low = (now if x is None else x for x in (bar.high, bar.low))
    return replace(bar, close=now, high=max(high, now), low=min(low, now))


def quote_of(
    symbol: str,
    days: Sequence[Bar],
    running: Running | None,
    price: Price | None,
    session: date,
    now: datetime,
    checked: datetime | None = None,
    is_paused: bool = False,
) -> dict | None:
    """As Quote in source.ts, or None without a close to compare with.

    `days` are the finished ones, `checked` is when IBKR was last asked for more of them, and
    `is_paused` means that no prices are coming.
    """
    earlier = [b for b in days[-10:] if day_of(b) < session]
    if not earlier:
        return None
    before = earlier[-1].close
    today = todays(days, running, price, session)
    if today is None:
        return {"last": before, "before": before, "stale": True}
    is_final = any(b is today for b in days[-10:])
    heard = []
    if price is not None and _is_in(session, price.at):
        heard.append((price.heard, STANDS))
    if running is not None and day_of(running.bar) == session:
        heard.append((running.asked, RUNNING_STANDS))
    is_new = is_final or any(
        is_over(session, when) if is_paused else is_current(session, when, now, allowed)
        for when, allowed in heard
    )
    is_next = _is_day_before(symbol, day_of(earlier[-1]), session, checked)
    return {"last": today.close, "before": before, "stale": not (is_new and is_next)}


def _is_day_before(symbol: str, last: date, session: date, checked: datetime | None) -> bool:
    """Whether no day is missing between them, or two days' move would pass for one."""
    if last >= _session_before(session):
        return True
    # Toronto can be closed while New York is open. Then IBKR was asked, and had nothing.
    asked_after = finished_at(last_weekday(session - timedelta(1)))
    return has_own_holidays(symbol) and checked is not None and checked >= asked_after


def yield_quote(days: Sequence[Bar], session: date) -> dict | None:
    """A yield is published in the evening, so the one before the session is still the latest."""
    known = [b for b in days[-10:] if day_of(b) <= session]
    if len(known) < 2:
        return None
    before, last = known[-2:]
    is_old = day_of(last) < _session_before(session)
    return {"last": last.close, "before": before.close, "stale": is_old}


def _session_before(session: date) -> date:
    day = session - timedelta(1)
    while not is_trading_day(day):
        day -= timedelta(1)
    return day
