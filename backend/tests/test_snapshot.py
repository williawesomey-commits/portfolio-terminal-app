"""The JSON the browser gets."""

import json
import re
from dataclasses import replace
from datetime import UTC, date, datetime, time
from pathlib import Path

import pytest

import invented
from app.engine.book import apart, build
from app.market_days import NEW_YORK
from app.snapshot import Part, assemble, clock_text, dates_ahead, paused

MONDAY = date(2026, 12, 28)
JANUARY = date(2027, 1, 15)
MARCH = invented.MARCH
# The browser's tests read this one too, so both sides agree on one snapshot.
SHARED = Path(__file__).parents[2] / "frontend" / "tests" / "fixtures" / "snapshot.json"


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK)


def snapshot(moment="2026-12-28T14:05", today=MONDAY, link="live", line=(), **more):
    book = build(invented.ACCOUNTS, today)
    dates = dates_ahead(invented.ACCOUNTS, today)
    return assemble(book, list(line), dates, at(moment), today, link, **more)


def test_the_clock_is_what_the_screen_can_read():
    for link, end in (("live", ""), ("paused", ", paused")):
        assert clock_text(at("2026-12-28T14:05"), link) == f"2:05 pm{end}"


@pytest.mark.parametrize(
    "moment, text",
    [
        (at("2026-12-28T09:30"), "9:30 am"),
        (at("2026-12-28T12:00"), "12:00 pm"),
        (at("2026-12-28T00:07"), "12:07 am"),
        (datetime.fromisoformat("2026-12-28T19:05+00:00"), "2:05 pm"),
    ],
)
def test_the_clock_is_new_yorks_on_twelve_hours(moment, text):
    assert clock_text(moment, "live") == text
    assert re.search(r"(\d+):(\d+) (am|pm)(.*)", text)  # as figures.ts reads it


def test_everything_the_browser_gets():
    book = build(invented.ACCOUNTS, MONDAY)
    assert snapshot() == {
        "version": 1,
        "name": "IBKR",
        "link": "live",
        "problem": None,
        "today": "2026-12-28",
        "pricedOn": "2026-12-28",
        "clock": "2:05 pm",
        "account": book.account,
        "positions": book.positions,
        "history": [],
        "paidFrom": None,
        "dates": dates_ahead(invented.ACCOUNTS, MONDAY),
        "accounts": [],
        "lists": {},
        "quotes": {},
        "listed": [],
    }
    assert json.loads(json.dumps(snapshot())) == snapshot()


def test_the_browsers_tests_have_the_same_snapshot():
    """After a change that is meant, write the file again from what this one makes."""
    days = [
        (date(2026, 2, 27), 15_000, 15_000),
        (date(2026, 11, 27), 19_500, 18_000),
        (date(2026, 12, 24), 20_500, 18_000),
        (MONDAY, 20_827, 18_000),
    ]
    line = [
        {"time": int(datetime.combine(day, time(), UTC).timestamp()), "value": value, "paid": paid}
        for day, value, paid in days
    ]
    # The TFSA's own days, and what is left of the whole for the margin account.
    tfsa = [9_000, 9_500, 9_650, 9_707]
    lines = [
        [p | {"value": p["value"] - own, "paid": p["paid"] - 9_000} for p, own in zip(line, tfsa)],
        [p | {"value": own, "paid": 9_000} for p, own in zip(line, tfsa)],
    ]
    parts = [
        Part(a.kind, book, own, days[0][0], (made, date(2026, 12, 24)))
        for (a, book), own, made in zip(apart(invented.ACCOUNTS, MONDAY), lines, (20.0, 5.0))
    ]
    whole = snapshot(
        line=line, paid_from=days[0][0], realised=(25.0, date(2026, 12, 24)), parts=parts
    )
    assert json.loads(SHARED.read_text()) == whole


def test_an_account_by_itself_has_only_its_own_dates():
    parts = [Part(a.kind, book) for a, book in apart(invented.ACCOUNTS, MONDAY)]
    whole = snapshot(parts=parts)
    margin, tfsa = whole["accounts"]
    assert set(margin) == {"name", "account", "positions", "history", "paidFrom", "dates"}
    assert [d["idea"] for d in margin["dates"]] == ["qqq-margin-270319c500"]
    assert (margin["name"], tfsa["name"], tfsa["dates"]) == ("Margin", "TFSA", [])
    assert "U1234567" not in json.dumps(whole) and "U7654321" not in json.dumps(whole)


def test_what_the_daily_report_adds():
    book = build(invented.ACCOUNTS, MONDAY)
    before = json.dumps(book.account)
    line = [{"time": 1_766_966_400, "value": 1.0, "paid": 1.0}]
    s = assemble(
        book, line, [], at("2026-12-28T14:05"), MONDAY, "live",
        paid_from=date(2025, 12, 29), realised=(25.0, date(2026, 12, 23)),
    )  # fmt: skip
    assert (s["history"], s["paidFrom"]) == (line, "2025-12-29")
    assert (s["account"]["realised"], s["account"]["realisedTo"]) == (25.0, "2026-12-23")
    assert json.dumps(book.account) == before  # the book handed in is left alone


def test_on_a_sunday_the_prices_are_from_the_last_session():
    sunday = snapshot("2026-12-24T13:00", date(2026, 12, 27))
    assert (sunday["today"], sunday["pricedOn"]) == ("2026-12-27", "2026-12-24")
    assert sunday["clock"] == "1:00 pm"


def test_paused_keeps_the_numbers_and_the_time():
    before = snapshot()
    after = paused(before, "TWS is closed.")
    changed = {"link": "paused", "clock": "2:05 pm, paused", "problem": "TWS is closed."}
    assert after == before | changed
    assert before == snapshot()  # the one handed in is left alone
    assert paused(after, "TWS is closed.") == after


def test_paused_says_that_the_prices_have_stopped_too():
    prices = {"problem": None, "clock": "1:50 pm", "delayed": True, "running": True}
    before = snapshot() | {"prices": prices}
    after = paused(before, "No answer for U1234567.")
    assert after["prices"] == prices | {"problem": "No answer for U***4567."}
    assert before["prices"]["problem"] is None
    # What stopped them first says more.
    own = snapshot() | {"prices": prices | {"problem": "Another login."}}
    assert paused(own, "TWS is closed.")["prices"]["problem"] == "Another login."
    assert "prices" not in paused(snapshot(), "TWS is closed.")


def test_a_problem_never_names_an_account():
    assert paused(snapshot(), "No answer for U1234567.")["problem"] == "No answer for U***4567."
    assert snapshot(problem="No answer for U1234567.")["problem"] == "No answer for U***4567."


def test_expiries_are_listed_by_position():
    assert dates_ahead(invented.ACCOUNTS, MONDAY) == [
        {"date": "2027-03-19", "what": "500 call expires", "idea": "qqq-margin-270319c500"}
    ]


def whats(accounts, today=MONDAY):
    return [(d["date"], d["what"]) for d in dates_ahead(accounts, today)]


def test_a_spread_is_one_date():
    spread = invented.puts((600, -1, 5, "10:00"), (590, 1, 3, "10:00"))
    assert whats(spread) == [("2027-03-19", "Bull put spread expires")]
    [position] = build(spread, MONDAY).positions
    assert dates_ahead(spread, MONDAY)[0]["idea"] == position["id"]


def test_legs_without_a_strategy_are_counted():
    legs = ((600, -1, 5, "10:00"), (590, 2, 3, "10:00"), (580, -1, 2, "10:00"))
    assert whats(invented.puts(*legs)) == [("2027-03-19", "3 legs expire")]


def test_a_trade_with_two_expiries_has_two_dates():
    near = invented.option(1, "SPY", "C", 600, -1, expiry=JANUARY)
    far = invented.option(2, "SPY", "C", 600, 1, expiry=MARCH)
    opened = [invented.Opening(h.con_id, invented.at("10:00"), h.quantity) for h in (near, far)]
    both = invented.holding_only([near, far], openings=opened)
    assert whats(both) == [("2027-01-15", "600 call expires"), ("2027-03-19", "600 call expires")]
    assert len({d["idea"] for d in dates_ahead(both, MONDAY)}) == 1


def test_a_strategy_is_not_over_while_some_of_it_is_left():
    """Shares with three calls sold on them, two of which expire first."""
    held = [
        invented.shares(1, "SPY", 300, 600),
        invented.option(2, "SPY", "C", 620, -1, expiry=JANUARY),
        invented.option(3, "SPY", "C", 630, -1, expiry=JANUARY),
        invented.option(4, "SPY", "C", 640, -1, expiry=MARCH),
    ]
    assert whats(invented.holding_only(held)) == [
        ("2027-01-15", "2 legs expire"),
        ("2027-03-19", "640 call expires"),
    ]


def test_a_future_only_expires():
    future = invented.holding(1, "MCL.F", 1, 60, "FUT", multiplier=100, expiry=JANUARY)
    assert whats(invented.holding_only([future])) == [("2027-01-15", "Expires")]


@pytest.mark.parametrize("days, listed", [(-1, False), (0, True), (92, True), (93, False)])
def test_only_the_next_92_days_count(days, listed):
    today = date.fromordinal(MARCH.toordinal() - days)
    assert bool(dates_ahead(invented.ACCOUNTS, today)) is listed


def test_the_soonest_comes_first():
    held = [
        invented.option(1, "SPY", "P", 500, 1, expiry=MARCH),
        invented.option(2, "QQQ", "P", 400, 1, expiry=JANUARY),
    ]
    assert [day for day, _ in whats(invented.holding_only(held))] == ["2027-01-15", "2027-03-19"]


def test_a_holding_without_a_date_has_none():
    stocks = tuple(
        replace(a, holdings=tuple(h for h in a.holdings if not h.is_option))
        for a in invented.ACCOUNTS
    )
    assert dates_ahead(stocks, MONDAY) == []
