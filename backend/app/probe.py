"""Checks what IBKR really delivers before anything is built on it.

Run `python -m app.probe` with TWS open. It only reads. Exit code: 0 nothing failed, 1 something
failed, 2 TWS can't be reached.
"""

import argparse
import json
import math
import os
import sys
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import groupby
from pathlib import Path
from typing import Literal

from app.broker.flex import (
    FlexAccount,
    FlexError,
    Flow,
    nav_jumps,
    spread_groups,
)
from app.broker.ibkr import (
    CLIENT_ID,
    DELAYED,
    NEEDS_SUBSCRIPTION,
    Broker,
    BrokerRefused,
    BrokerUnavailable,
    QuoteValues,
    contract_for,
)
from app.engine.book import (
    MAY_BE_OUT,
    SHARE_MAY_BE_OUT,
    AccountFacts,
    day_gap,
    may_be_out,
    settled,
    value_gap,
)
from app.live import DOUBT_LASTS
from app.market_days import NEW_YORK, session_hours
from app.record import FlexReports, saved_flex
from app.secrets import KeychainError
from app.settings import DATA_DIR, SAVE_SECRETS
from app.values import mask_account, mask_text, number, price

# The sector grid, the cross-asset strip and one future.
USUAL_SYMBOLS = (
    "SPY", "QQQ",
    "XLK", "XLF", "XLV", "XLY", "XLP", "XLE", "XLI", "XLB", "XLU",
    "VT", "IEF", "HYG", "UUP", "GLD", "USO", "VIXY",
    "/MNQ",
)
UNSUBSCRIBED_SYMBOL = "XIC.TO"  # Toronto prices need a feed of their own
DIVIDEND_SYMBOLS = ("SPY", "KO")
YEARS_IF_UNKNOWN = 40  # when IBKR won't say when a symbol started; for IEF it refused 56
TOLERANCE = Decimal(20)  # account values may be C$20 apart

# The shares and funds in the lists of frontend/src/sample/index.ts.
LISTED_SYMBOLS = (
    "SPY", "QQQ", "IWM", "RSP", "XIU.TO", "VT", "EEM", "VIXY",
    "NVDA", "MSFT", "AAPL", "SMH", "AMD", "PTON",
    "UUP", "GLD", "USO", "CPER",
    "IEI", "IEF", "TLT", "LQD", "HYG",
    "XLK", "XLF", "XLV", "XLY", "XLP", "XLE", "XLI", "XLB", "XLU", "XLC",
)
CANDLES = ("SPY", "1 min")
PROFIT_SETTLES = 5  # seconds before TWS's running profit can be used
READINGS = 60  # one a second
REFUSALS_ALLOWED = 3  # an unanswered request takes 20 seconds, so don't sit through 60
PRICES_WITHIN = 15  # seconds
CANDLES_FOR = 210
CANDLES_NEEDED = 2  # three minutes always start in that time, and the last candle can come late
CANDLE_LATE = 90  # seconds after its minute that a new candle may come
DELAY = 15 * 60  # how far behind prices are without a live feed

SHUT = (
    "The US market is shut or about to shut, so this can't be answered. "
    "Run this again while it is open, after 9:50 New York time."
)
TOO_EARLY = (
    "The US market has only just opened, and without a live feed prices are 15 minutes late. "
    "Run this again after 9:50 New York time."
)
OPTIONAL_FEED = "The feeds for futures and Toronto are optional, so this isn't a failure."

OFF_HOURS = "Without a live feed, that is usual outside US market hours."
NOTHING_CAME = f"TWS sent no price. {OFF_HOURS}"

Status = Literal["PASS", "FAIL", "SKIP", "INFO"]
Result = tuple[Status, str]


@dataclass(frozen=True)
class Check:
    key: str
    title: str
    status: Status
    detail: str


def run(
    broker: Broker,
    flex: FlexReports | None,
    symbols: Sequence[str],
    on_check: Callable[[Check], None] = lambda _: None,
    say: Callable[[str], None] = lambda _: None,
) -> list[Check]:
    """Every check in order. One that fails never stops the rest. `say` hears of each long wait."""
    try:
        accounts = broker.accounts()
    except Exception:  # the first check reports it
        accounts = []
    checks: list[Check] = []

    def add(key: str, title: str, look: Callable[[], Result]) -> None:
        status, detail = _look(look)
        check = Check(key, title, status, mask_text(detail, accounts))
        checks.append(check)
        on_check(check)

    def add_flex(key: str, title: str, look: Callable[[FlexReports], Result]) -> None:
        if flex is None:
            add(key, title, lambda: ("SKIP", f"Not set up yet. Run {SAVE_SECRETS} first."))
        else:
            add(key, title, lambda: look(flex))

    add("settings", "TWS settings", lambda: _settings(broker))
    add("accounts", "Accounts and total value", lambda: _accounts(broker))
    add("positions", "Positions", lambda: _positions(broker))
    add("fills", "Trades seen in read-only mode", lambda: _fills(broker))
    add("pnl", "Profit and loss", lambda: _pnl(broker))
    add("margin", "Margin cushion", lambda: _margin(broker))
    add("options", "Option delta and implied volatility", lambda: _options(broker))
    add("quotes", "Live quotes", lambda: _quotes(broker, symbols))
    for symbol in symbols:
        add(f"history:{symbol}", f"Price history for {symbol}", lambda s=symbol: _history(broker, s))
    add(
        "no-subscription",
        f"A symbol without a subscription ({UNSUBSCRIBED_SYMBOL})",
        lambda: _no_subscription(broker),
    )
    add("dividends", "Dividend dates", lambda: _dividends(broker))
    add("toronto", "A Toronto holding's price with the position", lambda: _toronto(broker))
    # After "pnl", which ends the profit feed that this one follows.
    add("day-adds-up", "Day and value against the holdings", lambda: _day_adds_up(broker, say))
    candles = _Candles(broker)
    add("many-quotes", "Many prices at once", lambda: _many_quotes(broker, candles, say))
    add("moving-bars", "Candles that keep moving", lambda: _moving_bars(candles, say))
    add_flex("flex-deposits", "Deposits against jumps in value", lambda f: _flex_deposits(f, accounts))
    add_flex("flex-spread", "A past spread as one trade", _flex_spread)
    add_flex("flex-confirms", "Trade-confirmation report", lambda f: _flex_confirms(f, broker))
    return checks


def _look(look: Callable[[], Result]) -> Result:
    try:
        return look()
    except (BrokerRefused, BrokerUnavailable, FlexError, KeychainError) as error:
        return "FAIL", str(error)
    except Exception as error:  # one broken check must not stop the rest
        return "FAIL", f"This check hit an unexpected problem ({type(error).__name__}: {error})."


# live checks


def _settings(broker: Broker) -> Result:
    s = broker.tws_settings()
    wrong = [
        f"{name} didn't arrive, so check that it is {right}."
        for name, value, right in (
            ("Read-Only API", s.read_only, "on"),
            ("The Master API client ID", s.master_client_id, CLIENT_ID),
            ('"Prepare DailyPnL when downloading positions"', s.daily_pnl, "on"),
            ('"Allow connections from localhost only"', s.localhost_only, "on"),
        )
        if value is None
    ]
    if s.read_only is False:
        wrong.append("Read-Only API is off. It is TWS's own lock against orders, so turn it on.")
    if s.master_client_id not in (None, CLIENT_ID):
        wrong.append(
            f"The Master API client ID is {s.master_client_id}, not {CLIENT_ID}, "
            "so trades you place by hand may not arrive."
        )
    if s.daily_pnl is False:
        wrong.append('"Prepare DailyPnL when downloading positions" isn\'t on.')
    if s.localhost_only is False:
        wrong.append("Connections aren't limited to localhost only, so other computers could connect.")
    end_of_day = (s.end_of_day or "").lower()
    if end_of_day == "restart":
        daily = ""
    elif end_of_day == "logoff":
        daily = (
            f"TWS logs off at {s.end_of_day_time or 'a set time'} each day. "
            "Choose Auto Restart to stay connected overnight."
        )
    else:
        has = f'is "{s.end_of_day}"' if s.end_of_day else "didn't arrive"
        daily = f"TWS's end-of-day setting {has}, so check that it is Auto Restart."
    if wrong:
        fix = "The setup guide's part A shows where these are."
        return "FAIL", " ".join(filter(None, [*wrong, daily, fix]))
    right = f"Read-Only is on, the client ID is {CLIENT_ID} and only this Mac can connect."
    return ("INFO", f"{right} {daily}") if daily else ("PASS", right)


def _net_value(values: dict[tuple[str, str], str]) -> tuple[float, str] | None:
    for (tag, currency), raw in values.items():
        if tag == "NetLiquidation" and (value := number(raw)) is not None:
            return value, currency
    return None


def _accounts(broker: Broker) -> Result:
    accounts = broker.accounts()
    if not accounts:
        return "FAIL", "TWS listed no accounts."
    lines, totals, complete = [], [], True
    for account in accounts:
        values = broker.account_values(account)
        net = _net_value(values)
        if values.get(("AccountReady", ""), "true").lower() == "false":
            lines.append(f"{mask_account(account)} isn't ready because IBKR is resetting")
            complete = False
        elif net is None:
            lines.append(f"{mask_account(account)} sent no value")
            complete = False
        else:
            totals.append(net)
            lines.append(f"{mask_account(account)} {net[0]:,.2f} {net[1]}")
    listed = "; ".join(lines) + ". "
    if not complete:
        return "FAIL", listed + "Wait a few minutes and run this again."
    currencies = {currency for _, currency in totals}
    if len(currencies) > 1:
        return "INFO", listed + "They are in different currencies, so they aren't added up here."
    total = sum(value for value, _ in totals)
    return "INFO", (
        f"{listed}Total {total:,.2f} {currencies.pop()}. Compare this with All in IBKR Desktop at "
        "the same market close. Within 0.2% or C$20 is a pass."
    )


def _positions(broker: Broker) -> Result:
    listed = {(p.account, p.contract.conId): p.position for p in broker.positions()}
    detailed = {
        (account, i.contract.conId): i.position
        for account in broker.accounts()
        for i in broker.portfolio(account)
    }
    if listed != detailed:
        return "FAIL", (
            f"TWS's two lists disagree: {_many(len(listed), 'position')} in one and {len(detailed)} in the "
            "other, or different sizes. Run this again, in case one changed in between."
        )
    return "PASS", f"{_many(len(listed), 'position')}, and TWS's two lists agree."


def _fills(broker: Broker) -> Result:
    fills = broker.fills()
    reminder = "This only counts if Read-Only was on, which the TWS settings check shows."
    if not fills:
        return "INFO", (
            "No trades came through. If you have traded in the past week, check in TWS that the "
            f"Master API client ID is {CLIENT_ID} and the trade list shows the last 7 days, then "
            "run this again. If you haven't, run it after your next trade."
        )
    counts = Counter(f.execution.clientId for f in fills)
    senders = ", ".join(f"{n} from client number {c}" for c, n in sorted(counts.items()))
    # Whether 0 always means "by hand" isn't documented, so the user matches it to a real trade.
    return "INFO", (
        f"{_many(len(fills), 'trade')} came through: {senders}. The latest was "
        f"{_clock(max(f.execution.time for f in fills))}. Trades placed by hand should be number "
        f"0, so check that one of yours is there. {reminder}"
    )


def _pnl(broker: Broker) -> Result:
    lines, missing, disagree, unchecked, gaps = [], [], [], [], []
    for account in broker.accounts():
        name = mask_account(account)
        got = broker.pnl(account)
        lines.append(f"{name} day {_amount(got.daily)}, unrealised {_amount(got.unrealized)}")
        if got.daily is None or got.unrealized is None:
            missing.append(name)
        if got.unrealized is None:
            continue
        values = broker.account_values(account)
        window, net = number(values.get(("UnrealizedPnL", "BASE"))), _net_value(values)
        if window is None or net is None:
            unchecked.append(name)
            continue
        gap = abs(got.unrealized - window)
        gaps.append(gap)
        # The account window can be three minutes old, so allow a small move, but not across zero.
        allowed = float(TOLERANCE)
        if got.unrealized * window > 0:
            allowed = max(allowed, abs(net[0]) * 0.002)
        if gap > allowed:
            disagree.append(f"{name} {got.unrealized:,.2f} and {window:,.2f}")

    if not lines:
        return "FAIL", "TWS listed no accounts."
    says = ["; ".join(lines) + "."]
    if missing:
        says.append(
            f"Figures are missing for {', '.join(missing)}, so check in TWS's API settings that "
            '"Prepare DailyPnL when downloading positions" is on, then run this again.'
        )
    if disagree:
        says.append(
            f"TWS's two figures for unrealised profit and loss disagree: {'; '.join(disagree)}. "
            "Run this again, in case one was still loading or prices moved fast."
        )
    if unchecked:
        says.append(f"This couldn't be checked against the account window for {', '.join(unchecked)}.")
    if missing or disagree:
        return "FAIL", " ".join(says)
    if unchecked:
        return "INFO", " ".join(says)
    says.append(
        f"The unrealised figures are within {max(gaps):,.2f} of TWS's account window. "
        "Nothing else checks the day figures."
    )
    return "PASS", " ".join(says)


def _margin(broker: Broker) -> Result:
    lines, missing = [], False
    for account in broker.accounts():
        values = broker.account_values(account)
        cushion = number(values.get(("Cushion", "")))
        net = _net_value(values)
        if cushion is None and net and net[0]:
            spare = number(values.get(("ExcessLiquidity", net[1])))
            cushion = None if spare is None else spare / net[0]
        missing = missing or cushion is None
        shown = "missing" if cushion is None else f"{cushion:.1%} of its value"
        lines.append(f"{mask_account(account)} {shown}")
    return "FAIL" if missing or not lines else "PASS", "; ".join(lines) + "."


def _options(broker: Broker) -> Result:
    g = broker.option_sample()
    name = f"{g.symbol} {g.expiry} {g.strike:g} call"
    if g.delta is None or g.implied_vol is None:
        return "FAIL", (
            f"{name}: {'no delta' if g.delta is None else f'delta {g.delta:.2f}'}, "
            f"{'no implied volatility' if g.implied_vol is None else f'volatility {g.implied_vol:.1%}'}. "
            "If the US market is closed, run this again between 9:30 and 4:00 New York time."
        )
    return "PASS", f"{name}: delta {g.delta:.2f}, implied volatility {g.implied_vol:.1%}."


def _quotes(broker: Broker, symbols: Sequence[str]) -> Result:
    by_kind: dict[str, list[str]] = {}
    reasons: list[str] = []
    failed = False
    for symbol in symbols:
        try:
            q = broker.quote(contract_for(symbol))
            if q.is_current:
                kind = q.kind or "Unlabelled"
            elif q.bid is not None or q.ask is not None:
                kind = "Only a bid or an ask"
            else:
                kind = "No price" if q.close is None else "Only the previous close"
            reason = q.note if q.has_price else f"Where there is no price, TWS sent none. {OFF_HOURS}"
            no_feed = _is_delayed(q)
        except BrokerRefused as error:
            kind, reason, no_feed = "No price", str(error), str(error) == NEEDS_SUBSCRIPTION
        by_kind.setdefault(kind, []).append(symbol)
        if kind == "Live":
            continue
        if reason and reason not in reasons:
            reasons.append(reason)
        optional = symbol.startswith("/") or symbol.endswith(".TO")
        failed = failed or not (optional and no_feed)
    listed = "; ".join(f"{kind}: {', '.join(names)}" for kind, names in by_kind.items())
    if set(by_kind) <= {"Live"}:
        return "PASS", f"{listed}."
    if failed:
        return "FAIL", " ".join([f"{listed}.", *reasons])
    reasons.append(OPTIONAL_FEED)
    return "INFO", " ".join([f"{listed}.", *reasons])


def _is_delayed(q: QuoteValues) -> bool:
    """Whether TWS treats this symbol as delayed, so there is no live feed for it."""
    if q.note is None:
        return (q.kind or "").startswith("Delayed")
    return q.note in (DELAYED, NEEDS_SUBSCRIPTION)


def _history(broker: Broker, symbol: str) -> Result:
    contract = contract_for(symbol)
    try:
        earliest = broker.earliest(contract)
    except BrokerRefused:
        earliest = None  # some kinds of symbol have no known start but still have prices
    years = YEARS_IF_UNKNOWN if earliest is None else (date.today() - earliest).days // 365 + 1
    daily = broker.bars(contract, f"{years} Y", "1 day")
    recent = broker.bars(contract, "1 W", "5 mins")
    if not daily or not recent:
        return "FAIL", f"{_many(len(daily), 'daily bar')} and {_many(len(recent), 'five-minute bar')} came."
    first = _bar_date(daily[0].time)
    got = f"{_many(len(daily), 'daily bar')} from {first}, {_many(len(recent), 'five-minute bar')}"
    late = " The newest 15 minutes are left out without a subscription." if broker.history_is_delayed else ""
    gaps = sum(bar.close is None for bar in [*daily, *recent])
    if gaps:
        return "FAIL", f"{got}, but {gaps:,} have no closing price."
    if earliest is None:
        return "PASS", (
            f"{got}. IBKR didn't say how far back it goes, so the app asked for {years} years.{late}"
        )
    if first - earliest > timedelta(days=10):
        return "FAIL", f"{got}, though IBKR says it starts {earliest}."
    return "PASS", f"{got}. That is as far back as IBKR goes.{late}"


def _no_subscription(broker: Broker) -> Result:
    contract = contract_for(UNSUBSCRIBED_SYMBOL)
    try:
        q = broker.quote(contract)
        quote = f"{q.kind or 'unlabelled'}. {q.note or ''}" if q.has_price else NOTHING_CAME
    except BrokerRefused as error:
        quote = str(error)
    try:
        bars = broker.bars(contract, "1 Y", "1 day")
        history = f"{_many(len(bars), 'daily bar')} for the past year."
    except BrokerRefused as error:
        history = str(error)
    return "INFO", f"Price: {quote.strip()} History: {history}"


def _dividends(broker: Broker) -> Result:
    lines, dated = [], False
    for symbol in DIVIDEND_SYMBOLS:
        try:
            q = broker.quote(contract_for(symbol), "456")
        except BrokerRefused as error:
            lines.append(f"{symbol}: {error}")
            continue
        if q.next_dividend_date is None:
            why = (q.note or "") if q.has_price else NOTHING_CAME
            lines.append(f"{symbol}: no date arrived. {why}".strip())
            continue
        dated = True
        lines.append(f"{symbol}: next on {q.next_dividend_date}, {_amount(q.next_dividend)} a share.")
    return "PASS" if dated else "FAIL", " ".join(lines)


def _toronto(broker: Broker) -> Result:
    held = [
        item
        for account in broker.accounts()
        for item in broker.portfolio(account)
        if item.contract.secType == "STK" and item.contract.currency == "CAD"
    ]
    if not held:
        return "SKIP", "No Toronto share or fund is held in any account."
    prices = [price(item.marketPrice) for item in held]
    if None in prices:
        return "FAIL", "A position arrived without a price, so it needs the Toronto feed."
    return "PASS", (
        f"{held[0].contract.symbol}: {prices[0]:,.2f} {held[0].contract.currency}. "
        "Check it against IBKR Desktop, because it could be out of date."
    )


# checks that wait, to see what TWS keeps sending


@dataclass(frozen=True)
class _Gap:
    percent: float | None  # of the value. Never an amount, because this is for sharing
    is_out: bool


_NOT_CHECKED = _Gap(None, False)  # every figure came, but a holding was closed today


def _day_adds_up(broker: Broker, say: Callable[[str], None]) -> Result:
    """Whether each account's day and value are those of its holdings, by the board's own rule.

    TWS sends an account's figures and its holdings' at different moments, so a gap only counts
    once it has lasted as long as the board waits, or if it is there most of the time.
    """
    was_open = _is_open()
    accounts = broker.accounts()
    say(f"Reading every account once a second for {READINGS} seconds, to see if they add up.")
    for account in accounts:
        broker.follow_profit(account)
    broker.listen(PROFIT_SETTLES)
    readings: list[list[AccountFacts | None]] = []
    times: list[datetime] = []
    refusals = 0
    for _ in range(READINGS):
        broker.listen(1)
        readings.append([])
        for account in accounts:
            try:
                broker.follow_profit(account)
                facts = broker.facts(account)
            except BrokerRefused:
                refusals += 1
                if refusals > REFUSALS_ALLOWED:
                    raise
                facts = None
            readings[-1].append(facts)
        times.append(_now())

    lines, unchecked, out, missing, mostly_out = [], [], [], [], []
    complete, wrong = [True] * READINGS, [False] * READINGS
    for i in range(len(accounts)):
        each = [[r[i]] for r in readings]
        name = next((r[i].kind for r in readings if r[i] and r[i].kind), "other")
        gaps = {"day": _day_gaps(each), "value": _gaps(each, value_gap)}
        lines.append(_gap_line(name, gaps))
        if _NOT_CHECKED in gaps["day"]:
            unchecked.append(name)
        # A reading without every figure is no better than one that is out.
        was_wrong = [
            any(gap is None or gap.is_out for gap in both)
            for both in zip(*gaps.values(), strict=True)
        ]
        wrong = [w or this for w, this in zip(wrong, was_wrong, strict=True)]
        if sum(was_wrong) > READINGS / 2:
            mostly_out.append(name)
        for figure, found in gaps.items():
            complete = [c and gap is not None for c, gap in zip(complete, found, strict=True)]
            if None in found:
                missing.append(f"{name}'s {figure} in {found.count(None)}")
            if says := _how_long(found):
                out.append(f"{name}'s {figure} was out in {says}")
    if len(accounts) > 1:
        both = {"day": _day_gaps(readings), "value": _gaps(readings, value_gap)}
        lines.append(_gap_line("Together", both))

    says = [
        f"{sum(complete)} of {READINGS} readings had every figure.",
        "The gaps, smallest to largest, as a percent of value:",
        *lines,
        f"Up to {SHARE_MAY_BE_OUT:.1%} of an account's value is allowed, or C${MAY_BE_OUT} if that "
        "is more.",
        *(
            f"{name}: a holding was closed today, so its day can't be checked."
            for name in unchecked
        ),
        *out,
    ]
    if missing:
        says.append(f"Missing: {', '.join(missing)}.")
    count, lasted = _longest(wrong, times)
    if count:
        says.append(
            f"{sum(wrong)} of {READINGS} readings were out or missed a figure, {count} in a row "
            f"at most, for {_many(round(lasted.total_seconds()), 'second')}."
        )
    waits = f"The board waits {DOUBT_LASTS.seconds} seconds before it marks a doubt"
    if lasted >= DOUBT_LASTS:
        says.append(f"{waits}, and this lasted at least that long.")
    elif count and not mostly_out:
        says.append(f"{waits}, so this is no failure.")
    says += [f"More than half of the {name} account's readings were wrong." for name in mostly_out]
    if not was_open:
        says.append("The US market was shut, so run this again while it is open.")
    return "FAIL" if mostly_out or lasted >= DOUBT_LASTS else "PASS", " ".join(says)


def _longest(wrong: Sequence[bool], times: Sequence[datetime]) -> tuple[int, timedelta]:
    """The most wrong readings in a row, and the longest time that any such run went on."""
    until = [*times[1:], times[-1] + timedelta(seconds=1)]  # each stands until the next one
    count, lasted = 0, timedelta(0)
    for is_wrong, run in groupby(range(len(wrong)), key=wrong.__getitem__):
        if is_wrong:
            each = list(run)
            count = max(count, len(each))
            lasted = max(lasted, until[each[-1]] - times[each[0]])
    return count, lasted


def _gaps(
    readings: Sequence[Sequence[AccountFacts | None]],
    gap_of: Callable[[AccountFacts], float | None],
) -> list[_Gap | None]:
    """For each reading, how far its accounts are out, added up. None when a figure is missing."""
    found = []
    for facts in readings:
        gaps = [None if f is None else gap_of(f) for f in facts]
        if None in gaps:
            found.append(None)
            continue
        gap, net = abs(sum(gaps)), sum(f.net for f in facts)
        percent = gap / net * 100 if net > 0 else math.inf if gap else 0
        found.append(_Gap(percent, gap > may_be_out(net)))
    return found


def _day_gaps(readings: Sequence[Sequence[AccountFacts | None]]) -> list[_Gap | None]:
    """The same for the day. A closed holding took its part of the day with it, so that reading
    is only looked at for figures that are missing."""
    whole = [[f and replace(f, closed_today=False) for f in facts] for facts in readings]
    if not _is_open():  # as the app does
        whole = [[f and settled(f) for f in facts] for facts in whole]
    return [
        _NOT_CHECKED if gap and any(f.closed_today for f in facts) else gap
        for facts, gap in zip(readings, _gaps(whole, day_gap), strict=True)
    ]


def _gap_line(name: str, gaps: dict[str, list[_Gap | None]]) -> str:
    shown = []
    for figure, found in gaps.items():
        sizes = [gap.percent for gap in found if gap and gap.percent is not None]
        ends = dict.fromkeys(_percent(size) for size in (min(sizes), max(sizes))) if sizes else ()
        none = "not checked" if _NOT_CHECKED in found else "never came"
        shown.append(f"{figure} {' to '.join(ends) or none}")
    return f"{name}: {', '.join(shown)}."


def _percent(size: float) -> str:
    return "over 100%" if size > 100 else f"{size:.2f}%"


def _how_long(found: Sequence[_Gap | None]) -> str | None:
    """How often it was out, and whether that lasts. None when it never was."""
    out = [gap.is_out for gap in found if gap and gap is not _NOT_CHECKED]
    if not any(out):
        return None
    if all(out):
        return f"all {len(out)} readings, so the gap stays."
    longest = max(len(list(run)) for is_out, run in groupby(out) if is_out)
    often = f"{sum(out)} of {len(out)} readings, {longest} in a row at most"
    return f"{often}, so the gap comes and goes."


class _Candles:
    """Candles kept moving while other things are waited for."""

    def __init__(self, broker: Broker) -> None:
        self._broker = broker
        self._is_kept = False
        self._newest: int | None = None  # the last candle's minute, once listening
        self.refusal: BrokerRefused | None = None
        self._began = 0.0  # when the listening did
        # The minute of each new one, and its age as it came, from the end of that minute.
        self.came: list[tuple[int, float]] = []
        self.listened = 0  # seconds

    def keep(self) -> None:
        """Safe to repeat. A refusal is for the candles' own check to report."""
        if self._is_kept or self.refusal:
            return
        try:
            symbol, size = CANDLES
            self._broker.keep_bars(symbol, contract_for(symbol), "1 D", size)
            self._is_kept = True
        except BrokerRefused as refusal:
            self.refusal = refusal

    def listen(self, seconds: int) -> None:
        self._look()  # one that came before now can't be timed
        for _ in range(seconds):
            self._broker.listen(1)
            self.listened += 1
            self._look()

    def _look(self) -> None:
        if not self._is_kept or self.refusal:
            return
        try:
            bars = self._broker.kept_bars(*CANDLES)
        except BrokerRefused as refusal:
            self.refusal = refusal
            return
        newest = bars[-1].time if bars else 0
        now = _now().timestamp()
        if self._newest is None:
            self._newest, self._began = newest, now
        elif newest > self._newest:
            self._newest = newest
            self.came.append((newest, now - (newest + 60)))

    def started(self) -> int:
        """How many began while this listened, by the clock of a live or a delayed feed."""
        if not self.came:
            return 0
        _, age = self.came[-1]
        delay = DELAY if abs(age - DELAY) < abs(age) else 0
        return sum(minute + delay >= self._began for minute, _ in self.came)

    def note(self) -> str | None:
        return self._broker.bars_note(*CANDLES)

    def drop(self) -> None:
        self._broker.drop_bars(*CANDLES)


def _many_quotes(broker: Broker, candles: _Candles, say: Callable[[str], None]) -> Result:
    if not _is_open(PRICES_WITHIN):
        return "SKIP", SHUT
    say(f"Waiting {PRICES_WITHIN} seconds for {len(LISTED_SYMBOLS)} prices at once.")
    candles.keep()  # so that its wait has begun too
    try:
        broker.watch({symbol: contract_for(symbol) for symbol in LISTED_SYMBOLS})
        candles.listen(PRICES_WITHIN)
        got = broker.watched()
    finally:
        broker.watch({})

    current: dict[str, list[str]] = {}
    missing: dict[str, QuoteValues] = {}
    for symbol, quote in got.items():
        # A price can move while TWS says that a part of what it was asked for isn't covered.
        is_moving = quote.kind in ("Live", "Delayed") and quote.note in (
            None, DELAYED, NEEDS_SUBSCRIPTION,
        )  # fmt: skip
        if quote.is_current and is_moving:
            current.setdefault(quote.kind, []).append(symbol)
        else:
            missing[symbol] = quote
    count = len(got) - len(missing)
    says = [f"{count} of {len(got)} had a current price after {PRICES_WITHIN} seconds."]
    kinds = sorted(current.items(), key=lambda kind: -len(kind[1]))
    for i, (kind, names) in enumerate(kinds):
        says.append(f"{kind}: {len(names)}{f' ({", ".join(names)})' if i else ''}.")
    if missing and count:
        says.append(f"None for {', '.join(missing)}.")
    old = Counter(
        q.kind or "Unlabelled"
        for q in missing.values()
        if q.has_price and q.kind not in ("Live", "Delayed")
    )
    says += [f"{kind}: {n}." for kind, n in old.items()]
    says += dict.fromkeys(q.note for q in got.values() if q.note not in (None, DELAYED))
    waiting = any(q.kind != "Live" and q.note in (None, DELAYED) for q in missing.values())
    if _is_early() and (waiting or "Delayed" in current):
        return "SKIP", " ".join([*says, TOO_EARLY])
    if not missing:
        return "PASS", " ".join(says)
    if all(symbol.endswith(".TO") and _is_delayed(q) for symbol, q in missing.items()):
        return "INFO", " ".join([*says, OPTIONAL_FEED])
    return "FAIL", " ".join(says)


def _moving_bars(candles: _Candles, say: Callable[[str], None]) -> Result:
    try:
        left = CANDLES_FOR - candles.listened
        if not _is_open(left):
            return "SKIP", SHUT
        candles.keep()
        if candles.refusal is None:
            say(f"Waiting {left} seconds more for new 1-minute candles of {CANDLES[0]}.")
            candles.listen(left)
        if candles.refusal is not None:
            raise candles.refusal
        note = candles.note()
    finally:
        candles.drop()

    status, says = _judge_candles(candles)
    return status, f"{says} {note}" if note else says


def _judge_candles(candles: _Candles) -> Result:
    count = candles.started()
    if count < CANDLES_NEEDED and _is_early():
        return "SKIP", TOO_EARLY
    if not candles.came:
        return "FAIL", f"No new candle came in {CANDLES_FOR} seconds."
    _, age = candles.came[-1]
    side = "before" if age < 0 else "after"
    newest = f"The newest came {abs(round(age)):,} seconds {side} its minute ended"
    if count < CANDLES_NEEDED:
        return "FAIL", (
            f"Only {_many(count, 'candle')} began and came in {CANDLES_FOR} seconds, and at least "
            f"{CANDLES_NEEDED} should. {newest}."
        )
    says = f"A new candle started {count} times in {CANDLES_FOR} seconds. {newest}"
    if abs(age) <= CANDLE_LATE:
        return "PASS", f"{says}, so these are live."
    if abs(age - DELAY) <= CANDLE_LATE:
        return "PASS", f"{says}, which is the usual 15-minute delay."
    return "FAIL", (
        f"{says}. It should come within {CANDLE_LATE} seconds of that, or of the 15-minute delay."
    )


def _is_open(seconds: float = 0) -> bool:
    """Whether the US market is open now, and still will be after so many seconds."""
    now = _now()
    hours = session_hours(now.astimezone(NEW_YORK).date())
    return hours is not None and hours[0] <= now and now + timedelta(seconds=seconds) <= hours[1]


def _is_early() -> bool:
    """Whether delayed prices may still be from before the open."""
    now = _now()
    hours = session_hours(now.astimezone(NEW_YORK).date())
    return hours is not None and now < hours[0] + timedelta(minutes=20)


# Flex checks


def _flex_deposits(reports: FlexReports, listed: Sequence[str]) -> Result:
    """Whether the report covers the accounts TWS listed, and its deposits explain the jumps."""
    activity = reports.activity()
    failed, to_judge, matched, covered = [], [], [], []
    for name in listed:
        if name not in {account.account for account in activity}:
            failed.append(
                f"The report leaves out {mask_account(name)}, so add it in the Flex query. "
                "Accounts and Multi-Account Format both decide which accounts are included."
            )
    if not listed:
        to_judge.append("TWS didn't list its accounts, so check that none is missing here.")

    for account in activity:
        name = mask_account(account.account)
        if not account.nav:
            failed.append(f"The report has no daily values for {name}.")
            continue
        covered.append(f"{name} covers {account.nav[0][0]} to {account.nav[-1][0]}.")
        for status, line in _jumps(account):
            {"FAIL": failed, "INFO": to_judge, "PASS": matched}[status].append(f"{name} {line}")
        to_judge += [f"{name}: {line}" for line in _doubts(account)]

    if not activity:
        failed.append("The report has no accounts.")
    if not (failed or to_judge or matched):
        to_judge.append(
            f"Leaving out changes under {TOLERANCE:,.2f}, no day moved by 15% or more, "
            "so there was nothing to explain."
        )
    status = "FAIL" if failed else "INFO" if to_judge else "PASS"
    return status, " ".join([*failed, *matched, *to_judge, *covered])


def _jumps(account: FlexAccount) -> Iterator[tuple[Status, str]]:
    """Each jump in value, and whether the money listed that day matches it."""
    days = [day for day, _ in account.nav]
    totals = [total for _, total in account.nav]

    def period(i: int) -> tuple[Decimal, list[Flow]]:
        """The change in value from the day before day i, and the money dated in between."""
        after = days[i - 1] if i else date.min
        upto = days[i] if i < len(days) else date.max
        change = totals[i] - totals[i - 1] if 0 < i < len(days) else Decimal(0)
        return change, [f for f in account.flows if after < f.day <= upto]

    for day, change, flows in nav_jumps(account):
        if max(abs(change), abs(change - flows)) < TOLERANCE:
            continue
        i = days.index(day)
        before = totals[i - 1]
        line = f"{day}: value changed {change:,.2f}, money in or out {flows:,.2f}"
        if _matches(before, change, flows):
            yield "PASS", f"{line}."
            continue
        near = [(other, money) for other, money in (period(i - 1), period(i + 1)) if money]
        for other, money in near:
            extra = sum(f.amount_base for f in money)
            # Both days together must add up too, or that money already explains its own day.
            if _matches(before, change, flows + extra) and _matches(
                before, change + other, flows + extra
            ):
                named = " and ".join(
                    f"a {'transfer' if f.kind == 'position out' else f.kind} of "
                    f"{abs(f.amount_base):,.2f} dated {f.day}"
                    for f in money
                )
                yield "INFO", f"{line} ({named} fits it)."
                break
        else:
            if abs(flows) >= TOLERANCE:
                yield "FAIL", f"{line} (doesn't match)."
            else:
                none = not (near or flows)
                why = "no money is listed near it" if none else "nothing listed near it matches"
                yield "INFO", (
                    f"{line} ({why}). If you moved money then, the report is missing it. "
                    "If not, it was the market."
                )


def _matches(before: Decimal, change: Decimal, flows: Decimal) -> bool:
    """Whether what the money leaves over is an ordinary day's move."""
    return abs(change - flows) < max(Decimal("0.15") * max(abs(before), abs(flows)), TOLERANCE)


def _doubts(account: FlexAccount) -> Iterator[str]:
    """Money the report doesn't settle how to count, whether or not the value jumped."""
    seen: dict[tuple[date, Decimal], list[str]] = {}
    for f in account.flows:
        seen.setdefault((f.day, f.amount_base), []).append(f.kind)
        if f.kind == "position out":
            yield (
                f"a position worth {abs(f.amount_base):,.2f} moved out on {f.day} and is counted "
                "as money out. If it was a short, it should be money in."
            )
    for (day, amount), kinds in seen.items():
        if len(kinds) > 1:
            yield (
                f"{amount:,.2f} is listed {len(kinds)} times on {day} ({', '.join(kinds)}) and "
                "counted each time. Check that they were separate, not one listed twice."
            )


def _flex_spread(reports: FlexReports) -> Result:
    same_order, same_minute = [], []
    for account in reports.activity():
        for group in spread_groups(account.trades):
            one_order = len({t.order_id for t in group}) == 1 and group[0].order_id
            legs = len({t.symbol for t in group})
            name = f"{group[0].underlying} on {group[0].when.date()} ({legs} legs)"
            (same_order if one_order else same_minute).append(name)
    if same_order:
        found = _many(len(same_order), "spread")
        return "PASS", f"{found} with one order number for every leg, such as {same_order[-1]}."
    if same_minute:
        return "INFO", (
            f"No legs share an order number, but {_many(len(same_minute), 'group')} matched by "
            f"underlying and minute, such as {same_minute[-1]}. The app would ask you to confirm these."
        )
    return "INFO", "No spreads in this report, so choose a period in the Flex query that has one."


def _flex_confirms(reports: FlexReports, broker: Broker) -> Result:
    trades = [t for account in reports.confirms() for t in account.trades]
    now = datetime.now(UTC)
    reported = max((t.when for t in trades), default=None)
    listed = _many(len(trades), "trade") + (f", latest {_clock(reported)}. " if reported else ". ")
    again = "Run this again within 15 minutes of a trade to see how fast it is."
    try:
        # TWS sends a week of trades, but this report only covers today.
        times = [f.execution.time for f in broker.fills()]
        today = now.astimezone(NEW_YORK).date()
        placed = max((t for t in times if t.astimezone(NEW_YORK).date() == today), default=None)
    except (BrokerRefused, BrokerUnavailable):
        placed = None
    if placed is None:
        return "INFO", listed + again
    minutes = math.ceil((now - placed).total_seconds() / 60)
    # The report's times are to the second, TWS's can be finer.
    if reported is None or reported < placed - timedelta(seconds=60):
        return "INFO", (
            f"{listed}TWS shows a trade from {_many(minutes, 'minute')} ago that isn't in the report yet."
        )
    if minutes > 30:
        return "INFO", listed + again
    return "PASS", f"{listed}The latest trade was in the report within {_many(minutes, 'minute')}."


def _now() -> datetime:
    return datetime.now(UTC)


# formatting


def _many(count: int, word: str) -> str:
    return f"{count:,} {word}{'' if count == 1 else 's'}"


def _amount(value: float | None) -> str:
    return "missing" if value is None else f"{value:,.2f}"


def _clock(when: datetime) -> str:
    return f"{when.astimezone(NEW_YORK):%Y-%m-%d %H:%M} New York time"


def _bar_date(seconds: int) -> date:
    return datetime.fromtimestamp(seconds, UTC).date()


# running it


def symbols_to_check(broker: Broker) -> list[str]:
    """The usual symbols, then any shares and funds held that aren't among them."""
    held = []
    try:
        for p in broker.positions():
            if p.contract.secType == "STK" and p.contract.currency in ("USD", "CAD"):
                held.append(p.contract.symbol + (".TO" if p.contract.currency == "CAD" else ""))
    except (BrokerRefused, BrokerUnavailable):
        pass  # the positions check reports it
    return list(dict.fromkeys([*USUAL_SYMBOLS, *sorted(held)]))


def _save(out_dir: Path, port: int, checks: list[Check]) -> Path:
    """Account data, so only this Mac's user may read it."""
    now = datetime.now().astimezone()
    out_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = out_dir / f"{now:%Y-%m-%d-%H%M%S}.json"
    report = {
        "when": now.isoformat(timespec="seconds"),
        "port": port,
        "checks": [asdict(c) for c in checks],
    }
    with open(os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w") as file:
        json.dump(report, file, indent=2)
    return path


def main(
    argv: Sequence[str] | None = None,
    make_broker: Callable[[], Broker] = Broker,
    load_flex: Callable[[], FlexReports | None] = saved_flex,
    out_dir: Path = DATA_DIR / "probe",
) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.probe",
        description="Check what IBKR sends the app. It only reads and never places an order.",
    )
    parser.add_argument("--port", type=int, help="the TWS port, if it isn't 7496 or 4001")
    parser.add_argument("--skip-flex", action="store_true", help="leave out the Flex reports")
    parser.add_argument(
        "--symbols", nargs="+", metavar="SYMBOL", help="for example SPY XIC.TO /MNQ"
    )
    options = parser.parse_args(argv)

    broker = make_broker()
    try:
        port = broker.connect(ports=(options.port,)) if options.port else broker.connect()
    except BrokerUnavailable as error:
        print(error)
        return 2

    try:
        reports, problem = None, None
        if not options.skip_flex:
            try:
                reports = load_flex()
            except KeychainError as error:
                problem = str(error)
        print("Connected to TWS. This takes a few minutes and only reads.\n", flush=True)
        if problem:
            print(f"{problem}\n")
        checks = run(broker, reports, options.symbols or symbols_to_check(broker), _show, _say)
    finally:
        broker.disconnect()

    count = {s: sum(c.status == s for c in checks) for s in ("PASS", "FAIL", "INFO", "SKIP")}
    print(
        f"\n{count['PASS']} passed, {count['FAIL']} failed, {count['INFO']} for you to judge, "
        f"{count['SKIP']} skipped."
    )
    try:
        print(f"Saved to {_save(out_dir, port, checks)}")
    except OSError:
        print("The report couldn't be saved, so copy what you need from above.")
    return 1 if count["FAIL"] else 0


def _show(check: Check) -> None:
    print(f"{check.status}  {check.title}\n      {check.detail}", flush=True)


def _say(text: str) -> None:
    print(f"WAIT  {text}", flush=True)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("\nStopped.")
