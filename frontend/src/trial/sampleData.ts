import { addTradingDays, dayNumber, isTradingDay, sessionSlots, type YMD } from '../charts/calendar';
import type { Bar } from '../charts/priceChart';

// Everything here is made up. The page labels it "Sample data".

/** The 20 trading days after Dec 21, 2026, written out by hand so that the page does not check the calendar with itself. */
export const NEXT_DAYS: readonly YMD[] = [
  '2026-12-22', '2026-12-23', '2026-12-24', '2026-12-28', '2026-12-29', '2026-12-30', '2026-12-31',
  '2027-01-04', '2027-01-05', '2027-01-06', '2027-01-07', '2027-01-08',
  '2027-01-11', '2027-01-12', '2027-01-13', '2027-01-14', '2027-01-15',
  '2027-01-19', '2027-01-20', '2027-01-21',
];

export const stamp = (d: YMD): number => dayNumber(d) * 86_400;
export const dateOf = (time: number): YMD => new Date(time * 1000).toISOString().slice(0, 10);

/** A repeatable stream of numbers from 0 to 1 (the mulberry32 method). */
export function random(seed: number): () => number {
  let state = seed;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 2 ** 32;
  };
}

/** Roughly bell-shaped, centred on 0. */
const noise = (next: () => number): number => next() + next() + next() - 1.5;

export function dailyBar(time: number, open: number, next: () => number): Bar {
  const close = open * (1 + 0.0004 + 0.018 * noise(next));
  return {
    time,
    open,
    close,
    high: Math.max(open, close) * (1 + 0.008 * next()),
    low: Math.min(open, close) * (1 - 0.008 * next()),
    volume: Math.round(1_000_000 * (0.6 + next())),
  };
}

export function dailyBars(last: YMD, count: number, seed: number): Bar[] {
  const dates: YMD[] = [];
  for (let d = isTradingDay(last) ? last : addTradingDays(last, -1); dates.length < count; d = addTradingDays(d, -1)) {
    dates.push(d);
  }
  const next = random(seed);
  let price = 40 + 60 * next();
  return dates.reverse().map((d) => {
    const bar = dailyBar(stamp(d), price, next);
    price = bar.close * (1 + 0.003 * noise(next));
    return bar;
  });
}

/** Weeks stamped with their last trading day. */
export function weeklyBars(daily: readonly Bar[]): Bar[] {
  const weeks = new Map<number, Bar>();
  for (const b of daily) {
    const week = Math.floor((b.time / 86_400 + 3) / 7);
    const w = weeks.get(week);
    weeks.set(week, {
      ...b,
      open: w?.open ?? b.open,
      high: Math.max(w?.high ?? b.high, b.high),
      low: Math.min(w?.low ?? b.low, b.low),
      volume: (w?.volume ?? 0) + b.volume,
    });
  }
  return [...weeks.values()];
}

/** One-minute bars that open and close each day where its daily bar does. */
export function minuteBars(daily: readonly Bar[], seed: number): Bar[] {
  const next = random(seed);
  return daily.flatMap((d) => {
    const slots = sessionSlots(dateOf(d.time), 1);
    const steps = slots.map(() => 0.0008 * d.open * noise(next));
    const drift = (d.close - d.open - steps.reduce((a, b) => a + b, 0)) / slots.length;
    let price = d.open;
    return slots.map((time, i) => {
      const open = price;
      price += steps[i] + drift;
      const reach = 0.0004 * d.open;
      return {
        time,
        open,
        close: price,
        high: Math.max(open, price) + reach * next(),
        low: Math.min(open, price) - reach * next(),
        volume: Math.round((d.volume / slots.length) * (0.5 + next())),
      };
    });
  });
}

/** The next live update of a bar that is still trading. */
export function nextTick(bar: Bar, next: () => number): Bar {
  const close = bar.close * (1 + 0.001 * noise(next));
  return {
    ...bar,
    close,
    high: Math.max(bar.high, close),
    low: Math.min(bar.low, close),
    volume: bar.volume + Math.round(2_000 * next()),
  };
}
