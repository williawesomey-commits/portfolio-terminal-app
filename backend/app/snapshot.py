"""The JSON the browser gets: everything it shows, in one piece."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

from app.engine.book import AccountFacts, Book, Trade, named_trades
from app.engine.trades import Holding, plain, strategy
from app.market_days import NEW_YORK, session_day
from app.markets.shared import Markets
from app.values import mask_text

Link = Literal["live", "paused"]

VERSION = 1
DAYS_AHEAD = 92
EX_DIVIDEND = "Goes ex-dividend"
_AFTER_THE_TIME = {"live": "", "paused": ", paused"}


@dataclass(frozen=True)
class Part:
    """One account by itself. Its last three are as in assemble()."""

    kind: Literal["margin", "TFSA"]
    book: Book
    history: Sequence[dict] = ()
    paid_from: date | None = None
    realised: tuple[float, date] | None = None


def assemble(
    book: Book,
    history: list[dict],
    dates: list[dict],
    moment: datetime,
    today: date,
    link: Link,
    problem: str | None = None,
    paid_from: date | None = None,
    realised: tuple[float, date] | None = None,
    markets: Markets | None = None,
    parts: Sequence[Part] = (),
) -> dict:
    """`moment` is when the prices are from, and `today` is New York's date now.

    `paid_from` is the first day of `history`, and `realised` this year's sum with its last day.
    `markets` brings the prices. `link` and `clock` are the account's, whatever those do.
    `parts` are the accounts one by one, for the page to show in place of them all.
    """
    snapshot = {
        "version": VERSION,
        "name": "IBKR",
        "link": link,
        "problem": None if problem is None else mask_text(problem),
        "today": today.isoformat(),
        "pricedOn": session_day(moment).isoformat(),
        "clock": clock_text(moment, link),
        **_figures(book, history, dates, paid_from, realised),
        "accounts": [
            {"name": p.kind[0].upper() + p.kind[1:]}
            | _figures(p.book, list(p.history), dates, p.paid_from, p.realised)
            for p in parts
        ],
        "lists": {},
        "quotes": {},
        "listed": [],
    }
    return snapshot if markets is None else snapshot | _prices(markets)


def _figures(
    book: Book,
    history: list[dict],
    dates: Sequence[dict],
    paid_from: date | None,
    realised: tuple[float, date] | None,
) -> dict:
    """What there is to say about a book, with only the dates of its own trades."""
    amount, last = realised or (None, None)
    ids = {p["id"] for p in book.positions}
    return {
        "account": book.account | {"realised": amount, "realisedTo": last and last.isoformat()},
        "positions": book.positions,
        "history": history,
        "paidFrom": paid_from and paid_from.isoformat(),
        "dates": [d for d in dates if d["idea"] in ids],
    }


def _prices(markets: Markets) -> dict:
    """The market's own time and trouble are in `prices`, because the account's are another's."""
    problem, heard = markets.paused(), markets.heard()
    return {
        "lists": markets.lists(),
        "quotes": markets.quotes(),
        "listed": [
            {"symbol": x.symbol, "name": x.name, "type": x.type, "from": x.source}
            for x in markets.listed()
        ],
        "prices": {
            "problem": problem and mask_text(problem),
            "pricedOn": heard and session_day(heard).isoformat(),
            "clock": heard and clock_text(heard, "live"),
            "delayed": markets.is_delayed(),
            "running": markets.is_running(),
        },
    }


def paused(snapshot: dict, problem: str) -> dict:
    """The same numbers and the same time, and why they stopped. Its prices are old ones now."""
    time, *_ = snapshot["clock"].split(",")
    clock = time + _AFTER_THE_TIME["paused"]
    stopped = snapshot | {"link": "paused", "clock": clock, "problem": mask_text(problem)}
    if quotes := snapshot.get("quotes"):
        stopped["quotes"] = {symbol: q | {"stale": True} for symbol, q in quotes.items()}
    if prices := snapshot.get("prices"):
        stopped["prices"] = prices | {"problem": prices["problem"] or mask_text(problem)}
    return stopped


def clock_text(moment: datetime, link: Link) -> str:
    """Such as "2:05 pm, paused". frontend/src/app/figures.ts reads it with a pattern."""
    there = moment.astimezone(NEW_YORK)
    half = "am" if there.hour < 12 else "pm"
    return f"{there.hour % 12 or 12}:{there:%M} {half}{_AFTER_THE_TIME[link]}"


def dates_ahead(
    accounts: Sequence[AccountFacts],
    today: date,
    dividends: Mapping[str, tuple[date, float | None]] | None = None,
) -> list[dict]:
    """What expires or goes ex-dividend in the next 92 days, the soonest first: one for each trade
    and day. `dividends` are the next ones, by symbol."""
    dates = []
    for trade in named_trades(accounts):
        expiring: dict[date, list[Holding]] = defaultdict(list)
        for h in trade.legs:
            if h.expiry and 0 <= (h.expiry - today).days <= DAYS_AHEAD:
                expiring[h.expiry].append(h)
        for day, legs in expiring.items():
            dates.append({"date": day.isoformat(), "what": _expires(trade, legs), "idea": trade.id})
        for symbol in {h.symbol for h in trade.legs if h.kind == "STK"}:
            day, _ = (dividends or {}).get(symbol, (None, None))
            if day and 0 <= (day - today).days <= DAYS_AHEAD:
                dates.append({"date": day.isoformat(), "what": EX_DIVIDEND, "idea": trade.id})
    return sorted(dates, key=lambda d: (d["date"], d["idea"]))


def _expires(trade: Trade, legs: Sequence[Holding]) -> str:
    """The trade's usual name only when all its options expire together."""
    if len(legs) == 1:
        [h] = legs
        if not h.is_option:
            return "Expires"
        return f"{plain(h.strike)} {'call' if h.right == 'C' else 'put'} expires"
    is_whole = all(h in legs for h in trade.legs if h.is_option)
    name = strategy(trade.legs) if is_whole else None
    return f"{name.capitalize()} expires" if name else f"{len(legs)} legs expire"
