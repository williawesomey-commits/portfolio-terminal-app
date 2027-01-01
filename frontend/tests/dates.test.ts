import { describe, expect, it } from 'vitest';
import { addTradingDays, isTradingDay, newYorkTime, sessionSlots, type YMD } from '../src/charts/calendar';
import { clearStart, step } from '../src/charts/dates';

const midnight = (d: YMD): number => Date.parse(`${d}T00:00:00Z`) / 1000;
const iso = (t: number): string => new Date(t * 1000).toISOString().slice(0, 10);
const days = (from: YMD, to: YMD): YMD[] => { const out: YMD[] = []; for (let d = isTradingDay(from) ? from : addTradingDays(from, 1); d <= to; d = addTradingDays(d, 1)) out.push(d); return out; };
/** The bars whose step is at least this coarse. */
const named = (times: readonly number[], least: number, intraday = false): number[] => times.filter((t, k) => k > 0 && step(t, times[k - 1], intraday) >= least);

describe('where a chart starts', () => {
  const times = days('2025-01-02', '2026-12-24').map(midnight);
  const before = (d: YMD, bars: number): number => times.indexOf(midnight(d)) - bars;
  it('is just after a date whose name the left edge would cut', () => {
    // At 2.2 px a bar only the quarters have room to be named.
    expect(iso(times[clearStart(times, before('2026-07-01', 3), 'Day', 2.2, 8)])).toBe('2026-07-02');
  });
  it('stays put when the date there is not named, or stands clear of the edge', () => {
    for (const from of [before('2026-06-01', 3), before('2026-07-01', 20)]) expect(clearStart(times, from, 'Day', 2.2, 8)).toBe(from);
  });
  it('minds the months once there is room for them', () => {
    expect(iso(times[clearStart(times, before('2026-06-01', 2), 'Day', 5, 8)])).toBe('2026-06-02');
  });
});

describe('the dates a chart names', () => {
  it('are quarters on a long daily chart', () => {
    expect(named(days('2025-12-15', '2026-12-24').map(midnight), 64).map(iso)).toEqual(['2026-01-02', '2026-04-01', '2026-07-01', '2026-10-01']);
  });
  it('are every second, fourth or twentieth year when one a year is too many, each a part of the one before', () => {
    const years = Array.from({ length: 12 }, (_, k) => midnight(`${2015 + k}-01-02`));
    expect(named(years, 74).map(iso).map((d) => d.slice(0, 4))).toEqual(['2016', '2018', '2020', '2022', '2024', '2026']);
    expect(named(years, 76).map(iso).map((d) => d.slice(0, 4))).toEqual(['2016', '2020', '2024']);
    expect(named(years, 78).map(iso).map((d) => d.slice(0, 4))).toEqual(['2020']);
  });
  it('are Mondays on an hourly chart, or the first open day of a week, but not beside the start of a month', () => {
    const hours = days('2026-11-13', '2026-12-24').flatMap((d) => sessionSlots(d, 60));
    // Nov 30 is the day before December starts, so only December is named.
    expect([...new Set(named(hours, 55, true).map(iso))]).toEqual(['2026-11-16', '2026-11-23', '2026-12-01', '2026-12-07', '2026-12-14', '2026-12-21']);
    const labour = days('2026-09-03', '2026-09-15').flatMap((d) => sessionSlots(d, 60));
    expect([...new Set(named(labour, 55, true).map(iso))]).toEqual(['2026-09-08', '2026-09-14']);
  });
  it('are half hours, and then every five minutes, on a one-minute chart', () => {
    const minutes = sessionSlots('2026-12-22', 1).slice(0, 61);
    const clocks = (least: number) => named(minutes, least, true).map((t) => (t - newYorkTime('2026-12-22', 9, 30)) / 60);
    expect(clocks(22)).toEqual([30, 60]);
    expect(clocks(21)).toEqual([5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60]);
  });
  it('are 13:00 in New York within a day, in winter and in summer', () => {
    for (const d of ['2026-12-22', '2026-07-01']) {
      const bars = [...sessionSlots(addTradingDays(d, -1), 5), ...sessionSlots(d, 5)];
      expect(named(bars, 33, true).filter((t) => t > newYorkTime(d, 0))).toEqual([newYorkTime(d, 9, 30), newYorkTime(d, 13)]);
    }
  });
});
