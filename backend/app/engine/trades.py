"""Which holdings belong together as one trade, and what that trade is called."""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from app.engine.funds import short_name, ticker


@dataclass(frozen=True)
class Holding:
    con_id: int
    symbol: str
    kind: str  # STK, OPT, FUT, FOP or CASH
    currency: str
    quantity: float
    multiplier: float
    # In its own currency. The cost is for one unit.
    price: float | None
    value: float | None
    cost: float | None
    gain: float | None
    # From TWS's profit feed, in its own currency.
    day: float | None
    live_value: float | None
    long_name: str = ""
    stock_type: str = ""
    expiry: date | None = None
    strike: float | None = None
    right: str | None = None  # "C" or "P"
    delta: float | None = None
    theta: float | None = None
    under: float | None = None  # the price of what an option is written on
    traded_today: bool = False
    # Today's fills: how many more are held for them, and what they cost with their fees, in its own
    # currency. Both are below zero for a sale. No cost: there were none, or a price is missing.
    quantity_today: float = 0
    paid_today: float | None = None

    @property
    def is_option(self) -> bool:
        return self.kind in ("OPT", "FOP")

    @property
    def units(self) -> float:
        """The shares it stands for. Below zero when sold."""
        return self.quantity * self.multiplier


@dataclass(frozen=True)
class Opening:
    """One fill."""

    con_id: int
    minute: datetime  # New York, seconds cut off
    quantity: float  # below zero for a sale


def link(holdings: Sequence[Holding], openings: Sequence[Opening]) -> list[list[Holding]]:
    """The holdings of one account, as one list for each trade."""
    trades = [[h] for h in sorted(holdings, key=lambda h: h.con_id)]

    def join(together: list[Holding]) -> None:
        """Make one trade of every trade that holds any of these."""
        touched = [t for t in trades if any(h in together for h in t)]
        if len(touched) > 1:
            trades[:] = [t for t in trades if t not in touched]
            trades.append([h for t in touched for h in t])

    def alone() -> list[Holding]:
        return [t[0] for t in trades if len(t) == 1]

    # Opened in the same minute. TWS doesn't say whether a fill opens or closes, so only one in the
    # direction now held counts.
    held = {h.con_id: h for h in holdings}
    minutes: dict[tuple[str, datetime], list[Holding]] = defaultdict(list)
    for o in openings:
        h = held.get(o.con_id)
        if h and h.quantity * o.quantity > 0:
            minutes[h.symbol, o.minute].append(h)
    for together in minutes.values():
        join(together)

    # One option bought and one sold, when there is only one way to pair them.
    options = [h for h in alone() if h.is_option]
    partners = {h.con_id: [o for o in options if _could_pair(h, o)] for h in options}
    for h in options:
        if len(partners[h.con_id]) == 1:
            [other] = partners[h.con_id]
            if len(partners[other.con_id]) == 1:
                join([h, other])

    # Shares, with every call sold on them.
    left = alone()
    for symbol in {h.symbol for h in left}:
        bought = [h for h in left if h.symbol == symbol and h.kind == "STK" and h.quantity > 0]
        calls = [
            h
            for h in left
            if h.symbol == symbol and h.kind == "OPT" and h.right == "C" and h.quantity < 0
        ]
        if len(bought) == 1 and _covered(bought[0], calls):
            join([*bought, *calls])

    return sorted(
        (sorted(t, key=lambda h: h.con_id) for t in trades), key=lambda t: t[0].con_id
    )


def _could_pair(a: Holding, b: Holding) -> bool:
    same = (a.symbol, a.kind, a.expiry, a.right) == (b.symbol, b.kind, b.expiry, b.right)
    return same and a.quantity * b.quantity < 0 and a.units == -b.units


def _covered(shares: Holding, options: Iterable[Holding]) -> bool:
    return sum(abs(o.units) for o in options) <= shares.quantity


def strategy(legs: Sequence[Holding]) -> str | None:
    """The trade's usual name, or None when it has no plain one."""
    options = sorted((h for h in legs if h.is_option), key=lambda h: (h.strike, h.right, h.expiry))
    others = [h for h in legs if not h.is_option]
    if others:
        return _on_shares(others, options)
    if len({abs(h.units) for h in options}) != 1:
        return None
    # Each leg as the right it gives and whether it was bought (+) or sold (-), lowest strike first.
    shape = " ".join(f"{h.right}{'+' if h.quantity > 0 else '-'}" for h in options)
    strikes = [h.strike for h in options]
    if len({h.expiry for h in options}) == 2:
        calendar = shape in ("C+ C-", "C- C+", "P+ P-", "P- P+") and strikes[0] == strikes[1]
        return "calendar spread" if calendar else None
    if len({h.expiry for h in options}) != 1:
        return None
    if len(set(strikes)) < len(strikes):
        return "straddle" if shape in ("C+ P+", "C- P-") else None
    return {
        "P+ P-": "bull put spread",
        "P- P+": "bear put spread",
        "C+ C-": "bull call spread",
        "C- C+": "bear call spread",
        "P+ P- C- C+": "iron condor",
        "P+ C+": "strangle",
        "P- C-": "strangle",
    }.get(shape)


def _on_shares(others: Sequence[Holding], options: Sequence[Holding]) -> str | None:
    if len(others) != 1 or others[0].kind != "STK" or others[0].quantity <= 0:
        return None
    calls = [h for h in options if h.right == "C"]
    puts = [h for h in options if h.right == "P"]
    if any(h.quantity > 0 for h in calls) or any(h.quantity < 0 for h in puts):
        return None
    if not _covered(others[0], calls) or not _covered(others[0], puts):
        return None
    if calls and puts:
        return "collar"
    return "covered call" if calls else "protective put" if puts else None


def plain(x: float) -> str:
    """500.0 is 500, and 22.5 stays 22.5."""
    return f"{x:.4f}".rstrip("0").rstrip(".")


def day_name(day: date) -> str:
    return f"{day:%b} {day.day}"


def leg_name(h: Holding) -> str:
    if h.is_option:
        right = "call" if h.right == "C" else "put"
        return f"{ticker(h.symbol)} {day_name(h.expiry)} {plain(h.strike)} {right}"
    # By the day it expires. The month a future is named after can be the one after that.
    return f"{ticker(h.symbol)} {day_name(h.expiry)}" if h.expiry else ticker(h.symbol)


def trade_name(legs: Sequence[Holding]) -> str:
    if len(legs) == 1:
        [h] = legs
        plain_name = short_name(h.symbol, h.long_name, h.kind, h.stock_type)
        return leg_name(h) if h.is_option else plain_name
    name = strategy(legs)
    symbol = ticker(legs[0].symbol)
    return f"{symbol} {name}" if name else f"{symbol}, {len(legs)} legs"
