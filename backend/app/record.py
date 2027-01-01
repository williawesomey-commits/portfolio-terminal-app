"""Fetches IBKR's daily report into the store. It has a finished day's figures the next morning."""

import logging
import sqlite3
import threading
import traceback
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from app import secrets
from app.broker.flex import FlexAccount, FlexClient, FlexError, parse
from app.market_days import NEW_YORK
from app.secrets import KeychainError
from app.settings import SAVE_SECRETS
from app.store import Store
from app.values import mask_text

log = logging.getLogger(__name__)

READY_AT = 6  # o'clock in New York
TUESDAY, SATURDAY = 1, 5
LOOK_EVERY = 60  # seconds
TRY_AGAIN = timedelta(hours=1)


class FlexReports:
    """The two saved Flex reports, each fetched at most once, even if that fails."""

    def __init__(self, client: FlexClient, activity_id: str, confirms_id: str) -> None:
        self._client = client
        self._ids = {"daily activity": activity_id, "trade confirmations": confirms_id}
        self._got: dict[str, list[FlexAccount] | Exception] = {}

    def activity(self) -> list[FlexAccount]:
        return self._report("daily activity")

    def confirms(self) -> list[FlexAccount]:
        return self._report("trade confirmations")

    def _report(self, name: str) -> list[FlexAccount]:
        if not self._ids[name]:
            raise FlexError(f"No query ID is saved for {name}, so run {SAVE_SECRETS} to save it.")
        if name not in self._got:
            try:
                self._got[name] = parse(self._client.fetch(self._ids[name]))
            except (FlexError, KeychainError) as error:
                self._got[name] = error
        got = self._got[name]
        if isinstance(got, Exception):
            raise got
        return got


def saved_flex() -> FlexReports | None:
    """The reports set up in the Keychain, or None if nothing has been saved yet."""
    token, activity, confirms = (
        bool(secrets.read(secrets.FLEX_TOKEN)),
        secrets.read(secrets.ACTIVITY_QUERY),
        secrets.read(secrets.CONFIRMS_QUERY),
    )
    if not (token or activity or confirms):
        return None
    return FlexReports(FlexClient(lambda: secrets.read(secrets.FLEX_TOKEN)), activity, confirms)


def due(fetched: datetime | None, now: datetime) -> bool:
    """Never fetched, or not since the latest 6:00 in New York on a Tuesday to Saturday."""
    if fetched is None:
        return True
    ready = now.astimezone(NEW_YORK).replace(hour=READY_AT, minute=0, second=0, microsecond=0)
    while ready > now or not TUESDAY <= ready.weekday() <= SATURDAY:
        ready -= timedelta(days=1)
    return fetched < ready


class RecordKeeper(threading.Thread):
    """Keeps the store's daily report up to date. Without one set up, it does nothing."""

    def __init__(
        self,
        store: Store,
        load_flex: Callable[[], FlexReports | None] = saved_flex,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        # A daemon, because IBKR can take minutes to prepare a report.
        super().__init__(name="record keeper", daemon=True)
        self._store = store
        self._load_flex = load_flex
        self._now = now
        self._ending = threading.Event()
        self._try_at: datetime | None = None
        self._said: str | None = None  # why the last try failed

    def stop(self) -> None:
        """Nothing is kept after this, even if a report is on its way."""
        self._ending.set()

    def run(self) -> None:
        while not self._ending.is_set():
            self.step()
            self._ending.wait(LOOK_EVERY)

    def step(self) -> None:
        """Fetch the report if it is due. A failure keeps the old one."""
        now = self._now()
        if self._try_at is not None and now < self._try_at:
            return
        try:
            if not due(self._store.report_fetched(), now):
                return
            self._try_at = now + TRY_AGAIN  # unless it works, or if nothing is set up
            reports = self._load_flex()  # a new one, because each keeps what it fetched
            if reports is None:
                return
            accounts = reports.activity()
            if self._ending.is_set():
                return
            self._store.keep_report(accounts, now)
            self._try_at = self._said = None
        except (FlexError, KeychainError) as error:
            self._say(mask_text(str(error)))
        except sqlite3.Error as error:
            self._say(f"The app can't use its data file ({type(error).__name__}).")
        except Exception as error:
            # Only its type and place, because its text can hold the token or an account number.
            place = traceback.extract_tb(error.__traceback__)[-1]
            self._say(f"{type(error).__name__} at {place.filename}:{place.lineno}")

    def _say(self, why: str) -> None:
        """Once for each reason. The token travels in the address, so never a library's error."""
        self._try_at = self._now() + TRY_AGAIN
        if why != self._said and not self._ending.is_set():
            log.error("The daily report wasn't fetched. %s", why)
        self._said = why
