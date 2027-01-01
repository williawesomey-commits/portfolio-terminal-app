"""The value of every account, day by day, and the profit realized this year."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.broker.flex import FlexAccount, Flow
from app.engine.history import history, realised


def day(text):
    return date.fromisoformat(text)


def account(name, nav=(), flows=(), realized=()):
    return FlexAccount(
        account=name,
        currency="CAD",
        nav=[(day(d), Decimal(str(v))) for d, v in nav],
        flows=[Flow(day(d), Decimal(str(v)), kind) for d, v, kind in flows],
        trades=[],
        realized=[(day(d), Decimal(str(v))) for d, v in realized],
    )


def point(text, value, paid):
    midnight = datetime.fromisoformat(text).replace(tzinfo=UTC)
    return {"time": int(midnight.timestamp()), "value": value, "paid": paid}


def test_two_accounts_make_one_line():
    a = account("U1", nav=[("2026-12-21", 100), ("2026-12-22", 110), ("2026-12-23", 60)], flows=[("2026-12-23", -50, "transfer")])
    b = account("U2", nav=[("2026-12-22", 10), ("2026-12-23", 61)], flows=[("2026-12-22", 10, "deposit"), ("2026-12-23", 50, "transfer")])
    assert history([a, b], live=(date(2026, 12, 24), 125.0)) == [
        point("2026-12-21", 100, 100), point("2026-12-22", 120, 110), point("2026-12-23", 121, 110), point("2026-12-24", 125, 110)]


def test_an_account_without_a_figure_for_a_day_keeps_its_last_one():
    a = account("U1", nav=[("2026-12-21", 100), ("2026-12-22", 110), ("2026-12-23", 120)])
    b = account("U2", nav=[("2026-12-21", 10), ("2026-12-23", 30)])
    values = [p["value"] for p in history([a, b], None)]
    assert values == [110, 120, 150]


def test_the_live_value_replaces_the_reports_own():
    a = account("U1", nav=[("2026-12-21", 100), ("2026-12-22", 110)])
    assert history([a], (day("2026-12-22"), 115.5)) == [
        point("2026-12-21", 100, 100),
        point("2026-12-22", 115.5, 100),
    ]
    assert history([a], (day("2026-12-21"), 101.0)) == [point("2026-12-21", 101, 100)]


def test_nothing_comes_after_the_live_value():
    """The report has a row for Christmas, a Friday. On Saturday the last session is Thursday's."""
    nav = [("2026-12-23", 100), ("2026-12-24", 110), ("2026-12-25", 160)]
    a = account("U1", nav=nav, flows=[("2026-12-25", 50, "deposit")])
    # The live value already has the deposit in it, so what was paid in must too.
    assert history([a], (day("2026-12-24"), 160.0)) == [
        point("2026-12-23", 100, 100),
        point("2026-12-24", 160, 150),
    ]
    assert history([a], (day("2026-12-22"), 160.0)) == []


def test_money_paid_in_at_the_weekend_counts_from_monday():
    nav = [("2026-12-18", 100), ("2026-12-21", 150)]
    a = account("U1", nav=nav, flows=[("2026-12-18", 5, "deposit"), ("2026-12-19", 50, "deposit")])
    # Friday's own deposit is already in Friday's value.
    assert [p["paid"] for p in history([a], None)] == [100, 150]


def test_money_paid_in_after_the_last_row_counts_at_the_live_value():
    a = account("U1", nav=[("2026-12-24", 100)], flows=[("2026-12-26", 50, "deposit")])
    assert history([a], (day("2026-12-28"), 151.0))[-1] == point("2026-12-28", 151, 150)


@pytest.mark.parametrize("live", [None, (date(2026, 12, 24), 125.0)])
@pytest.mark.parametrize("accounts", [[], [account("U1")]])
def test_an_empty_report_has_no_line(accounts, live):
    assert history(accounts, live) == []


def test_it_can_be_sent_to_the_browser():
    a = account("U1", nav=[("2026-12-21", "100.25")])
    line = history([a], (day("2026-12-22"), 101.5))
    assert json.loads(json.dumps(line)) == line
    assert line[0]["value"] == 100.25


def test_realised_this_year_leaves_last_year_out():
    a = account("U1", realized=[("2025-12-31", 500), ("2026-01-02", 40), ("2026-12-23", -15)])
    assert realised([a], 2026) == (25.0, date(2026, 12, 23))


def test_realised_stops_at_the_day_both_accounts_reach():
    a = account("U1", realized=[("2026-12-22", 40), ("2026-12-23", 7)])
    b = account("U2", realized=[("2026-12-21", 1), ("2026-12-22", 2)])
    assert realised([a, b], 2026) == (43.0, date(2026, 12, 22))


def test_nothing_realised_is_a_real_zero():
    assert realised([account("U1", realized=[("2026-12-22", 0)])], 2026) == (0.0, day("2026-12-22"))


def test_realised_is_missing_when_part_of_it_is():
    a = account("U1", nav=[("2026-12-22", 100)], realized=[("2026-12-22", 40)])
    b = account("U2", nav=[("2026-12-22", 100)])
    assert realised([], 2026) is None
    assert realised([a, b], 2026) is None
    assert realised([a], 2027) is None  # the first days of January, before a report covers them
