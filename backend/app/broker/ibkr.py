"""The only file that talks to TWS, and it only reads.

tests/test_readonly.py lists every IBKR call allowed here and fails on any other.
"""

import copy
import logging
import re
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from eventkit import Event
from ib_async import (
    IB,
    ContFuture,
    Contract,
    ExecutionFilter,
    Fill,
    Forex,
    Option,
    PortfolioItem,
    Position,
    RequestError,
    StartupFetchNONE,
    Stock,
    Ticker,
    util,
    wrapper,
)

from app.engine.book import AccountFacts
from app.engine.trades import Holding, Opening
from app.market_days import session_day
from app.values import mask_text, number, price

# Their own log lines can hold account numbers, and Python prints them when no logging is set up.
for _name in ("ib_async", "eventkit"):
    logging.getLogger(_name).addHandler(logging.NullHandler())
    logging.getLogger(_name).propagate = False


class _OwnSignal(threading.local):
    """ib_async's "connection lost" signal, one for each thread, not one for the whole program."""

    def __init__(self) -> None:
        self.heard = Event()

    def connect(self, listener: Callable[..., None]) -> None:
        self.heard += listener  # not .connect(), which the read-only guard looks for

    def disconnect(self, listener: Callable[..., None]) -> None:
        self.heard -= listener

    def emit(self, *args: object) -> None:
        self.heard.emit(*args)


util.globalErrorEvent = wrapper.globalErrorEvent = _OwnSignal()  # both modules hold the name

NEW_YORK = ZoneInfo("America/New_York")
CLIENT_ID = 17  # the Master API client ID in TWS must match, or it hides trades placed by hand

CLOSED = (
    "The app can't reach TWS, so log out of IBKR Desktop, open TWS and log in, "
    "check that its API setting is on, and try again."
)
NO_ANSWER = (
    "TWS is open but did not answer, so look in TWS for a message asking to allow "
    "the connection, accept it, and try again."
)
IN_USE = (
    "Another program is already connected to TWS as client {client_id}, "
    "so close that program and try again."
)
TOO_OLD = "This version of TWS is too old for the app, so update TWS and try again."
CUT_OFF = (
    "TWS is open but has lost its connection to IBKR, usually because IBKR Desktop or the "
    "phone app is logged in, so log out there and try again."
)
DROPPED = "The connection to TWS was lost, so check that TWS is still open and try again."

DELAYED = "IBKR is sending delayed prices, because there is no subscription for live ones."
NEEDS_SUBSCRIPTION = "IBKR won't send this without a market data subscription that covers it."
OTHER_LOGIN = (
    "IBKR is sending live prices to another login, so log out of IBKR Desktop and the phone app."
)
TOO_SLOW = "TWS did not answer in time."
STOPPED = "TWS stopped sending these candles."
MAX_WATCHED = 60  # TWS allows about 100 streams at once, and other programs use some
TOO_MANY = "The app follows {most} prices at once at most, and this asks for {asked}."
NOT_CAD = (
    "The app adds accounts up in Canadian dollars, and one of yours is kept in another currency."
)

# https://www.interactivebrokers.com/docs/tws-api/doc/error/codes
_PLAIN = {
    200: "IBKR does not recognise this symbol.",
    354: NEEDS_SUBSCRIPTION,
    10089: NEEDS_SUBSCRIPTION,
    10090: NEEDS_SUBSCRIPTION,
    10091: NEEDS_SUBSCRIPTION,
    2186: DELAYED,
    2187: "IBKR won't send this with delayed prices, only with a subscription for live ones.",
    10167: DELAYED,
    10186: NEEDS_SUBSCRIPTION,
    10197: OTHER_LOGIN,
}
# After one of these no price will come, so there is no point waiting for one.
_NO_PRICE_COMING = {200, 321, 354, 10089, 10186, 10197}
# These promise delayed prices, so they don't refuse anything, even if no price then comes.
_DELAYED_NOTICES = {2186, 10167}
_LINK_LOST, _LINK_BACK = {1100, 2110}, {1101, 1102}
_REQUESTS_LOST = 1101  # the link is back, but TWS has forgotten what it was asked to follow
_HISTORY_DELAYED = 2188
_FARM_LOST, _FARM_BACK = 2103, {2104, 2106, 2108}  # 2108 is one that sleeps until it is needed
# Each message ends with the farm's name, as "is broken:usfarm" or "upon demand.usfarm".
_FARM = re.compile(r"(?::|demand\.)\s*(\S+)\s*$")

_KIND = {1: "Live", 2: "Last at close", 3: "Delayed", 4: "Delayed, last at close"}

_FUTURES = {
    **dict.fromkeys(("ES", "MES", "NQ", "MNQ", "RTY", "M2K"), "CME"),
    **dict.fromkeys(("YM", "MYM", "ZN", "ZB"), "CBOT"),
    **dict.fromkeys(("GC", "MGC", "SI", "SIL"), "COMEX"),
    **dict.fromkeys(("CL", "MCL", "NG"), "NYMEX"),
}
CURRENCIES = frozenset({"USDCAD"})


class BrokerUnavailable(Exception):
    """TWS can't be used right now. The message is one plain sentence for the user."""


class BrokerRefused(Exception):
    """TWS is fine but one request got no usable answer. The message is plain English."""

    def __init__(self, message: str, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class TwsSettings:
    """How TWS is set up. None means TWS didn't say."""

    read_only: bool | None
    master_client_id: int | None
    daily_pnl: bool | None
    localhost_only: bool | None
    end_of_day: str | None  # "logoff" or "restart"
    end_of_day_time: str | None


@dataclass(frozen=True)
class PnLValues:
    daily: float | None
    unrealized: float | None
    realized: float | None


@dataclass(frozen=True)
class ModelGreeks:
    """An option's figures by IBKR's own model."""

    delta: float | None
    theta: float | None  # for one unit, a day
    implied_vol: float | None
    under: float | None  # the price of what it is written on


@dataclass(frozen=True)
class QuoteValues:
    bid: float | None = None
    ask: float | None = None
    last: float | None = None
    close: float | None = None
    volume: float | None = None
    kind: str | None = None  # Live, Delayed and so on; None if TWS didn't say
    note: str | None = None  # why it isn't live, when TWS gave a reason
    next_dividend_date: date | None = None
    next_dividend: float | None = None
    dividends_past_year: float | None = None
    traded_at: datetime | None = None  # when the last trade was, by IBKR
    heard_at: datetime | None = None  # when TWS last sent anything about it
    greeks: ModelGreeks | None = None  # for an option
    no_bid: bool = False  # TWS says that nobody bids, which isn't the same as no bid yet
    has_dividends: bool = False  # TWS has answered about dividends, even if there are none

    @property
    def has_price(self) -> bool:
        return any(x is not None for x in (self.bid, self.ask, self.last, self.close))

    @property
    def is_current(self) -> bool:
        """Whether there is a price from now, not just the previous close."""
        return self.last is not None or (self.bid is not None and self.ask is not None)


@dataclass(frozen=True)
class GreekValues:
    symbol: str
    expiry: date
    strike: float
    right: str
    delta: float | None
    implied_vol: float | None
    gamma: float | None
    theta: float | None
    vega: float | None
    underlying_price: float | None


@dataclass(frozen=True)
class Bar:
    time: int  # UTC seconds; daily and longer bars are midnight UTC of their date
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    volume: float | None


@dataclass(frozen=True)
class KnownContract:
    """What IBKR said a symbol is: enough to ask for its prices without looking it up again."""

    con_id: int
    kind: str  # STK, CONTFUT, CASH, OPT or FOP
    symbol: str = ""  # as IBKR writes it
    currency: str = ""
    exchange: str = "SMART"
    primary: str = ""
    long_name: str = ""
    stock_type: str = ""


@dataclass(frozen=True)
class _Window:
    """A copy of one account's window in TWS."""

    asked: float  # when, by time.monotonic()
    values: dict[tuple[str, str], str]
    rows: list[PortfolioItem]

    @property
    def ready(self) -> bool:
        return self.values.get(("AccountReady", ""), "true").lower() != "false"

    def figure(self, tag: str, currency: str) -> float | None:
        return number(self.values.get((tag, currency)))


@dataclass(frozen=True)
class _Line:
    """One watched price: what was asked for, and what came of it."""

    asked: Contract
    generic_ticks: str
    contract: Contract | None = None  # as IBKR knows it. None when it couldn't be asked for
    ticker: Ticker | None = None  # ib_async keeps it up to date
    problem: BrokerRefused | None = None  # why it couldn't be asked for

    def answers(self, contract: Contract | None, generic_ticks: str) -> bool:
        """Whether this is that price, so there is nothing more to ask. To ib_async a contract with
        the same id is equal on any exchange."""
        timed_out = self.problem is not None and self.problem.code is None
        return (
            not timed_out
            and (self.asked, self.generic_ticks) == (contract, generic_ticks)
            and self.asked.exchange == contract.exchange
        )

    @property
    def is_running(self) -> bool:
        return self.ticker is not None and not self.ticker.updateEvent.done()


def contract_for(symbol: str) -> Contract:
    """SPY is a US share or fund, XIC.TO is one in Toronto, MNQ.F or /MNQ is a future, and USDCAD is
    a currency."""
    symbol = symbol.strip().upper()
    if symbol in CURRENCIES:
        return Forex(symbol)
    if symbol.startswith("/") or symbol.endswith(".F"):
        root = symbol.removeprefix("/").removesuffix(".F")
        if root not in _FUTURES:
            raise BrokerRefused(f"The app doesn't know which exchange {symbol} trades on.")
        return ContFuture(root, _FUTURES[root], currency="USD")
    if symbol.endswith(".TO"):
        return Stock(symbol[:-3].replace(".", " "), "SMART", "CAD", primaryExchange="TSE")
    return Stock(symbol.replace(".", " "), "SMART", "USD")


def from_known(known: KnownContract) -> Contract:
    return Contract(
        conId=known.con_id,
        secType=known.kind,
        symbol=known.symbol,
        currency=known.currency,
        exchange=known.exchange,
        primaryExchange=known.primary,
    )


def held_share(con_id: int) -> Contract:
    """To look up a share or fund held. Its ticker can be another company's on another exchange."""
    return Contract(conId=con_id, secType="STK")


def known_option(con_id: int, symbol: str, kind: str) -> KnownContract:
    """An option held, by its id. `symbol` is the app's for what it is written on."""
    exchange = _FUTURES.get(symbol.removesuffix(".F"), "") if kind == "FOP" else "SMART"
    return KnownContract(con_id, kind, exchange=exchange)


class Broker:
    request_timeout: float = 20
    history_timeout: float = 60  # thirty years of daily bars can be slow
    data_timeout: float = 10  # prices, Greeks and P&L trickle in after the request
    settle_time: float = 1  # how long TWS gets to say it has lost IBKR
    pnl_settle_time: float = 3  # TWS's first profit and loss figures can be wrong for a second or so
    notice_time: float = 0.2  # how long TWS gets, after sending bars, to say they are delayed
    window_age: float = 15  # how old a copy of an account's window may get
    fills_age: float = 60  # and of the list of trades
    name_wait: float = 60  # how long to leave a name that TWS didn't answer about
    history_is_delayed: bool = False  # the last bars or kept bars left out the newest 15 minutes

    def __init__(self, ib: IB | None = None) -> None:
        self._ib = ib if ib is not None else IB()
        self._ib.RaiseRequestErrors = True  # otherwise a refusal looks like an empty answer
        self._ib.errorEvent += self._note_error
        # Code, text, the contract as it was asked for, and request.
        self._errors: deque[tuple[int, str, Contract | None, int]] = deque(maxlen=200)
        self._delayed_request: int | None = None  # the last request TWS called delayed
        self._forget_farms()
        self._forget()

    def _forget_farms(self) -> None:
        self._lost_farms: set[str] = set()
        self._farm_losses: deque[datetime] = deque(maxlen=200)
        self._farms_since = datetime.min.replace(tzinfo=UTC)

    def _forget(self) -> None:
        """Start with nothing remembered. TWS drops every feed when a connection ends."""
        self._updating: str | None = None
        self._windows: dict[str, _Window] = {}
        self._sent_before: list[PortfolioItem] = []  # rows from before TWS's window last moved
        # ib_async's PnL or PnLSingle, which it keeps up to date, and when each was asked for. By
        # account and contract id, which is None for the account's own.
        self._feeds: dict[tuple[str, int | None], tuple[Any, float]] = {}
        self._closed: dict[tuple[str, int], date] = {}  # the session each holding went in
        self._names: dict[int, tuple[str, str]] = {}  # long name and stock type, by contract id
        self._slow_names: dict[int, float] = {}  # when TWS last didn't answer about one
        self._fills: tuple[float, list[Fill]] | None = None  # and when they were asked for
        self._lines: dict[str, _Line] = {}  # the watched prices, by the caller's names
        # ib_async's list of candles, which it keeps up to date, by symbol and size.
        self._kept_bars: dict[tuple[str, str], Any] = {}

    # connecting

    def connect(
        self,
        host: str = "127.0.0.1",
        ports: Sequence[int] = (7496, 4001),
        client_id: int = CLIENT_ID,
        timeout: float = 8,
    ) -> int:
        """Connect to TWS, or else Gateway, and return the port that answered."""
        reasons = []
        for port in ports:
            reason = self._try_port(host, port, client_id, timeout)
            if reason is None:
                return port
            reasons.append(reason)
        # "Nothing is there" is the least useful reason, so report another one if there is one.
        raise BrokerUnavailable(next((r for r in reasons if r != CLOSED), CLOSED))

    def _try_port(self, host: str, port: int, client_id: int, timeout: float) -> str | None:
        """None when connected, else why not."""
        self._errors.clear()
        self._forget_farms()
        self._forget()
        try:
            # Nothing is fetched at startup, so that each later request reports its own failure.
            self._ib.connect(
                host,
                port,
                clientId=client_id,
                timeout=timeout,
                readonly=True,
                fetchFields=StartupFetchNONE,
            )
            self._wait(self._cut_off, self.settle_time)
        except TimeoutError:
            return NO_ANSWER
        except ConnectionRefusedError:
            return CLOSED
        except (ConnectionError, OSError) as error:
            if any(code == 326 for code, *_ in self._errors) or "326" in str(error):
                return IN_USE.format(client_id=client_id)
            if "older than" in str(error):
                return TOO_OLD
            return NO_ANSWER if isinstance(error, ConnectionError) else CLOSED
        if self._cut_off():
            self._ib.disconnect()
            return CUT_OFF
        return None

    def disconnect(self) -> None:
        self._ib.disconnect()

    def tws_settings(self) -> TwsSettings:
        """How TWS's API is set up. Only TWS itself can change these."""
        with self._asking():
            got = self._ib.run(self._ib.reqConfigAsync(), timeout=self.request_timeout)
        if got is None:
            raise BrokerRefused("TWS wouldn't share its API settings.")
        api, end = got.api.settings, got.lockAndExit
        return TwsSettings(
            # A field TWS left out reads as False or 0, so ask whether it was sent.
            read_only=api.readOnlyApi if api.HasField("readOnlyApi") else None,
            master_client_id=api.masterClientId if api.HasField("masterClientId") else None,
            daily_pnl=api.prepareDailyPnL if api.HasField("prepareDailyPnL") else None,
            localhost_only=api.allowLocalhostOnly if api.HasField("allowLocalhostOnly") else None,
            end_of_day=end.autoLogoffType or None,
            end_of_day_time=f"{end.autoLogoffTime} {end.autoLogoffPeriod}".strip() or None,
        )

    # accounts

    def accounts(self) -> list[str]:
        accounts = self._ib.managedAccounts()
        if not accounts:
            # TWS names at least one while connected; ib_async forgets them when it drops.
            raise self._lost()
        return accounts

    def account_values(self, account: str) -> dict[tuple[str, str], str]:
        """Everything in the TWS account window, by (tag, currency)."""
        self._follow(account)
        return {
            (v.tag, v.currency): v.value
            for v in self._ib.accountValues(account)
            if not v.modelCode
        }

    def portfolio(self, account: str) -> list[PortfolioItem]:
        self._follow(account)
        # TWS sends every row again when it moves to an account. One that ib_async still has from
        # last time was sold while TWS was on another account.
        old = self._sent_before
        return [row for row in self._ib.portfolio(account) if not any(row is o for o in old)]

    def _follow(self, account: str) -> None:
        """TWS keeps one account up to date at a time, so only ask when the account changes."""
        self.accounts()  # raises if the connection dropped, which empties what was sent before
        if self._updating == account:
            return
        self._updating = None
        self._sent_before = self._ib.portfolio(account)
        with self._asking():
            self._ib.reqAccountUpdates(account)
        self._updating = account

    def positions(self) -> list[Position]:
        with self._asking():
            return [p for p in self._ib.reqPositions() if p.position]

    def pnl(self, account: str) -> PnLValues:
        with self._asking():
            live = self._ib.reqPnL(account)
            try:
                self._wait(
                    lambda: number(live.dailyPnL) is not None or self._cut_off(), self.data_timeout
                )
                if number(live.dailyPnL) is not None:
                    self._wait(self._cut_off, self.pnl_settle_time)
            finally:
                self._ib.cancelPnL(account)
        if self._cut_off():
            raise self._lost()
        return PnLValues(
            number(live.dailyPnL), number(live.unrealizedPnL), number(live.realizedPnL)
        )

    def fills(self) -> list[Fill]:
        """The last 7 days of trades, the most TWS gives. Unasked, it sends only today's."""
        with self._asking():
            return list(self._ib.reqExecutions(ExecutionFilter(lastNDays=7)))

    # holdings and running profit

    def listen(self, seconds: float) -> None:
        """Let TWS's messages in. Raises BrokerUnavailable if the link is gone."""
        with self._asking():
            self._wait(self._cut_off, seconds)
        self._check_link()

    def follow_profit(self, account: str) -> None:
        """Keep a profit feed for the account and one for each holding. Safe to repeat.

        pnl() would end the account's feed, so don't use both on one Broker.
        """
        self._check_link()
        window = self._window(account)
        with self._asking():
            if (account, None) not in self._feeds:
                self._feeds[account, None] = self._ib.reqPnL(account), time.monotonic()
            if not window.ready:
                return  # its holdings may not all be there
            held = {row.contract.conId for row in window.rows}
            followed = {i for a, i in self._feeds if a == account and i is not None}
            for con_id in sorted(held - followed):
                feed = self._ib.reqPnLSingle(account, "", con_id)
                self._feeds[account, con_id] = feed, time.monotonic()
            for con_id in followed - held:
                # The list of trades can be a minute old, and an option can expire without one.
                self._closed[account, con_id] = session_day(datetime.now(NEW_YORK))
                self._ib.cancelPnLSingle(account, "", con_id)
                del self._feeds[account, con_id]

    def facts(self, account: str) -> AccountFacts | None:
        """What TWS says about an account. None if it isn't ready, or a needed value is missing."""
        self._check_link()
        window = self._window(account)
        base = next((c for tag, c in window.values if tag == "NetLiquidation"), None)
        if not window.ready or base is None:
            return None
        if base != "CAD":
            raise BrokerRefused(NOT_CAD)
        net = window.figure("NetLiquidation", base)
        cash = window.figure("CashBalance", "BASE")
        futures = window.figure("FuturesPNL", "BASE")
        interest = window.figure("AccruedCash", "BASE")
        dividends = window.figure("AccruedDividend", base)
        if None in (net, cash, futures, interest, dividends):
            return None
        self._learn_names()
        spare = window.figure("ExcessLiquidity", base)
        profit = self._profit(account)
        fills = [f for f in self._recent_fills() if f.execution.acctNumber == account]
        session = session_day(datetime.now(NEW_YORK))
        made = [f for f in fills if _new_york(f).date() >= session]
        today = [f.contract for f in made]
        held = {row.contract.conId for row in window.rows}
        closed = {i for (a, i), day in self._closed.items() if a == account and day == session}
        # An exchange of currency isn't a holding, so the window leaves it out.
        closed |= {c.conId for c in today if c.secType != "CASH"} - held
        return AccountFacts(
            account=account,
            kind=_account_kind(window.values.get(("AccountType", ""), "")),
            net=net,
            cash=cash + futures,
            accrued=interest + dividends,
            keep=window.figure("MaintMarginReq", base),
            spare=spare,
            power=window.figure("BuyingPower", base),
            day=number(profit.dailyPnL) if profit else None,
            rates=_rates(window),
            holdings=tuple(self._holding(account, row, made) for row in window.rows),
            selling=spare is not None and spare < 0,
            openings=tuple(_opening(f) for f in fills),
            closed_today=bool(closed),
        )

    def _window(self, account: str) -> _Window:
        """TWS keeps one account up to date at a time, so go back to it only for an old copy."""
        kept = self._windows.get(account)
        if kept is None or time.monotonic() - kept.asked > self.window_age:
            asked = time.monotonic()
            values = self.account_values(account)
            # Currency held is already in CashBalance.
            rows = [row for row in self.portfolio(account) if row.contract.secType != "CASH"]
            rows.sort(key=lambda row: row.contract.conId)
            kept = self._windows[account] = _Window(asked, values, rows)
        return kept

    def _profit(self, account: str, con_id: int | None = None) -> Any | None:
        """The latest from a profit feed, once it has run long enough to be right."""
        feed, started = self._feeds.get((account, con_id), (None, 0))
        return feed if time.monotonic() - started >= self.pnl_settle_time else None

    def _holding(self, account: str, row: PortfolioItem, today: list[Fill]) -> Holding:
        contract = row.contract
        fills = [f for f in today if f.contract.conId == contract.conId]
        is_option = contract.secType in ("OPT", "FOP")
        multiplier = number(contract.multiplier) or 1  # empty for shares
        now, cost = price(row.marketPrice), number(row.averageCost)
        if is_option and _is_worthless(row):
            now = 0.0
        profit = self._profit(account, contract.conId)
        long_name, stock_type = self._names.get(contract.conId, ("", ""))
        return Holding(
            con_id=contract.conId,
            symbol=_app_symbol(contract),
            kind=contract.secType,
            currency=contract.currency,
            quantity=number(row.position),
            multiplier=multiplier,
            price=now,
            # Without a price, TWS's value of 0 only means that it doesn't know.
            value=None if now is None else number(row.marketValue),
            cost=None if cost is None else cost / multiplier,  # IBKR's is for a whole contract
            gain=None if now is None else number(row.unrealizedPNL),
            day=number(profit.dailyPnL) if profit else None,
            live_value=number(profit.value) if profit else None,
            long_name=long_name,
            stock_type=stock_type,
            expiry=_expiry(contract),
            strike=number(contract.strike) if is_option else None,
            right=contract.right[:1] if is_option else None,
            traded_today=bool(fills),
            quantity_today=sum(_size(f) for f in fills),
            paid_today=_paid(fills, multiplier, contract.currency),
        )

    def _learn_names(self) -> None:
        """Ask for the long names and stock types still missing, in every account.

        TWS can take 20 seconds not to answer, so one slow name ends the asking for now, and only
        one is tried again each time name_wait has passed: the one that has waited longest.
        """
        held = {row.contract.conId for w in self._windows.values() for row in w.rows}
        slow = {i: tried for i, tried in self._slow_names.items() if i in held}
        ask = sorted(held - self._names.keys() - slow.keys())
        if slow and time.monotonic() - max(slow.values()) > self.name_wait:
            ask.append(min(slow, key=slow.get))
        for con_id in ask:
            found = []
            try:
                with self._asking():
                    found = self._ib.reqContractDetails(Contract(conId=con_id))
            except BrokerRefused as refusal:
                if refusal.code is not None:  # an answer, where a timeout has no code
                    self._names[con_id] = "", ""
            if found:
                self._names[con_id] = found[0].longName, found[0].stockType
            if con_id not in self._names:
                self._slow_names[con_id] = time.monotonic()
                return
            self._slow_names.pop(con_id, None)

    def _recent_fills(self) -> list[Fill]:
        """Every account's, asked for once a minute at most."""
        if self._fills is None or time.monotonic() - self._fills[0] > self.fills_age:
            asked = time.monotonic()
            # A spread's own row, if TWS sends one, only repeats its legs.
            self._fills = asked, [f for f in self.fills() if f.contract.secType != "BAG"]
        return self._fills[1]

    # prices

    def watch(
        self, contracts: dict[str, Contract], generic_ticks: Mapping[str, str] | None = None
    ) -> None:
        """Stream exactly these prices, by the caller's names, until the next call.

        `generic_ticks` are IBKR's numbers for more figures, for the names that want any. ib_async
        has one stream for a contract, so changing these ends it and asks again.

        What stays goes on undisturbed. A symbol that is refused stops no other: watched() says why.
        """
        if len(contracts) > MAX_WATCHED:
            raise BrokerRefused(TOO_MANY.format(most=MAX_WATCHED, asked=len(contracts)))
        ticks = generic_ticks or {}
        before = self._lines
        self._lines = {
            name: line
            for name, line in before.items()
            if line.answers(contracts.get(name), ticks.get(name, ""))
        }
        # Two names can be one contract to IBKR, so go by its id.
        old, staying = (
            {line.contract.conId: line.contract for line in lines.values() if line.contract}
            for lines in (before, self._lines)
        )
        new = [name for name in contracts if name not in self._lines]
        with self._asking():
            for con_id in old.keys() - staying.keys():
                self._ib.cancelMktData(old[con_id])
        # Only now: TWS can lose IBKR and get it back, and would go on sending what isn't cancelled.
        self._check_link()
        with self._asking():
            if new:
                # 3 allows delayed prices; TWS still sends live ones where there is a subscription.
                self._ib.reqMarketDataType(3)
        for name in new:
            asked = copy.copy(contracts[name])
            try:
                contract = self._streamable(self._qualified(asked))
            except BrokerRefused as problem:
                self._lines[name] = _Line(asked, ticks.get(name, ""), problem=problem)
                continue
            self._forget_errors(contract)
            with self._asking():
                ticker = self._ib.reqMktData(contract, ticks.get(name, ""))
            self._lines[name] = _Line(asked, ticks.get(name, ""), contract, ticker)

    def watched(self) -> dict[str, QuoteValues]:
        """The latest of each watched price. Those that haven't come, or have stopped, are None."""
        self._check_link()
        return {name: self._latest(line) for name, line in self._lines.items()}

    def _latest(self, line: _Line) -> QuoteValues:
        if line.problem is not None:
            return QuoteValues(note=str(line.problem))
        problem = self._problem_with(line.contract)
        note = problem[1] if problem else None
        # A stream that ended keeps its last values, which would look like new ones.
        return _quote_values(line.ticker, note) if line.is_running else QuoteValues(note=note)

    def farms_whole_since(self) -> datetime | None:
        """Since when TWS has had all of IBKR's price farms. None while one is lost: its prices stay
        as they were, and TWS doesn't say which those are."""
        return None if self._lost_farms else self._farms_since

    def farms_lost_at(self) -> tuple[datetime, ...]:
        """When each was lost since connecting, back by now or not."""
        return tuple(self._farm_losses)

    def quote(self, contract: Contract, generic_ticks: str = "") -> QuoteValues:
        """One price, asked for once. For a watched one, only what watch() asked for can come."""
        contract = copy.copy(self._streamable(self._qualified(contract)))
        got = self._stream(contract, generic_ticks)
        if "456" in generic_ticks.split(",") and got.next_dividend_date is None:
            # IBKR's docs: dividends sometimes only come from the listing exchange.
            direct = copy.copy(contract)
            direct.exchange = contract.primaryExchange
            if direct.exchange and direct.exchange != contract.exchange:
                try:
                    extra = self._stream(direct, generic_ticks)
                except BrokerRefused:
                    return got
                got = replace(
                    got,
                    next_dividend_date=extra.next_dividend_date,
                    next_dividend=extra.next_dividend,
                    dividends_past_year=extra.dividends_past_year or got.dividends_past_year,
                )
        return got

    def look_up(self, contract: Contract) -> KnownContract:
        """What IBKR says this contract is. A refusal without a code is only a late answer."""
        with self._asking():
            found = self._ib.reqContractDetails(contract)
        # A search can bring other kinds with it.
        found = [d for d in found if d.contract.secType == contract.secType] or found
        if len(found) != 1:
            raise BrokerRefused(f"IBKR has more than one match for {contract.symbol}, or none.", 200)
        [details] = found
        return KnownContract(
            con_id=details.contract.conId,
            kind=contract.secType,
            symbol=details.contract.symbol,
            currency=details.contract.currency,
            exchange=contract.exchange or details.contract.exchange or "SMART",
            primary=details.contract.primaryExchange,
            long_name=details.longName,
            stock_type=details.stockType,
        )

    def _stream(self, contract: Contract, generic_ticks: str) -> QuoteValues:
        # What TWS says about a watched price comes with the contract watch() asked with.
        lines = [line for line in self._lines.values() if line.is_running]
        contract = next((x.contract for x in lines if x.contract.conId == contract.conId), contract)
        wants_dividends = "456" in generic_ticks.split(",")

        def ready(ticker: Ticker) -> bool:
            q = _quote_values(ticker)
            complete = ticker.dividends is not None or not wants_dividends
            return q.is_current and q.kind is not None and complete  # the kind can come after the price

        ticker = self._watch(contract, generic_ticks, ready)
        problem = self._problem_with(contract)
        got = _quote_values(ticker, problem[1] if problem else None)
        refused = problem and problem[0] not in _DELAYED_NOTICES
        if refused and not got.has_price and ticker.dividends is None:
            raise BrokerRefused(problem[1], problem[0])
        return got

    def _watch(
        self, contract: Contract, generic_ticks: str, ready: Callable[[Ticker], bool]
    ) -> Ticker:
        """Stream one contract until it is ready, refused or out of time."""
        is_watched = any(
            line.is_running and line.contract.conId == contract.conId
            for line in self._lines.values()
        )
        if not is_watched:
            self._forget_errors(contract)
        with self._asking():
            # 3 allows delayed prices; TWS still sends live ones where there is a subscription.
            self._ib.reqMarketDataType(3)
            ticker = self._ib.reqMktData(contract, generic_ticks)
            try:
                self._wait(
                    lambda: ready(ticker) or self._no_price_coming(contract), self.data_timeout
                )
            finally:
                if not is_watched:  # ib_async shares one stream, so this would end that one too
                    self._ib.cancelMktData(contract)
        return ticker

    def option_sample(self, symbol: str = "SPY") -> GreekValues:
        """Greeks for a call about a month out, at the listed strike nearest the price."""
        stock = self._qualified(contract_for(symbol))
        spot = self._last_known_price(stock)
        with self._asking():
            chains = self._ib.reqSecDefOptParams(stock.symbol, "", stock.secType, stock.conId)
        # A symbol can have odd-sized options too; the ones named after it are the ordinary ones.
        chains = [c for c in chains if c.tradingClass == stock.symbol] or chains
        today = datetime.now(NEW_YORK).date()
        expiries = sorted({e for c in chains for e in c.expirations if _day(e) > today})
        if not expiries:
            raise BrokerRefused(f"IBKR lists no options for {symbol}.")
        month_out = [e for e in expiries if _day(e) >= today + timedelta(days=21)]
        expiry = month_out[0] if month_out else expiries[-1]
        with self._asking():
            listed = self._ib.reqOptionStrikes(stock, expiry)
        listed = [s for s in listed if s.tradingClass == stock.symbol] or listed
        if not listed or not listed[0].strikes:
            raise BrokerRefused(f"IBKR lists no strikes for {symbol} options.")
        strike = min(listed[0].strikes, key=lambda s: abs(s - spot))
        option = self._qualified(
            Option(
                stock.symbol, expiry, strike, "C", "SMART",
                currency=stock.currency, tradingClass=listed[0].tradingClass,
            )
        )

        def ready(ticker: Ticker) -> bool:
            g = ticker.modelGreeks
            return g is not None and None not in (number(g.delta), number(g.impliedVol))

        ticker = self._watch(option, "", ready)
        greeks = ticker.modelGreeks
        problem = self._problem_with(option)
        if greeks is None and problem:
            raise BrokerRefused(problem[1], problem[0])
        return GreekValues(
            symbol=symbol,
            expiry=_day(expiry),
            strike=strike,
            right="C",
            delta=number(greeks.delta) if greeks else None,
            implied_vol=number(greeks.impliedVol) if greeks else None,
            gamma=number(greeks.gamma) if greeks else None,
            theta=number(greeks.theta) if greeks else None,
            vega=number(greeks.vega) if greeks else None,
            underlying_price=price(greeks.undPrice) if greeks else None,
        )

    def _last_known_price(self, stock: Contract) -> float:
        try:
            q = self.quote(stock)
            if (known := q.last or q.close or q.bid or q.ask) is not None:
                return known
        except BrokerRefused:
            pass  # history can work when quotes don't
        for bar in reversed(self.bars(stock, "5 D", "1 day")):
            if bar.close is not None:
                return bar.close
        raise BrokerRefused(f"No price arrived for {stock.symbol}.")

    # history

    def bars(
        self,
        contract: Contract,
        duration: str,
        bar_size: str,
        what: str | None = None,
        regular_hours: bool = True,
    ) -> list[Bar]:
        """Past prices up to now. An empty list means IBKR answered and has none.

        `what` is IBKR's name for a kind of price. Left out, it is the usual one for the contract.
        """
        return _as_bars(self._history(contract, duration, bar_size, what, regular_hours))

    def keep_bars(self, symbol: str, contract: Contract, duration: str, bar_size: str) -> None:
        """Ask for candles that go on moving, as kept_bars(). Safe to repeat.

        While a symbol and size are kept, another contract or duration for them is ignored. Use
        drop_bars() first.
        """
        self._check_link()
        kept = self._kept_bars.get((symbol, bar_size))
        if kept is None or kept.updateEvent.done():
            self._kept_bars[symbol, bar_size] = self._history(
                contract, duration, bar_size, keep=True
            )

    def kept_bars(self, symbol: str, bar_size: str) -> list[Bar]:
        """The candles so far. The last one may still be moving. Empty if they aren't kept."""
        self._check_link()
        kept = self._kept_bars.get((symbol, bar_size))
        if kept is None:
            return []
        if kept.updateEvent.done():
            problem = self._problem_with_kept(kept)
            raise BrokerRefused(problem[1] if problem else STOPPED, problem and problem[0])
        return _as_bars(kept)

    def bars_note(self, symbol: str, bar_size: str) -> str | None:
        """What TWS last said about these kept candles, such as why no more come."""
        self._check_link()
        kept = self._kept_bars.get((symbol, bar_size))
        problem = self._problem_with_kept(kept) if kept is not None else None
        return problem[1] if problem else None

    def drop_bars(self, symbol: str, bar_size: str) -> None:
        """Stop keeping these candles. Does nothing if they aren't kept."""
        kept = self._kept_bars.pop((symbol, bar_size), None)
        if kept is not None:
            with self._asking():
                self._ib.cancelHistoricalData(kept)
            self._forget_request(kept.reqId)

    def _history(
        self,
        contract: Contract,
        duration: str,
        bar_size: str,
        what: str | None = None,
        regular_hours: bool = True,
        keep: bool = False,
    ) -> Any:
        """ib_async's own list of candles, which it keeps up to date if asked to."""
        self.history_is_delayed, self._delayed_request = False, None
        contract = self._qualified(contract)
        with self._asking(self.history_timeout):
            got = self._ib.reqHistoricalData(
                contract,
                endDateTime="",  # adjusted prices and continuous futures allow nothing else
                durationStr=duration,
                barSizeSetting=bar_size,
                whatToShow=what or _usual_prices(contract),
                useRTH=regular_hours,
                formatDate=2,  # UTC
                keepUpToDate=keep,
                timeout=0,  # its own timeout returns an empty list; ours raises
            )
            self._wait(lambda: self._delayed_request == got.reqId, self.notice_time)
        self.history_is_delayed = self._delayed_request == got.reqId
        return got

    def earliest(self, contract: Contract, what: str | None = None) -> date | None:
        """The first date IBKR has prices for."""
        contract = self._qualified(contract)
        with self._asking():
            first = self._ib.reqHeadTimeStamp(
                contract,
                whatToShow=what or _usual_prices(contract),
                useRTH=True,
                formatDate=2,
            )
        return None if first is None else datetime.fromtimestamp(_utc_seconds(first), UTC).date()

    # plumbing

    def _qualified(self, contract: Contract) -> Contract:
        """The contract with IBKR's own id filled in. The caller's copy is left alone."""
        if contract.conId and contract.exchange:
            return contract
        contract = copy.copy(contract)
        if not contract.exchange:
            contract.exchange = "SMART"  # contracts from positions come without one
        with self._asking():
            found = self._ib.qualifyContracts(contract)
        if not found or found[0] is None:
            raise BrokerRefused(f"IBKR has more than one match for {contract.symbol}, or none.", 200)
        return found[0]

    @staticmethod
    def _streamable(contract: Contract) -> Contract:
        if contract.secType != "CONTFUT":
            return contract
        # A continuous future can't be streamed, but it shares its id with the front month.
        return Contract(
            conId=contract.conId, symbol=contract.symbol, exchange=contract.exchange
        )

    @contextmanager
    def _asking(self, timeout: float | None = None) -> Iterator[None]:
        """Put a time limit on requests, and turn failures into plain English."""
        self._ib.RequestTimeout = timeout or self.request_timeout
        problem: Exception
        try:
            yield
            return
        except RequestError as error:
            self._forget_request(error.reqId)  # told by raising it, so it is no news of a stream
            problem = BrokerRefused(_plain(error.code, error.message), error.code)
        except TimeoutError:
            problem = BrokerUnavailable(CUT_OFF) if self._cut_off() else BrokerRefused(TOO_SLOW)
        except ConnectionError:
            problem = self._lost()
        # "from None" because the original can hold account numbers.
        raise problem from None

    def _check_link(self) -> None:
        """Raise if TWS is gone, or has lost IBKR and with it what it was asked to follow."""
        if self._cut_off() or any(code == _REQUESTS_LOST for code, *_ in self._errors):
            raise BrokerUnavailable(CUT_OFF)
        if not self._ib.isConnected():
            raise self._lost()

    def _lost(self) -> BrokerUnavailable:
        self._updating = None
        return BrokerUnavailable(CUT_OFF if self._cut_off() else DROPPED)

    def _wait(self, done: Callable[[], bool], timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while not done() and (left := deadline - time.monotonic()) > 0:
            self._ib.waitOnUpdate(timeout=left)

    def _note_error(self, request: int, code: int, text: str, contract: Contract | None) -> None:
        if code == _HISTORY_DELAYED:  # comes after the bars, and is no problem
            self._delayed_request = request
            return
        named = _FARM.search(text)
        farm = named[1] if named else ""
        if code == _FARM_LOST and farm not in self._lost_farms:
            self._lost_farms.add(farm)
            self._farm_losses.append(datetime.now(UTC))
        elif code in _FARM_BACK and farm in self._lost_farms:
            self._lost_farms.remove(farm)
            self._farms_since = datetime.now(UTC)
        self._errors.append((code, text, contract, request))

    def _cut_off(self) -> bool:
        """Whether the last thing TWS said about its link to IBKR is that it's down."""
        for code, *_ in reversed(self._errors):
            if code in _LINK_LOST | _LINK_BACK:
                return code in _LINK_LOST
        return False

    def _forget_errors(self, contract: Contract) -> None:
        """Before it is asked for again, so that an old answer isn't taken for the new one."""
        self._keep_errors(
            lambda e: e[2] is None or e[2].conId != contract.conId or e[3] in self._kept_requests()
        )

    def _forget_request(self, request: int) -> None:
        self._keep_errors(lambda e: e[3] != request)

    def _keep_errors(
        self, wanted: Callable[[tuple[int, str, Contract | None, int]], bool]
    ) -> None:
        self._errors = deque(filter(wanted, self._errors), maxlen=self._errors.maxlen)

    def _kept_requests(self) -> set[int]:
        return {kept.reqId for kept in self._kept_bars.values()}

    def _said_about(self, contract: Contract) -> list[tuple[int, str]]:
        """What TWS said about this price. A message comes with the very contract its request was made
        with, and each request has its own copy, so none about candles is among them."""
        return [(code, text) for code, text, about, _ in self._errors if about is contract]

    def _no_price_coming(self, contract: Contract) -> bool:
        return any(code in _NO_PRICE_COMING for code, _ in self._said_about(contract))

    def _problem_with(self, contract: Contract) -> tuple[int, str] | None:
        return _last_problem(self._said_about(contract))

    def _problem_with_kept(self, kept: Any) -> tuple[int, str] | None:
        return _last_problem([(c, text) for c, text, _, r in self._errors if r == kept.reqId])


def _last_problem(said: list[tuple[int, str]]) -> tuple[int, str] | None:
    """The last thing TWS said. "Prices are delayed" is the least useful."""
    said = [s for s in said if s[0] not in _DELAYED_NOTICES] or said
    return (said[-1][0], _plain(*said[-1])) if said else None


def _account_kind(account_type: str) -> Literal["margin", "TFSA"] | None:
    if "Tax Free Savings Account" in account_type:
        return "TFSA"
    return "margin" if account_type == "INDIVIDUAL" else None


def _rates(window: _Window) -> dict[str, float]:
    """What one unit of each currency is worth in the account's own."""
    rates = {c: price(raw) for (tag, c), raw in window.values.items() if tag == "ExchangeRate"}
    return {c: rate for c, rate in rates.items() if rate is not None and c != "BASE"}


def _is_worthless(row: PortfolioItem) -> bool:
    """An option can end at 0. For a share, TWS's 0 only means that it doesn't know."""
    return bool(number(row.position)) and number(row.marketPrice) == 0 == number(row.marketValue)


def _app_symbol(contract: Contract) -> str:
    """As contract_for reads it. An option's is written like that of what it is on."""
    symbol = contract.symbol.replace(" ", ".")
    if contract.secType in ("FUT", "FOP"):
        return f"{symbol}.F"
    return f"{symbol}.TO" if contract.currency == "CAD" else symbol


def _expiry(contract: Contract) -> date | None:
    text = contract.lastTradeDateOrContractMonth
    return _day(text) if len(text) >= 8 else None  # shorter is only a month, or nothing


def _new_york(fill: Fill) -> datetime:
    """When it was traded. Fill.time is when its message came."""
    return fill.execution.time.astimezone(NEW_YORK)


def _opening(fill: Fill) -> Opening:
    return Opening(
        con_id=fill.contract.conId,
        minute=_new_york(fill).replace(second=0, microsecond=0),
        quantity=_size(fill),
    )


def _size(fill: Fill) -> float:
    """Below zero for a sale."""
    size = number(fill.execution.shares) or 0
    return -size if fill.execution.side == "SLD" else size


def _paid(fills: list[Fill], multiplier: float, currency: str) -> float | None:
    """What one holding's fills cost with their fees, less what was sold. None when there are none,
    or a price is missing. A fee that hasn't come, or is in another currency, is left out."""
    prices = [number(f.execution.price) for f in fills]
    if not fills or None in prices:
        return None
    reports = [f.commissionReport for f in fills]
    fees = [number(r.commissionAndFees) for r in reports if r and r.currency == currency]
    cost = sum(_size(f) * p * multiplier for f, p in zip(fills, prices, strict=True))
    return cost + sum(fee for fee in fees if fee is not None)


def _plain(code: int, text: str) -> str:
    if "read-only" in text.lower():
        return "TWS refused this because its Read-Only setting is on."
    if code == 162 and "permission" in text.lower():
        return NEEDS_SUBSCRIPTION
    return _PLAIN.get(code) or f'IBKR refused this (code {code}): "{mask_text(text.strip())}"'


def _quote_values(t: Ticker, note: str | None = None) -> QuoteValues:
    d = t.dividends
    return QuoteValues(
        bid=price(t.bid),
        ask=price(t.ask),
        last=price(t.last),
        close=price(t.close),
        volume=_count(t.volume),
        kind=_KIND.get(t.marketDataType) if t.marketDataType is not None else None,
        note=note,
        next_dividend_date=d.nextDate if d else None,
        next_dividend=price(d.nextAmount) if d else None,
        dividends_past_year=number(d.past12Months) if d else None,
        traded_at=max((x for x in (t.lastTimestamp, t.delayedLastTimestamp) if x), default=None),
        heard_at=t.time,
        greeks=_greeks(t.modelGreeks),
        no_bid=t.bid in (0, -1),  # ib_async writes -1 for an empty side, and NaN before any tick
        has_dividends=d is not None,
    )


def _greeks(g: Any | None) -> ModelGreeks | None:
    if g is None:
        return None
    return ModelGreeks(number(g.delta), number(g.theta), number(g.impliedVol), price(g.undPrice))


def _usual_prices(contract: Contract) -> str:
    """IBKR has no trades for a currency, only the middle of bid and ask."""
    return "MIDPOINT" if contract.secType == "CASH" else "TRADES"


def _as_bars(got: Any) -> list[Bar]:
    return [
        Bar(
            _utc_seconds(b.date),
            price(b.open), price(b.high), price(b.low), price(b.close),
            _count(b.volume),
        )
        for b in got
    ]


def _count(x: object) -> float | None:
    """A volume. Zero is real, and IBKR sends -1 for "no volume"."""
    value = number(x)
    return None if value is None or value < 0 else value


def _day(yyyymmdd: str) -> date:
    return datetime.strptime(yyyymmdd[:8], "%Y%m%d").date()


def _utc_seconds(when: date | datetime) -> int:
    if not isinstance(when, datetime):
        when = datetime(when.year, when.month, when.day, tzinfo=UTC)
    return int(when.timestamp())
