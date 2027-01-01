import { describe, expect, it } from 'vitest';
import { addTradingDays } from '../src/charts/calendar';
import { dailyBars, minuteBars, NEXT_DAYS, nextTick, random, stamp, weeklyBars } from '../src/trial/sampleData';

describe('sample data', () => {
  const daily = dailyBars('2026-12-23', 300, 7);

  it('is the same every time for one seed', () => {
    expect(dailyBars('2026-12-23', 300, 7)).toEqual(daily);
    expect(dailyBars('2026-12-23', 300, 8)).not.toEqual(daily);
  });
  it('has believable bars', () => {
    expect(daily).toHaveLength(300);
    expect(daily.at(-1)!.time).toBe(stamp('2026-12-23'));
    for (const b of [...daily, ...minuteBars(daily.slice(-2), 7)]) {
      expect(b.low).toBeGreaterThan(0);
      expect(b.low).toBeLessThanOrEqual(Math.min(b.open, b.close));
      expect(b.high).toBeGreaterThanOrEqual(Math.max(b.open, b.close));
    }
  });
  it('stamps each week with its last trading day', () => {
    const weeks = weeklyBars(daily);
    expect(weeks.slice(-5).map((w) => w.time)).toEqual(
      ['2026-11-27', '2026-12-04', '2026-12-11', '2026-12-18', '2026-12-23'].map(stamp),
    );
    expect(weeks.at(-1)!.close).toBe(daily.at(-1)!.close);
  });
  it('has minutes that start and end the day where the daily bar does', () => {
    const minutes = minuteBars(daily.slice(-2), 7);
    expect(minutes).toHaveLength(780);
    expect(minutes[390].open).toBeCloseTo(daily.at(-1)!.open);
    expect(minutes[779].close).toBeCloseTo(daily.at(-1)!.close);
  });
  it('ticks inside the same bar', () => {
    const last = daily.at(-1)!;
    const next = nextTick(last, random(1));
    expect(next).toMatchObject({ time: last.time, open: last.open });
    expect(next.high).toBeGreaterThanOrEqual(next.close);
    expect(next.low).toBeLessThanOrEqual(next.close);
  });
  it('lists the next trading days by hand, and the calendar agrees', () => {
    expect(NEXT_DAYS).toEqual(NEXT_DAYS.map((_, i) => addTradingDays('2026-12-21', i + 1)));
    expect(NEXT_DAYS).toHaveLength(20);
  });
});
