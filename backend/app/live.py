"""The latest snapshot for whoever is waiting, and the thread that reads the accounts from TWS."""

import asyncio
import logging
import sqlite3
import threading
import time
import traceback
from collections.abc import Callable
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.broker.flex import FlexAccount
from app.broker.ibkr import Broker, BrokerRefused, BrokerUnavailable
from app.engine.book import AccountFacts, Book, apart, build, settled
from app.engine.history import history, realised
from app.engine.trades import Holding, Opening
from app.market_days import NEW_YORK, is_open, is_trading_day, last_moment, session_day, session_hours
from app.markets.shared import Markets
from app.snapshot import VERSION, Part, assemble, dates_ahead, paused
from app.store import Store
from app.values import mask_account, mask_text

log = logging.getLogger(__name__)

CONNECTING = "The app is connecting to TWS."
WAITING = "Waiting for the first numbers from TWS."
NOT_WHOLE = "TWS hasn't sent all of your account yet."
WENT_WRONG = "Something went wrong in the app, so it has paused and will try again."
SLEPT = "This Mac was asleep. Reading TWS again."
STUCK = "The app has stopped reading your account. If this stays, stop the app and start it again."

CLOCK_AGE = 20  # seconds a snapshot stands when only its time has changed
DOUBT_LASTS = timedelta(seconds=30)  # a trade can reach the holdings 15 seconds after the profit
WHOLE_WITHIN = timedelta(seconds=30)  # after that the numbers on screen are too old to call live
DAY_WITHIN = timedelta(seconds=10)  # the profit feed needs a few seconds after connecting
SAVE_EVERY = timedelta(seconds=60)
ASLEEP = timedelta(seconds=60)  # one call to TWS doesn't take longer, so the Mac was sleeping
STUCK_AFTER = 240  # seconds. An honest turn can take 155, and more when TWS is slow with names


class Hub:
    """The latest snapshot. Safe between threads, as long as nobody changes one."""

    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._changed = threading.Condition()
        self._number = 0
        self._snapshot: dict | None = None
        self._problem: str | None = None
        self._since = 0.0
        self._turned: float | None = None  # when the reader last began a turn
        self._closed = False

    def put(self, snapshot: dict) -> None:
        """Does nothing when nothing changed, or only the clock and that too soon."""
        with self._changed:
            held = self._snapshot
            if held and self._problem is None and held | {"clock": snapshot["clock"]} == snapshot:
                is_new = self._now() - self._since < CLOCK_AGE
                if is_new or held["clock"] == snapshot["clock"]:
                    return
            self._number += 1
            self._snapshot, self._since = snapshot, self._now()
            self._problem = None
            self._changed.notify_all()

    def say(self, problem: str | None) -> None:
        """Why there is no snapshot yet. The first one clears it, and later ones carry their own."""
        problem = None if problem is None else mask_text(problem)
        with self._changed:
            if problem != self._problem:
                self._number += 1
                self._problem = problem
                self._changed.notify_all()

    def turn(self) -> None:
        """The reader is beginning a turn, so it is still going."""
        with self._changed:
            was_stuck = self._is_stuck()
            self._turned = self._now()
            if was_stuck:
                self._number += 1
                self._changed.notify_all()

    def _is_stuck(self) -> bool:
        """Never before its first turn, and time asleep doesn't count."""
        return self._turned is not None and self._now() - self._turned >= STUCK_AFTER

    def problem(self) -> str | None:
        with self._changed:
            return STUCK if self._is_stuck() else self._problem

    def latest(self) -> tuple[int, dict | None]:
        """The snapshot, and a number that goes up when it or the problem changes."""
        with self._changed:
            return self._number, self._snapshot

    def wait(self, seen: int, seconds: float) -> tuple[int, dict | None]:
        """As latest(), once its number is above `seen`, the time is up or the hub is closed."""
        with self._changed:
            self._changed.wait_for(lambda: self._number > seen or self._closed, seconds)
            return self._number, self._snapshot

    def close(self) -> None:
        """The program is ending, so nobody has to wait any longer."""
        with self._changed:
            self._closed = True
            self._changed.notify_all()

    def is_closed(self) -> bool:
        with self._changed:
            return self._closed


class AccountReader(threading.Thread):
    """Reads every account once a second. When TWS goes away, the last snapshot stays."""

    def __init__(
        self,
        hub: Hub,
        store: Store,
        make_broker: Callable[[], Broker] = Broker,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),  # goes on while the Mac sleeps
        retry: float = 15,
        monotonic: Callable[[], float] = time.monotonic,  # stands still while the Mac sleeps
        markets: Markets | None = None,
    ) -> None:
        super().__init__(name="account reader", daemon=True)
        self._markets = markets
        self._markets_failed = False
        self._hub = hub
        self._store = store
        self._make_broker = make_broker
        self._now = now
        self._monotonic = monotonic
        self._retry = timedelta(seconds=retry)
        self._ending = threading.Event()

        self._broker: Broker | None = None  # None while waiting to try again
        self._accounts: list[str] = []
        self._try_at: datetime | None = None
        self._connected_at: datetime | None = None
        self._awake_at: tuple[datetime, float] | None = None  # by both clocks
        self._whole_at: datetime | None = None  # when every account last came, or else connecting
        self._doubted_at: datetime | None = None  # since when there has been any doubt

        self._names: dict[int, tuple[str, str]] = {}  # as in Holding, by its con_id

        self._report: list[FlexAccount] = []  # IBKR's daily one, as the store has it
        self._opened: dict[str, tuple[Opening, ...]] = {}  # its trades, by account
        self._report_from: datetime | None = None  # when it was fetched
        self._missing: tuple[datetime, str] | None = None  # the report and accounts last said

        self._last: dict | None = None  # the last whole snapshot, never a paused one
        self._is_saved = True
        self._saved_at: datetime | None = None
        self._store_failed = False  # since the last save that worked
        self._hours: dict[date, tuple[float, float]] = {}  # live and paused, not yet written
        self._counted_to: datetime | None = None
        self._is_connected = False

    def stop(self) -> None:
        """Ends the thread after this turn. join() it, so that TWS is let go."""
        self._ending.set()

    def run(self) -> None:
        with asyncio.Runner() as runner:
            # A Broker belongs to the loop of the thread it was made in.
            asyncio.set_event_loop(runner.get_loop())
            try:
                while not self._ending.is_set():
                    self.step()
                    if self._broker is None:
                        self._ending.wait(1)
            finally:
                self._let_go()
                self._save()

    def step(self) -> None:
        """One turn: about a second while connected, and no time while waiting to try again."""
        self._hub.turn()
        self._safely(self._turn)
        self._safely(self._keep_hours)  # by itself, as a turn that fails has hours to keep too

    def _safely(self, work: Callable[[], None]) -> None:
        """Pause when it fails, so that the thread goes on."""
        try:
            work()
        except (BrokerUnavailable, BrokerRefused) as error:
            self._pause(str(error))
        except (Exception, asyncio.CancelledError) as error:
            # Only its type and place, because its text can hold account numbers or amounts.
            place = traceback.extract_tb(error.__traceback__)[-1]
            log.error("%s at %s:%s", type(error).__name__, place.filename, place.lineno)
            self._pause(WENT_WRONG)

    def _turn(self) -> None:
        is_first = self._counted_to is None
        self._count()
        if is_first:
            self._show_the_stored_one()
        if self._broker is None and (self._try_at is None or self._now() >= self._try_at):
            self._connect()
        if self._broker is not None:
            self._read(self._broker)
        if self._saved_at is None or self._now() - self._saved_at >= SAVE_EVERY:
            self._save()

    def _show_the_stored_one(self) -> None:
        _, stored = self._ask_store(self._store.last_snapshot)
        if stored is not None and stored.get("version") == VERSION:
            self._hub.put(paused(stored, CONNECTING))
            self._last = stored  # only once it has proved readable

    def _connect(self) -> None:
        self._broker = broker = self._make_broker()
        broker.connect()
        self._accounts = list(broker.accounts())  # a copy, as the library empties its own
        self._count()
        self._is_connected = True
        self._connected_at = self._whole_at = self._now()
        self._awake_at = self._connected_at, self._monotonic()
        self._report_from = None  # the accounts may be others now, so look at the report again
        _, names = self._ask_store(self._store.names)
        self._names = (names or {}) | self._names
        if self._last is None:
            self._hub.say(WAITING)

    def _read(self, broker: Broker) -> None:
        broker.listen(1)
        facts = []
        for account in self._accounts:
            # TWS can be slow about each of these, so count the time after each.
            broker.follow_profit(account)
            self._count()
            asked = self._now()
            facts.append(broker.facts(account))
            self._whole_at += self._now() - asked  # a slow answer isn't a missing one
            self._count()
        now = self._now()
        self._check_awake(now)
        if None in facts:
            if now - self._whole_at >= WHOLE_WITHIN:
                self._show_paused(NOT_WHOLE)
            return

        self._whole_at = now
        self._read_report()
        # TWS only knows the last seven days' trades.
        facts = [
            replace(f, openings=(*f.openings, *self._opened.get(f.account, ()))) for f in facts
        ]
        facts = self._with_names(facts)
        facts = self._ask_markets(lambda markets: _with_greeks(facts, markets), facts)
        if not is_open(now):
            facts = [settled(f) for f in facts]
        today = now.astimezone(NEW_YORK).date()
        book = build(facts, today)
        if not book.account["doubts"]:
            self._doubted_at = None
        else:
            self._doubted_at = self._doubted_at or now
            if now - self._doubted_at < DOUBT_LASTS:
                return
        is_new = now - self._connected_at < DAY_WITHIN
        if is_new and self._last is not None and book.account["day"] is None:
            return
        day = today if is_trading_day(today) else session_day(now)
        reported = _reported(self._report, day, book, today.year)
        parts = []
        for a, own in apart(facts, today):
            its = [r for r in self._report if r.account == a.account]
            parts.append(Part(a.kind, own, *_reported(its, day, own, today.year)))

        def put_together(markets: Markets | None) -> dict:
            line, paid_from, made = reported
            return assemble(
                book,
                line,
                dates_ahead(facts, today, markets and markets.dividends()),
                last_moment(now),
                today,
                "live",  # the account window and the profit feed are TWS's own, and never delayed
                paid_from=paid_from,
                realised=made,
                markets=markets,
                parts=parts,
            )

        self._last = self._ask_markets(put_together, None) or put_together(None)
        self._is_saved = False
        self._hub.put(self._last)

    def _with_names(self, facts: list[AccountFacts]) -> list[AccountFacts]:
        """Names that TWS didn't give this time, from an earlier one. Without its name a fund may
        be leveraged, so it would drop out of the exposure."""
        given = {h.con_id: (h.long_name, h.stock_type) for f in facts for h in f.holdings}
        new = {i: name for i, name in given.items() if name[0] and self._names.get(i) != name}
        if new:
            self._names |= new
            self._ask_store(self._store.keep_names, new)

        def named(h: Holding) -> Holding:
            if h.long_name or h.con_id not in self._names:
                return h
            long_name, stock_type = self._names[h.con_id]
            return replace(h, long_name=long_name, stock_type=stock_type)

        return [replace(f, holdings=tuple(named(h) for h in f.holdings)) for f in facts]

    def _ask_markets[T](self, ask: Callable[[Markets], T], otherwise: T) -> T:
        """Whatever goes wrong with the prices, the account goes on without them."""
        if self._markets is None:
            return otherwise
        try:
            return ask(self._markets)
        except Exception as error:
            if not self._markets_failed:
                place = traceback.extract_tb(error.__traceback__)[-1]
                log.error("%s at %s:%s", type(error).__name__, place.filename, place.lineno)
            self._markets_failed = True
            return otherwise

    def _check_awake(self, now: datetime) -> None:
        """A Broker tells the age of its copies by a clock that stands still while the Mac sleeps,
        so after that they would pass for new ones. A slow TWS moves both clocks."""
        (then, ticks), self._awake_at = self._awake_at, (now, self._monotonic())
        awake = timedelta(seconds=self._awake_at[1] - ticks)
        if now - then - awake > ASLEEP:
            raise BrokerUnavailable(SLEPT)

    def _read_report(self) -> None:
        """Ask the store for IBKR's daily report again, only when there is a newer one."""
        _, fetched = self._ask_store(self._store.report_fetched)
        if fetched is None or fetched == self._report_from:
            return
        # The names first, so that a report kept in between can't be short of one of them.
        has_names, reported = self._ask_store(self._store.reported)
        has_report, report = self._ask_store(self._store.report)
        opened = {a: self._ask_store(self._store.openings, a) for a in self._accounts}
        if not (has_report and has_names and all(worked for worked, _ in opened.values())):
            return
        self._report_from = fetched
        self._opened = {account: found for account, (_, found) in opened.items()}

        # The same accounts as in the value beside it, or the line would jump at its last point.
        self._report = [a for a in report if a.account in self._accounts]
        if missing := set(self._accounts) - reported:
            self._report = []
            names = ", ".join(sorted(mask_account(a) for a in missing))
            if self._missing != (fetched, names):
                log.error(
                    "IBKR's daily report leaves out %s, so value over time isn't shown.", names
                )
            self._missing = fetched, names

    def _pause(self, problem: str) -> None:
        with suppress(Exception):  # it may be what went wrong, and has been logged
            self._count()
        self._is_connected = False
        self._let_go()
        self._doubted_at = None
        self._try_at = self._now() + self._retry
        self._show_paused(problem)

    def _show_paused(self, problem: str) -> None:
        if self._last is None:
            self._hub.say(problem)
        else:
            self._hub.put(paused(self._last, problem))

    def _let_go(self) -> None:
        broker, self._broker = self._broker, None
        if broker is not None:
            with suppress(Exception, asyncio.CancelledError):  # it may be the reason for the pause
                broker.disconnect()

    def _count(self) -> None:
        """Add the time since the last count to the market hours, as live or paused."""
        start, end = self._counted_to, self._now()
        self._counted_to = end
        if start is None or end - start > ASLEEP:
            return
        if seconds := _open_seconds(start, end):
            day = end.astimezone(NEW_YORK).date()
            live, paused_for = self._hours.get(day, (0, 0))
            if self._is_connected:
                live += seconds
            else:
                paused_for += seconds
            self._hours[day] = live, paused_for

    def _keep_hours(self) -> None:
        for day, (live, paused_for) in list(self._hours.items()):
            worked, _ = self._ask_store(self._store.add_hours, day, live, paused_for)
            if worked:
                del self._hours[day]

    def _save(self) -> None:
        if not self._is_saved:
            self._is_saved, _ = self._ask_store(self._store.keep_snapshot, self._last)
            self._saved_at = self._now()  # a failed one waits its minute too
            if self._is_saved:  # the largest thing the store is asked, so the rest works too
                self._store_failed = False

    def _ask_store(self, method: Callable[..., Any], *given: object) -> tuple[bool, Any]:
        """Whether it worked, and its answer. A store that fails, as with a full disk, doesn't stop
        the board. It is said once, until a snapshot can be saved again."""
        try:
            return True, method(*given)
        except sqlite3.Error as error:
            if not self._store_failed:
                log.error("The app can't use its data file (%s).", type(error).__name__)
            self._store_failed = True
            return False, None


def _reported(
    report: list[FlexAccount], day: date, book: Book, year: int
) -> tuple[list[dict], date | None, tuple[float, date] | None]:
    """What IBKR's daily report adds to a book: value over time with its first day, and this
    year's realized profit."""
    line = history(report, (day, book.account["value"]))
    return line, min(a.nav[0][0] for a in report) if line else None, realised(report, year)


def _with_greeks(facts: list[AccountFacts], markets: Markets) -> list[AccountFacts]:
    """Tells the market reader what is held, and takes what it knows of the options."""
    markets.hold([h for f in facts for h in f.holdings])
    greeks = markets.greeks()

    def filled(h: Holding) -> Holding:
        if h.con_id not in greeks:
            return h
        delta, theta, under = greeks[h.con_id]
        return replace(h, delta=delta, theta=theta, under=under)

    return [replace(f, holdings=tuple(filled(h) for h in f.holdings)) for f in facts]


def _open_seconds(start: datetime, end: datetime) -> float:
    """How much of a short time was in the regular session."""
    hours = session_hours(end.astimezone(NEW_YORK).date())
    if hours is None:
        return 0
    opens, closes = hours
    return max(0, (min(end, closes) - max(start, opens)).total_seconds())
