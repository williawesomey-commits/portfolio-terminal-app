"""Every account's holdings added up into one, in Canadian dollars, with a row for each trade.

A figure TWS didn't send is None, and so is any sum that would need it.
"""

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

from app.engine.funds import NAMES, UNKNOWN, Fund, fund, short_name, ticker
from app.engine.trades import (
    Holding,
    Opening,
    day_name,
    leg_name,
    link,
    plain,
    trade_name,
)

MARGIN_RULE = "In Canadian dollars. Margin as TWS works it out"
NO_MARGIN = "In Canadian dollars. A TFSA can't borrow, so it has no margin figures"

# How far a total may be from its parts, because TWS's figures arrive a moment apart.
MAY_BE_OUT = 20
SHARE_MAY_BE_OUT = 0.002


@dataclass(frozen=True)
class AccountFacts:
    """What TWS says about one account, in Canadian dollars except for the holdings."""

    account: str
    kind: Literal["margin", "TFSA"] | None  # None: a type the app doesn't know
    net: float
    cash: float
    accrued: float
    keep: float | None
    spare: float | None
    power: float | None
    day: float | None
    rates: dict[str, float]
    holdings: tuple[Holding, ...]
    selling: bool = False
    openings: tuple[Opening, ...] = ()
    closed_today: bool = False  # a holding is gone, and what it made is in the day alone


@dataclass(frozen=True)
class Book:
    account: dict
    positions: list[dict]


@dataclass(frozen=True)
class Trade:
    id: str
    name: str
    account: AccountFacts
    legs: tuple[Holding, ...]


def named_trades(accounts: Sequence[AccountFacts]) -> list[Trade]:
    """Every account's trades. No two share an id or a name."""
    found = [(a, tuple(legs)) for a in accounts for legs in link(a.holdings, a.openings)]
    ids = [_id(a, legs) for a, legs in found]
    names = [trade_name(legs) for _, legs in found]

    # Shares in a TFSA say so when the other account has something on the same ticker.
    for k, (a, legs) in enumerate(found):
        elsewhere = {h.symbol for b in accounts if b is not a for h in b.holdings}
        if a.kind == "TFSA" and not _options(legs) and legs[0].symbol in elsewhere:
            names[k] += ", TFSA"

    _tell_apart(ids, [lambda k: _future_expiry(found[k][1]), lambda k: f"-{k + 1}"])
    _tell_apart(
        names,
        [
            lambda k: _strikes(found[k][1]),
            lambda k: _expiries(found[k][1]),
            lambda k: _ticker_after(found[k][1]),
            lambda k: _account_after(found[k][0]),
            lambda k: f", {k + 1}",
        ],
    )
    return [Trade(i, n, a, legs) for i, n, (a, legs) in zip(ids, names, found, strict=True)]


def _tell_apart(texts: list[str], more: Sequence[Callable[[int], str]]) -> None:
    """Add a little more to the texts that are the same, until none are."""
    for ending in more:
        times = Counter(texts)
        for k, text in enumerate(texts):
            if times[text] > 1 and not text.endswith(ending(k)):
                texts[k] = text + ending(k)


def _options(legs: Iterable[Holding]) -> list[Holding]:
    return [h for h in legs if h.is_option]


def _id(account: AccountFacts, legs: Sequence[Holding]) -> str:
    """The same after a call is sold on the shares or rolled, so that a reason can be tied to it."""
    text = f"{legs[0].symbol}-{account.kind or 'other'}".lower()
    options = _options(legs)
    if len(options) < len(legs):
        return text
    first = min(options, key=lambda h: (h.expiry, h.right, h.strike))
    return f"{text}-{first.expiry:%y%m%d}{first.right.lower()}{plain(first.strike)}"


def _future_expiry(legs: Sequence[Holding]) -> str:
    expiries = [h.expiry for h in legs if h.kind == "FUT" and h.expiry]
    return f"-{min(expiries):%y%m%d}" if expiries else ""


def _strikes(legs: Sequence[Holding]) -> str:
    """The highest first. A single option's name already has its strike."""
    strikes = sorted({h.strike for h in _options(legs)}, reverse=True)
    return " " + "/".join(plain(s) for s in strikes) if strikes and len(legs) > 1 else ""


def _expiries(legs: Sequence[Holding]) -> str:
    dated = {h.expiry for h in legs if h.expiry}
    if not dated or (len(legs) == 1 and legs[0].is_option):
        return ""
    return " " + "/".join(day_name(d) for d in sorted(dated))


def _ticker_after(legs: Sequence[Holding]) -> str:
    """For a name that has no ticker in it."""
    h = legs[0]
    named = len(legs) == 1 and not h.is_option
    named = named and short_name(h.symbol, h.long_name, h.kind, h.stock_type) != ticker(h.symbol)
    return f", {ticker(h.symbol)}" if named else ""


def _account_after(account: AccountFacts) -> str:
    return "" if account.kind == "margin" else f", {account.kind or 'other account'}"


def build(accounts: Sequence[AccountFacts], today: date) -> Book:
    """The whole book. `today` is only for counting the days an option has left."""
    return _book(accounts, named_trades(accounts), today)


def apart(accounts: Sequence[AccountFacts], today: date) -> list[tuple[AccountFacts, Book]]:
    """Each account with a book of its own, the margin account first. A trade has the same id there
    as in the whole one. None at all when an account's kind isn't enough to tell which it is."""
    kinds = {a.kind for a in accounts}
    if len(accounts) < 2 or None in kinds or len(kinds) < len(accounts):
        return []
    everywhere = named_trades(accounts)
    found = []
    for a in sorted(accounts, key=lambda a: a.kind != "margin"):
        ids = [t.id for t in everywhere if t.account is a]
        # Its names are its own, because one like "XIU, TFSA" says no more here.
        own = [replace(t, id=i) for i, t in zip(ids, named_trades([a]), strict=True)]
        found.append((a, _book([a], own, today)))
    return found


def _book(accounts: Sequence[AccountFacts], trades: Sequence[Trade], today: date) -> Book:
    positions = sorted(
        (_position(t, today) for t in trades),
        # The unknown ones last, by value.
        key=lambda p: (
            p["exposure"] is None,
            -abs(p["exposure"] or 0),
            -abs(p["value"] or 0),
            p["id"],
        ),
    )
    legs = [leg for p in positions for leg in p["legs"]]
    uncounted = [leg["name"] for leg in legs if leg["exposure"] is None]
    value = sum(a.net for a in accounts)

    exposure = _known(leg["exposure"] for leg in legs) if legs else 0
    account = {
        "value": value,
        "cash": sum(a.cash for a in accounts),
        "accrued": sum(a.accrued for a in accounts),
        "day": _whole(a.day for a in accounts),
        "gain": _whole(leg["gain"] for leg in legs),
        "realised": None,
        "realisedTo": None,
        **_margin(accounts),
        "exposure": None if exposure is None or value <= 0 else exposure / value,
        "uncounted": list(dict.fromkeys(uncounted)),
        "exposures": _exposures(trades),
        "marginRule": _margin_rule(accounts),
        "doubts": _doubts(accounts),
        "normal": None,
    }
    if len(accounts) > 1:
        account["marginOnly"] = True
    return Book(account, positions)


def _whole(figures: Iterable[float | None]) -> float | None:
    """The sum, or None when any is missing: part of a sum looks like the whole."""
    figures = list(figures)
    return None if None in figures else sum(figures)


def _known(figures: Iterable[float | None]) -> float | None:
    """The sum of those known, or None when none is."""
    known = [f for f in figures if f is not None]
    return sum(known) if known else None


def _in_cad(figure: float | None, h: Holding, account: AccountFacts) -> float | None:
    rate = account.rates.get(h.currency)
    return None if figure is None or rate is None else figure * rate


def _value(h: Holding, account: AccountFacts) -> float | None:
    """A future is worth nothing itself: its profit is already in the cash."""
    return 0 if h.kind == "FUT" else _in_cad(h.value, h, account)


def _fund(h: Holding) -> Fund | None:
    """The fund it is, or is written on."""
    return fund(h.symbol, h.long_name, h.stock_type) if h.kind in ("STK", "OPT") else None


def _follows(h: Holding) -> str:
    f = _fund(h)
    return f.follows if f and f != UNKNOWN else h.symbol


def _exposure(h: Holding, account: AccountFacts) -> float | None:
    """What it moves like, in Canadian dollars of the thing it follows."""
    f = _fund(h)
    price, delta = (h.under, h.delta) if h.is_option else (h.price, 1)
    if f == UNKNOWN or price is None or delta is None:
        return None
    return _in_cad(h.units * price * delta * (f.times if f else 1), h, account)


def _exposures(trades: Sequence[Trade]) -> list[dict]:
    """Exposure added up by what it follows, so Nvidia counts NVDA and NVDL together."""
    parts: dict[str, list[tuple[float, Trade]]] = {}
    for t in trades:
        exposure = _known(_exposure(h, t.account) for h in t.legs)
        if exposure is not None:
            parts.setdefault(_follows(t.legs[0]), []).append((exposure, t))
    rows = []
    for symbol, each in parts.items():
        _, most = max(each, key=lambda part: abs(part[0]))
        h = next((h for h in most.legs if not h.is_option), most.legs[0])
        rows.append(
            {
                "symbol": symbol,
                "name": NAMES.get(symbol)
                or short_name(h.symbol, h.long_name, h.kind, h.stock_type),
                "idea": most.id,
                "exposure": sum(exposure for exposure, _ in each),
            }
        )
    return sorted(rows, key=lambda r: (-abs(r["exposure"]), r["symbol"]))


def _margin(accounts: Sequence[AccountFacts]) -> dict:
    """The margin account's own figures. TWS sends some for a TFSA too, though it can't borrow."""
    borrowing = [a for a in accounts if a.kind == "margin"]
    if len(borrowing) != 1 or any(a.kind is None for a in accounts):
        return {"keep": None, "spare": None, "power": None, "cushion": None}
    [a] = borrowing
    cushion = None if a.spare is None or a.net <= 0 else a.spare / a.net * 100
    figures = {"keep": a.keep, "spare": a.spare, "power": a.power, "cushion": cushion}
    return figures | ({"selling": True} if a.selling else {})


def _margin_rule(accounts: Sequence[AccountFacts]) -> str:
    if {a.kind for a in accounts} == {"TFSA"}:
        return NO_MARGIN
    return MARGIN_RULE + (", for the margin account only" if len(accounts) > 1 else "")


def _doubts(accounts: Sequence[AccountFacts]) -> list[str]:
    """The figures that don't add up with the holdings behind them, in any account."""
    values = [(a, value_gap(a)) for a in accounts]
    days = [(a, day_gap(a)) for a in accounts]
    doubts = []
    if any(gap is None or abs(gap) > may_be_out(a.net) for a, gap in values):
        doubts.append("value")
    # The day is not judged while any part of it is missing.
    if any(gap is not None and abs(gap) > may_be_out(a.net) for a, gap in days):
        doubts.append("day")
    return doubts


def may_be_out(net: float) -> float:
    """How far a figure may be from its parts, in an account of this value."""
    return max(MAY_BE_OUT, SHARE_MAY_BE_OUT * abs(net))


def value_gap(a: AccountFacts) -> float | None:
    """The account's value less that of its parts. None when any of them is missing."""
    held = _whole(_value(h, a) for h in a.holdings)
    return None if held is None else a.net - (held + a.cash + a.accrued)


def day_gap(a: AccountFacts) -> float | None:
    """The account's day less its holdings' days. None when any of them is missing, as is that of
    a holding closed today."""
    if a.closed_today:
        return None
    held = _whole(_in_cad(h.day, h, a) for h in a.holdings)
    return None if a.day is None or held is None else a.day - held


def settled(a: AccountFacts) -> AccountFacts:
    """With what today's trades made before the close put back in their holdings' days, when that is
    what is missing.

    In the evening TWS starts each holding's day again from the close, but the account's day keeps
    what a trade of that day made before it, less its fee. Not for an open market: a holding added
    to that day starts from two prices then, so the sum would be wrong.
    """
    gap = day_gap(a)
    if gap is None or abs(gap) <= may_be_out(a.net):
        return a
    whole = replace(a, holdings=tuple(_with_its_trades(h) for h in a.holdings))
    gap = day_gap(whole)
    return whole if gap is not None and abs(gap) <= may_be_out(a.net) else a


def _with_its_trades(h: Holding) -> Holding:
    known = None not in (h.paid_today, h.day, h.live_value)
    if not known or not h.quantity or h.kind == "FUT":
        return h
    at_the_close = (h.live_value - h.day) * h.quantity_today / h.quantity
    return replace(h, day=h.day + at_the_close - h.paid_today)


def _position(trade: Trade, today: date) -> dict:
    legs = [_leg(h, trade.account, today) for h in trade.legs]
    legs.sort(key=lambda leg: (-abs(leg["value"] or 0), leg["name"]))
    value = _whole(leg["value"] for leg in legs)
    exposure = _known(leg["exposure"] for leg in legs)
    leaning = exposure if exposure is not None else value
    if leaning is None:
        leaning = max(h.quantity for h in trade.legs)
    return {
        "id": trade.id,
        "name": trade.name,
        "symbol": trade.legs[0].symbol,
        "side": "Short" if leaning < 0 else "Long",
        "legs": legs,
        "value": value,
        "day": _whole(leg["day"] for leg in legs),
        "gain": _whole(leg["gain"] for leg in legs),
        "exposure": exposure,
        "trades": [],
        "test": None,
        "thesis": None,
        "state": {"text": "No thesis", "level": "none"},
    }


def _leg(h: Holding, account: AccountFacts, today: date) -> dict:
    option = None
    if h.is_option:
        decay = None if h.theta is None else _in_cad(h.theta * h.units, h, account)
        option = {"days": (h.expiry - today).days, "delta": h.delta, "decay": decay}
    return {
        "name": leg_name(h),
        "detail": _detail(h),
        "price": h.price,
        "cost": h.cost,
        "value": _value(h, account),
        "day": _in_cad(h.day, h, account),
        "dayPercent": _day_percent(h),
        "gain": _in_cad(h.gain, h, account),
        "exposure": _exposure(h, account),
        "option": option,
    }


def _day_percent(h: Holding) -> float | None:
    """How far its price moved today. Shares bought today would make it wrong."""
    if h.kind == "FUT" or h.traded_today or h.day is None or h.live_value is None:
        return None
    before = h.live_value - h.day
    return h.day / before * 100 if before else None


def _detail(h: Holding) -> str:
    """How many, such as "100 shares, 2x fund" or "1 contract sold"."""
    unit = {"STK": "share", "FUT": "future", "CASH": "unit"}.get(h.kind, "contract")
    size = abs(h.quantity)
    text = f"{plain(size)} {unit}{'' if size == 1 else 's'}"
    if h.quantity < 0:
        text += " sold" if h.is_option else " short"
    f = _fund(h)
    if f and not h.is_option:
        text += ", unknown leverage" if f == UNKNOWN else f", {plain(f.times)}x fund"
    return text
