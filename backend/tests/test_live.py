"""The hub, and the reader's turns. No test connects to anything."""

import asyncio
import inspect
import json
import logging
import re
import sqlite3
import threading
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import create_autospec

import pytest

import invented
from app.broker.flex import FlexAccount, FlexTrade, Flow
from app.broker.ibkr import CLOSED, CUT_OFF, TOO_SLOW, Broker, BrokerRefused, BrokerUnavailable
from app.live import (
    CONNECTING,
    NOT_WHOLE,
    SLEPT,
    STUCK,
    STUCK_AFTER,
    WAITING,
    WENT_WRONG,
    AccountReader,
    Hub,
)
from app.market_days import NEW_YORK
from app.snapshot import VERSION
from app.store import Store

MONDAY = date(2026, 12, 28)
DOUBTFUL = invented.with_net("U1234567", 12_000)  # its parts add up to 11,120


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK)


class Clock:
    """The time, and `awake`, which is time.monotonic: it stands still while the Mac sleeps."""

    def __init__(self, text="2026-12-28T11:00"):
        self.slept = timedelta(0)
        self.set(text)

    def __call__(self):
        return self.time

    def awake(self):
        return self.time.timestamp() - self.slept.total_seconds()

    def set(self, text):
        self.time = at(text).astimezone(UTC)

    def forward(self, seconds):
        self.time += timedelta(seconds=seconds)

    def sleep(self, seconds):
        self.forward(seconds)
        self.slept += timedelta(seconds=seconds)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def hub():
    return Hub()


@pytest.fixture
def path(tmp_path):
    return tmp_path / "t.sqlite"


@pytest.fixture
def store(path):
    store = Store(path)
    yield store
    store.close()


def empty_store():
    """One that only notes what it is asked."""
    store = create_autospec(Store, instance=True)
    store.last_snapshot.return_value = None
    store.report_fetched.return_value = None
    store.names.return_value = {}
    return store


def give(broker, accounts):
    """What TWS says from now on."""
    by_number = {a.account: a for a in accounts}
    broker.facts.side_effect = lambda account: by_number[account]


@pytest.fixture
def broker():
    broker = create_autospec(Broker, instance=True)
    broker.accounts.return_value = [a.account for a in invented.ACCOUNTS]
    give(broker, invented.ACCOUNTS)
    return broker


@pytest.fixture
def made():
    """One entry for each Broker made."""
    return []


@pytest.fixture
def reader(hub, store, broker, clock, made):
    def make_broker():
        made.append(threading.current_thread())
        return broker

    return AccountReader(hub, store, make_broker, now=clock, monotonic=clock.awake)


def value(hub):
    return hub.latest()[1]["account"]["value"]


# the hub


class Seconds:
    now = 0.0

    def __call__(self):
        return self.now


def test_the_hub_counts_changes():
    hub = Hub()
    assert hub.latest() == (0, None)
    hub.put({"clock": "2:05 pm", "value": 1})
    hub.put({"clock": "2:05 pm", "value": 1})
    assert hub.latest() == (1, {"clock": "2:05 pm", "value": 1})
    hub.put({"clock": "2:05 pm", "value": 2})
    assert hub.latest() == (2, {"clock": "2:05 pm", "value": 2})


def test_a_new_time_alone_waits_twenty_seconds():
    seconds = Seconds()
    hub = Hub(seconds)
    hub.put({"clock": "2:05 pm", "value": 1})
    seconds.now = 19
    hub.put({"clock": "2:06 pm", "value": 1})
    assert hub.latest() == (1, {"clock": "2:05 pm", "value": 1})
    seconds.now = 20
    hub.put({"clock": "2:06 pm", "value": 1})
    assert hub.latest() == (2, {"clock": "2:06 pm", "value": 1})


def test_waiting_ends_at_once_when_there_is_something_newer():
    hub = Hub()
    hub.put({"clock": "2:05 pm"})
    assert hub.wait(0, 60) == (1, {"clock": "2:05 pm"})


def test_waiting_ends_when_something_comes():
    hub = Hub()
    threading.Timer(0.02, hub.put, [{"clock": "2:05 pm"}]).start()
    assert hub.wait(0, 60) == (1, {"clock": "2:05 pm"})


def test_waiting_gives_up_after_its_seconds():
    hub = Hub()
    assert hub.wait(0, 0.01) == (0, None)
    hub.put({"clock": "2:05 pm"})
    assert hub.wait(1, 0.01) == (1, {"clock": "2:05 pm"})


def test_the_hub_holds_a_problem_until_there_is_a_snapshot():
    hub = Hub()
    assert hub.problem() is None
    hub.say("TWS is closed.")
    assert (hub.problem(), hub.latest()) == ("TWS is closed.", (1, None))
    hub.say("TWS is closed.")
    assert hub.latest() == (1, None)
    hub.put({"clock": "2:05 pm"})
    assert (hub.problem(), hub.latest()) == (None, (2, {"clock": "2:05 pm"}))


def test_a_problem_goes_even_when_the_snapshot_is_the_same():
    hub = Hub()
    hub.put({"clock": "2:05 pm"})
    hub.say("TWS is closed.")
    hub.put({"clock": "2:05 pm"})
    assert hub.problem() is None


def test_waiting_ends_when_the_problem_changes():
    hub = Hub()
    threading.Timer(0.02, hub.say, ["TWS is closed."]).start()
    assert hub.wait(0, 60) == (1, None)
    threading.Timer(0.02, hub.say, [None]).start()
    assert hub.wait(1, 60) == (2, None)
    assert hub.problem() is None


def test_waiting_ends_when_the_hub_closes():
    hub = Hub()
    threading.Timer(0.02, hub.close).start()
    assert hub.wait(0, 60) == (0, None)
    assert hub.is_closed()
    assert hub.wait(0, 60) == (0, None)


def test_the_hub_masks_a_problem():
    hub = Hub()
    hub.say("No answer for U1234567.")
    assert hub.problem() == "No answer for U***4567."


# a reader that hangs or dies


def test_the_hub_says_when_the_reader_has_stopped_until_its_next_turn():
    seconds = Seconds()
    hub = Hub(seconds)
    seconds.now = 10_000  # there is no reader yet
    assert hub.problem() is None
    hub.turn()
    hub.put({"clock": "2:05 pm"})
    seconds.now += STUCK_AFTER - 1
    assert hub.problem() is None
    seconds.now += 1
    assert hub.problem() == STUCK
    number, _ = hub.latest()
    threading.Timer(0.02, hub.turn).start()
    assert hub.wait(number, 60) == (number + 1, {"clock": "2:05 pm"})  # so it is told at once
    assert hub.problem() is None
    hub.turn()
    assert hub.latest()[0] == number + 1


def test_the_hub_gives_its_earlier_problem_back():
    seconds = Seconds()
    hub = Hub(seconds)
    hub.turn()
    hub.say("TWS is closed.")
    seconds.now = STUCK_AFTER
    assert hub.problem() == STUCK
    hub.turn()
    assert hub.problem() == "TWS is closed."


def test_the_longest_honest_turn_is_shorter():
    """Every wait just short of its limit, for a second port and two accounts."""
    connect = inspect.signature(Broker.connect).parameters
    # TWS gets the time once to open the connection, and once to answer on it.
    connecting = len(connect["ports"].default) * (2 * connect["timeout"].default + 1)
    window = slow_name = fills = Broker.request_timeout
    reading = 1 + 2 * (window + slow_name) + 2 * fills  # the trades again, once a minute has gone
    assert connecting + reading == 155
    assert STUCK_AFTER >= 155 + 60  # for names that come, but slowly


def test_each_turn_is_marked_even_one_that_fails(store, broker, clock):
    hub = Hub(clock.awake)
    reader = AccountReader(hub, store, lambda: broker, now=clock, monotonic=clock.awake)
    broker.connect.side_effect = BrokerUnavailable(CLOSED)
    for _ in range(3):
        reader.step()
        clock.forward(STUCK_AFTER - 1)
        assert hub.problem() == CLOSED
    clock.forward(1)
    assert hub.problem() == STUCK


def test_a_sleep_is_not_taken_for_a_reader_that_stopped(store, broker, clock):
    hub = Hub(clock.awake)
    AccountReader(hub, store, lambda: broker, now=clock, monotonic=clock.awake).step()
    clock.sleep(28_800)
    assert hub.problem() is None


@pytest.mark.parametrize("where", ["_count", "_keep_hours"])
def test_an_error_in_counting_the_hours_does_not_end_the_thread(
    reader, hub, clock, monkeypatch, caplog, where
):
    reader.step()

    def fail(*_):
        raise ValueError("U1234567 has 11120")

    monkeypatch.setattr(reader, where, fail)
    for _ in range(3):
        clock.forward(15)
        reader.step()
    assert (hub.latest()[1]["link"], hub.latest()[1]["problem"]) == ("paused", WENT_WRONG)
    assert "ValueError at" in caplog.text and "test_live.py" in caplog.text
    assert "U1234567" not in caplog.text and "11120" not in caplog.text
    monkeypatch.undo()
    clock.forward(15)
    reader.step()
    assert hub.latest()[1]["link"] == "live"


# a turn


def test_a_turn_publishes_both_accounts(reader, broker, hub):
    reader.step()
    s = hub.latest()[1]
    assert (s["link"], s["problem"], s["clock"]) == ("live", None, "11:00 am")
    assert (s["today"], s["pricedOn"]) == ("2026-12-28", "2026-12-28")
    assert s["account"]["value"] == pytest.approx(20_827)
    assert [d["what"] for d in s["dates"]] == ["500 call expires"]
    broker.listen.assert_called_once_with(1)
    assert [c.args for c in broker.follow_profit.call_args_list] == [("U1234567",), ("U7654321",)]
    broker.pnl.assert_not_called()  # it would end the profit feed


def test_the_clock_is_from_after_the_reading(reader, broker, hub, clock):
    broker.listen.side_effect = lambda seconds: clock.forward(120)
    reader.step()
    assert hub.latest()[1]["clock"] == "11:02 am"


def test_after_hours_the_clock_stays_at_the_close(reader, hub, clock):
    clock.set("2026-12-28T21:30")
    reader.step()
    s = hub.latest()[1]
    assert (s["today"], s["pricedOn"], s["clock"]) == ("2026-12-28", "2026-12-28", "4:00 pm")


def test_a_missing_account_leaves_the_last_whole_picture(reader, broker, hub):
    reader.step()
    whole = hub.latest()
    broker.facts.side_effect = [invented.ACCOUNTS[0], None]
    reader.step()
    assert hub.latest() == whole


@pytest.mark.parametrize("missing", [0, 1])
def test_nothing_is_published_before_every_account_has_come(reader, broker, hub, missing):
    facts = list(invented.ACCOUNTS)
    facts[missing] = None
    broker.facts.side_effect = facts
    reader.step()
    assert hub.latest()[1] is None


def test_no_account_number_leaves(reader, hub):
    reader.step()
    assert not re.search(r"U\d{7}", json.dumps(hub.latest()[1]))


# an account that doesn't come


def without_the_tfsa(broker):
    broker.facts.side_effect = lambda account: (
        invented.MARGIN if account == invented.MARGIN.account else None
    )


def test_an_account_missing_for_30_seconds_pauses_until_it_is_back(
    reader, broker, hub, clock, made
):
    reader.step()
    whole = hub.latest()
    without_the_tfsa(broker)
    clock.forward(29)
    reader.step()
    assert hub.latest() == whole
    clock.forward(1)
    reader.step()
    number, s = hub.latest()
    assert (s["link"], s["problem"], s["clock"]) == ("paused", NOT_WHOLE, "11:00 am, paused")
    assert s["account"] == whole[1]["account"]
    clock.forward(5)
    reader.step()
    assert hub.latest()[0] == number  # said once
    give(broker, invented.ACCOUNTS)
    reader.step()
    assert (hub.latest()[1]["link"], hub.latest()[1]["problem"]) == ("live", None)
    assert len(made) == 1  # it stayed connected
    broker.disconnect.assert_not_called()


def test_the_30_seconds_start_again_at_each_whole_picture(reader, broker, hub, clock):
    reader.step()
    for _ in range(3):
        without_the_tfsa(broker)
        clock.forward(20)
        reader.step()
        give(broker, invented.ACCOUNTS)
        reader.step()
        assert hub.latest()[1]["link"] == "live"


def test_the_30_seconds_start_at_connecting(reader, broker, hub, clock):
    reader.step()
    broker.listen.side_effect = BrokerUnavailable(CUT_OFF)
    reader.step()
    broker.listen.side_effect = None
    without_the_tfsa(broker)
    clock.forward(100)
    reader.step()
    clock.forward(29)
    reader.step()
    assert hub.latest()[1]["problem"] == CUT_OFF
    clock.forward(1)
    reader.step()
    assert hub.latest()[1]["problem"] == NOT_WHOLE


def test_an_account_that_never_comes_is_only_a_problem_when_nothing_is_stored(
    reader, broker, hub, clock
):
    without_the_tfsa(broker)
    reader.step()
    assert hub.problem() == WAITING
    clock.forward(30)
    reader.step()
    assert (hub.latest()[1], hub.problem()) == (None, NOT_WHOLE)
    give(broker, invented.ACCOUNTS)
    reader.step()
    assert (hub.latest()[1]["link"], hub.problem()) == ("live", None)


@pytest.mark.parametrize("tfsa", [invented.TFSA, None])
def test_the_time_a_slow_call_takes_does_not_pause(reader, broker, hub, clock, tfsa):
    reader.step()

    def slow(account):
        clock.forward(20)
        return invented.MARGIN if account == invented.MARGIN.account else tfsa

    broker.facts.side_effect = slow
    reader.step()
    assert hub.latest()[1]["link"] == "live"


# after the Mac has slept


def test_what_was_read_before_a_sleep_is_not_shown_as_new(reader, broker, hub, store, clock, made):
    reader.step()
    turns(reader, clock, 2, 1)
    clock.sleep(7_200)
    give(broker, invented.with_net("U1234567", 11_130))
    reader.step()
    s = hub.latest()[1]
    assert (s["link"], s["problem"], s["clock"]) == ("paused", SLEPT, "11:00 am, paused")
    assert s["account"]["value"] == pytest.approx(20_827)
    broker.disconnect.assert_called_once()  # its copies are as old as the sleep

    clock.forward(14)
    reader.step()
    assert hub.latest()[1]["link"] == "paused" and len(made) == 1
    clock.forward(1)
    reader.step()
    s = hub.latest()[1]
    assert (s["link"], s["problem"], s["clock"]) == ("live", None, "1:00 pm")
    assert value(hub) == pytest.approx(20_837)
    turns(reader, clock, 5, 1)
    assert hub.latest()[1]["link"] == "live" and len(made) == 2
    assert store.paused_share(MONDAY) == pytest.approx(15 / 22)  # none of the two hours


@pytest.mark.parametrize("where", ["listen", "follow_profit", "facts"])
def test_a_sleep_in_the_middle_of_a_turn_is_noticed_in_it(reader, broker, hub, clock, where):
    reader.step()
    method = getattr(broker, where)
    before = method.side_effect

    def slept(*given):
        clock.sleep(61)
        return before and before(*given)

    method.side_effect = slept
    reader.step()
    assert hub.latest()[1]["problem"] == SLEPT


def test_a_sleep_while_an_account_is_missing_is_noticed_too(reader, broker, hub, clock):
    reader.step()
    without_the_tfsa(broker)
    clock.sleep(7_200)
    reader.step()
    assert hub.latest()[1]["problem"] == SLEPT


def test_a_sleep_while_paused_ends_in_one_connection(reader, broker, hub, clock, made):
    reader.step()
    broker.listen.side_effect = BrokerUnavailable(CUT_OFF)
    reader.step()
    broker.listen.side_effect = None
    clock.sleep(7_200)
    turns(reader, clock, 5, 1)
    assert hub.latest()[1]["link"] == "live" and len(made) == 2


def test_a_slow_answer_or_a_short_sleep_is_no_sleep(reader, broker, hub, clock, made):
    reader.step()
    clock.forward(7_200)
    clock.sleep(60)
    give(broker, invented.with_net("U1234567", 11_130))
    reader.step()
    assert (hub.latest()[1]["link"], hub.latest()[1]["clock"]) == ("live", "1:01 pm")
    clock.sleep(60)  # each turn's sleep is its own
    reader.step()
    assert hub.latest()[1]["link"] == "live" and len(made) == 1


# the day's profit, just after connecting


def without_the_day(broker):
    give(broker, invented.with_day("U1234567", None))


def cut_off_and_back(reader, broker, clock):
    """The turn that connects again hasn't been taken yet."""
    broker.listen.side_effect = BrokerUnavailable(CUT_OFF)
    reader.step()
    broker.listen.side_effect = None
    clock.forward(15)


def test_a_missing_day_waits_ten_seconds_after_connecting(reader, broker, hub, clock):
    reader.step()
    cut_off_and_back(reader, broker, clock)
    without_the_day(broker)
    reader.step()
    clock.forward(9)
    reader.step()
    assert hub.latest()[1]["link"] == "paused"
    assert hub.latest()[1]["account"]["day"] is not None
    clock.forward(1)
    reader.step()
    assert (hub.latest()[1]["link"], hub.latest()[1]["account"]["day"]) == ("live", None)


def test_the_day_ends_the_wait_when_it_comes(reader, broker, hub, clock):
    reader.step()
    cut_off_and_back(reader, broker, clock)
    without_the_day(broker)
    reader.step()
    clock.forward(3)
    give(broker, invented.ACCOUNTS)
    reader.step()
    assert (hub.latest()[1]["link"], hub.latest()[1]["account"]["day"]) == ("live", 188)


def test_with_nothing_earlier_a_missing_day_is_shown_at_once(reader, broker, hub):
    without_the_day(broker)
    reader.step()
    assert hub.latest()[1]["account"]["day"] is None


def test_a_day_that_goes_missing_later_is_shown_as_missing(reader, broker, hub, clock):
    reader.step()
    clock.forward(10)
    without_the_day(broker)
    reader.step()
    assert hub.latest()[1]["account"]["day"] is None


def test_waiting_for_the_day_does_not_delay_a_pause(reader, broker, hub, clock):
    reader.step()
    without_the_day(broker)
    clock.forward(5)
    reader.step()
    assert hub.latest()[1]["link"] == "live"  # the earlier one, while it waits
    broker.listen.side_effect = BrokerUnavailable(CUT_OFF)
    reader.step()
    assert (hub.latest()[1]["link"], hub.latest()[1]["problem"]) == ("paused", CUT_OFF)
    assert hub.latest()[1]["account"]["day"] == 188


# doubts


def test_a_short_doubt_is_never_published(reader, broker, hub, clock):
    reader.step()
    whole = hub.latest()
    give(broker, DOUBTFUL)
    for _ in range(3):
        reader.step()
        clock.forward(5)
    assert hub.latest() == whole
    give(broker, invented.with_net("U1234567", 11_130))
    reader.step()
    assert value(hub) == 11_130 + 9_707


def test_a_doubt_that_lasts_is_published(reader, broker, hub, clock):
    give(broker, DOUBTFUL)
    reader.step()
    clock.forward(29)
    reader.step()
    assert hub.latest()[1] is None
    clock.forward(1)
    reader.step()
    assert hub.latest()[1]["account"]["doubts"] == ["value"]


@pytest.mark.parametrize(
    ("now", "days", "doubts"),
    [
        ("2026-12-28T21:00", [-280, -280], []),
        ("2026-12-28T16:00", [-280, -280], []),
        ("2026-12-28T15:59", [140, 140], ["day"]),
        ("2026-12-29T09:30", [140, 140], ["day"]),
    ],
)
def test_a_trades_part_of_the_day_is_put_back_only_when_the_market_is_shut(
    reader, broker, hub, clock, now, days, doubts
):
    """QLD's 100 shares, bought today at US$51.98 with a fee of US$2, closed at US$49."""
    bought = {"traded_today": True, "quantity_today": 100, "paid_today": 5_200}
    margin, tfsa = invented.with_holding(1, **bought)
    give(broker, (replace(margin, day=168 - 420), tfsa))
    clock.set(now)
    reader.step()
    clock.forward(31)
    reader.step()
    _, s = hub.latest()
    views = (s, s["accounts"][0])
    assert [p["day"] for v in views for p in v["positions"] if p["symbol"] == "QLD"] == (
        pytest.approx(days)
    )
    assert [v["account"]["doubts"] for v in views] == [doubts, doubts]


def test_a_doubt_that_went_away_starts_again(reader, broker, hub, clock):
    give(broker, DOUBTFUL)
    reader.step()
    clock.forward(20)
    give(broker, invented.ACCOUNTS)
    reader.step()
    give(broker, DOUBTFUL)
    reader.step()
    clock.forward(20)
    reader.step()
    assert hub.latest()[1]["account"]["doubts"] == []


def test_a_doubt_from_before_a_pause_starts_again(reader, broker, hub, clock):
    give(broker, DOUBTFUL)
    reader.step()
    broker.listen.side_effect = BrokerUnavailable(CUT_OFF)
    reader.step()
    broker.listen.side_effect = None
    clock.forward(30)
    reader.step()
    assert hub.latest()[1] is None


def test_a_new_doubt_beside_an_old_one_is_published_at_once(reader, broker, hub, clock):
    give(broker, invented.with_day("U1234567", 1_000))
    reader.step()
    clock.forward(30)
    reader.step()
    assert hub.latest()[1]["account"]["doubts"] == ["day"]
    give(broker, invented.changed("U1234567", day=1_000, net=12_000))
    clock.forward(1)
    reader.step()
    assert hub.latest()[1]["account"]["doubts"] == ["value", "day"]


def test_doubts_that_take_turns_are_one_long_doubt(reader, broker, hub, clock):
    reader.step()
    whole = hub.latest()
    for turn in range(6):
        give(broker, invented.with_day("U1234567", 1_000) if turn % 2 else DOUBTFUL)
        reader.step()
        assert hub.latest() == whole
        clock.forward(5)
    give(broker, DOUBTFUL)
    reader.step()
    assert hub.latest()[1]["account"]["doubts"] == ["value"]


# IBKR's daily report


FETCHED = at("2026-12-28T06:00")


def reported(name, nav, flows=(), realized=(), trades=()):
    def rows(given):
        return [(date.fromisoformat(day), Decimal(amount)) for day, amount in given]

    moved = [Flow(day, amount, "deposit") for day, amount in rows(flows)]
    return FlexAccount(name, "CAD", rows(nav), moved, list(trades), rows(realized))


def report(**more):
    return [
        reported(
            "U1234567",
            [("2026-12-23", 11_000), ("2026-12-24", 11_050), ("2026-12-25", 11_050)],
            flows=[("2026-12-24", 40)],
            realized=[("2025-12-31", 900), ("2026-12-23", 300), ("2026-12-24", -20)],
            **more,
        ),
        reported(
            "U7654321",
            [("2026-12-23", 9_600), ("2026-12-24", 9_650), ("2026-12-25", 9_650)],
            realized=[("2026-12-23", 0), ("2026-12-24", 5)],
        ),
    ]


def line(hub):
    """Each day's value and money paid in."""
    return {
        datetime.fromtimestamp(p["time"], UTC).date().isoformat(): (p["value"], p["paid"])
        for p in hub.latest()[1]["history"]
    }


def test_the_daily_report_becomes_the_line_and_the_realized_profit(reader, store, hub):
    store.keep_report(report(), FETCHED)
    reader.step()
    assert line(hub) == {
        "2026-12-23": (20_600, 20_600),
        "2026-12-24": (20_700, 20_640),
        "2026-12-25": (20_700, 20_640),
        "2026-12-28": (pytest.approx(20_827), 20_640),
    }
    s = hub.latest()[1]
    assert s["paidFrom"] == "2026-12-23"
    assert (s["account"]["realised"], s["account"]["realisedTo"]) == (285, "2026-12-24")
    assert store.last_snapshot() == s  # it can be kept, so it can be sent


def test_each_account_has_its_own_line_and_realized_profit(reader, store, hub):
    store.keep_report(report(), FETCHED)
    reader.step()
    margin, tfsa = hub.latest()[1]["accounts"]
    assert (margin["name"], tfsa["name"]) == ("Margin", "TFSA")
    assert [(p["value"], p["paid"]) for p in margin["history"]] == [
        (11_000, 11_000), (11_050, 11_040), (11_050, 11_040), (11_120, 11_040),
    ]  # fmt: skip
    assert [(p["value"], p["paid"]) for p in tfsa["history"]] == [
        (9_600, 9_600), (9_650, 9_600), (9_650, 9_600), (9_707, 9_600),
    ]  # fmt: skip
    assert (margin["paidFrom"], tfsa["paidFrom"]) == ("2026-12-23", "2026-12-23")
    assert [a["account"]["realised"] for a in (margin, tfsa)] == [280, 5]


def test_without_a_report_an_account_still_has_its_holdings(reader, hub):
    reader.step()
    for a in hub.latest()[1]["accounts"]:
        assert (a["history"], a["paidFrom"], a["account"]["realised"]) == ([], None, None)
        assert a["positions"]


def test_without_a_report_there_is_no_line(reader, hub):
    reader.step()
    s = hub.latest()[1]
    assert (s["history"], s["paidFrom"]) == ([], None)
    assert (s["account"]["realised"], s["account"]["realisedTo"]) == (None, None)


@pytest.mark.parametrize(
    "now, last",
    [
        ("2026-12-27T12:00", "2026-12-24"),  # Sunday, after a holiday the report has a row for
        ("2026-12-28T08:00", "2026-12-28"),  # before the open
        ("2026-12-28T23:00", "2026-12-28"),
        ("2026-12-29T00:30", "2026-12-29"),
        ("2027-01-01T12:00", "2026-12-31"),  # a holiday
    ],
)
def test_the_live_value_belongs_to_a_trading_day(reader, store, hub, clock, now, last):
    clock.set(now)
    store.keep_report(report(), FETCHED)
    reader.step()
    assert list(line(hub))[-1] == last
    assert line(hub)[last] == (pytest.approx(20_827), 20_640)


def test_last_years_profit_is_not_this_years(reader, store, hub, clock):
    clock.set("2027-01-04T11:00")
    store.keep_report(report(), FETCHED)
    reader.step()
    assert hub.latest()[1]["account"]["realised"] is None


def test_a_new_report_is_picked_up_and_an_old_one_not_read_again(broker, hub, path, clock):
    class Counting(Store):
        reads = 0

        def report(self):
            self.reads += 1
            return super().report()

    store = Counting(path)
    reader = AccountReader(hub, store, lambda: broker, now=clock, monotonic=clock.awake)
    store.keep_report(report(), FETCHED)
    for _ in range(3):
        reader.step()
    assert store.reads == 1
    newer = report()
    newer[0].nav[0] = (date(2026, 12, 23), Decimal(11_500))
    store.keep_report(newer, FETCHED + timedelta(days=1))
    reader.step()
    assert store.reads == 2
    assert line(hub)["2026-12-23"] == (21_100, 21_100)
    store.close()


def test_a_report_without_one_of_the_accounts_is_not_shown(reader, store, hub, caplog):
    """The line would jump by the whole of the missing account at the live value."""
    store.keep_report(report()[:1], FETCHED)
    for _ in range(3):
        reader.step()
    s = hub.latest()[1]
    assert (s["link"], s["history"], s["paidFrom"]) == ("live", [], None)
    assert s["account"]["realised"] is None
    [said] = caplog.records
    assert "U***4321" in said.getMessage() and "U7654321" not in caplog.text


def test_an_account_gone_from_the_latest_report_is_missed_until_it_is_back(
    reader, broker, store, hub, clock, caplog
):
    """Its last value would stay the same, day after day, until the line jumped at its end."""
    store.keep_report(report(), FETCHED)
    reader.step()
    before = line(hub)
    store.keep_report(report()[:1], FETCHED + timedelta(days=1))
    reader.step()
    s = hub.latest()[1]
    assert (s["history"], s["paidFrom"]) == ([], None)
    assert (s["account"]["realised"], s["account"]["realisedTo"]) == (None, None)
    assert "U***4321" in caplog.text
    assert store.report()[1].nav == report()[1].nav
    store.keep_report(report(), FETCHED + timedelta(days=2))
    reader.step()
    assert line(hub) == before


def test_a_missing_account_is_said_once_for_each_report(reader, broker, store, clock, caplog):
    store.keep_report(report()[:1], FETCHED)
    reader.step()
    for _ in range(2):
        cut_off_and_back(reader, broker, clock)
        reader.step()
    assert len(caplog.records) == 1
    store.keep_report(report()[:1], FETCHED + timedelta(days=1))
    reader.step()
    assert len(caplog.records) == 2


def test_an_account_tws_does_not_have_is_left_out_of_the_line(reader, store, hub):
    store.keep_report([*report(), reported("U9999999", [("2026-12-23", 1_000)])], FETCHED)
    reader.step()
    assert line(hub)["2026-12-23"] == (20_600, 20_600)


def test_a_failing_store_keeps_the_line(reader, store, hub, clock):
    store.keep_report(report(), FETCHED)
    reader.step()
    before = line(hub)
    store.close()
    for _ in range(3):
        clock.forward(1)
        reader.step()
    assert hub.latest()[1]["link"] == "live"
    assert line(hub) == before


def test_spreads_opened_a_month_ago_are_one_row_each(reader, broker, store, hub):
    """TWS only sends seven days of trades, and four puts can be paired in more than one way."""
    legs = ((600, -1, 5, None), (590, 1, 3, None), (580, -1, 2, None), (570, 1, 1, None))
    give(broker, invented.puts(*legs))
    reader.step()
    assert len(hub.latest()[1]["positions"]) == 4

    def trade(con_id, size, clock):
        when = at(f"2026-11-23T{clock}")
        return FlexTrade(when, "SPY", "SPY", "OPT", Decimal(size), Decimal(1), "", "O", con_id)

    trades = [
        trade(20, -1, "10:00:01"),
        trade(21, 1, "10:00:59"),
        trade(22, -1, "10:05:00"),
        trade(23, 1, "10:05:00"),
    ]
    store.keep_report(report(trades=trades), FETCHED)
    reader.step()
    s = hub.latest()[1]
    assert sorted(p["name"] for p in s["positions"]) == [
        "SPY bull put spread 580/570",
        "SPY bull put spread 600/590",
    ]
    assert {d["idea"] for d in s["dates"]} == {p["id"] for p in s["positions"]}


# pausing, and coming back


def test_losing_the_login_pauses_and_comes_back(reader, broker, hub, clock):
    reader.step()
    broker.listen.side_effect = BrokerUnavailable(CUT_OFF)
    reader.step()
    s = hub.latest()[1]
    assert (s["link"], s["problem"], s["account"]["value"]) == (
        "paused",
        CUT_OFF,
        pytest.approx(20_827),
    )
    assert s["clock"] == "11:00 am, paused"
    broker.listen.side_effect = None
    clock.forward(15)
    reader.step()
    assert hub.latest()[1]["link"] != "paused" and hub.latest()[1]["problem"] is None


def test_it_waits_before_trying_again_with_a_new_broker(reader, broker, clock, made):
    reader.step()
    broker.facts.side_effect = BrokerRefused(TOO_SLOW)
    reader.step()
    broker.disconnect.assert_called_once()
    clock.forward(14)
    reader.step()
    assert len(made) == 1
    clock.forward(1)
    reader.step()
    assert len(made) == 2


def test_a_tws_that_is_closed_at_the_start_publishes_nothing(reader, broker, hub, clock, made):
    broker.connect.side_effect = BrokerUnavailable(CLOSED)
    for turn in range(1, 4):
        reader.step()
        assert (len(made), hub.latest()[1], hub.problem()) == (turn, None, CLOSED)
        clock.forward(15)
    broker.connect.side_effect = None
    reader.step()
    assert (hub.latest()[1]["link"], hub.problem()) == ("live", None)


def test_an_old_problem_ends_when_it_connects(reader, broker, hub, clock):
    broker.connect.side_effect = BrokerUnavailable(CLOSED)
    without_the_tfsa(broker)
    reader.step()
    assert hub.problem() == CLOSED
    broker.connect.side_effect = None
    clock.forward(15)
    reader.step()
    assert (hub.latest()[1], hub.problem()) == (None, WAITING)


def test_the_last_picture_is_there_at_the_start_and_says_paused(path, store, broker, clock):
    first = AccountReader(Hub(), store, lambda: broker, now=clock, monotonic=clock.awake)
    first.step()
    store.close()

    clock.forward(86_400)
    store, hub, shown = Store(path), Hub(), []
    broker.connect.side_effect = lambda: shown.append(hub.latest()[1])  # before TWS has answered
    second = AccountReader(hub, store, lambda: broker, now=clock, monotonic=clock.awake)
    second.step()
    [s] = shown
    assert (s["link"], s["problem"], s["clock"]) == ("paused", CONNECTING, "11:00 am, paused")
    assert (s["today"], s["account"]["value"]) == ("2026-12-28", pytest.approx(20_827))
    assert (hub.latest()[1]["link"], hub.latest()[1]["today"]) == ("live", "2026-12-29")
    store.close()


def test_a_stored_picture_says_why_tws_is_not_there(store, broker, clock):
    AccountReader(Hub(), store, lambda: broker, now=clock, monotonic=clock.awake).step()
    broker.connect.side_effect = BrokerUnavailable(CLOSED)
    hub = Hub()
    AccountReader(hub, store, lambda: broker, now=clock, monotonic=clock.awake).step()
    assert (hub.latest()[1]["link"], hub.latest()[1]["problem"]) == ("paused", CLOSED)


@pytest.mark.parametrize("version", [VERSION - 1, VERSION + 1, None])
def test_a_stored_picture_of_another_version_is_ignored(store, broker, hub, clock, version):
    AccountReader(Hub(), store, lambda: broker, now=clock, monotonic=clock.awake).step()
    store.keep_snapshot(store.last_snapshot() | {"version": version})
    broker.connect.side_effect = BrokerUnavailable(CLOSED)
    AccountReader(hub, store, lambda: broker, now=clock, monotonic=clock.awake).step()
    assert (hub.latest()[1], hub.problem()) == (None, CLOSED)


def test_a_stored_picture_that_cannot_be_read_is_left(store, broker, hub, clock):
    store.keep_snapshot({"version": VERSION})
    reader = AccountReader(hub, store, lambda: broker, now=clock, monotonic=clock.awake)
    reader.step()
    assert (hub.latest()[1], hub.problem()) == (None, WENT_WRONG)
    clock.forward(15)
    reader.step()
    assert hub.latest()[1]["link"] == "live"


def test_accounts_forgotten_in_mid_turn_are_not_an_empty_book(reader, broker, hub):
    names = broker.accounts.return_value
    reader.step()
    whole = hub.latest()
    broker.listen.side_effect = lambda seconds: names.clear()
    reader.step()
    assert hub.latest() == whole


def test_a_problem_never_names_an_account(reader, broker, hub):
    reader.step()
    broker.facts.side_effect = BrokerRefused("No answer for U7654321.")
    reader.step()
    assert hub.latest()[1]["problem"] == "No answer for U***4321."


@pytest.mark.parametrize("error", [ValueError, asyncio.CancelledError])
@pytest.mark.parametrize("where", ["connect", "accounts", "listen", "follow_profit", "facts"])
def test_an_unexpected_error_pauses_without_its_text(
    reader, broker, hub, store, clock, caplog, where, error
):
    reader.step()
    if where in ("connect", "accounts"):  # only called when connecting
        broker.listen.side_effect = BrokerUnavailable(CUT_OFF)
        reader.step()
        broker.listen.side_effect = None
        clock.forward(15)
    method = getattr(broker, where)
    before = method.side_effect
    method.side_effect = error("U1234567 has 11120")
    with caplog.at_level(logging.DEBUG):
        reader.step()
    s = hub.latest()[1]
    assert (s["link"], s["problem"]) == ("paused", WENT_WRONG)
    assert error.__name__ in caplog.text
    assert "U1234567" not in caplog.text and "11120" not in caplog.text
    method.side_effect = before
    clock.forward(15)
    reader.step()
    assert hub.latest()[1]["link"] == "live"


def test_a_broker_that_cannot_be_made_is_tried_again(hub, store, broker, clock):
    brokers = iter([OSError("no room"), broker])

    def make_broker():
        made = next(brokers)
        if made is broker:
            return broker
        raise made

    reader = AccountReader(hub, store, make_broker, now=clock, monotonic=clock.awake)
    reader.step()
    clock.forward(15)
    reader.step()
    assert hub.latest()[1]["link"] == "live"


@pytest.mark.parametrize("error", [OSError, asyncio.CancelledError])
def test_a_broker_that_will_not_close_changes_nothing(reader, broker, hub, error):
    reader.step()
    broker.listen.side_effect = BrokerUnavailable(CUT_OFF)
    broker.disconnect.side_effect = error
    reader.step()
    assert hub.latest()[1]["problem"] == CUT_OFF


# keeping


def test_the_store_is_written_once_a_minute(reader, broker, store, clock):
    reader.step()
    assert store.last_snapshot()["account"]["value"] == pytest.approx(20_827)
    give(broker, invented.with_net("U1234567", 11_130))
    clock.forward(59)
    reader.step()
    assert store.last_snapshot()["account"]["value"] == pytest.approx(20_827)
    clock.forward(1)
    reader.step()
    assert store.last_snapshot()["account"]["value"] == pytest.approx(20_837)


def test_a_store_that_fails_does_not_stop_the_board(hub, broker, clock, caplog):
    store = empty_store()
    store.keep_snapshot.side_effect = sqlite3.OperationalError("disk full")
    store.add_hours.side_effect = sqlite3.OperationalError("disk full")
    reader = AccountReader(hub, store, lambda: broker, now=clock, monotonic=clock.awake)
    for _ in range(3):
        reader.step()
        clock.forward(60)
    assert hub.latest()[1]["link"] == "live"
    assert len(caplog.records) == 1


FULL = sqlite3.OperationalError("disk full")


@pytest.fixture
def flaky():
    """A store whose writes can be made to fail."""
    return empty_store()


def test_a_failed_save_is_tried_again(flaky, hub, broker, clock):
    reader = AccountReader(hub, flaky, lambda: broker, now=clock, monotonic=clock.awake)
    flaky.keep_snapshot.side_effect = FULL
    reader.step()
    broker.listen.side_effect = BrokerUnavailable(CUT_OFF)  # so there is nothing newer to save
    flaky.keep_snapshot.side_effect = None
    clock.forward(59)
    reader.step()
    assert flaky.keep_snapshot.call_count == 1
    clock.forward(1)
    reader.step()
    assert flaky.keep_snapshot.call_count == 2
    clock.forward(60)
    reader.step()
    assert flaky.keep_snapshot.call_count == 2


def test_a_store_that_fails_again_after_working_is_said_again(flaky, hub, broker, clock, caplog):
    reader = AccountReader(hub, flaky, lambda: broker, now=clock, monotonic=clock.awake)
    for problem, said in ((FULL, 1), (FULL, 1), (None, 1), (FULL, 2)):
        flaky.keep_snapshot.side_effect = problem
        reader.step()
        clock.forward(60)
        assert len(caplog.records) == said


def test_what_still_works_does_not_make_a_failure_new(flaky, hub, broker, clock, caplog):
    """A small write can fit on a disk that has no room for the snapshot."""
    flaky.keep_snapshot.side_effect = FULL
    reader = AccountReader(hub, flaky, lambda: broker, now=clock, monotonic=clock.awake)
    for _ in range(3):
        reader.step()
        clock.forward(60)
    assert flaky.add_hours.call_count == 2
    assert len(caplog.records) == 1


# hours paused


def turns(reader, clock, count, seconds=60):
    for _ in range(count):
        clock.forward(seconds)
        reader.step()


def cut_off(reader, broker):
    broker.listen.side_effect = BrokerUnavailable(CUT_OFF)
    reader.step()
    broker.connect.side_effect = BrokerUnavailable(CUT_OFF)


def test_an_hour_live_and_an_hour_paused_is_half(reader, broker, store, clock):
    reader.step()
    assert store.paused_share(MONDAY) is None
    turns(reader, clock, 60)
    assert store.paused_share(MONDAY) == 0
    cut_off(reader, broker)
    turns(reader, clock, 60)
    assert store.paused_share(MONDAY) == pytest.approx(0.5)


def test_waiting_for_the_first_answer_is_paused(reader, broker, store, clock):
    broker.connect.side_effect = BrokerUnavailable(CLOSED)
    reader.step()
    turns(reader, clock, 2, 5)
    assert store.paused_share(MONDAY) == 1


def test_the_time_it_takes_to_connect_is_paused(reader, broker, store, clock):
    broker.connect.side_effect = lambda: clock.forward(10)
    broker.listen.side_effect = lambda seconds: clock.forward(30)
    reader.step()
    assert store.paused_share(MONDAY) == 0.25


@pytest.mark.parametrize(
    "start",
    ["2026-12-27T12:00", "2026-12-25T12:00", "2026-12-28T08:00", "2026-12-28T16:00"],
)
def test_a_closed_market_is_not_counted(reader, store, clock, start):
    clock.set(start)
    reader.step()
    turns(reader, clock, 5)
    assert store.paused_share(date(2026, 1, 1)) is None


def test_only_the_open_part_of_a_turn_counts(store, broker, clock):
    counted = empty_store()
    reader = AccountReader(Hub(), counted, lambda: broker, now=clock, monotonic=clock.awake)
    clock.set("2026-12-28T09:29:30")
    reader.step()
    clock.forward(40)
    reader.step()
    clock.set("2026-12-28T15:59:50")
    reader.step()  # a long gap
    clock.forward(40)
    reader.step()
    assert [c.args for c in counted.add_hours.call_args_list] == [(MONDAY, 10, 0), (MONDAY, 10, 0)]


def test_a_sleeping_mac_is_not_counted(reader, store, clock):
    reader.step()
    turns(reader, clock, 1, 7_200)
    assert store.paused_share(MONDAY) is None
    turns(reader, clock, 1)
    assert store.paused_share(MONDAY) == 0


def test_a_slow_tws_is_neither_asleep_nor_paused(broker, hub, clock):
    """20 seconds for each account and more, twice over, is longer than a minute."""
    counted = empty_store()
    facts = broker.facts.side_effect

    def slow(account):
        clock.forward(40)
        return facts(account)

    broker.facts.side_effect = slow
    reader = AccountReader(hub, counted, lambda: broker, now=clock, monotonic=clock.awake)
    reader.step()
    reader.step()
    assert hub.latest()[1]["link"] == "live"
    assert [c.args for c in counted.add_hours.call_args_list] == [(MONDAY, 80, 0)] * 2


def test_hours_that_could_not_be_written_are_kept_for_the_next_turn(flaky, hub, broker, clock):
    reader = AccountReader(hub, flaky, lambda: broker, now=clock, monotonic=clock.awake)
    reader.step()
    flaky.add_hours.side_effect = FULL
    turns(reader, clock, 2, 10)
    flaky.add_hours.reset_mock(side_effect=True)
    turns(reader, clock, 2, 10)
    assert [c.args for c in flaky.add_hours.call_args_list] == [(MONDAY, 30, 0), (MONDAY, 10, 0)]


# the thread


def test_the_thread_has_its_own_loop_and_leaves_nothing_open(hub, path, broker):
    loops, closed_on = [], []

    def make_broker():
        loops.append(asyncio.get_event_loop())
        return broker

    def listen(seconds):
        loops[0].run_until_complete(asyncio.sleep(0.001))

    broker.listen.side_effect = listen
    broker.disconnect.side_effect = lambda: closed_on.append(
        (threading.current_thread(), loops[0].is_closed())
    )
    store = Store(path)
    clock = Clock()
    reader = AccountReader(hub, store, make_broker, now=clock, monotonic=clock.awake)
    reader.start()
    assert hub.wait(1, 10)[0] == 2  # after the word that it is waiting
    give(broker, invented.with_net("U1234567", 11_130))
    assert hub.wait(2, 10)[0] == 3
    reader.stop()
    reader.join(10)
    assert not reader.is_alive()
    assert closed_on == [(reader, False)]
    assert loops[0].is_closed()
    # Saved on the way out, though a minute hadn't passed.
    assert store.last_snapshot()["account"]["value"] == pytest.approx(20_837)
    store.close()


def test_stopping_does_not_wait_for_the_next_try(hub, store, broker):
    tried = threading.Event()

    def connect():
        tried.set()
        raise BrokerUnavailable(CLOSED)

    broker.connect.side_effect = connect
    reader = AccountReader(hub, store, lambda: broker, retry=3_600)
    reader.start()
    assert tried.wait(10)
    reader.stop()
    reader.join(5)
    assert not reader.is_alive()
    assert broker.connect.call_count == 1


def test_by_default_it_reads_the_real_clock(hub, store, broker):
    reader = AccountReader(hub, store, lambda: broker)
    reader.step()
    today = datetime.now(NEW_YORK).date()
    assert hub.latest()[1]["today"] == today.isoformat()
