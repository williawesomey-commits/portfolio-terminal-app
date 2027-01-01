"""The thread that follows prices, candles and option figures, on a connection to TWS of its own.

What to ask for next is decided in plan.py, and what a quote is in quotes.py. A slow or refused
request here holds up nothing but the next one.
"""

import asyncio
import logging
import threading
import time
import traceback
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta

from app.broker.ibkr import (
    OTHER_LOGIN,
    Broker,
    BrokerRefused,
    BrokerUnavailable,
    QuoteValues,
    contract_for,
    from_known,
    held_share,
    known_option,
)
from app.market_days import NEW_YORK, session_day
from app.markets.dividends import WITH_DIVIDENDS, steps_between
from app.markets.history import (
    ALL,
    FRAMES,
    cut,
    day_of,
    finished,
    merge,
    was_rewritten,
)
from app.markets.memory import Memory
from app.markets.plan import (
    AGAIN,
    ASKED_WITHIN,
    RECENT_NAME,
    Ask,
    Chart,
    Watching,
    is_meant,
    marks_due,
    next_ask,
    shares_held,
    to_stream,
)
from app.markets.quotes import Running, figures_of, last_sure, mark_of, price_of
from app.markets.shared import Markets
from app.store import Store
from app.values import mask_text

__all__ = ["CLIENT_ID", "MarketReader", "Markets", "Watching"]

log = logging.getLogger(__name__)

CLIENT_ID = 18
WENT_WRONG = "Something went wrong with the prices, so the app will try again."
SLEPT = "This Mac was asleep. Asking for prices again."
ASLEEP = timedelta(seconds=60)
NEXT_LOOK_UP = timedelta(minutes=1)  # after one that TWS didn't answer, for any symbol
LATE = timedelta(minutes=5)  # before the same thing is asked for again
REFUSED = timedelta(hours=1)
DIVIDENDS = "456"  # IBKR's number for them
DIVIDEND_WITHIN = timedelta(seconds=60)  # while the share's price goes on beside it
LET_GO = timedelta(seconds=2)  # how long that price may stop for it
NEXT_DIVIDEND = timedelta(hours=3)  # after none came
NO_SUCH_SYMBOL = 200


@dataclass
class _Dividend:
    """The one being asked about. ib_async has one stream for a contract, and what that wasn't asked
    for never comes, so the share's price is asked for again together with its dividends."""

    symbol: str
    since: datetime
    at_listing: bool = False  # on the listing exchange alone, so its price isn't the share's
    has_price: bool = False  # the share's own comes too


class MarketReader(threading.Thread):
    """Without TWS, what is stored stays and gets old."""

    def __init__(
        self,
        markets: Markets,
        store: Store,
        make_broker: Callable[[], Broker] = Broker,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),  # goes on while the Mac sleeps
        retry: float = 15,
        monotonic: Callable[[], float] = time.monotonic,  # stands still while the Mac sleeps
    ) -> None:
        super().__init__(name="market reader", daemon=True)
        self._markets = markets
        self._store = store
        self._make_broker = make_broker
        self._now = now
        self._monotonic = monotonic
        self._retry = timedelta(seconds=retry)
        self._ending = threading.Event()
        self._memory = Memory(markets, store, now, self._ending)

        self._broker: Broker | None = None  # None while waiting to try again
        self._try_at: datetime | None = None
        self._awake_at: tuple[datetime, float] | None = None  # by both clocks
        self._said: str | None = None  # why it last paused

        self._watching = Watching()  # set by other threads, always whole
        self._is_busy = False  # there was something to ask for in the last turn

        self._latest: dict[str | int, QuoteValues] = {}  # by symbol, or an option's id
        self._late: dict[str, bool] = {}  # whether a US share's prices come 15 minutes late
        self._options: frozenset[int] = frozenset()  # those followed
        self._options_since: datetime | None = None
        self._marked: date | None = None  # the last session whose option prices are saved
        self._taken_at: datetime | None = None  # when prices were asked for again after a login
        self._dividend: _Dividend | None = None

    def watch(self, what: Watching) -> None:
        """What the open board shows from now on. Any thread may say so."""
        self._watching = what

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

    def step(self) -> None:
        """One turn: the latest prices, then at most one request."""
        try:
            self._turn()
        except (BrokerUnavailable, BrokerRefused) as error:
            self._pause(str(error))
        except (Exception, asyncio.CancelledError) as error:
            # Only its type and place, because its text can hold what is held.
            place = traceback.extract_tb(error.__traceback__)[-1]
            log.error("%s at %s:%s", type(error).__name__, place.filename, place.lineno)
            self._pause(WENT_WRONG)

    def _turn(self) -> None:
        self._memory.recall(self._watching)
        if self._broker is None and (self._try_at is None or self._now() >= self._try_at):
            self._broker = broker = self._make_broker()
            broker.connect(client_id=CLIENT_ID)
            self._awake_at = self._now(), self._monotonic()
        if self._broker is not None:
            self._read(self._broker)

    def _read(self, broker: Broker) -> None:
        broker.listen(0.05 if self._is_busy else 1)
        self._check_awake()
        self._follow(broker)
        self._hear_dividend(broker)
        self._save_marks(broker)
        self._memory.notes.to_check = self._markets.to_check()
        known = self._memory
        ask = next_ask(known.notes, known.charts, known.watching, known.holdings, self._now())
        if self._dividend and ask and ask.what == "dividend":
            ask = None  # one at a time
        self._is_busy = ask is not None
        if ask is not None and not self._ending.is_set():
            if self._dividend and not self._dividend.has_price:
                self._end_dividend(broker, LATE)  # this request could take a minute
            self._carry_out(broker, ask)

    def _check_awake(self) -> None:
        """As the account reader's: what was read before a sleep would pass for new."""
        (then, ticks), self._awake_at = self._awake_at, (self._now(), self._monotonic())
        now, awake = self._awake_at[0], timedelta(seconds=self._awake_at[1] - ticks)
        if now - then - awake > ASLEEP:
            raise BrokerUnavailable(SLEPT)

    def _pause(self, problem: str) -> None:
        self._let_go()
        self._try_at = self._now() + self._retry
        self._options, self._options_since = frozenset(), None
        self._dividend = None  # it wasn't answered, so it is asked for again
        self._markets.pause(mask_text(problem))
        if problem != self._said and not self._ending.is_set():
            log.error("No prices are coming. %s", mask_text(problem))
        self._said = problem

    def _let_go(self) -> None:
        broker, self._broker = self._broker, None
        if broker is not None:
            with suppress(Exception, asyncio.CancelledError):  # it may be the reason for the pause
                broker.disconnect()

    # prices

    def _follow(self, broker: Broker) -> None:
        """Follow what is wanted, and hand over the latest of it."""
        watching, holdings = self._memory.watching, self._memory.holdings
        known = self._memory.notes.contracts
        options = {h.con_id: h for h in self._memory.holdings if h.is_option}
        wanted = {
            name: from_known(
                known[name]
                if isinstance(name, str)
                else known_option(name, options[name].symbol, options[name].kind)
            )
            for name in to_stream(watching, holdings, known)
        }
        ticks, elsewhere = {}, None
        if self._dividend and self._dividend.symbol in wanted:
            symbol = self._dividend.symbol
            ticks[symbol] = DIVIDENDS
            if self._dividend.at_listing:
                elsewhere = symbol
                wanted[symbol] = from_known(replace(known[symbol], exchange=known[symbol].primary))
        now = self._now()
        is_taken = any(q.note == OTHER_LOGIN for q in self._latest.values())
        if is_taken and (self._taken_at is None or now - self._taken_at >= AGAIN):
            broker.watch({})  # they may not begin again by themselves
            self._taken_at = now
        broker.watch(wanted, ticks)
        followed = frozenset(name for name in wanted if name in options)
        if not followed <= self._options or self._options_since is None:
            self._options_since = now
        self._options = followed

        self._latest = latest = broker.watched()
        session = session_day(now)
        quotes = {name: q for name, q in latest.items() if isinstance(name, str)}
        any_heard = max((q.heard_at for q in quotes.values() if q.heard_at), default=None)
        farms = broker.farms_whole_since()
        prices = {
            s: price_of(q, session, last_sure(q, any_heard, farms))
            for s, q in quotes.items()
            if s != elsewhere
        }
        greeks = {
            name: figures_of(q, last_sure(q, any_heard, farms))
            for name, q in latest.items()
            if name in options
        }
        self._late = {
            name: q.kind.startswith("Delayed") if q.kind else self._late.get(name, False)
            for name, q in quotes.items()
            if (known[name].kind, known[name].currency) == ("STK", "USD")
        }
        heard_us = [q.heard_at for s, q in quotes.items() if s in self._late and q.is_current]
        arrived = [q.heard_at for q in latest.values() if q.heard_at and (q.is_current or q.greeks)]
        if any(q.note == OTHER_LOGIN for q in latest.values()):
            self._markets.pause(OTHER_LOGIN)
        elif arrived:
            self._markets.hear(
                {s: p for s, p in prices.items() if p},
                {i: g for i, g in greeks.items() if g},
                any(self._late.values()),
                max(arrived),
                max((at for at in heard_us if at), default=None),
            )
            self._said = None

    def _save_marks(self, broker: Broker) -> None:
        """Each held option's figures, once after every session."""
        now = self._now()
        session = session_day(now)
        options = {h.con_id: h for h in self._memory.holdings if h.is_option}
        if self._marked == session or not marks_due([*options.values()], self._options_since, now):
            return
        if any(q.note == OTHER_LOGIN for q in self._latest.values()):
            return
        worked, saved = self._memory.ask_store(self._store.option_marks, session)
        if worked and not saved:
            nothing, lost = QuoteValues(), broker.farms_lost_at()
            rows = [
                mark_of(h, self._latest.get(con_id, nothing), session, lost)
                for con_id, h in options.items()
            ]
            worked, _ = self._memory.ask_store(self._store.keep_option_marks, session, rows)
        if worked:
            self._marked = session

    # one request

    def _carry_out(self, broker: Broker, ask: Ask) -> None:
        now = self._now()
        chart = ask.symbol, ask.frame or ask.what
        work = {
            "contract": self._look_up,
            "days": self._ask_days,
            "candles": self._ask_candles,
            "steps": self._ask_steps,
            "dividend": self._ask_dividend,
        }
        try:
            work[ask.what](broker, ask, now)
        except BrokerRefused as refusal:
            if refusal.code is None:
                self._wait_longer(ask, chart)
            else:
                self._take_no(ask, chart, refusal)
        else:
            self._memory.notes.not_before.pop(chart, None)

    def _wait_longer(self, ask: Ask, chart: Chart) -> None:
        """TWS didn't answer in time, which says nothing about the symbol."""
        now = self._now()
        self._memory.notes.not_before[chart] = now + LATE
        if ask.what == "contract":
            self._memory.notes.look_ups_from = now + NEXT_LOOK_UP

    def _take_no(self, ask: Ask, chart: Chart, refusal: BrokerRefused) -> None:
        notes, now = self._memory.notes, self._now()
        today = now.astimezone(NEW_YORK).date()
        is_unknown = refusal.code == NO_SUCH_SYMBOL
        if ask.what == "steps":  # its price has nothing to do with that
            notes.not_before[chart] = now + REFUSED
        elif ask.what == "contract" and not is_unknown:
            self._wait_longer(ask, chart)
        elif ask.what == "contract" and ask.symbol in notes.contracts:
            notes.not_before[chart] = now + REFUSED  # the one remembered goes on
        elif ask.what == "contract" or (is_unknown and notes.looked_up.get(ask.symbol) == today):
            notes.refused[ask.symbol] = today, str(refusal)
            notes.contracts.pop(ask.symbol, None)
            notes.looked_up.pop(ask.symbol, None)
            self._memory.tell_known()
        elif is_unknown:  # a contract remembered from another day may be over: look it up again
            notes.looked_up.pop(ask.symbol, None)
            notes.not_before[chart] = now + REFUSED
        elif ask.what == "dividend":
            notes.asked[chart] = now
        else:
            # Its price isn't shown until this is answered, so that can't wait an hour.
            is_held_back = ask.what == "days" and ask.symbol in notes.to_check
            notes.not_before[chart] = now + (LATE if is_held_back else REFUSED)
            self._markets.say(ask.symbol, ask.frame, mask_text(str(refusal)))

    def _look_up(self, broker: Broker, ask: Ask, now: datetime) -> None:
        notes, today = self._memory.notes, now.astimezone(NEW_YORK).date()
        held = shares_held(self._memory.watching, self._memory.holdings)
        try:
            con_id = held.get(ask.symbol)
            wanted = held_share(con_id) if con_id else contract_for(ask.symbol)
        except BrokerRefused as refusal:  # the app's own, without asking
            raise BrokerRefused(str(refusal), NO_SUCH_SYMBOL) from None
        known = broker.look_up(wanted)
        if not is_meant(ask.symbol, known, held):
            raise BrokerRefused("IBKR answered with another contract.")
        for chart in [key for key in notes.not_before if key[0] == ask.symbol]:
            del notes.not_before[chart]
        notes.contracts[ask.symbol], notes.looked_up[ask.symbol] = known, today
        notes.refused.pop(ask.symbol, None)
        notes.look_ups_from = None
        self._memory.ask_store(self._store.keep_contract, ask.symbol, known, today)
        self._memory.tell_known()

    def _ask_days(self, broker: Broker, ask: Ask, now: datetime) -> None:
        symbol, chart = ask.symbol, (ask.symbol, "Day")
        contract = from_known(self._memory.notes.contracts[symbol])
        new = broker.bars(contract, ask.duration, FRAMES["Day"][1])
        self._memory.notes.asked[chart] = now
        done = finished(new, now)
        kept = self._memory.bars.get(chart, [])
        if ask.duration != ALL and was_rewritten(kept, new):
            self._memory.start_again(symbol)
            return
        if ask.duration == ALL:
            done = done or kept
        self._memory.keep(symbol, "Day", merge(kept, done) if ask.duration != ALL else done)
        self._memory.show(symbol, "Day", now)
        session = session_day(now)
        for bar in new:
            if day_of(bar) == session and bar.close is not None:
                self._markets.run_on(symbol, Running(bar, now))

    def _ask_candles(self, broker: Broker, ask: Ask, now: datetime) -> None:
        chart = ask.symbol, ask.frame
        recent = [at for at in self._memory.notes.candles_asked if now - at < ASKED_WITHIN]
        self._memory.notes.candles_asked = [*recent, now]  # whatever comes of it
        self._memory.ask_store(self._store.note_asked, now)
        contract = from_known(self._memory.notes.contracts[ask.symbol])
        new = broker.bars(contract, ask.duration, FRAMES[ask.frame][1])
        self._memory.notes.asked[chart] = now
        kept = self._memory.bars.get(chart, [])
        if ask.duration == RECENT_NAME and new and any(b.time == new[0].time for b in kept):
            new = new[1:]  # two hours can begin in the middle of the first
        self._memory.keep(*chart, cut(merge(kept, new), ask.frame))
        self._memory.show(*chart)

    def _ask_steps(self, broker: Broker, ask: Ask, now: datetime) -> None:
        """What dividends took off the price. Both series are asked for at once: those kept from
        before could have been corrected since, or split."""
        contract = from_known(self._memory.notes.contracts[ask.symbol])
        size = FRAMES["Day"][1]
        plain = broker.bars(contract, ask.duration, size)
        adjusted = broker.bars(contract, ask.duration, size, WITH_DIVIDENDS)
        steps = steps_between(plain, adjusted, now)
        if steps is None:
            raise BrokerRefused("IBKR's two series don't go together.", 0)  # so not at once again
        self._memory.keep_steps(ask.symbol, steps, now)

    def _ask_dividend(self, broker: Broker, ask: Ask, now: datetime) -> None:
        """Only asks. The answer can take long, so later turns listen for it."""
        if ask.symbol not in self._latest:
            raise BrokerRefused("TWS follows too many other prices.")  # so later, if there is room
        self._dividend = _Dividend(ask.symbol, now)
        self._follow(broker)

    def _hear_dividend(self, broker: Broker) -> None:
        asked = self._dividend
        if asked is None:
            return
        got, known = self._latest.get(asked.symbol), self._memory.notes.contracts.get(asked.symbol)
        if got is None or known is None:  # it isn't followed any more
            self._dividend = None
            return
        asked.has_price = not asked.at_listing and got.heard_at is not None
        waited = self._now() - asked.since
        # IBKR's docs: dividends sometimes only come from the listing exchange.
        can_ask_there = not asked.at_listing and known.primary not in ("", known.exchange)
        if got.next_dividend_date is not None:
            self._markets.pay(asked.symbol, (got.next_dividend_date, got.next_dividend))
            self._end_dividend(broker)
        elif got.has_dividends and not can_ask_there:
            self._markets.pay(asked.symbol, None)
            self._end_dividend(broker)
        elif not asked.has_price and waited >= LET_GO:
            self._end_dividend(broker, NEXT_DIVIDEND)
        elif got.has_dividends or waited >= DIVIDEND_WITHIN:
            if can_ask_there:
                self._dividend = _Dividend(asked.symbol, self._now(), at_listing=True)
                self._follow(broker)
            else:
                self._end_dividend(broker, NEXT_DIVIDEND)

    def _end_dividend(self, broker: Broker, again: timedelta | None = None) -> None:
        """Follow the price alone again. `again` is when to ask next, if there was no answer. Until
        then what was known stands."""
        chart, now = (self._dividend.symbol, "dividend"), self._now()
        if again is None:
            self._memory.notes.asked[chart] = now
        else:
            self._memory.notes.not_before[chart] = now + again
        self._dividend = None
        self._follow(broker)
