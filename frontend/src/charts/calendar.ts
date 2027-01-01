// The US stock market calendar, worked out by rule so future years need no table.

/** A calendar date, `YYYY-MM-DD`. */
export type YMD = string;

const DAY = 86_400;
const HOUR = 3_600;

/** Whole-day closures that follow no rule, back to 1980, where the oldest price history starts. */
const EXTRA_CLOSURES: ReadonlySet<YMD> = new Set([
  '1980-11-04', // Election Day, for the last time
  '1985-09-27', // Hurricane Gloria
  '1994-04-27', // President Nixon
  '2001-09-11', // September 11, reopening on the 17th
  '2001-09-12',
  '2001-09-13',
  '2001-09-14',
  '2004-06-11', // President Reagan
  '2007-01-02', // President Ford
  '2012-10-29', // Hurricane Sandy
  '2012-10-30',
  '2018-12-05', // President Bush
  '2025-01-09', // President Carter
]);

/** Whole days since 1970-01-01, which was a Thursday. */
export const dayNumber = (d: YMD): number => Date.parse(`${d}T00:00:00Z`) / 1000 / DAY;
export const dayFromNumber = (n: number): YMD => new Date(n * DAY * 1000).toISOString().slice(0, 10);

const numberOf = (year: number, month: number, day: number): number => Date.UTC(year, month - 1, day) / 1000 / DAY;
/** 0 is Sunday. */
const weekday = (n: number): number => (((n + 4) % 7) + 7) % 7;

function nthWeekday(year: number, month: number, day: number, nth: number): number {
  const first = numberOf(year, month, 1);
  return first + ((day - weekday(first) + 7) % 7) + (nth - 1) * 7;
}

function lastWeekday(year: number, month: number, day: number): number {
  const last = numberOf(year, month + 1, 1) - 1;
  return last - ((weekday(last) - day + 7) % 7);
}

/** Easter Sunday, by the anonymous Gregorian method. */
function easter(year: number): number {
  const a = year % 19;
  const b = Math.floor(year / 100);
  const c = year % 100;
  const g = Math.floor((8 * b + 13) / 25);
  const h = (19 * a + b - Math.floor(b / 4) - g + 15) % 30;
  const l = (32 + 2 * (b % 4) + 2 * Math.floor(c / 4) - h - (c % 4)) % 7;
  const m = Math.floor((a + 11 * h + 22 * l) / 451);
  const n = h + l - 7 * m + 114;
  return numberOf(year, Math.floor(n / 31), (n % 31) + 1);
}

function observed(n: number): number {
  const day = weekday(n);
  return day === 6 ? n - 1 : day === 0 ? n + 1 : n;
}

function holidays(year: number): number[] {
  const newYear = numberOf(year, 1, 1);
  return [
    // A Saturday New Year's Day is not moved to the Friday, which belongs to the old year.
    weekday(newYear) === 0 ? newYear + 1 : newYear,
    ...(year >= 1998 ? [nthWeekday(year, 1, 1, 3)] : []), // Martin Luther King Jr. Day
    nthWeekday(year, 2, 1, 3), // Presidents' Day
    easter(year) - 2, // Good Friday
    lastWeekday(year, 5, 1), // Memorial Day
    ...(year >= 2022 ? [observed(numberOf(year, 6, 19))] : []), // Juneteenth
    observed(numberOf(year, 7, 4)),
    nthWeekday(year, 9, 1, 1), // Labor Day
    nthWeekday(year, 11, 4, 4), // Thanksgiving
    observed(numberOf(year, 12, 25)),
  ];
}

const EXTRA_NUMBERS = [...EXTRA_CLOSURES].map(dayNumber);

const isWeekend = (n: number): boolean => weekday(n) === 0 || weekday(n) === 6;
const yearOf = (n: number): number => new Date(n * DAY * 1000).getUTCFullYear();

/** The weekdays of one year that are not full trading days, and how many came before it. */
interface Year {
  closed: number[];
  early: number[];
  /** Running totals from the start of 1970, so negative for earlier years. */
  closedBefore: number;
  earlyBefore: number;
}

function makeYear(year: number): Year {
  const closed = [...holidays(year), ...EXTRA_NUMBERS.filter((n) => yearOf(n) === year)].filter((n) => !isWeekend(n));
  const early = [numberOf(year, 7, 3), nthWeekday(year, 11, 4, 4) + 1, numberOf(year, 12, 24)];
  return {
    closed,
    early: early.filter((n) => !isWeekend(n) && !closed.includes(n)),
    closedBefore: 0,
    earlyBefore: 0,
  };
}

const from1970: Year[] = [];
const before1970: Year[] = [];

function yearHolding(n: number): Year {
  const year = yearOf(n);
  while (from1970.length <= year - 1970) {
    const next = makeYear(1970 + from1970.length);
    const last = from1970.at(-1);
    if (last) {
      next.closedBefore = last.closedBefore + last.closed.length;
      next.earlyBefore = last.earlyBefore + last.early.length;
    }
    from1970.push(next);
  }
  while (before1970.length < 1970 - year) {
    const next = makeYear(1969 - before1970.length);
    const last = before1970.at(-1);
    next.closedBefore = (last?.closedBefore ?? 0) - next.closed.length;
    next.earlyBefore = (last?.earlyBefore ?? 0) - next.early.length;
    before1970.push(next);
  }
  return year >= 1970 ? from1970[year - 1970] : before1970[1969 - year];
}

function countUpTo(days: readonly number[], n: number): number {
  let count = 0;
  for (const day of days) if (day <= n) count++;
  return count;
}

// Running totals up to the end of a day. Only the difference between two of them means anything.
// They let a date decades away be looked up instead of walked to, which drawing does at every frame.

export function openDaysThrough(n: number): number {
  const year = yearHolding(n);
  const sinceMonday = weekday(n - 1);
  const weekdays = Math.floor((n - sinceMonday) / 7) * 5 + Math.min(sinceMonday + 1, 5);
  return weekdays - year.closedBefore - countUpTo(year.closed, n);
}

export function earlyClosesThrough(n: number): number {
  const year = yearHolding(n);
  return year.earlyBefore + countUpTo(year.early, n);
}

/** The first day on which a running total reaches `target`, looking outwards from `near`. */
export function dayReaching(total: (day: number) => number, target: number, near: number): number {
  let low = near;
  let high = near;
  for (let reach = 1; total(low) >= target; reach *= 2) low -= reach;
  for (let reach = 1; total(high) < target; reach *= 2) high += reach;
  while (high - low > 1) {
    const middle = Math.floor((low + high) / 2);
    if (total(middle) < target) low = middle;
    else high = middle;
  }
  return high;
}

function isOpen(n: number): boolean {
  return !isWeekend(n) && !yearHolding(n).closed.includes(n);
}

export function isTradingDay(d: YMD): boolean {
  return isOpen(dayNumber(d));
}

/** From a closed day, +1 is the next open day and -1 the one before. */
export function addTradingDays(d: YMD, n: number): YMD {
  if (n === 0) return d;
  const day = dayNumber(d);
  const target = n > 0 ? openDaysThrough(day) + n : openDaysThrough(day - 1) + n + 1;
  return dayFromNumber(dayReaching(openDaysThrough, target, day));
}

/** Signed count of the `addTradingDays` steps from `a` that do not go past `b`. */
export function tradingDaysBetween(a: YMD, b: YMD): number {
  const from = dayNumber(a);
  const to = dayNumber(b);
  // Each way, the day it starts on is not a step and the day it ends on is.
  return to >= from ? openDaysThrough(to) - openDaysThrough(from) : openDaysThrough(to - 1) - openDaysThrough(from - 1);
}

const newYork = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York',
  hourCycle: 'h23',
  year: 'numeric',
  month: 'numeric',
  day: 'numeric',
  hour: 'numeric',
});
const offsetCache = new Map<number, number>();

/** Seconds to add to UTC to get New York time. Clocks change on a whole UTC hour, so one answer serves the hour. */
export function newYorkOffset(ts: number): number {
  const hour = Math.floor(ts / HOUR);
  let offset = offsetCache.get(hour);
  if (offset === undefined) {
    const part: Record<string, number> = {};
    for (const { type, value } of newYork.formatToParts(hour * HOUR * 1000)) part[type] = Number(value);
    offset = Date.UTC(part.year, part.month - 1, part.day, part.hour) / 1000 - hour * HOUR;
    offsetCache.set(hour, offset);
  }
  return offset;
}

/** UTC seconds of a New York wall-clock time. Only for hours well away from the 2 am clock change. */
export function newYorkTime(d: YMD, hour: number, minute = 0): number {
  const wall = dayNumber(d) * DAY + hour * HOUR + minute * 60;
  return wall - newYorkOffset(wall + 5 * HOUR);
}

/** Regular hours in New York. */
export const OPENS = 9.5;
export const CLOSES = 16;
export const CLOSES_EARLY = 13;

export interface SessionHours {
  open: number;
  close: number;
}
const hoursCache = new Map<YMD, SessionHours | null>();

/** Regular trading hours in UTC seconds, or null on a closed day. */
export function sessionHours(d: YMD): SessionHours | null {
  let hours = hoursCache.get(d);
  if (hours === undefined) {
    const n = dayNumber(d);
    const closes = yearHolding(n).early.includes(n) ? CLOSES_EARLY : CLOSES;
    hours = isOpen(n) ? { open: newYorkTime(d, OPENS), close: newYorkTime(d, closes) } : null;
    hoursCache.set(d, hours);
  }
  return hours;
}

/**
 * UTC seconds of each regular-session bar start. After the open, bars start on the clock, which
 * only matters for hourly ones: 9:30, 10:00, 11:00. A feed that counts from 9:30 has as many bars.
 */
export function sessionSlots(d: YMD, minutes: number): number[] {
  const hours = sessionHours(d);
  if (!hours) return [];
  const step = minutes * 60;
  const slots = [hours.open];
  for (let t = (Math.floor(hours.open / step) + 1) * step; t < hours.close; t += step) slots.push(t);
  return slots;
}

/** The trading date an intraday time belongs to: from 8 pm in New York, the next trading day. */
export function tradeDate(ts: number): YMD {
  const local = ts + newYorkOffset(ts);
  const date = dayFromNumber(Math.floor(local / DAY));
  return local % DAY >= 20 * HOUR ? addTradingDays(date, 1) : date;
}
