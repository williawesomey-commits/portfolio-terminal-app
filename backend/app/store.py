"""The SQLite file: the last snapshot, IBKR's daily report, candles, what IBKR calls things, the
options' prices day by day, and the market hours spent paused."""

import json
import sqlite3
import threading
from collections import Counter
from collections.abc import Sequence
from dataclasses import astuple, dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from app.broker.flex import FlexAccount, FlexTrade, Flow
from app.broker.ibkr import Bar, KnownContract
from app.engine.trades import Opening
from app.market_days import NEW_YORK
from app.settings import DATA_DIR

# Each entry takes the file one version further. Add to the end, and never change an old one.
UPGRADES: tuple[tuple[str, ...], ...] = (
    (
        "CREATE TABLE snapshot (only INTEGER PRIMARY KEY CHECK (only = 1), body TEXT NOT NULL)",
        "CREATE TABLE hours (day TEXT PRIMARY KEY, live REAL NOT NULL, paused REAL NOT NULL)",
    ),
    (  # Amounts are text, so that they stay exact.
        "CREATE TABLE nav (account TEXT NOT NULL, day TEXT NOT NULL, total TEXT NOT NULL, "
        "PRIMARY KEY (account, day))",
        # Two of the same size on one day are both real.
        "CREATE TABLE flows (account TEXT NOT NULL, day TEXT NOT NULL, amount TEXT NOT NULL, "
        "kind TEXT NOT NULL)",
        "CREATE TABLE realized (account TEXT NOT NULL, day TEXT NOT NULL, amount TEXT NOT NULL, "
        "PRIMARY KEY (account, day))",
        # The minute is New York's. Two fills alike in one minute say no more than one.
        "CREATE TABLE openings (account TEXT NOT NULL, con_id INTEGER NOT NULL, "
        "minute TEXT NOT NULL, quantity REAL NOT NULL, "
        "PRIMARY KEY (account, con_id, minute, quantity))",
        # `accounts` is a list in JSON: those the report had a value for.
        "CREATE TABLE reports (fetched_at TEXT PRIMARY KEY NOT NULL, last_day TEXT, "
        "accounts TEXT NOT NULL)",
    ),
    (  # The time is as in Bar. A price IBKR didn't send is NULL.
        "CREATE TABLE bars (symbol TEXT NOT NULL, frame TEXT NOT NULL, time INTEGER NOT NULL, "
        "open REAL, high REAL, low REAL, close REAL, volume REAL, "
        "PRIMARY KEY (symbol, frame, time)) WITHOUT ROWID",
    ),
    (
        # What is needed to ask for a symbol's prices without looking it up, and when it was.
        "CREATE TABLE contracts (symbol TEXT PRIMARY KEY NOT NULL, looked_up TEXT NOT NULL, "
        "con_id INTEGER NOT NULL, kind TEXT NOT NULL, ibkr_symbol TEXT NOT NULL, "
        "currency TEXT NOT NULL, exchange TEXT NOT NULL, primary_exchange TEXT NOT NULL, "
        "long_name TEXT NOT NULL, stock_type TEXT NOT NULL)",
        # Of what is held, by its id.
        "CREATE TABLE names (con_id INTEGER PRIMARY KEY, long_name TEXT NOT NULL, "
        "stock_type TEXT NOT NULL)",
        # The last day each symbol was followed.
        "CREATE TABLE followed (symbol TEXT PRIMARY KEY NOT NULL, day TEXT NOT NULL)",
        # The options held after each session. A figure that didn't come is NULL.
        "CREATE TABLE option_marks (day TEXT NOT NULL, con_id INTEGER NOT NULL, "
        "symbol TEXT NOT NULL, expiry TEXT, strike REAL, right TEXT, "
        "price REAL, implied_vol REAL, delta REAL, under REAL, PRIMARY KEY (day, con_id))",
    ),
    (  # When intraday candles were asked for, in UTC seconds. IBKR counts across a restart.
        "CREATE TABLE asked (at REAL NOT NULL)",
    ),
    (  # What dividends took off each share's price: its steps in JSON, and when IBKR gave them.
        "CREATE TABLE dividend_steps (symbol TEXT PRIMARY KEY NOT NULL, asked TEXT NOT NULL, "
        "steps TEXT NOT NULL)",
    ),
)
Step = tuple[int, float]  # as in markets/dividends.py
FORGET_AFTER = timedelta(days=60)  # without being followed
FORGET_ASKED = timedelta(hours=1)


@dataclass(frozen=True)
class OptionMark:
    """An option after a session. `under` is the price of what it is written on."""

    con_id: int
    symbol: str
    expiry: date | None
    strike: float | None
    right: str | None
    price: float | None
    implied_vol: float | None
    delta: float | None
    under: float | None


class Store:
    """Any thread may use it. A second program may read the file at the same time."""

    def __init__(self, path: Path = DATA_DIR / "terminal.sqlite") -> None:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.parent.chmod(0o700)  # it may have been there already
        # Private before anything is in it. SQLite gives the files it adds beside it the same mode.
        path.touch(mode=0o600)
        path.chmod(0o600)
        self._lock = threading.Lock()
        # Not the usual way to open one, as tests/test_readonly.py takes any `.connect(` for TWS's.
        self._db = sqlite3.Connection(path, isolation_level=None, check_same_thread=False)
        try:
            self._db.execute("PRAGMA journal_mode = WAL")  # a reader never waits for a writer
            self._db.execute("PRAGMA synchronous = NORMAL")
            self._upgrade()
        except sqlite3.Error:
            self._db.close()
            raise

    def _version(self) -> int:
        return self._db.execute("PRAGMA user_version").fetchone()[0]

    def _upgrade(self) -> None:
        if self._version() >= len(UPGRADES):
            return
        with self._db:  # all of it or none
            self._db.execute("BEGIN IMMEDIATE")
            # Read again, because another program may have just done it.
            for statements in UPGRADES[self._version() :]:
                for statement in statements:
                    self._db.execute(statement)
            self._db.execute(f"PRAGMA user_version = {len(UPGRADES)}")

    def keep_snapshot(self, body: dict) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO snapshot VALUES (1, ?)", (json.dumps(body),))

    def last_snapshot(self) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT body FROM snapshot").fetchone()
        return json.loads(row[0]) if row else None

    def keep_report(self, accounts: Sequence[FlexAccount], fetched_at: datetime) -> None:
        """Replaces the days its statements cover, for the accounts in it. Earlier days stay."""
        with_values = [a for a in accounts if a.nav]
        last = max((a.nav[-1][0].isoformat() for a in with_values), default=None)
        with self._lock, self._db:  # all of it or none
            self._db.execute("BEGIN IMMEDIATE")
            for a in accounts:
                self._replace(a)
            self._db.execute(
                "INSERT OR REPLACE INTO reports VALUES (?, ?, ?)",
                (
                    fetched_at.astimezone(UTC).isoformat(),
                    last,
                    json.dumps([a.account for a in with_values]),
                ),
            )

    def _replace(self, a: FlexAccount) -> None:
        # Not by the days with a value: the first of those is from before the first statement.
        covered = [(a.account, start.isoformat(), end.isoformat()) for start, end in a.covers]
        for table, day in (
            ("nav", "day"),
            ("flows", "day"),
            ("realized", "day"),
            ("openings", "substr(minute, 1, 10)"),
        ):
            self._db.executemany(
                f"DELETE FROM {table} WHERE account = ? AND {day} BETWEEN ? AND ?", covered
            )
        # Money can be dated outside every statement, and may be there from the last report.
        there = Counter(
            self._db.execute("SELECT day, amount, kind FROM flows WHERE account = ?", (a.account,))
        )
        listed = Counter((f.day.isoformat(), str(f.amount_base), f.kind) for f in a.flows)
        self._db.executemany(
            "INSERT INTO flows VALUES (?, ?, ?, ?)",
            [(a.account, *flow) for flow in (listed - there).elements()],
        )
        self._db.executemany(
            "INSERT OR REPLACE INTO nav VALUES (?, ?, ?)",
            [(a.account, day.isoformat(), str(total)) for day, total in a.nav],
        )
        self._db.executemany(
            "INSERT OR REPLACE INTO realized VALUES (?, ?, ?)",
            [(a.account, day.isoformat(), str(amount)) for day, amount in a.realized],
        )
        self._db.executemany(
            "INSERT OR IGNORE INTO openings VALUES (?, ?, ?, ?)",
            [
                (a.account, t.con_id, _minute(t), float(t.quantity))
                for t in a.trades
                if t.con_id and t.has_time
            ],
        )

    def report(self) -> list[FlexAccount]:
        """Every day ever kept, by account. Its trades are left empty, and so are its currency and
        what it covers. An account may be gone from the latest report: see reported()."""
        with self._lock:
            nav, flows, realized = (
                self._db.execute(f"SELECT * FROM {table} ORDER BY account, day, rowid").fetchall()
                for table in ("nav", "flows", "realized")
            )
        return [
            FlexAccount(
                account=name,
                currency="",
                nav=[(date.fromisoformat(d), Decimal(x)) for a, d, x in nav if a == name],
                flows=[
                    Flow(date.fromisoformat(d), Decimal(x), kind)
                    for a, d, x, kind in flows
                    if a == name
                ],
                trades=[],
                realized=[(date.fromisoformat(d), Decimal(x)) for a, d, x in realized if a == name],
            )
            for name in sorted({row[0] for row in (*nav, *flows, *realized)})
        ]

    def report_fetched(self) -> datetime | None:
        """When the latest report was fetched."""
        with self._lock:
            [latest] = self._db.execute("SELECT max(fetched_at) FROM reports").fetchone()
        return datetime.fromisoformat(latest) if latest else None

    def reported(self) -> frozenset[str]:
        """The accounts the latest report had a value for."""
        with self._lock:
            row = self._db.execute(
                "SELECT accounts FROM reports ORDER BY fetched_at DESC LIMIT 1"
            ).fetchone()
        return frozenset(json.loads(row[0]) if row else ())

    def openings(self, account: str) -> tuple[Opening, ...]:
        """The report's fills, the oldest first. Those it gave no time for are left out."""
        with self._lock:
            rows = self._db.execute(
                "SELECT con_id, minute, quantity FROM openings WHERE account = ? "
                "ORDER BY minute, con_id",
                (account,),
            ).fetchall()
        return tuple(
            Opening(con_id, datetime.fromisoformat(minute).astimezone(NEW_YORK), quantity)
            for con_id, minute, quantity in rows
        )

    def keep_bars(self, symbol: str, frame: str, bars: Sequence[Bar]) -> None:
        """Replaces all that was kept of this symbol and candle size."""
        with self._lock, self._db:  # all of it or none
            self._db.execute("BEGIN IMMEDIATE")
            self._db.execute("DELETE FROM bars WHERE symbol = ? AND frame = ?", (symbol, frame))
            self._db.executemany(
                "INSERT INTO bars VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(symbol, frame, b.time, b.open, b.high, b.low, b.close, b.volume) for b in bars],
            )

    def bars(self, symbol: str, frame: str) -> list[Bar]:
        """The oldest first. Empty when none are kept."""
        with self._lock:
            rows = self._db.execute(
                "SELECT time, open, high, low, close, volume FROM bars "
                "WHERE symbol = ? AND frame = ? ORDER BY time",
                (symbol, frame),
            ).fetchall()
        return [Bar(*row) for row in rows]

    def keep_steps(self, symbol: str, steps: Sequence[Step], asked: datetime) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO dividend_steps VALUES (?, ?, ?)",
                (symbol, asked.astimezone(UTC).isoformat(), json.dumps(steps)),
            )

    def forget_steps(self, symbol: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM dividend_steps WHERE symbol = ?", (symbol,))

    def steps(self) -> dict[str, tuple[list[Step], datetime]]:
        """What dividends took off, by symbol, with when IBKR was asked for it."""
        with self._lock:
            rows = self._db.execute("SELECT * FROM dividend_steps").fetchall()
        return {
            symbol: ([(day, step) for day, step in json.loads(steps)], datetime.fromisoformat(at))
            for symbol, at, steps in rows
        }

    def note_asked(self, at: datetime) -> None:
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            old = (at - FORGET_ASKED).timestamp()
            self._db.execute("DELETE FROM asked WHERE at < ?", (old,))
            self._db.execute("INSERT INTO asked VALUES (?)", (at.timestamp(),))

    def asked_since(self, start: datetime) -> list[datetime]:
        """When intraday candles were asked for, the oldest first. Within the last hour only."""
        with self._lock:
            rows = self._db.execute(
                "SELECT at FROM asked WHERE at >= ? ORDER BY at", (start.timestamp(),)
            ).fetchall()
        return [datetime.fromtimestamp(at, UTC) for [at] in rows]

    def keep_contract(self, symbol: str, known: KnownContract, looked_up: date) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO contracts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (symbol, looked_up.isoformat(), *astuple(known)),
            )

    def contracts(self) -> dict[str, tuple[KnownContract, date]]:
        """By the app's symbol, with the day each was looked up."""
        with self._lock:
            rows = self._db.execute("SELECT * FROM contracts").fetchall()
        return {s: (KnownContract(*known), date.fromisoformat(day)) for s, day, *known in rows}

    def keep_names(self, names: dict[int, tuple[str, str]]) -> None:
        """Long names and stock types, by contract id."""
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.executemany(
                "INSERT OR REPLACE INTO names VALUES (?, ?, ?)",
                [(con_id, *name) for con_id, name in names.items()],
            )

    def names(self) -> dict[int, tuple[str, str]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM names").fetchall()
        return {con_id: (long_name, stock_type) for con_id, long_name, stock_type in rows}

    def note_followed(self, symbols: Sequence[str], today: date) -> None:
        """Forgets the candles and the contract of any symbol not followed for 60 days."""
        old = (today - FORGET_AFTER).isoformat()
        with self._lock, self._db:  # all of it or none
            self._db.execute("BEGIN IMMEDIATE")
            self._db.executemany(
                "INSERT OR REPLACE INTO followed VALUES (?, ?)",
                [(symbol, today.isoformat()) for symbol in symbols],
            )
            for table in ("bars", "contracts", "dividend_steps"):
                # One nobody has noted yet starts its 60 days now.
                self._db.execute(
                    f"INSERT OR IGNORE INTO followed SELECT DISTINCT symbol, ? FROM {table}",
                    (today.isoformat(),),
                )
                self._db.execute(
                    f"DELETE FROM {table} WHERE symbol IN "
                    "(SELECT symbol FROM followed WHERE day < ?)",
                    (old,),
                )
            self._db.execute("DELETE FROM followed WHERE day < ?", (old,))

    def keep_option_marks(self, day: date, rows: Sequence[OptionMark]) -> None:
        with self._lock, self._db:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.executemany(
                "INSERT OR REPLACE INTO option_marks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        day.isoformat(), m.con_id, m.symbol, m.expiry and m.expiry.isoformat(),
                        m.strike, m.right, m.price, m.implied_vol, m.delta, m.under,
                    )
                    for m in rows
                ],
            )  # fmt: skip

    def option_marks(self, day: date) -> list[OptionMark]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM option_marks WHERE day = ? ORDER BY con_id", (day.isoformat(),)
            ).fetchall()
        return [
            OptionMark(con_id, symbol, expiry and date.fromisoformat(expiry), *rest)
            for _, con_id, symbol, expiry, *rest in rows
        ]

    def add_hours(self, day: date, live: float, paused: float) -> None:
        """Add seconds of market time to a day's."""
        with self._lock:
            self._db.execute(
                "INSERT INTO hours VALUES (?, ?, ?) ON CONFLICT (day) DO UPDATE "
                "SET live = live + excluded.live, paused = paused + excluded.paused",
                (day.isoformat(), live, paused),
            )

    def counted_since(self) -> date | None:
        """The first day with any market time counted."""
        with self._lock:
            [first] = self._db.execute("SELECT min(day) FROM hours").fetchone()
        return date.fromisoformat(first) if first else None

    def paused_share(self, since: date) -> float | None:
        """From 0 to 1, or None when nothing was counted."""
        with self._lock:
            live, paused = self._db.execute(
                "SELECT total(live), total(paused) FROM hours WHERE day >= ?", (since.isoformat(),)
            ).fetchone()
        return paused / (live + paused) if live + paused else None

    def close(self) -> None:
        with self._lock:
            self._db.close()


def _minute(trade: FlexTrade) -> str:
    return trade.when.replace(second=0, microsecond=0).isoformat(timespec="minutes")
