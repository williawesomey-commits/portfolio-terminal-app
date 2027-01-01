"""All accounts' value and the money paid in, day by day, from IBKR's daily report."""

from collections.abc import Sequence
from datetime import UTC, date, datetime, time
from decimal import Decimal

from app.broker.flex import FlexAccount


def history(accounts: Sequence[FlexAccount], live: tuple[date, float] | None) -> list[dict]:
    """A point for each day the report has, then the live value as the last one.

    Money paid in starts as the value on the first day, because what came before isn't known.
    """
    values = [dict(a.nav) for a in accounts]
    days = sorted({day for account in values for day in account})
    if not days or (live and live[0] < days[0]):
        return []
    first = days[0]
    start = sum((account.get(first, Decimal(0)) for account in values), Decimal(0))
    flows = [f for a in accounts for f in a.flows if f.day > first]
    if live:
        days = [day for day in days if day < live[0]]

    points = []
    latest = [Decimal(0)] * len(values)  # each account's, and nothing before its first
    for day in days:
        latest = [account.get(day, last) for account, last in zip(values, latest, strict=True)]
        paid = start + sum(f.amount_base for f in flows if f.day <= day)
        points.append(_point(day, sum(latest), paid))
    if live:
        # Whatever the report lists has happened by now, so it is in the live value already.
        points.append(_point(*live, start + sum(f.amount_base for f in flows)))
    return points


def _point(day: date, value: Decimal | float, paid: Decimal) -> dict:
    midnight = datetime.combine(day, time(), UTC)
    return {"time": int(midnight.timestamp()), "value": float(value), "paid": float(paid)}


def realised(accounts: Sequence[FlexAccount], year: int) -> tuple[float, date] | None:
    """The year's realized profit up to the last day that every account has, and that day.

    None when an account has nothing for the year, because part of a sum looks like the whole.
    """
    figures = [[(day, amount) for day, amount in a.realized if day.year == year] for a in accounts]
    if not figures or not all(figures):
        return None
    last = min(max(day for day, _ in account) for account in figures)
    total = sum(amount for account in figures for day, amount in account if day <= last)
    return float(total), last
