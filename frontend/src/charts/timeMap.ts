import {
  addTradingDays,
  CLOSES,
  CLOSES_EARLY,
  dayFromNumber,
  dayNumber,
  dayReaching,
  earlyClosesThrough,
  isTradingDay,
  newYorkTime,
  openDaysThrough,
  OPENS,
  sessionHours,
  sessionSlots,
  tradeDate,
  tradingDaysBetween,
  type YMD,
} from './calendar';

/** Shortest to longest. */
export const TIMEFRAMES = ['1m', '5m', '15m', '30m', '1h', '1D', '1W', '1M'] as const;
export type Timeframe = (typeof TIMEFRAMES)[number];

/** A point in time that means the same on every chart. `ts` comes only from intraday bars. */
export interface Moment {
  date: YMD;
  ts: number | null;
}

const MINUTES: Partial<Record<Timeframe, number>> = { '1m': 1, '5m': 5, '15m': 15, '30m': 30, '1h': 60 };
const DAY = 86_400;

export const isIntraday = (tf: Timeframe): boolean => MINUTES[tf] !== undefined;

/** Seconds in one intraday bar, or 0 for daily and longer. */
const barSeconds = (tf: Timeframe): number => (MINUTES[tf] ?? 0) * 60;

// Daily and longer bars are stamped midnight UTC, which in New York is the evening before.
// So their date is always read from the UTC stamp and never through tradeDate().
const stampDate = (time: number): YMD => dayFromNumber(Math.floor(time / DAY));
const stampOf = (date: YMD): number => dayNumber(date) * DAY;

const mondayOf = (day: number): number => day - ((((day + 3) % 7) + 7) % 7);
const monthOf = (date: YMD): number => Number(date.slice(0, 4)) * 12 + Number(date.slice(5, 7)) - 1;
const firstOfMonth = (month: number): number =>
  Date.UTC(Math.floor(month / 12), ((month % 12) + 12) % 12, 1) / 1000 / DAY;

/** The first open day at or after `day`. */
function openFrom(day: number): YMD {
  const date = dayFromNumber(day);
  return isTradingDay(date) ? date : addTradingDays(date, 1);
}

/** How many of a day's `sessionSlots` have started by `ts`, without building the list. */
function slotsStarted(date: YMD, ts: number, step: number): number {
  const hours = sessionHours(date);
  if (!hours || ts < hours.open) return 0;
  return Math.floor(Math.min(ts, hours.close - 1) / step) - Math.floor(hours.open / step) + 1;
}

function slotAt(date: YMD, n: number, step: number): number {
  const { open } = sessionHours(date)!;
  return n === 0 ? open : (Math.floor(open / step) + n) * step;
}

/** How many regular bars a day has when it closes at `closes`. Clocks change by whole hours, so the season does not matter. */
const slotsUntil = (closes: number, step: number): number =>
  Math.ceil((closes * 3600) / step) - Math.floor((OPENS * 3600) / step);

/** Running total of regular bar starts up to the end of a day. */
function slotsThroughDay(day: number, step: number): number {
  const lost = slotsUntil(CLOSES, step) - slotsUntil(CLOSES_EARLY, step);
  return openDaysThrough(day) * slotsUntil(CLOSES, step) - earlyClosesThrough(day) * lost;
}

/** The same running total up to and including a time. */
function slotsThrough(ts: number, step: number): number {
  const date = tradeDate(ts);
  return slotsThroughDay(dayNumber(date) - 1, step) + slotsStarted(date, ts, step);
}

/** The nth regular bar start after `from`, or before it when `n` is negative. */
function stepSlots(from: number, n: number, step: number): number {
  const target = n > 0 ? slotsThrough(from, step) + n : slotsThrough(from - 1, step) + n + 1;
  const day = dayReaching((d) => slotsThroughDay(d, step), target, dayNumber(tradeDate(from)));
  return slotAt(dayFromNumber(day), target - slotsThroughDay(day - 1, step) - 1, step);
}

/**
 * Turns bar numbers into dates and back for one chart. It must hold every time point the chart
 * holds, empty ones included, so that its indexes are the chart's own.
 */
export class TimeMap {
  private times: number[] = [];
  /** What identifies each bar: its day, the Monday of its week, its month, or its start time. */
  private keys: number[] = [];

  constructor(
    readonly tf: Timeframe,
    times: readonly number[],
  ) {
    this.replace(times);
  }

  /** Take a whole new list. Whatever holds this map goes on with the new one. */
  replace(times: readonly number[]): void {
    for (let i = 1; i < times.length; i++) {
      if (times[i] <= times[i - 1]) throw new Error(`Bar ${i} is not later than the bar before it`);
    }
    this.times = [...times];
    this.keys = this.times.map((t) => this.keyOfTime(t));
  }

  get length(): number {
    return this.times.length;
  }

  /** Add a bar. The same bar again changes nothing, even if a week in progress has a new stamp. */
  append(time: number): void {
    const key = this.keyOfTime(time);
    const last = this.keys.at(-1);
    if (last !== undefined && key < last) throw new Error('A new bar cannot be earlier than the last one');
    if (key === last) return;
    this.times.push(time);
    this.keys.push(key);
  }

  timeAt(index: number): number {
    const { times, length } = this;
    if (length === 0) throw new Error('This chart has no bars');
    if (index >= 0 && index < length) return times[index];
    return index < 0 ? this.step(times[0], index) : this.step(times[length - 1], index - length + 1);
  }

  momentAt(index: number): Moment {
    const time = this.timeAt(index);
    return isIntraday(this.tf) ? { date: tradeDate(time), ts: time } : { date: stampDate(time), ts: null };
  }

  /** The bar that contains the moment. With `floor`, the bar before it when there is none. */
  indexOf(m: Moment, mode: 'exact' | 'floor' = 'exact'): number | null {
    if (this.length === 0) return null;
    const index = this.floorIndex(m);
    return mode === 'floor' || this.covers(index, m) ? index : null;
  }

  private covers(index: number, m: Moment): boolean {
    const time = this.timeAt(index);
    if (!isIntraday(this.tf)) return this.keyOfTime(time) === this.keyOfDate(m.date);
    return m.ts === null ? tradeDate(time) === m.date : m.ts < time + barSeconds(this.tf);
  }

  private floorIndex(m: Moment): number {
    const { keys, length } = this;
    // On intraday bars a bare date means its last bar, and the trading date ends at 8 pm in New York.
    const key = !isIntraday(this.tf) ? this.keyOfDate(m.date) : (m.ts ?? newYorkTime(m.date, 20) - 1);
    if (key < keys[0]) return -1 - this.barsBetween(key, keys[0] - 1);
    if (key > keys[length - 1]) return length - 1 + this.barsBetween(keys[length - 1], key);
    let low = 0;
    let high = length - 1;
    while (low < high) {
      const middle = Math.ceil((low + high) / 2);
      if (keys[middle] <= key) low = middle;
      else high = middle - 1;
    }
    return low;
  }

  private keyOfTime(time: number): number {
    return isIntraday(this.tf) ? time : this.keyOfDate(stampDate(time));
  }

  private keyOfDate(date: YMD): number {
    if (this.tf === '1M') return monthOf(date);
    return this.tf === '1W' ? mondayOf(dayNumber(date)) : dayNumber(date);
  }

  /** Calendar bars whose key is after `a`, up to and including `b`. */
  private barsBetween(a: number, b: number): number {
    if (b <= a) return 0;
    if (isIntraday(this.tf)) return slotsThrough(b, barSeconds(this.tf)) - slotsThrough(a, barSeconds(this.tf));
    if (this.tf === '1M') return b - a;
    return this.tf === '1W' ? Math.floor((b - a) / 7) : tradingDaysBetween(dayFromNumber(a), dayFromNumber(b));
  }

  /** The time `n` calendar bars away from a loaded one. */
  private step(time: number, n: number): number {
    if (isIntraday(this.tf)) return stepSlots(time, n, barSeconds(this.tf));
    const date = stampDate(time);
    if (this.tf === '1D') return stampOf(addTradingDays(date, n));
    if (this.tf === '1M') return stampOf(openFrom(firstOfMonth(monthOf(date) + n)));
    // Keep the weekday the feed stamps weeks with, unless the market is closed that day.
    const day = dayNumber(date) + 7 * n;
    return stampOf(isTradingDay(dayFromNumber(day)) ? dayFromNumber(day) : openFrom(mondayOf(day)));
  }
}

/** The last moment inside a bar, so that a shorter timeframe can find where the bar closes. */
export function barEnd(map: TimeMap, index: number): Moment {
  const start = map.momentAt(index);
  if (start.ts !== null) {
    return { date: start.date, ts: Math.min(start.ts + barSeconds(map.tf), map.timeAt(index + 1)) - 1 };
  }
  if (map.tf === '1W') return { date: dayFromNumber(mondayOf(dayNumber(start.date)) + 6), ts: null };
  if (map.tf === '1M') return { date: dayFromNumber(firstOfMonth(monthOf(start.date) + 1) - 1), ts: null };
  return start;
}

/** Empty bar times to put in front of `times`, so a short history can line up with a long one. */
export function padBefore(tf: Timeframe, times: readonly number[], from: YMD): number[] {
  if (times.length === 0) return [];
  const first = times[0];
  const pad: number[] = [];
  if (tf === '1W' || tf === '1M') {
    const map = new TimeMap(tf, [first]);
    for (let i = map.indexOf({ date: from, ts: null }, 'floor')!; i < 0; i++) pad.push(map.timeAt(i));
    return pad;
  }
  const lastDay = isIntraday(tf) ? tradeDate(first) : stampDate(first);
  for (let d = openFrom(dayNumber(from)); d <= lastDay; d = addTradingDays(d, 1)) {
    const slots = isIntraday(tf) ? sessionSlots(d, barSeconds(tf) / 60) : [stampOf(d)];
    for (const t of slots) if (t < first) pad.push(t);
  }
  return pad;
}
