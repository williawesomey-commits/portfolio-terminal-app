"""Keeping yields up to date. No test asks the Treasury."""

import logging
from datetime import UTC, date, datetime

import pytest

from app.market_days import NEW_YORK
from app.markets.shared import Markets
from app.markets.yield_keeper import YieldKeeper, due, years_to_ask
from app.markets.yields import YIELDS, YieldError
from app.store import Store


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK).astimezone(UTC)


class Treasury:
    """One yield on January 4 and one on December 23 of each year, and what it was asked."""

    def __init__(self):
        self.asked, self.empty, self.broken = [], set(), set()
        self.late = None  # one more day, once it is out

    def __call__(self, year, today):
        self.asked.append(year)
        if year in self.broken:
            raise YieldError("The Treasury's site isn't answering.")
        days = [] if year in self.empty else [date(year, 1, 4), date(year, 12, 23)]
        if self.late and self.late.year == year:
            days.append(self.late)
        return {symbol: [(day, 4.0) for day in days if day <= today] for symbol in YIELDS}


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "t.sqlite")
    yield store
    store.close()


class Rig:
    def __init__(self, store, now="2026-12-28T12:00"):
        self.now, self.treasury, self.store = at(now), Treasury(), store
        self.markets = Markets(lambda: self.now)
        self.keeper = YieldKeeper(self.markets, store, self.treasury, lambda: self.now)

    def step(self, now=None):
        self.now = at(now) if now else self.now
        self.treasury.asked = []
        self.keeper.step()
        return self.treasury.asked


@pytest.mark.parametrize(
    "kept, today, years",
    [
        (None, "2026-12-28", [2021, 2022, 2023, 2024, 2025, 2026]),
        ("2026-12-24", "2026-12-28", [2026]),
        ("2026-12-31", "2027-01-04", [2026, 2027]),
        ("2027-01-06", "2027-01-09", [2026, 2027]),
        ("2027-01-08", "2027-01-10", [2027]),
        ("2024-05-01", "2026-12-28", [2024, 2025, 2026]),
    ],
)
def test_which_years_are_asked_for(kept, today, years):
    kept = kept and date.fromisoformat(kept)
    assert years_to_ask(kept, date.fromisoformat(today)) == years


def test_once_a_day_after_six():
    monday = date(2026, 12, 28)
    assert due(None, at("2026-12-28T12:00"), monday)
    assert not due(at("2026-12-28T12:00"), at("2026-12-28T17:59"), monday)
    assert due(at("2026-12-28T12:00"), at("2026-12-28T18:00"), monday)
    assert not due(at("2026-12-28T18:00"), at("2026-12-29T17:59"), monday)


@pytest.mark.parametrize(
    "kept, fetched, now, is_due",
    [
        ("2026-12-24", "28T18:00", "28T18:59", False),
        ("2026-12-24", "28T18:00", "28T19:00", True),
        ("2026-12-24", "28T22:59", "28T23:59", True),
        ("2026-12-28", "28T18:00", "28T23:59", False),  # it is in
        # At midnight a day that hasn't come counts as a holiday of the bond market.
        ("2026-12-24", "28T23:00", "29T00:00", False),
        ("2026-12-24", "28T23:00", "29T17:59", False),
        ("2026-12-24", "28T23:00", "29T18:00", True),
        ("2026-12-23", "26T18:00", "26T20:00", False),  # a Saturday
        (None, "28T18:00", "28T19:00", True),
    ],
)
def test_every_hour_of_the_evening_until_the_days_yields_are_in(kept, fetched, now, is_due):
    kept = kept and date.fromisoformat(kept)
    assert due(at(f"2026-12-{fetched}"), at(f"2026-12-{now}"), kept) is is_due


def test_a_day_the_treasury_posts_late_is_asked_for_again(store, caplog):
    rig = Rig(store)
    rig.step()
    assert rig.step("2026-12-28T18:00") == [2026]
    assert rig.step("2026-12-28T18:59") == []
    rig.treasury.late = date(2026, 12, 28)
    assert rig.step("2026-12-28T19:00") == [2026]
    assert len(store.bars("US10Y", "Day")) == 13
    assert rig.step("2026-12-28T20:00") == []
    assert not caplog.records


def test_six_years_the_first_time_and_then_this_one(store):
    rig = Rig(store)
    assert rig.step() == [2021, 2022, 2023, 2024, 2025, 2026]
    assert len(store.bars("US10Y", "Day")) == 12
    assert rig.markets.quotes()["US10Y"] == {"last": 4.0, "before": 4.0, "stale": True}
    assert rig.step() == []
    assert rig.step("2026-12-28T18:00") == [2026]


def test_a_failure_keeps_what_is_stored_and_is_tried_again_an_hour_later(store, caplog):
    Rig(store).step()
    kept = store.bars("US10Y", "Day")
    rig = Rig(store)
    rig.treasury.broken = {2026}
    with caplog.at_level(logging.ERROR):
        assert rig.step() == [2026]
        assert rig.step("2026-12-28T12:59") == []
        assert rig.step("2026-12-28T13:00") == [2026]
    assert len(caplog.records) == 1  # the same reason is said once
    assert store.bars("US10Y", "Day") == kept
    assert rig.markets.bars("US10Y", "Day") == kept
    rig.treasury.broken = set()
    rig.step("2026-12-28T14:00")
    assert rig.step("2026-12-28T14:01") == []


def test_a_year_that_fails_leaves_no_gap(store):
    rig = Rig(store)
    rig.treasury.broken = {2025}
    rig.step()
    assert store.bars("US10Y", "Day") == []


def test_an_empty_new_year_is_a_fault_only_from_january_10(store):
    Rig(store).step()
    rig = Rig(store, "2027-01-05T12:00")
    rig.treasury.empty = {2027}
    assert rig.step() == [2026, 2027]
    assert rig.keeper._said is None
    rig.step("2027-01-10T18:30")
    assert rig.keeper._said is not None
    assert len(store.bars("US10Y", "Day")) == 12


def test_nothing_is_kept_after_stop(store):
    rig = Rig(store)
    fetch = rig.treasury

    def stopped_meanwhile(year, today):
        rig.keeper.stop()
        return fetch(year, today)

    rig.keeper._fetch = stopped_meanwhile
    rig.step()
    assert store.bars("US10Y", "Day") == []


def test_the_thread_ends_at_once(store):
    rig = Rig(store)
    rig.keeper.start()
    rig.keeper.stop()
    rig.keeper.join(2)
    assert not rig.keeper.is_alive()
