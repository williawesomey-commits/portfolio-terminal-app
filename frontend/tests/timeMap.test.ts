import { describe, expect, it } from 'vitest';
import { addTradingDays, newYorkTime, sessionSlots, type YMD } from '../src/charts/calendar';
import { mapRange } from '../src/charts/link';
import { barEnd, padBefore, TimeMap } from '../src/charts/timeMap';

const stamp = (d: YMD) => Date.parse(`${d}T00:00:00Z`) / 1000;
/** The `count` trading days ending on `last`. */
const daysTo = (last: YMD, count: number): YMD[] =>
  Array.from({ length: count }, (_, i) => addTradingDays(last, i - count + 1));
const daily = (last: YMD, count: number) => new TimeMap('1D', daysTo(last, count).map(stamp));
const day = (date: YMD) => ({ date, ts: null });

describe('daily bars', () => {
  it('takes the date from the stamp, in winter and in summer', () => {
    // Midnight UTC is the evening before in New York, on either side of 8 pm.
    expect(daily('2026-12-23', 5).momentAt(4)).toEqual(day('2026-12-23'));
    expect(daily('2026-07-08', 5).momentAt(4)).toEqual(day('2026-07-08'));
  });

  it('gives one date a different index on a one-year and a ten-year chart, and each round-trips', () => {
    const one = daily('2026-12-23', 252);
    const ten = daily('2026-12-23', 2520);
    const a = one.indexOf(day('2026-06-17'))!;
    const b = ten.indexOf(day('2026-06-17'))!;
    expect(b - a).toBe(2520 - 252);
    expect(one.momentAt(a)).toEqual(day('2026-06-17'));
    expect(ten.momentAt(b)).toEqual(day('2026-06-17'));
  });

  it('steps past the last bar and before the first by trading day', () => {
    const map = daily('2026-12-21', 100);
    expect(map.timeAt(map.length - 1 + 20)).toBe(stamp(addTradingDays('2026-12-21', 20)));
    expect(map.momentAt(map.length - 1 + 20).date).toBe('2027-01-21');
    expect(map.indexOf(day('2027-01-21'))).toBe(119);
    expect(map.indexOf(day('2027-01-18'))).toBeNull(); // MLK Day
    expect(map.indexOf(day('2027-01-18'), 'floor')).toBe(map.indexOf(day('2027-01-15')));
    const first = map.momentAt(0).date;
    expect(map.indexOf(day(addTradingDays(first, -7)))).toBe(-7);
    expect(map.momentAt(-7).date).toBe(addTradingDays(first, -7));
  });

  it('keeps a date on its index while bars arrive across Christmas and a weekend', () => {
    const map = daily('2026-12-21', 100);
    const target = day('2027-01-12');
    const before = map.indexOf(target);
    const arrivals = ['2026-12-22', '2026-12-23', '2026-12-24', '2026-12-28', '2026-12-29', '2026-12-30', '2026-12-31', '2027-01-04', '2027-01-05', '2027-01-06'];
    for (const d of arrivals) {
      map.append(stamp(d));
      expect(map.indexOf(target)).toBe(before);
    }
    expect(map.length).toBe(110);
  });

  it('handles a missing bar', () => {
    const days = daysTo('2026-12-23', 20).filter((d) => d !== '2026-12-16');
    const map = new TimeMap('1D', days.map(stamp));
    expect(map.indexOf(day('2026-12-16'))).toBeNull();
    expect(map.indexOf(day('2026-12-16'), 'floor')).toBe(map.indexOf(day('2026-12-15')));
    expect(map.indexOf(day('2026-12-19'))).toBeNull(); // Saturday
    expect(map.indexOf(day('2026-12-19'), 'floor')).toBe(map.indexOf(day('2026-12-18')));
  });

  it('trusts a loaded bar over the calendar', () => {
    // Toronto trades on some US holidays.
    const map = new TimeMap('1D', ['2026-11-25', '2026-11-26', '2026-11-27'].map(stamp));
    expect(map.indexOf(day('2026-11-26'))).toBe(1);
  });
});

describe('append', () => {
  it('ignores the same bar, adds a later one and refuses an earlier one', () => {
    const map = daily('2026-12-22', 3);
    map.append(stamp('2026-12-22'));
    expect(map.length).toBe(3);
    map.append(stamp('2026-12-23'));
    expect(map.length).toBe(4);
    expect(() => map.append(stamp('2026-12-21'))).toThrow();
  });
  it('sees a re-stamped week as the same bar', () => {
    const map = new TimeMap('1W', [stamp('2026-12-18'), stamp('2026-12-22')]);
    map.append(stamp('2026-12-23'));
    expect(map.length).toBe(2);
    expect(map.timeAt(1)).toBe(stamp('2026-12-22'));
  });
  it('refuses times out of order', () => {
    expect(() => new TimeMap('1D', [stamp('2026-12-22'), stamp('2026-12-21')])).toThrow();
  });
});

describe('weekly and monthly bars', () => {
  it.each([
    ['Monday', ['2026-12-07', '2026-12-14', '2026-12-21']],
    ['Friday', ['2026-12-11', '2026-12-18', '2026-12-24']],
  ])('finds the week of a Wednesday when weeks are stamped %s', (_, stamps) => {
    const map = new TimeMap('1W', stamps.map(stamp));
    expect(map.indexOf(day('2026-12-09'))).toBe(0);
    expect(map.indexOf(day('2026-12-16'))).toBe(1);
    expect(map.indexOf(day('2026-12-23'))).toBe(2);
    expect(map.indexOf(day('2026-12-30'))).toBe(3);
    expect(map.indexOf(day('2026-12-02'))).toBe(-1);
    for (const i of [-3, -1, 0, 2, 3, 30]) expect(map.indexOf(map.momentAt(i))).toBe(i);
  });
  it('gives future weeks and months a day the market is open', () => {
    const weeks = new TimeMap('1W', [stamp('2027-01-04')]);
    expect(weeks.momentAt(1).date).toBe('2027-01-11');
    expect(weeks.momentAt(2).date).toBe('2027-01-19'); // Monday the 18th is MLK Day
    const months = new TimeMap('1M', [stamp('2026-11-30')]);
    expect(months.momentAt(2).date).toBe('2027-01-04');
  });
  it('matches months by year and month', () => {
    const map = new TimeMap('1M', ['2026-10-30', '2026-11-30', '2026-12-23'].map(stamp));
    expect(map.indexOf(day('2026-11-03'))).toBe(1);
    expect(map.indexOf(day('2027-02-10'))).toBe(4);
    for (const i of [-14, 0, 2, 15]) expect(map.indexOf(map.momentAt(i))).toBe(i);
  });
});

describe('intraday bars', () => {
  const minutes = new TimeMap('1m', ['2026-12-22', '2026-12-23', '2026-12-24'].flatMap((d) => sessionSlots(d, 1)));

  it('steps from the last minute of Dec 24 to the open on Dec 28', () => {
    const next = minutes.timeAt(minutes.length);
    expect(next).toBe(newYorkTime('2026-12-28', 9, 30));
    expect(minutes.momentAt(minutes.length)).toEqual({ date: '2026-12-28', ts: next });
    expect(minutes.timeAt(minutes.length + 390)).toBe(newYorkTime('2026-12-29', 9, 30));
    expect(minutes.timeAt(-1)).toBe(newYorkTime('2026-12-21', 15, 59));
    for (const i of [-1000, -391, -1, 0, 780, 989, 990, 1379, 1380, 5000]) {
      expect(minutes.indexOf(minutes.momentAt(i))).toBe(i);
    }
  });
  it('reads a date without a time as the last bar of that date', () => {
    expect(minutes.indexOf(day('2026-12-22'))).toBe(389);
    expect(minutes.indexOf(day('2026-12-24'))).toBe(989);
    expect(minutes.indexOf(day('2026-12-25'))).toBeNull();
    expect(minutes.indexOf(day('2026-12-25'), 'floor')).toBe(989);
    expect(minutes.indexOf(day('2026-12-28'))).toBe(989 + 390);
    expect(minutes.indexOf(day('2026-12-21'))).toBe(-1);
    expect(minutes.indexOf(day('2026-12-20'))).toBeNull();
    expect(minutes.indexOf(day('2026-12-20'), 'floor')).toBe(-391);
  });
  it('keeps a bare date on the closing bar while the session is still running', () => {
    const slots = sessionSlots('2026-12-23', 1);
    const map = new TimeMap('1m', slots.slice(0, 100));
    expect(map.indexOf(day('2026-12-23'))).toBe(389);
    slots.slice(100).forEach((t) => map.append(t));
    expect(map.indexOf(day('2026-12-23'))).toBe(389);
  });
  it('finds the bar that contains a time', () => {
    const five = new TimeMap('5m', sessionSlots('2026-12-23', 5));
    const at = (h: number, m: number) => ({ date: '2026-12-23', ts: newYorkTime('2026-12-23', h, m) });
    expect(five.indexOf(at(9, 34))).toBe(0);
    expect(five.indexOf(at(9, 35))).toBe(1);
    expect(five.indexOf(at(17, 0))).toBeNull();
    expect(five.indexOf(at(17, 0), 'floor')).toBe(77);
  });
  it('clears a minute that has no bar', () => {
    const slots = sessionSlots('2026-12-23', 1);
    const map = new TimeMap('1m', slots.filter((_, i) => i !== 10));
    const missing = { date: '2026-12-23', ts: slots[10] };
    expect(map.indexOf(missing)).toBeNull();
    expect(map.indexOf(missing, 'floor')).toBe(9);
  });
  it.each([
    ['on the clock hour', [[9, 30], [10, 0], [11, 0], [12, 0]]],
    ['every hour from 9:30', [[9, 30], [10, 30], [11, 30], [12, 30]]],
  ])('keeps a future moment on its bar when hourly bars start %s', (_, starts) => {
    const map = new TimeMap('1h', sessionSlots('2026-12-23', 60));
    const target = map.momentAt(map.length + 9); // the sixth bar of Dec 28
    expect(target.date).toBe('2026-12-28');
    for (const [h, m] of starts) {
      map.append(newYorkTime('2026-12-24', h, m));
      expect(map.indexOf(target)).toBe(7 + 9);
    }
  });
});

describe('dates far outside the loaded bars', () => {
  const minutes = { '1m': 1, '5m': 5, '15m': 15, '30m': 30, '1h': 60 } as const;
  const frames = Object.entries(minutes) as [keyof typeof minutes, number][];

  it.each(frames)('counts the %s bars that the calendar lists, over holidays, early closes and clock changes', (tf, n) => {
    // Two years listed one day at a time, with only a day in the middle loaded.
    const listed: number[] = [];
    for (let d = '2025-10-01'; d < '2027-10-01'; d = addTradingDays(d, 1)) listed.push(...sessionSlots(d, n));
    const map = new TimeMap(tf, sessionSlots('2026-11-27', n));
    const start = listed.indexOf(map.timeAt(0));
    const stride = tf === '1m' ? 37 : 1;
    for (let i = 0; i < listed.length; i += stride) {
      if (map.timeAt(i - start) !== listed[i]) throw new Error(`Bar ${i - start} is ${map.timeAt(i - start)}, not ${listed[i]}`);
      const index = map.indexOf({ date: map.momentAt(i - start).date, ts: listed[i] });
      if (index !== i - start) throw new Error(`${listed[i]} is bar ${index}, not ${i - start}`);
    }
  });

  it('counts from times outside regular hours', () => {
    // One bar before the open and one after the close, on a half day.
    const map = new TimeMap('5m', [newYorkTime('2026-12-24', 8), newYorkTime('2026-12-24', 17)]);
    expect(map.timeAt(-1)).toBe(newYorkTime('2026-12-23', 15, 55));
    expect(map.timeAt(2)).toBe(newYorkTime('2026-12-28', 9, 30));
    expect(map.indexOf(day('2026-12-23'))).toBe(-1);
    expect(map.indexOf({ date: '2026-12-28', ts: newYorkTime('2026-12-28', 9, 41) })).toBe(4);
  });

  /** The quickest of several runs, in milliseconds, so that a busy computer does not fail the test. */
  const cost = (run: () => void) => {
    let best = Infinity;
    for (let i = 0; i < 5; i++) {
      const start = performance.now();
      run();
      best = Math.min(best, performance.now() - start);
    }
    return best;
  };
  // A frame is about 16 ms. Counting day by day, these two took about 45 ms and 17 ms.
  it('finds twenty dates ten years back on a minute chart in a fraction of a frame', () => {
    const map = new TimeMap('1m', sessionSlots('2026-12-23', 1));
    const dates = Array.from({ length: 20 }, (_, i) => day(addTradingDays('2016-12-23', -i)));
    expect(cost(() => dates.forEach((d) => map.indexOf(d, 'floor')))).toBeLessThan(4);
  });
  it('maps a weekly chart zoomed right out onto a daily one in a fraction of a frame', () => {
    const week = new TimeMap('1W', [stamp('2026-12-18'), stamp('2026-12-23')]);
    const days = daily('2026-12-23', 252);
    expect(cost(() => mapRange(week, days, { from: -14_000, to: 1 }))).toBeLessThan(2);
  });
});

describe('replace', () => {
  it('takes a whole new list, for everything that already holds the map', () => {
    const map = new TimeMap('1D', [stamp('2026-12-21'), stamp('2026-12-22')]);
    map.replace([stamp('2026-12-18'), stamp('2026-12-21'), stamp('2026-12-22')]);
    expect(map.length).toBe(3);
    expect(map.indexOf(day('2026-12-22'))).toBe(2);
    expect(map.timeAt(0)).toBe(stamp('2026-12-18'));
  });
  it('refuses a list out of order, and keeps the one it had', () => {
    const map = new TimeMap('1D', [stamp('2026-12-21'), stamp('2026-12-22')]);
    expect(() => map.replace([stamp('2026-12-22'), stamp('2026-12-21')])).toThrow();
    expect(map.timeAt(0)).toBe(stamp('2026-12-21'));
  });
});

describe('barEnd', () => {
  it('is the last moment inside the bar', () => {
    const weeks = new TimeMap('1W', [stamp('2026-12-18')]);
    expect(barEnd(weeks, 0)).toEqual(day('2026-12-20'));
    expect(barEnd(new TimeMap('1M', [stamp('2026-11-30')]), 0)).toEqual(day('2026-11-30'));
    const five = new TimeMap('5m', sessionSlots('2026-12-23', 5));
    expect(barEnd(five, 0).ts).toBe(newYorkTime('2026-12-23', 9, 35) - 1);
  });
  it('stops at the next bar when the first hourly bar is short', () => {
    const hours = new TimeMap('1h', [newYorkTime('2026-12-23', 9, 30), newYorkTime('2026-12-23', 10)]);
    expect(barEnd(hours, 0).ts).toBe(newYorkTime('2026-12-23', 10) - 1);
  });
});

describe('padBefore', () => {
  it('fills trading days from the start date to the day before the first bar', () => {
    const times = daysTo('2026-12-23', 252).map(stamp);
    const from = '2019-03-04';
    const pad = padBefore('1D', times, from);
    const first = new Date(times[0] * 1000).toISOString().slice(0, 10);
    expect(pad[0]).toBe(stamp(from));
    expect(pad.at(-1)).toBe(stamp(addTradingDays(first, -1)));
    expect(new TimeMap('1D', [...pad, ...times]).indexOf(day(from))).toBe(0);
  });
  it('starts on the next open day when the start is closed', () => {
    expect(padBefore('1D', [stamp('2026-12-30')], '2026-12-25')).toEqual([stamp('2026-12-28'), stamp('2026-12-29')]);
  });
  it('works for weeks, months and minutes', () => {
    expect(padBefore('1W', [stamp('2026-12-23')], '2026-12-09')).toEqual([stamp('2026-12-09'), stamp('2026-12-16')]);
    expect(padBefore('1M', [stamp('2026-12-23')], '2026-10-15')).toEqual([stamp('2026-10-01'), stamp('2026-11-02')]);
    const pad = padBefore('1m', sessionSlots('2026-12-23', 1).slice(5), '2026-12-22');
    expect(pad).toHaveLength(395);
    expect(pad[0]).toBe(newYorkTime('2026-12-22', 9, 30));
  });
  it('is empty when there is nothing to fill', () => {
    expect(padBefore('1D', [], '2026-12-09')).toEqual([]);
    expect(padBefore('1D', [stamp('2026-12-23')], '2026-12-23')).toEqual([]);
    expect(padBefore('1W', [stamp('2026-12-23')], '2027-03-01')).toEqual([]);
  });
});
