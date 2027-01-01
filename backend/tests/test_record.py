"""Fetching the daily report. Nothing here reaches IBKR or the Keychain."""

import logging
import threading
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import create_autospec

import pytest

from app import record
from app.broker.flex import FlexAccount, FlexClient, FlexError
from app.market_days import NEW_YORK
from app.record import FlexReports, RecordKeeper, due
from app.secrets import KeychainError
from app.store import Store

TOKEN = "111122223333444455556666"
REPORT = [
    FlexAccount("U1234567", "CAD", [(date(2026, 12, 28), Decimal(100))], [], []),
    FlexAccount("U7654321", "CAD", [(date(2026, 12, 28), Decimal(10))], [], []),
]


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK)


# when


def test_a_report_never_fetched_is_due_at_any_time():
    assert due(None, at("2026-12-27T03:00"))  # a Sunday


@pytest.mark.parametrize(
    "now, is_due",
    [
        ("2026-12-27T12:00", False),  # Sunday, after a fetch on Saturday
        ("2026-12-28T12:00", False),  # Monday: Friday's report came on Saturday
        ("2026-12-29T05:59", False),
        ("2026-12-29T06:00", True),
        ("2026-12-29T23:00", True),
        ("2027-01-02T06:00", True),  # Saturday
    ],
)
def test_a_new_report_is_due_at_six_from_tuesday_to_saturday(now, is_due):
    fetched = at("2026-12-26T06:01")
    assert due(fetched, at(now)) is is_due
    assert due(fetched.astimezone(UTC), at(now).astimezone(UTC)) is is_due


@pytest.mark.parametrize(
    "fetched, now, is_due",
    [
        ("2026-12-25T07:00", "2026-12-26T05:59", False),
        ("2026-12-25T07:00", "2026-12-27T12:00", True),  # off on Saturday, on at Sunday noon
        ("2026-12-25T07:00", "2026-12-28T12:00", True),  # or not until Monday
        ("2026-12-25T07:00", "2026-12-29T05:59", True),
        ("2026-12-27T12:00", "2026-12-28T12:00", False),  # caught up on Sunday
        ("2026-12-26T07:00", "2026-12-28T12:00", False),
        ("2026-12-26T07:00", "2026-12-29T05:59", False),
        ("2026-12-26T07:00", "2026-12-29T06:00", True),
        ("2026-12-22T07:00", "2026-12-24T03:00", True),  # off all Wednesday
        ("2026-10-31T05:59", "2026-11-01T12:00", True),  # the clocks went back that Sunday
        ("2026-10-31T06:00", "2026-11-01T12:00", False),
    ],
)
def test_a_missed_morning_is_made_up(fetched, now, is_due):
    assert due(at(fetched), at(now)) is is_due


def test_a_saturday_that_failed_is_tried_again_on_sunday(store, caplog):
    store.keep_report(REPORT, at("2026-12-25T07:00"))
    clock = Clock("2026-12-26T23:30")
    keeper = RecordKeeper(store, Flex(FlexError("Expired."), REPORT), now=clock)
    keeper.step()
    clock.forward(3_600)
    keeper.step()
    assert store.report_fetched() == at("2026-12-27T00:30")


def test_one_report_a_morning_is_enough():
    assert not due(at("2026-12-29T06:00"), at("2026-12-29T23:59"))
    assert due(at("2026-12-29T05:59"), at("2026-12-29T06:00"))
    assert due(at("2026-12-29T06:01"), at("2026-12-30T06:00"))


# the thread's turns


class Clock:
    def __init__(self, text="2026-12-29T06:00"):
        self.time = at(text).astimezone(UTC)

    def __call__(self):
        return self.time

    def forward(self, seconds):
        self.time += timedelta(seconds=seconds)


class Flex:
    """Stands in for saved_flex(). Each entry answers one try."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.tries = 0

    def __call__(self):
        answer = self.answers[min(self.tries, len(self.answers) - 1)]
        self.tries += 1
        if answer is None:
            return None
        reports = create_autospec(FlexReports, instance=True)
        reports.activity.side_effect = [answer]
        return reports


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "t.sqlite")
    yield store
    store.close()


def value(store):
    return [a.nav[-1][1] for a in store.report()]


def test_a_report_that_is_due_is_kept(store, clock):
    flex = Flex(REPORT)
    keeper = RecordKeeper(store, flex, now=clock)
    for _ in range(3):
        keeper.step()
        clock.forward(60)
    assert flex.tries == 1
    assert value(store) == [100, 10]
    assert store.report_fetched() == at("2026-12-29T06:00")


def test_each_morning_asks_again(store, clock):
    """FlexReports keeps what it got, so there must be a new one each time."""
    newer = [FlexAccount("U1234567", "CAD", [(date(2026, 12, 29), Decimal(120))], [], [])]
    keeper = RecordKeeper(store, Flex(REPORT, newer), now=clock)
    keeper.step()
    clock.forward(86_400)
    keeper.step()
    assert value(store) == [120, 10]


def test_a_failure_keeps_the_old_record_waits_an_hour_and_is_said_once(store, clock, caplog):
    store.keep_report(REPORT, at("2026-12-26T06:00"))
    expired = "The Flex token has expired."
    flex = Flex(FlexError(expired), FlexError(expired))
    keeper = RecordKeeper(store, flex, now=clock)
    keeper.step()
    clock.forward(3_599)
    keeper.step()
    assert flex.tries == 1
    clock.forward(1)
    keeper.step()
    assert flex.tries == 2
    assert value(store) == [100, 10]
    assert store.report_fetched() == at("2026-12-26T06:00")
    [said] = caplog.records
    assert expired in said.getMessage()


def test_a_failure_after_a_success_is_said_again(store, clock, caplog):
    flex = Flex(FlexError("Expired."), REPORT, FlexError("Expired."))
    keeper = RecordKeeper(store, flex, now=clock)
    for _ in range(3):
        keeper.step()
        clock.forward(86_400)
    assert len(caplog.records) == 2


def test_a_locked_keychain_is_a_failure_too(store, clock, caplog):
    flex = create_autospec(record.saved_flex, side_effect=KeychainError("The Keychain is locked."))
    keeper = RecordKeeper(store, flex, now=clock)
    keeper.step()
    clock.forward(60)
    keeper.step()
    assert flex.call_count == 1
    assert "The Keychain is locked." in caplog.text


@pytest.mark.parametrize(
    "error", [ValueError, FlexError], ids=["unexpected", "from the download"]
)
def test_no_failure_shows_the_token_or_an_account(store, clock, caplog, error):
    """The real FlexClient, with a download that fails and repeats the address back."""

    def get(url, params):
        raise error(f"{url}?t={params['t']} for U1234567")

    def load():
        if error is ValueError:  # one that nothing expects, from outside the client
            raise ValueError(f"t={TOKEN} for U1234567")
        return FlexReports(FlexClient(lambda: TOKEN, get=get, sleep=lambda _: None), "1", "2")

    with caplog.at_level(logging.DEBUG):
        RecordKeeper(store, load, now=clock).step()
    assert len(caplog.records) == 1
    assert caplog.records[0].exc_info is None
    assert TOKEN not in caplog.text and "U1234567" not in caplog.text and "http" not in caplog.text


def test_a_store_that_fails_is_a_failure_too(store, clock, caplog):
    store.close()
    flex = Flex(REPORT)
    keeper = RecordKeeper(store, flex, now=clock)
    keeper.step()
    keeper.step()
    assert (flex.tries, len(caplog.records)) == (0, 1)


def test_without_flex_it_does_nothing_and_says_nothing(store, clock, caplog):
    flex = Flex(None)
    keeper = RecordKeeper(store, flex, now=clock)
    for _ in range(59):
        keeper.step()
        clock.forward(60)
    assert flex.tries == 1  # reading the Keychain can make the Mac ask, so not every minute
    assert (store.report(), store.report_fetched(), caplog.records) == ([], None, [])


# the thread


def test_the_thread_fetches_and_stops(store):
    kept = threading.Event()
    keep = store.keep_report

    def keep_report(*given):
        keep(*given)
        kept.set()

    store.keep_report = keep_report
    keeper = RecordKeeper(store, Flex(REPORT))
    keeper.start()
    assert kept.wait(10)
    keeper.stop()
    keeper.join(5)
    assert not keeper.is_alive()
    assert keeper.daemon  # a fetch can wait for minutes, and must not hold up the program's end


def test_a_report_that_comes_after_stopping_is_left(store, clock, caplog):
    """The store may be closed by then."""

    def load():
        keeper.stop()
        return Flex(REPORT)()

    keeper = RecordKeeper(store, load, now=clock)
    keeper.step()
    assert (store.report_fetched(), caplog.records) == (None, [])
