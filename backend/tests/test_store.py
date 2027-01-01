"""The SQLite file."""

import stat
import threading
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app import store as store_module
from app.broker import flex
from app.broker.flex import FlexAccount, FlexTrade, Flow
from app.broker.ibkr import Bar, KnownContract
from app.engine.history import history, realised
from app.engine.trades import Opening
from app.market_days import NEW_YORK
from app.store import OptionMark, Store

MONDAY = date(2026, 12, 28)
SPY = KnownContract(7, "STK", "SPY", "USD", "SMART", "ARCA", "SPDR S&P 500 ETF TRUST", "ETF")
MARK = OptionMark(3, "QQQ", date(2027, 3, 19), 500, "C", 12.5, 0.21, 0.6, 520.0)


@pytest.fixture
def path(tmp_path):
    return tmp_path / "t.sqlite"


@pytest.fixture
def store(path):
    store = Store(path)
    yield store
    store.close()


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def test_the_file_is_private(tmp_path):
    Store(tmp_path / "t.sqlite").close()
    assert stat.S_IMODE((tmp_path / "t.sqlite").stat().st_mode) == 0o600


def test_everything_beside_it_is_private_too(tmp_path):
    folder = tmp_path / "new" / "folder"
    store = Store(folder / "t.sqlite")
    store.keep_snapshot({"clock": "2:05 pm"})
    files = list(folder.iterdir())
    assert len(files) > 1  # SQLite's own, beside the one asked for
    assert {mode(f) for f in files} == {0o600}
    assert mode(folder) == 0o700
    store.close()


def test_a_file_left_open_to_others_is_closed_to_them(path):
    path.touch()
    path.chmod(0o644)
    Store(path).close()
    assert mode(path) == 0o600


def test_a_folder_left_open_to_others_is_closed_to_them(tmp_path):
    folder = tmp_path / "app"  # the connection test can make it first, with the usual mode
    folder.mkdir()
    folder.chmod(0o755)
    Store(folder / "t.sqlite").close()
    assert mode(folder) == 0o700


def test_the_last_snapshot_is_kept(path, store):
    assert store.last_snapshot() is None
    store.keep_snapshot({"clock": "2:05 pm"})
    body = {"clock": "2:06 pm", "account": {"day": None, "value": 20_827.5}, "name": "é"}
    store.keep_snapshot(body)
    assert store.last_snapshot() == body
    store.close()
    again = Store(path)
    assert again.last_snapshot() == body
    again.close()


def test_the_share_of_hours_paused(store):
    assert store.paused_share(MONDAY) is None
    assert store.counted_since() is None
    store.add_hours(date(2026, 12, 24), 0, 500)
    store.add_hours(MONDAY, 100, 0)
    store.add_hours(MONDAY, 200, 100)
    assert store.paused_share(MONDAY) == 0.25
    assert store.paused_share(date(2026, 12, 24)) == pytest.approx(600 / 900)
    assert store.paused_share(date(2026, 12, 29)) is None
    assert store.counted_since() == date(2026, 12, 24)


def test_an_older_file_is_brought_up_to_date(path, monkeypatch):
    old = Store(path)
    old.keep_snapshot({"clock": "2:05 pm"})
    old.close()
    more = (*store_module.UPGRADES, ("CREATE TABLE extra (day TEXT)",))
    monkeypatch.setattr(store_module, "UPGRADES", more)
    for _ in range(2):  # the second time there is nothing left to do
        new = Store(path)
        assert new.last_snapshot() == {"clock": "2:05 pm"}
        assert new._db.execute("SELECT * FROM extra").fetchall() == []
        assert new._db.execute("PRAGMA user_version").fetchone() == (len(more),)
        new.close()


# The file as each version made it, with something in every table. Written out, so that a change to
# UPGRADES can't change it too.
AS_IT_WAS = (
    """
    CREATE TABLE snapshot (only INTEGER PRIMARY KEY CHECK (only = 1), body TEXT NOT NULL);
    CREATE TABLE hours (day TEXT PRIMARY KEY, live REAL NOT NULL, paused REAL NOT NULL);
    INSERT INTO snapshot VALUES (1, '{"clock": "2:05 pm"}');
    INSERT INTO hours VALUES ('2026-12-28', 300, 100);
    """,
    """
    CREATE TABLE nav (account TEXT NOT NULL, day TEXT NOT NULL, total TEXT NOT NULL,
        PRIMARY KEY (account, day));
    CREATE TABLE flows (account TEXT NOT NULL, day TEXT NOT NULL, amount TEXT NOT NULL,
        kind TEXT NOT NULL);
    CREATE TABLE realized (account TEXT NOT NULL, day TEXT NOT NULL, amount TEXT NOT NULL,
        PRIMARY KEY (account, day));
    CREATE TABLE openings (account TEXT NOT NULL, con_id INTEGER NOT NULL, minute TEXT NOT NULL,
        quantity REAL NOT NULL, PRIMARY KEY (account, con_id, minute, quantity));
    CREATE TABLE reports (fetched_at TEXT PRIMARY KEY NOT NULL, last_day TEXT,
        accounts TEXT NOT NULL);
    INSERT INTO nav VALUES ('U1234567', '2026-12-21', '100.10');
    INSERT INTO flows VALUES ('U1234567', '2026-12-21', '5', 'deposit');
    INSERT INTO flows VALUES ('U1234567', '2026-12-21', '5', 'deposit');
    INSERT INTO realized VALUES ('U1234567', '2026-12-21', '-3.25');
    INSERT INTO openings VALUES ('U1234567', 7, '2026-12-21T10:00-05:00', 1);
    INSERT INTO reports VALUES ('2026-12-29T11:00:01.000500+00:00', '2026-12-21', '["U1234567"]');
    """,
    """
    CREATE TABLE bars (symbol TEXT NOT NULL, frame TEXT NOT NULL, time INTEGER NOT NULL,
        open REAL, high REAL, low REAL, close REAL, volume REAL,
        PRIMARY KEY (symbol, frame, time)) WITHOUT ROWID;
    INSERT INTO bars VALUES ('QQQ', 'Day', 1798070400, 5, 9, 4, 6.5, NULL);
    """,
    """
    CREATE TABLE contracts (symbol TEXT PRIMARY KEY NOT NULL, looked_up TEXT NOT NULL,
        con_id INTEGER NOT NULL, kind TEXT NOT NULL, ibkr_symbol TEXT NOT NULL,
        currency TEXT NOT NULL, exchange TEXT NOT NULL, primary_exchange TEXT NOT NULL,
        long_name TEXT NOT NULL, stock_type TEXT NOT NULL);
    CREATE TABLE names (con_id INTEGER PRIMARY KEY, long_name TEXT NOT NULL,
        stock_type TEXT NOT NULL);
    CREATE TABLE followed (symbol TEXT PRIMARY KEY NOT NULL, day TEXT NOT NULL);
    CREATE TABLE option_marks (day TEXT NOT NULL, con_id INTEGER NOT NULL,
        symbol TEXT NOT NULL, expiry TEXT, strike REAL, right TEXT,
        price REAL, implied_vol REAL, delta REAL, under REAL, PRIMARY KEY (day, con_id));
    INSERT INTO contracts VALUES ('QQQ', '2026-12-27', 6, 'STK', 'QQQ', 'USD', 'SMART', '', '', '');
    INSERT INTO names VALUES (6, 'INVESCO QQQ TRUST SERIES 1', 'ETF');
    INSERT INTO followed VALUES ('QQQ', '2026-12-27');
    INSERT INTO option_marks VALUES ('2026-12-24', 3, 'QQQ', '2027-03-19', 500, 'C', 12, 0.2,
        NULL, NULL);
    """,
    """
    CREATE TABLE asked (at REAL NOT NULL);
    INSERT INTO asked VALUES (1.5);
    """,
)


@pytest.mark.parametrize("version", range(1, len(AS_IT_WAS) + 1))
def test_a_file_of_any_earlier_version_keeps_all_it_has(path, version):
    old = store_module.sqlite3.Connection(path)
    old.executescript("".join(AS_IT_WAS[:version]) + f"PRAGMA user_version = {version};")
    [*tables] = [t for [t] in old.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    before = {t: old.execute(f"SELECT * FROM {t}").fetchall() for t in tables}
    assert len(tables) == (2, 7, 8, 12, 13)[version - 1] and all(before.values())
    old.close()
    new = Store(path)
    assert new._db.execute("PRAGMA user_version").fetchone() == (6,)
    assert {t: new._db.execute(f"SELECT * FROM {t}").fetchall() for t in tables} == before
    assert new.last_snapshot() == {"clock": "2:05 pm"}
    assert new.paused_share(MONDAY) == 0.25
    if version == 1:
        assert (new.report(), new.report_fetched(), new.reported()) == ([], None, frozenset())
    else:
        [kept] = new.report()
        assert kept.nav == [(date(2026, 12, 21), Decimal("100.10"))] and len(kept.flows) == 2
        assert new.report_fetched() == FETCHED and len(new.openings("U1234567")) == 1
    new.keep_report([FIRST], FETCHED)  # what each version added works
    assert new.report()[0].nav == FIRST.nav
    new.keep_bars("SPY", "Day", CANDLES)
    assert new.bars("SPY", "Day") == CANDLES
    assert len(new.bars("QQQ", "Day")) == (version >= 3)
    new.keep_contract("SPY", SPY, MONDAY)
    new.keep_names({1: ("PROSHARES ULTRA QQQ", "ETF")})
    new.note_followed(["SPY"], MONDAY)
    new.keep_option_marks(MONDAY, [MARK])
    assert (new.contracts()["SPY"], new.option_marks(MONDAY)) == ((SPY, MONDAY), [MARK])
    assert new.names()[1] == ("PROSHARES ULTRA QQQ", "ETF")
    new.note_asked(FETCHED)
    assert new.asked_since(FETCHED) == [FETCHED]
    new.keep_steps("SPY", [(1798070400, 0.98)], FETCHED)
    assert new.steps() == {"SPY": ([(1798070400, 0.98)], FETCHED)}
    new.close()


def test_a_contract_looked_up_again_takes_the_old_ones_place(store):
    store.keep_contract("SPY", SPY, MONDAY)
    newer = replace(SPY, con_id=9)
    store.keep_contract("SPY", newer, date(2026, 12, 29))
    assert store.contracts() == {"SPY": (newer, date(2026, 12, 29))}


def test_a_symbol_nobody_follows_is_forgotten_after_60_days(store):
    for symbol in ("SPY", "ZZZ", "OLD"):
        store.keep_bars(symbol, "Day", CANDLES)
        store.keep_contract(symbol, SPY, MONDAY)
    store.note_followed(["SPY", "ZZZ"], MONDAY)  # OLD was kept before anyone noted it
    store.note_followed(["SPY"], MONDAY + timedelta(60))
    assert set(store.contracts()) == {"SPY", "ZZZ", "OLD"}
    store.note_followed(["SPY"], MONDAY + timedelta(61))
    assert set(store.contracts()) == {"SPY"}
    assert (store.bars("ZZZ", "Day"), store.bars("OLD", "Day")) == ([], [])
    assert store.bars("SPY", "Day") == CANDLES


def test_an_options_missing_figures_stay_missing(store):
    nothing = replace(MARK, price=None, implied_vol=None, delta=None, under=None)
    store.keep_option_marks(MONDAY, [nothing])
    assert store.option_marks(MONDAY) == [nothing]
    assert store.option_marks(date(2026, 12, 29)) == []


def test_an_upgrade_that_fails_changes_nothing(path, monkeypatch):
    Store(path).close()
    good = store_module.UPGRADES
    bad = (*good, ("CREATE TABLE extra (day TEXT)", "NOT SQL"))
    monkeypatch.setattr(store_module, "UPGRADES", bad)
    with pytest.raises(store_module.sqlite3.OperationalError):
        Store(path)
    monkeypatch.setattr(store_module, "UPGRADES", (*good, ("CREATE TABLE extra (day TEXT)",)))
    Store(path).close()


def test_it_opens_elsewhere_while_it_is_written(path, store):
    """`--paused` reads the same file from another program."""
    store.add_hours(MONDAY, 100, 100)
    with store._db:
        store._db.execute("BEGIN IMMEDIATE")
        store._db.execute("UPDATE hours SET live = 0")
        other = Store(path)
        assert other.paused_share(MONDAY) == 0.5
        other.close()


def test_threads_can_share_it(store):
    threads = [
        threading.Thread(target=lambda: [store.add_hours(MONDAY, 1, 1) for _ in range(50)])
        for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert store._db.execute("SELECT live, paused FROM hours").fetchall() == [(200, 200)]


# the daily report


FETCHED = datetime(2026, 12, 29, 11, 0, 1, 500, tzinfo=UTC)
TABLES = ("nav", "flows", "realized", "openings")


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK)


def trade(when, con_id, quantity):
    return FlexTrade(at(when), "X", "X", "OPT", Decimal(quantity), Decimal(1), "", "", con_id)


def account(name, nav=(), flows=(), realized=(), trades=(), covers=()):
    def rows(given):
        return [(date(2026, 12, d), Decimal(v)) for d, v in given]

    moved = [Flow(day, amount, "deposit") for day, amount in rows(flows)]
    spans = [(date(2026, 12, start), date(2026, 12, end)) for start, end in covers]
    return FlexAccount(name, "CAD", rows(nav), moved, list(trades), rows(realized), spans)


def everything(store):
    ask = store._db.execute
    return [ask(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall() for table in TABLES]


FIRST = account(
    "U1234567",
    nav=[(21, "100.10"), (22, 110)],
    flows=[(22, 5), (22, 5)],  # two of the same size on one day are both real
    realized=[(21, 0), (22, "-3.25")],
    trades=[trade("2026-12-21T10:00:05", 7, 1), trade("2026-12-21T10:00:40", 7, 1)],
    covers=[(21, 21), (22, 22)],
)


def test_nothing_is_there_before_the_first_report(store):
    assert (store.report(), store.report_fetched(), store.openings("U1234567")) == ([], None, ())


def test_a_report_is_kept_to_the_cent(path, store):
    other = account("U7654321", nav=[(22, 7)])
    store.keep_report([FIRST, other], FETCHED)
    store.close()
    again = Store(path)
    kept, second = again.report()
    assert (kept.nav, kept.flows, kept.realized) == (FIRST.nav, FIRST.flows, FIRST.realized)
    assert (kept.account, kept.trades) == ("U1234567", [])
    assert (second.nav, second.flows, second.realized) == (other.nav, [], [])
    assert again.report_fetched() == FETCHED
    again.close()


def test_keeping_the_same_report_twice_changes_nothing(store):
    # Money and trades can be dated outside every statement.
    first = account(
        "U1234567",
        nav=[(22, 100)],
        flows=[(19, 1), (22, 2), (26, 3), (26, 3)],
        realized=[(22, 4)],
        trades=[trade("2026-12-20T20:00", 1, 1), trade("2026-12-22T10:00", 2, -1)],
        covers=[(22, 22)],
    )
    store.keep_report([first], FETCHED)
    before = everything(store)
    store.keep_report([first], FETCHED)
    assert everything(store) == before
    assert [len(rows) for rows in before] == [1, 4, 1, 2]


def test_a_newer_report_replaces_only_the_days_it_covers(store):
    store.keep_report([FIRST, account("U7654321", nav=[(21, 7), (22, 8)])], FETCHED)
    newer = account(
        "U1234567", nav=[(22, 111), (23, 120)], realized=[(23, 1)], covers=[(22, 22), (23, 23)]
    )
    store.keep_report([newer], datetime(2026, 12, 30, 11, tzinfo=UTC))
    kept, left_out = store.report()
    assert [(d.day, v) for d, v in kept.nav] == [(21, Decimal("100.10")), (22, 111), (23, 120)]
    assert [(d.day, v) for d, v in kept.realized] == [(21, 0), (23, 1)]
    assert kept.flows == []  # the 22nd's are gone from IBKR's own report
    assert len(store.openings("U1234567")) == 1  # the 21st isn't covered
    assert [(d.day, v) for d, v in left_out.nav] == [(21, 7), (22, 8)]
    assert store.report_fetched() == datetime(2026, 12, 30, 11, tzinfo=UTC)


def by_day(*days):
    """IBKR's report split by day, read as it arrives. Each day's statement repeats the value of the
    trading day before it, as it does without "Exclude prior report date"."""
    march = ((3, 1_000), (4, 1_500), (5, 1_500), (6, 1_510), (9, 1_520))
    statements = ""
    for k, (day, value) in enumerate(march):
        if day not in days:
            continue
        before, was = march[k - 1]
        extra = ""
        if day == 4:
            extra = (
                '<CashTransactions><CashTransaction type="Deposits/Withdrawals" amount="500" '
                'fxRateToBase="1" reportDate="20260304"/></CashTransactions>'
                '<Trades><Trade symbol="AAAA" conid="101" assetCategory="STK" quantity="1" '
                'tradePrice="5" dateTime="20260304;100000"/></Trades>'
            )
        statements += (
            f'<FlexStatement accountId="U1000001" fromDate="2026030{day}" toDate="2026030{day}">'
            '<AccountInformation currency="CAD"/><EquitySummaryInBase>'
            f'<EquitySummaryByReportDateInBase reportDate="2026030{before}" total="{was}"/>'
            f'<EquitySummaryByReportDateInBase reportDate="2026030{day}" total="{value}"/>'
            f'</EquitySummaryInBase><ChangeInNAV toDate="2026030{day}" realized="10"/>{extra}'
            "</FlexStatement>"
        )
    return flex.parse(
        f'<FlexQueryResponse type="AF"><FlexStatements>{statements}</FlexStatements>'
        "</FlexQueryResponse>".encode()
    )


def test_a_window_that_moves_on_leaves_the_days_before_it(store):
    """Its first value is for the day before its first statement, and comes alone."""
    store.keep_report(by_day(4, 5, 6), FETCHED)
    store.keep_report(by_day(5, 6, 9), datetime(2026, 12, 30, 11, tzinfo=UTC))
    line = history(store.report(), None)
    assert [p["value"] for p in line] == [1_000, 1_500, 1_500, 1_510, 1_520]
    assert [p["paid"] for p in line] == [1_000, 1_500, 1_500, 1_500, 1_500]
    assert realised(store.report(), 2026) == (40, date(2026, 3, 9))
    assert len(store.openings("U1000001")) == 1


def test_the_value_of_the_day_before_the_first_statement_is_brought_up_to_date(store):
    store.keep_report([account("U1234567", nav=[(21, 100)], covers=[(21, 21)])], FETCHED)
    store.keep_report([account("U1234567", nav=[(21, 101), (22, 5)], covers=[(22, 22)])], FETCHED)
    assert [v for _, v in store.report()[0].nav] == [101, 5]


def test_money_outside_every_statement_does_not_replace_other_money_that_day(store):
    store.keep_report([account("U1234567", flows=[(21, 7), (21, 8)], covers=[(21, 21)])], FETCHED)
    late = account("U1234567", flows=[(21, 8), (21, 9)], covers=[(22, 22)])
    for _ in range(2):
        store.keep_report([late], FETCHED)
        assert [f.amount_base for f in store.report()[0].flows] == [7, 8, 9]


def test_it_knows_whose_values_the_latest_report_had(store):
    other = account("U7654321", nav=[(21, 7)])
    store.keep_report([FIRST, other], FETCHED)
    assert store.reported() == {"U1234567", "U7654321"}
    without = account("U7654321", realized=[(22, 1)])  # there, but with no value
    store.keep_report([FIRST, without], datetime(2026, 12, 30, 11, tzinfo=UTC))
    assert store.reported() == {"U1234567"}
    assert store.report()[1].nav == other.nav  # what was kept stays


def test_a_report_that_cannot_be_kept_changes_nothing(store):
    store.keep_report([FIRST], FETCHED)
    before = everything(store)
    broken = account("U1234567", nav=[(22, 1)])
    broken.flows.append(Flow(date(2026, 12, 22), Decimal(1), None))  # the table refuses this
    with pytest.raises(store_module.sqlite3.IntegrityError):
        store.keep_report([broken], datetime(2026, 12, 30, 11, tzinfo=UTC))
    assert everything(store) == before
    assert store.report_fetched() == FETCHED


def test_an_empty_report_is_only_noted(store):
    store.keep_report([FIRST], FETCHED)
    before = everything(store)
    later = datetime(2026, 12, 30, 11, tzinfo=UTC)
    store.keep_report([], later)
    assert everything(store) == before and store.report_fetched() == later


def test_openings_are_by_the_minute_in_new_york(store):
    trades = [
        trade("2026-12-21T10:00:05", 7, 2),
        trade("2026-12-21T10:01:59", 8, "-0.5"),
        trade("2026-12-21T00:00", 9, 1),  # midnight means the report gave no time
        trade("2026-12-21T11:00", 0, 1),  # nor which contract it was
    ]
    store.keep_report([account("U1234567", nav=[(21, 1)], trades=trades)], FETCHED)
    assert store.openings("U1234567") == (
        Opening(7, at("2026-12-21T10:00"), 2.0),
        Opening(8, at("2026-12-21T10:01"), -0.5),
    )
    assert store.openings("U7654321") == ()


# candles


CANDLES = [
    Bar(1_798_070_400, 1.5, 3.25, 1.0, 2.0, 0.0),
    Bar(1_798_416_000, None, None, None, 2.5, None),  # missing is not zero
]


def test_candles_are_kept_by_symbol_and_size(path, store):
    assert store.bars("CL", "Day") == []
    store.keep_bars("CL", "Day", CANDLES[::-1])
    store.keep_bars("CL", "1h", CANDLES[:1])
    store.keep_bars("CL.F", "Day", CANDLES[1:])
    store.close()
    again = Store(path)
    assert again.bars("CL", "Day") == CANDLES  # the oldest first
    assert again.bars("CL", "1h") == CANDLES[:1]
    assert again.bars("CL.F", "Day") == CANDLES[1:]
    again.close()


def test_new_candles_replace_the_old_ones(store):
    """After a split, none from before it may stay."""
    store.keep_bars("CL", "Day", CANDLES)
    store.keep_bars("CL.F", "Day", CANDLES)
    store.keep_bars("CL", "Day", CANDLES[1:])
    assert store.bars("CL", "Day") == CANDLES[1:]
    assert store.bars("CL.F", "Day") == CANDLES


def test_candles_that_cannot_be_kept_change_nothing(store):
    store.keep_bars("CL", "Day", CANDLES)
    with pytest.raises(store_module.sqlite3.IntegrityError):
        store.keep_bars("CL", "Day", [CANDLES[0], CANDLES[0]])
    assert store.bars("CL", "Day") == CANDLES


def test_what_was_asked_is_kept_for_an_hour(path):
    store = Store(path)
    for minutes in (0, 0, 30, 61):
        store.note_asked(FETCHED + timedelta(minutes=minutes))
    assert store.asked_since(FETCHED - timedelta(days=1)) == [
        FETCHED + timedelta(minutes=m) for m in (30, 61)
    ]
    assert store.asked_since(FETCHED + timedelta(minutes=31)) == [FETCHED + timedelta(minutes=61)]
    store.close()
