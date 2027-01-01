"""Price history: checking it, joining it up, and how much of it to ask for. Pure."""

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta

from app.broker.ibkr import CURRENCIES, Bar
from app.market_days import CLOSES, NEW_YORK, SATURDAY, is_trading_day, session_hours

# How far back each candle size goes, and what IBKR calls it.
FRAMES = {
    "1m": ("5 D", "1 min"),
    "5m": ("12 D", "5 mins"),
    "1h": ("45 D", "1 hour"),
    "Day": ("5 Y", "1 day"),
}
ALL = FRAMES["Day"][0]
MOST_DAYS = 365  # IBKR counts anything longer in years

CHECK_SPLIT = "Check for a split"
# Not 3 for 2, because real moves of that size happen.
SPLITS = [ratio for n in (2, 3, 4, 5, 10) for ratio in (n, 1 / n)]
NEAR_A_SPLIT = 0.06
SAME_CLOSE = 0.005  # two closes of one day further apart than this are not the same price

# In New York. By then shares, currencies and futures have all closed, the last two at 17:00, and
# the 15 minutes that IBKR holds back without a subscription have come.
DAY_IS_FINISHED = time(18)
DAY = 86_400


def clean(bars: Sequence[Bar], symbol: str, frame: str) -> tuple[list[Bar], str | None]:
    """The candles that can be used, and what is wrong with the rest, in a few words.

    Not for yields: one near zero can halve overnight.
    """
    if frame not in FRAMES:
        raise ValueError(f"{frame!r} is not one of the app's candle sizes")
    us_days = frame == "Day" and not has_own_holidays(symbol)
    usable: list[Bar] = []
    problem = None
    for bar in bars:
        if bar.close is None or (us_days and not is_trading_day(day_of(bar))):
            continue
        if frame != "Day" and _is_empty_after_the_close(bar, symbol):
            continue
        if usable and _looks_split(usable[-1], bar):
            usable, problem = [], CHECK_SPLIT
        usable.append(bar)
    return usable, problem


def _is_empty_after_the_close(bar: Bar, symbol: str) -> bool:
    """IBKR goes on with flat candles after an early close in Toronto. Nothing was traded in them.
    A currency has no volume at all, and a future trades on."""
    if bar.volume != 0 or symbol in CURRENCIES or symbol.endswith(".F"):
        return False
    at = datetime.fromtimestamp(bar.time, NEW_YORK)
    hours = session_hours(at.date())
    return hours is not None and hours[1].time() < CLOSES and at >= hours[1]


def _looks_split(before: Bar, bar: Bar) -> bool:
    if bar.open is None:
        return False
    return is_like_a_split(bar.open / before.close)


def is_like_a_split(jump: float) -> bool:
    return any(abs(jump / split - 1) <= NEAR_A_SPLIT for split in SPLITS)


def weekly(days: Sequence[Bar]) -> list[Bar]:
    """One candle for each week, stamped with its Monday even if that was a holiday."""
    weeks: dict[int, list[Bar]] = {}
    for bar in days:
        weeks.setdefault(bar.time - day_of(bar).weekday() * DAY, []).append(bar)
    return [
        Bar(
            time=monday,
            open=next((b.open for b in week if b.open is not None), None),
            high=max((b.high for b in week if b.high is not None), default=None),
            low=min((b.low for b in week if b.low is not None), default=None),
            close=week[-1].close,
            # A sum with a day missing would look like a quiet week.
            volume=None if any(b.volume is None for b in week) else sum(b.volume for b in week),
        )
        for monday, week in weeks.items()
    ]


def merge(kept: Sequence[Bar], new: Sequence[Bar]) -> list[Bar]:
    """Both, the oldest first. Where both have a candle, the new one wins."""
    by_time = {bar.time: bar for bar in (*kept, *new)}
    return [by_time[time] for time in sorted(by_time)]


def cut(bars: Sequence[Bar], frame: str) -> list[Bar]:
    """The last days of an intraday list, as many as FRAMES asks for."""
    most = int(FRAMES[frame][0].split()[0])
    dates = [datetime.fromtimestamp(b.time, NEW_YORK).date() for b in bars]
    kept = set(sorted(set(dates))[-most:])
    return [b for b, day in zip(bars, dates, strict=True) if day in kept]


def finished(days: Sequence[Bar], asked_at: datetime) -> list[Bar]:
    """The daily candles that were whole when IBKR was asked for them. Keep only these: half a day
    would pass for the final close. `asked_at` must say its time zone."""
    return [b for b in days if asked_at >= finished_at(day_of(b))]


def finished_at(day: date) -> datetime:
    return datetime.combine(day, DAY_IS_FINISHED, NEW_YORK)


def last_weekday(day: date) -> date:
    """That day itself, or the Friday before."""
    return day - timedelta(max(0, day.weekday() - SATURDAY + 1))


def last_day(days: Sequence[Bar]) -> date | None:
    """The last day with a close. Of finished() candles, this is ask_for()'s `kept_until`."""
    return next((day_of(b) for b in reversed(days) if b.close is not None), None)


def was_rewritten(kept: Sequence[Bar], new: Sequence[Bar]) -> bool:
    """Whether IBKR has changed the daily past since it was kept, as a split or a correction does.
    Then what is kept can't be joined to the new, and all of it has to be fetched again.

    `kept` must be finished() candles. With no day to compare, the past can't be trusted either.
    """
    if not kept or not new:
        return False
    before = {bar.time: bar.close for bar in kept if bar.close is not None}
    both = [(before[b.time], b.close) for b in new if b.time in before and b.close is not None]
    return not both or any(abs(now - was) > SAME_CLOSE * abs(was) for was, now in both)


def ask_for(kept_until: date | None, today: date, symbol: str) -> str | None:
    """How much daily history to ask IBKR for. None when no day is missing.

    `kept_until` is the last day kept after its close, from last_day(). `today` is New York's. The
    last kept day is asked for again, so that was_rewritten() can compare it.
    """
    if kept_until is None:
        return ALL
    after = [kept_until + timedelta(n) for n in range(1, (today - kept_until).days + 1)]
    weekdays = [day for day in after if day.weekday() < SATURDAY]
    if not any(has_own_holidays(symbol) or is_trading_day(day) for day in weekdays):
        return None
    # Two more: the last kept day, and tomorrow, which a currency or a future has a candle for from
    # the evening on. US holidays count too. One day too many does no harm, and one too few would.
    days = len(weekdays) + 2
    return f"{days} D" if days <= MOST_DAYS else ALL


def has_own_holidays(symbol: str) -> bool:
    """Whether it can trade while New York is closed: in Toronto, or as a currency."""
    return symbol.endswith(".TO") or symbol in CURRENCIES


def day_of(bar: Bar) -> date:
    return datetime.fromtimestamp(bar.time, UTC).date()
