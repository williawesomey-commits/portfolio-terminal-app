"""An invented book of two accounts, and variations on it. US$1 is C$1.40."""

from dataclasses import replace
from datetime import date, datetime

from app.engine.book import AccountFacts, Holding, Opening
from app.market_days import NEW_YORK

TODAY = date(2026, 12, 27)
MARCH = date(2027, 3, 19)
RATES = {"CAD": 1.0, "USD": 1.40}

MARGIN = AccountFacts(
    account="U1234567",
    kind="margin",
    net=11_120,
    cash=3_000,
    accrued=0,
    keep=8_896,
    spare=2_224,
    power=6_700,
    day=168,
    rates=RATES,
    holdings=(
        Holding(
            con_id=1, symbol="QLD", kind="STK", currency="USD", quantity=100, multiplier=1,
            price=50, value=5_000, cost=45, gain=500, day=100, live_value=5_000,
            long_name="PROSHARES ULTRA QQQ", stock_type="ETF",
        ),
        Holding(
            con_id=2, symbol="PTON", kind="STK", currency="USD", quantity=-50, multiplier=1,
            price=8, value=-400, cost=10, gain=100, day=-10, live_value=-400,
            long_name="PELOTON INTERACTIVE INC", stock_type="COMMON",
        ),
        Holding(
            con_id=3, symbol="QQQ", kind="OPT", currency="USD", quantity=1, multiplier=100,
            price=12, value=1_200, cost=10, gain=200, day=30, live_value=1_200,
            long_name="INVESCO QQQ TRUST SERIES 1", expiry=MARCH, strike=500, right="C",
        ),
    ),
)  # fmt: skip
TFSA = AccountFacts(
    account="U7654321",
    kind="TFSA",
    net=9_707,
    cash=1_700,
    accrued=7,
    keep=0,
    spare=1_700,
    power=1_700,
    day=20,
    rates=RATES,
    holdings=(
        Holding(
            con_id=4, symbol="XIU.TO", kind="STK", currency="CAD", quantity=200, multiplier=1,
            price=40, value=8_000, cost=38, gain=400, day=20, live_value=8_000,
            long_name="ISHARES S&P/TSX 60 INDEX ETF", stock_type="ETF",
        ),
    ),
)  # fmt: skip
ACCOUNTS = (MARGIN, TFSA)


def changed(account, **figures):
    """The book with some of one account's figures changed."""
    return tuple(replace(a, **figures) if a.account == account else a for a in ACCOUNTS)


def with_kind(account, kind):
    return changed(account, kind=kind)


def with_net(account, net):
    return changed(account, net=net)


def with_day(account, day):
    return changed(account, day=day)


def with_holding(con_id, **figures):
    """The book with one holding changed, and its account's own totals left as they were."""
    return tuple(
        replace(
            a,
            holdings=tuple(replace(h, **figures) if h.con_id == con_id else h for h in a.holdings),
        )
        for a in ACCOUNTS
    )


def with_greeks(delta, under):
    return with_holding(3, delta=delta, under=under)


def holding(con_id, symbol, quantity, price, kind="STK", currency="USD", **more):
    """A holding bought at today's price, so its gain and its day are nothing."""
    multiplier = more.pop("multiplier", 100 if kind == "OPT" else 1)
    value = quantity * multiplier * price
    figures = {"value": value, "cost": price, "gain": 0, "day": 0, "live_value": value} | more
    return Holding(con_id, symbol, kind, currency, quantity, multiplier, price, **figures)


def option(con_id, symbol, right, strike, quantity, price=5, expiry=MARCH, **more):
    return holding(
        con_id, symbol, quantity, price, "OPT", right=right, strike=strike, expiry=expiry, **more
    )


def holding_only(margin=(), tfsa=(), openings=()):
    """Both accounts with nothing but these holdings. Their totals agree with them."""
    return tuple(
        replace(
            account,
            holdings=tuple(held),
            openings=tuple(opened),
            cash=0,
            accrued=0,
            net=sum(h.value * RATES[h.currency] for h in held if h.kind != "FUT"),
            day=sum(h.day * RATES[h.currency] for h in held),
        )
        for account, held, opened in ((MARGIN, margin, openings), (TFSA, tfsa, ()))
    )


def shares(con_id, symbol, quantity, price, long_name="", stock_type="ETF", **more):
    names = {"long_name": long_name, "stock_type": stock_type}
    return holding(con_id, symbol, quantity, price, **names, **more)


def nvdl(shares, calls):
    """NVDL at US$80: (margin, TFSA) shares, and calls sold in the margin account."""
    name = {"long_name": "GRANITESHARES 2X LONG NVDA DAILY ETF"}
    held = [
        [holding(10, "NVDL", quantity, 80, stock_type="ETF", **name)] if quantity else []
        for quantity in shares
    ]
    if calls:
        held[0].append(option(11, "NVDL", "C", 90, -calls, 6, delta=0.40, under=80, **name))
    return holding_only(*held)


def at(clock):
    hour, minute = map(int, clock.split(":"))
    return datetime(2026, 12, 21, hour, minute, tzinfo=NEW_YORK)


def puts(*legs):
    """SPY puts of March 19: (strike, quantity, price, minute opened or None) for each."""
    held = [
        option(20 + k, "SPY", "P", strike, quantity, price)
        for k, (strike, quantity, price, _) in enumerate(legs)
    ]
    opened = [
        Opening(h.con_id, at(clock), h.quantity)
        for h, (*_, clock) in zip(held, legs, strict=True)
        if clock
    ]
    return holding_only(held, openings=opened)
