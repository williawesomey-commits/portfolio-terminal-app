"""What each dividend took off a share's price. Pure.

IBKR has two daily series: one adjusted for splits, and one for splits and dividends. They only
part on ex-dividend days, so those days and the size of each step are all that is kept. A step is a
proportion, so a later split leaves it as it is, and today's price needs none.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from itertools import pairwise

from app.broker.ibkr import Bar
from app.market_days import NEW_YORK, OPENS
from app.markets.history import DAY, finished, finished_at, is_like_a_split, last_weekday
from app.markets.quotes import HELD_BACK

WITH_DIVIDENDS = "ADJUSTED_LAST"  # IBKR's name for that series
# IBKR's rounding moves the proportion by up to 2 millionths, and its smallest dividends by 30.
NOISE = 1e-5
MOST_MISSING = 5  # days in between that only the plain one has

Step = tuple[int, float]  # the ex-day, as in Bar.time, and what earlier closes are multiplied by


def steps_between(
    plain: Sequence[Bar], adjusted: Sequence[Bar], asked: datetime
) -> list[Step] | None:
    """The oldest first. None when the two don't belong together, which says nothing of dividends.

    `asked` is when both were asked for. The day that was still moving then isn't compared.
    """
    whole = {b.time: b.close for b in finished(adjusted, asked) if b.close}
    days = [b for b in finished(plain, asked) if b.close]
    both = [(b.time, whole[b.time] / b.close) for b in days if b.time in whole]
    is_all = len(both) > 1 and both[0][0] == days[0].time and both[-1][0] == days[-1].time
    if not is_all or len(days) - len(both) > MOST_MISSING:
        return None
    last = both[-1][0]
    # Whatever is off the last whole day belongs to the next one: today, or the day still to come.
    today = datetime.combine(asked.astimezone(NEW_YORK).date(), time(), UTC)
    soon = max(last + DAY, int(today.timestamp()))
    after = next((b.time for b in plain if b.time > last), soon)
    steps = []
    for (_, before), (day, now) in pairwise([*both, (after, 1.0)]):
        step = before / now
        if step > 1 + NOISE or is_like_a_split(step):
            return None
        if step < 1 - NOISE:
            steps.append((day, step))
    return steps


def first_check(day: date) -> datetime:
    """From when IBKR's answer has a dividend that came off on this day."""
    return datetime.combine(day, OPENS, NEW_YORK) + HELD_BACK


def last_check(now: datetime) -> datetime:
    """When IBKR should last have been asked for the steps: once in each session, when
    its first late price can have come, and once after it. Every weekday counts as one, because
    Toronto can trade while New York is closed."""
    today = now.astimezone(NEW_YORK).date()
    day = last_weekday(today)
    first = first_check(day)
    if now >= finished_at(day):
        return finished_at(day)
    return first if now >= first else finished_at(last_weekday(day - timedelta(1)))
