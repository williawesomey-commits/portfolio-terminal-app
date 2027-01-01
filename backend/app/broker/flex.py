"""IBKR's Flex reports: trades, deposits and daily account value.

Requests follow https://www.interactivebrokers.com/docs/web-api/flex-web-service/introduction.md.
The access token travels in the web address, so nothing here may repeat an address, a library's
error or IBKR's own wording.
"""

import re
import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree
from xml.etree.ElementTree import Element
from zoneinfo import ZoneInfo

from app.settings import SAVE_SECRETS

BASE = "https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService/"
USER_AGENT = "flex-client/1.0"  # IBKR requires one
NEW_YORK = ZoneInfo("America/New_York")

# IBKR allows one request a second and ten a minute for each token.
_WAITS = (4, 8, 10, 15, 20, *[30] * 8)  # about five minutes in all
_TOO_MANY = 1018
_RETRY = {1001, 1004, 1005, 1006, 1007, 1008, 1009, _TOO_MANY, 1019, 1021}

_SAVE_AGAIN = f"then run {SAVE_SECRETS} to save it."
_REASONS = {
    1003: "IBKR says this report isn't available right now, so try again later.",
    1010: "This Flex query is an old kind that IBKR has dropped, so create a new one.",
    1011: "The Flex Web Service is switched off, so turn it on in Client Portal.",
    1012: f"The Flex token has expired, so create a new one in Client Portal, {_SAVE_AGAIN}",
    1013: "The Flex token only works from certain internet addresses, "
    f"so create one without that limit in Client Portal, {_SAVE_AGAIN}",
    1014: f"IBKR doesn't recognise the query ID, so copy it from Client Portal, {_SAVE_AGAIN}",
    1015: f"IBKR doesn't recognise the Flex token, so copy it from Client Portal, {_SAVE_AGAIN}",
    1016: "The Flex query includes an account IBKR won't report on, "
    "so check its accounts in Client Portal.",
    1017: "IBKR lost track of the report while preparing it, so try again.",
    1020: f"IBKR couldn't use the saved token or query ID, so copy both again, {_SAVE_AGAIN}",
    1025: "IBKR has paused the token after too many failed tries, so try again later.",
}
_NO_TOKEN = f"No Flex token is saved yet, so run {SAVE_SECRETS} to save it."
_OFFLINE = "The app couldn't reach IBKR's report service, so check your internet and try again."
_BROKEN = "IBKR's report service isn't working properly right now, so try again later."
_STILL_BUSY = "IBKR is still preparing the report, so try again in a few minutes."
_NOT_XML = "The report isn't in XML, so set the Flex query's format to XML in Client Portal."


class FlexError(Exception):
    """A report couldn't be fetched or read. One plain sentence, never containing the token."""


# fetching


class _StayWithIBKR(HTTPRedirectHandler):
    """Never forward the token to another site, or unencrypted."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or not (target.hostname or "").endswith(
            ".interactivebrokers.com"
        ):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = build_opener(_StayWithIBKR)


def _download(url: str, params: dict[str, str]) -> bytes:
    request = Request(f"{url}?{urlencode(params)}", headers={"User-Agent": USER_AGENT})
    with _opener.open(request, timeout=60) as reply:
        return reply.read()


class FlexClient:
    def __init__(
        self,
        token: Callable[[], str],
        get: Callable[[str, dict[str, str]], bytes] = _download,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._token = token
        self._get = get
        self._sleep = sleep

    def __repr__(self) -> str:
        return "FlexClient()"

    def fetch(self, query_id: str) -> bytes:
        """The report as XML. Takes seconds to a few minutes while IBKR prepares it."""
        waits = iter(_WAITS)
        self._sleep(1.5)  # keeps two reports in a row under one request a second
        started = self._until_ready("SendRequest", query_id, waits)
        reference = (_root(started).findtext("ReferenceCode") or "").strip()
        if not reference:
            raise FlexError(_BROKEN)
        self._sleep(next(waits, 30))
        report = self._until_ready("GetStatement", reference, waits)
        if _root(report).tag != "FlexQueryResponse":
            raise FlexError(_BROKEN)
        return report

    def _until_ready(self, step: str, q: str, waits: Iterator[int]) -> bytes:
        while True:
            body, problem = self._ask(step, q)
            if problem:
                raise FlexError(problem)
            code = _error_code(_root(body))
            if code is None:
                return body
            if code not in _RETRY:
                raise FlexError(
                    _REASONS.get(code, f"IBKR refused to prepare the report (code {code}).")
                )
            wait = next(waits, None)
            if wait is None:
                raise FlexError(_STILL_BUSY)
            self._sleep(max(wait, 30) if code == _TOO_MANY else wait)

    def _ask(self, step: str, q: str) -> tuple[bytes, str]:
        """The reply, or what went wrong. Never raises a library's error, which can hold the token."""
        token = self._token()
        if not token:
            return b"", _NO_TOKEN
        try:
            reply = self._get(BASE + step, {"t": token, "q": q, "v": "3"})
            return reply.replace(token.encode(), b"***"), ""  # in case IBKR repeats it back
        except HTTPError:
            return b"", _BROKEN
        except Exception:
            return b"", _OFFLINE


def _root(body: bytes) -> Element:
    text = body.lstrip()
    if text and not text.startswith((b"<", b"\xef\xbb\xbf<")):
        raise FlexError(_NOT_XML)
    root = None
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError:
        pass
    if root is None or not root.tag.startswith("Flex"):
        raise FlexError(_BROKEN)
    return root


def _error_code(root: Element) -> int | None:
    if root.tag != "FlexStatementResponse":
        return None
    code = (root.findtext("ErrorCode") or "").strip()
    if code.isdigit():
        return int(code)
    # ib_async's own Flex reader has met this shorter form too.
    if "in progress" in (root.findtext("code") or ""):
        return 1019
    return None


# reading


@dataclass(frozen=True)
class Flow:
    day: date
    amount_base: Decimal
    # deposit, withdrawal, transfer or position out. The last is counted as money out, which is
    # wrong if the position was a short, and the report's signs don't settle which it was.
    kind: str


@dataclass(frozen=True)
class FlexTrade:
    when: datetime  # New York time; midnight if the report gave no time
    symbol: str
    underlying: str
    asset: str
    quantity: Decimal  # negative for a sale
    price: Decimal
    order_id: str  # empty if there was none
    code: str  # IBKR's notes, separated by semicolons
    con_id: int = 0  # IBKR's number for the contract; 0 if the report gave none

    @property
    def has_time(self) -> bool:
        return (self.when.hour, self.when.minute, self.when.second) != (0, 0, 0)


@dataclass(frozen=True)
class FlexAccount:
    account: str
    currency: str
    nav: list[tuple[date, Decimal]]
    flows: list[Flow]
    trades: list[FlexTrade]
    # Realized profit each day, in the base currency. Empty if the report doesn't have it by day.
    realized: list[tuple[date, Decimal]] = field(default_factory=list)
    # The first and last day of each statement. `nav` starts a day earlier, with that day's value
    # and none of its money, trades or profit.
    covers: list[tuple[date, date]] = field(default_factory=list)


# What the report calls each part, and what Client Portal calls it.
_SECTIONS = {
    "AccountInformation": "Account Information",
    "EquitySummaryInBase": "Net Asset Value (NAV) in Base",
    "ChangeInNAV": "Change in NAV",
    "CashTransactions": "Cash Transactions",
    "Transfers": "Transfers",
    "Trades": "Trades",
    "TradeConfirms": "Trade Confirmation",
}
_REQUIRED = {
    "AF": ("AccountInformation", "EquitySummaryInBase"),  # activity
    "TCF": ("TradeConfirms",),  # trade confirmations
}
_FIELDS = {
    "currency": "Currency",
    "reportDate": "Report Date",
    "total": "Total",
    "fromDate": "From Date",
    "toDate": "To Date",
    "realized": "Realized",
    "type": "Type",
    "amount": "Amount",
    "fxRateToBase": "FX Rate to Base",
    "positionAmountInBase": "Position Amount in Base",
    "cashTransfer": "Cash Transfer",
    "dateTime": "Date/Time",
    "symbol": "Symbol",
    "assetCategory": "Asset Class",
    "quantity": "Quantity",
    "tradePrice": "Trade Price",
    "price": "Price",
}


def parse(xml: bytes) -> list[FlexAccount]:
    """One entry per account, whether the report is activity or trade confirmations."""
    root = _root(xml)
    if root.tag != "FlexQueryResponse":
        raise FlexError(_BROKEN)
    # A query broken out by day has one statement per account for each day.
    by_account: dict[str, list[Element]] = defaultdict(list)
    for statement in root.iter("FlexStatement"):
        by_account[statement.get("accountId", "")].append(statement)
    required = _REQUIRED.get(root.get("type", ""), ())
    return [_account(name, parts, required) for name, parts in by_account.items()]


def _account(name: str, statements: list[Element], required: tuple[str, ...]) -> FlexAccount:
    for section in required:
        if all(s.find(section) is None for s in statements):
            raise FlexError(
                f"The report has no {_SECTIONS[section]} section, "
                "so add it to the Flex query in Client Portal."
            )
    infos = [i for s in statements for i in s.iterfind("AccountInformation")]
    return FlexAccount(
        account=name,
        currency=_need(infos[0], "AccountInformation", "currency") if infos else "",
        # A day can be repeated in the next day's statement, so keep one value for each.
        nav=sorted(dict(row for s in statements for row in _nav(s)).items()),
        flows=sorted(_flows(statements), key=lambda f: f.day),
        trades=sorted((t for s in statements for t in _trades(s)), key=lambda t: t.when),
        realized=_realized(statements),
        covers=sorted(
            (_when(s.get("fromDate", "")).date(), _when(s.get("toDate", "")).date())
            for s in statements
            if s.get("fromDate") and s.get("toDate")
        ),
    )


def _nav(statement: Element) -> Iterator[tuple[date, Decimal]]:
    section = "EquitySummaryInBase"
    for row in statement.iterfind(f"{section}/EquitySummaryByReportDateInBase"):
        yield _when(_need(row, section, "reportDate")).date(), _decimal(row, section, "total")


def _realized(statements: list[Element]) -> list[tuple[date, Decimal]]:
    """Nothing when a row covers more than a day, as reports would overlap and count twice."""
    section = "ChangeInNAV"
    found = {}
    for statement, row in ((s, r) for s in statements for r in s.iterfind(section)):
        day = _when(_need(row, section, "toDate")).date()
        start = row.get("fromDate") or statement.get("fromDate")
        if _when(start or _need(row, section, "fromDate")).date() != day:
            return []
        found[day] = _decimal(row, section, "realized")
    return sorted(found.items())


def _flows(statements: list[Element]) -> Iterator[Flow]:
    section = "CashTransactions"
    rows = [r for s in statements for r in s.iterfind(f"{section}/CashTransaction")]
    detailed = [r for r in rows if r.get("levelOfDetail", "").upper() != "SUMMARY"]
    if rows and not detailed:
        raise FlexError(
            f"The {_SECTIONS[section]} section lists only totals, "
            f"so choose Detail for {_SECTIONS[section]} in the Flex query."
        )
    booked = set()
    for row in detailed:
        if not _need(row, section, "type").startswith("Deposit"):  # "Deposits/Withdrawals"
            continue
        booked.add(row.get("transactionID"))
        amount = _decimal(row, section, "amount") * _decimal(row, section, "fxRateToBase")
        yield Flow(_booked(row, section), amount, "deposit" if amount > 0 else "withdrawal")

    section = "Transfers"
    for row in (r for s in statements for r in s.iterfind(f"{section}/Transfer")):
        day = _booked(row, section)
        cash, position = _moved(row, section)
        if row.get("transactionID") and row.get("transactionID") in booked:
            cash = Decimal(0)  # the same movement, already listed as a deposit or withdrawal
        out = row.get("direction", "").upper() == "OUT"
        if out:  # IBKR doesn't say whether these have a minus sign
            cash, position = -abs(cash), -abs(position)
        if cash:
            yield Flow(day, cash, "transfer")
        if position:
            yield Flow(day, position, "position out" if out else "transfer")


def _moved(row: Element, section: str) -> tuple[Decimal, Decimal]:
    """The cash and the position in one transfer, in the base currency.

    An amount that isn't there is an error, because skipping it would read as nothing moved.
    """

    def amount(field: str) -> Decimal | None:
        return _decimal(row, section, field) if row.get(field, "").strip() else None

    cash, position, units = map(amount, ("cashTransfer", "positionAmountInBase", "quantity"))
    asset = row.get("assetCategory", "").upper()
    in_cash = asset == "CASH" or not (asset or units)
    if in_cash and cash is None and position is None:
        _need(row, section, "cashTransfer")
    if position is None and (not in_cash or (units and not cash)):
        _need(row, section, "positionAmountInBase")
    if cash:
        cash *= _decimal(row, section, "fxRateToBase")
    if in_cash:
        # Both fields would describe the same money.
        return cash or position or Decimal(0), Decimal(0)
    return cash or Decimal(0), position or Decimal(0)


def _trades(statement: Element) -> Iterator[FlexTrade]:
    for section, tag, price_field, order_field, code_field in (
        ("Trades", "Trade", "tradePrice", "ibOrderID", "notes"),
        ("TradeConfirms", "TradeConfirm", "price", "orderID", "code"),
    ):
        listed = statement.find(section)
        if listed is None or not len(listed):
            continue
        # Orders and closed lots repeat the same trades.
        rows = [
            r for r in listed.iter(tag) if r.get("levelOfDetail", "EXECUTION").upper() == "EXECUTION"
        ]
        if not rows:
            raise FlexError(
                f"The {_SECTIONS[section]} section lists no single trades, "
                "so tick Executions for it in the Flex query."
            )
        for row in rows:
            symbol = _need(row, section, "symbol")
            con_id = row.get("conid", "").strip()
            quantity = _decimal(row, section, "quantity")
            if row.get("buySell") == "SELL":
                quantity = -abs(quantity)
            when = row.get("dateTime") or ";".join(
                filter(None, (row.get("tradeDate"), row.get("tradeTime")))
            )
            yield FlexTrade(
                when=_when(when or _need(row, section, "dateTime")),
                symbol=symbol,
                underlying=row.get("underlyingSymbol") or symbol,
                asset=_need(row, section, "assetCategory"),
                quantity=quantity,
                price=_decimal(row, section, price_field),
                order_id=_order_id(row.get(order_field, "")),
                code=row.get(code_field, ""),
                con_id=int(con_id) if con_id.isdecimal() else 0,
            )


def _order_id(text: str) -> str:
    """Trades nobody ordered, such as expiries, can have a placeholder that would link them all."""
    return "" if text.strip() in ("0", "-", "--") else text.strip()


def _need(row: Element, section: str, field: str) -> str:
    value = row.get(field, "").strip()
    if not value:
        raise FlexError(
            f"The {_SECTIONS[section]} section has no {_FIELDS.get(field, field)} field, "
            "so tick it in the Flex query."
        )
    return value


def _decimal(row: Element, section: str, field: str) -> Decimal:
    value = None
    try:
        value = Decimal(_need(row, section, field).replace(",", ""))
    except InvalidOperation:
        pass
    if value is None or not value.is_finite():
        raise FlexError(
            f"The {_SECTIONS[section]} section has a {_FIELDS.get(field, field)} "
            "that isn't a number."
        )
    return value


def _booked(row: Element, section: str) -> date:
    """The day IBKR counts it in the account's value."""
    for field in ("reportDate", "dateTime", "date"):
        if row.get(field):
            return _when(row.get(field, "")).date()
    return _when(_need(row, section, "reportDate")).date()


_WHEN = re.compile(
    r"(\d{4})-?(\d\d)-?(\d\d)(?:[;, T]*(\d\d):?(\d\d)(?::?(\d\d))?(?: E[SD]T)?)?"
)


def _when(text: str) -> datetime:
    match = _WHEN.fullmatch(text.strip())
    found = None
    if match:
        try:
            found = datetime(*(int(part or 0) for part in match.groups()), tzinfo=NEW_YORK)
        except ValueError:
            pass
    if found is None:
        raise FlexError(
            "The report's dates are in a format the app can't read, so set the Flex query's "
            "date format to yyyyMMdd and its time format to HHmmss."
        )
    return found


# using


def nav_jumps(
    a: FlexAccount, threshold: Decimal = Decimal("0.15")
) -> list[tuple[date, Decimal, Decimal]]:
    """Days the account's value moved by the threshold or more: day, change, flows that day."""
    jumps = []
    for (before, was), (day, now) in zip(a.nav, a.nav[1:], strict=False):
        change = now - was
        if change and abs(change) >= abs(was) * threshold:
            # A weekend deposit first shows in Monday's value.
            flows = sum((f.amount_base for f in a.flows if before < f.day <= day), Decimal(0))
            jumps.append((day, change, flows))
    return jumps


# Assigned, expired or exercised in some way, so nobody chose to trade then.
# https://www.ibkrguides.com/reportingreference/reportguide/codes_default.htm
_ENDED = {"A", "AEx", "Ep", "Ex", "GEA", "MEx"}


def spread_groups(trades: list[FlexTrade]) -> list[list[FlexTrade]]:
    """Trades in different contracts that look like one decision, oldest first.

    IBKR doesn't document how a spread's legs are linked. The same order comes first; whatever
    that leaves is matched by underlying and minute.
    """
    # Options that expire together share a minute without being a spread.
    trades = [t for t in trades if not _ENDED & {code.strip() for code in t.code.split(";")}]
    by_order: dict[str, list[FlexTrade]] = defaultdict(list)
    for t in trades:
        if order_id := _order_id(t.order_id):
            by_order[order_id].append(t)
    groups = [g for g in by_order.values() if _several_contracts(g)]
    used = {t.order_id for g in groups for t in g}

    by_minute: dict[tuple[str, datetime], list[FlexTrade]] = defaultdict(list)
    for t in trades:
        if t.has_time and not (t.order_id and t.order_id in used):
            by_minute[t.underlying, t.when.replace(second=0, microsecond=0)].append(t)
    groups += [g for g in by_minute.values() if _several_contracts(g)]
    return sorted(groups, key=lambda g: g[0].when)


def _several_contracts(trades: list[FlexTrade]) -> bool:
    return len({t.symbol for t in trades}) > 1
