import { describe, expect, it } from 'vitest';
import {
  addTradingDays,
  dayFromNumber,
  dayNumber,
  isTradingDay,
  newYorkTime,
  sessionSlots,
  tradeDate,
  tradingDaysBetween,
} from '../src/charts/calendar';

const utc = (y: number, m: number, d: number, h = 0, min = 0) => Date.UTC(y, m - 1, d, h, min) / 1000;

describe('isTradingDay', () => {
  it.each([
    ['2026-01-01', "New Year's Day"],
    ['2026-01-19', 'MLK Day'],
    ['2026-02-16', "Presidents' Day"],
    ['2026-04-03', 'Good Friday'],
    ['2024-03-29', 'Good Friday in March'],
    ['2026-05-25', 'Memorial Day'],
    ['2026-06-19', 'Juneteenth'],
    ['2022-06-20', 'Juneteenth on a Sunday, kept on Monday'],
    ['2026-07-03', 'July 4 2026 is a Saturday, kept on Friday'],
    ['2021-07-05', 'July 4 2021 is a Sunday, kept on Monday'],
    ['2026-09-07', 'Labor Day'],
    ['2026-11-26', 'Thanksgiving'],
    ['2026-12-25', 'Christmas'],
    ['2021-12-24', 'Christmas 2021 is a Saturday, kept on Friday'],
    ['2023-01-02', "New Year's Day 2023 is a Sunday, kept on Monday"],
    ['2025-01-09', 'one-off closure'],
    ['2018-12-05', 'one-off closure'],
    ['2012-10-29', 'Hurricane Sandy'],
    ['2012-10-30', 'Hurricane Sandy'],
    ['2007-01-02', 'mourning for President Ford'],
    ['2004-06-11', 'mourning for President Reagan'],
    ['2001-09-11', 'September 11'],
    ['2001-09-14', 'still closed after September 11'],
    ['1994-04-27', 'mourning for President Nixon'],
    ['1980-11-04', 'the last Election Day the market kept'],
    ['1998-01-19', 'the first MLK Day the market kept'],
    ['2026-12-26', 'Saturday'],
    ['2026-12-27', 'Sunday'],
  ])('%s is closed (%s)', (day) => expect(isTradingDay(day)).toBe(false));

  it.each([
    ['2021-12-31', 'Jan 1 2022 is a Saturday, not observed'],
    ['2021-06-18', 'before Juneteenth was a market holiday'],
    ['1984-11-06', 'Election Day, no longer a market holiday'],
    ['1997-01-20', 'before MLK Day was a market holiday'],
    ['2001-09-10', 'the day before the closure'],
    ['2001-09-17', 'the market reopened'],
    ['2007-07-02', "a Monday that IBKR leaves out of most ETFs' history"],
    ['2026-12-24', 'early close, still open'],
    ['2026-11-27', 'early close, still open'],
    ['2026-10-12', 'Columbus Day'],
    ['2026-11-11', 'Veterans Day'],
  ])('%s is open (%s)', (day) => expect(isTradingDay(day)).toBe(true));
});

describe('trading day steps', () => {
  it('skips Christmas and the weekend in both directions', () => {
    expect(addTradingDays('2026-12-24', 1)).toBe('2026-12-28');
    expect(addTradingDays('2026-12-28', -1)).toBe('2026-12-24');
    expect(addTradingDays('2026-12-24', 0)).toBe('2026-12-24');
  });
  it('starts from a closed day', () => {
    expect(addTradingDays('2026-12-25', 1)).toBe('2026-12-28');
    expect(addTradingDays('2026-12-26', -1)).toBe('2026-12-24');
  });
  it('counts the steps that addTradingDays takes', () => {
    expect(tradingDaysBetween('2026-12-21', '2027-01-21')).toBe(20);
    for (const from of ['2026-12-24', '2026-12-25']) {
      for (const n of [-30, -1, 1, 2, 30]) {
        expect(tradingDaysBetween(from, addTradingDays(from, n))).toBe(n);
      }
    }
    expect(tradingDaysBetween('2026-12-24', '2026-12-24')).toBe(0);
    expect(tradingDaysBetween('2026-12-24', '2026-12-26')).toBe(0);
  });

  /** The same answers the slow way, one day at a time. */
  const walk = (d: string, n: number) => {
    let day = dayNumber(d);
    for (let left = Math.abs(n); left > 0; ) {
      day += Math.sign(n);
      if (isTradingDay(dayFromNumber(day))) left--;
    }
    return dayFromNumber(day);
  };
  const count = (a: string, b: string) => {
    const step = Math.sign(dayNumber(b) - dayNumber(a));
    let steps = 0;
    for (let day = dayNumber(a); day !== dayNumber(b); ) {
      day += step;
      if (isTradingDay(dayFromNumber(day))) steps += step;
    }
    return steps;
  };
  it('agrees with walking, from every day around the holidays and year ends', () => {
    for (const [from, to] of [['2018-11-15', '2019-01-10'], ['2021-12-15', '2022-01-10'], ['2024-12-20', '2025-01-15'], ['2026-06-15', '2026-07-10'], ['2026-12-15', '2027-01-25'], ['1969-12-15', '1970-01-15']]) {
      for (let day = dayNumber(from); day <= dayNumber(to); day++) {
        const d = dayFromNumber(day);
        for (const n of [-300, -21, -5, -2, -1, 0, 1, 2, 5, 21, 300]) expect(`${d} ${n} ${addTradingDays(d, n)}`).toBe(`${d} ${n} ${walk(d, n)}`);
        for (const n of [-400, -30, -3, -1, 0, 1, 3, 30, 400]) {
          const other = dayFromNumber(day + n);
          expect(`${d} ${other} ${tradingDaysBetween(d, other)}`).toBe(`${d} ${other} ${count(d, other)}`);
        }
      }
    }
  });
  it('agrees with walking over decades', () => {
    for (const n of [-20_000, -5000, 5000, 20_000]) {
      expect(addTradingDays('2026-12-23', n)).toBe(walk('2026-12-23', n));
      expect(tradingDaysBetween('2026-12-23', walk('2026-12-23', n))).toBe(n);
    }
  });
});

describe('sessionSlots', () => {
  it('has a full day, a half day and a closed day', () => {
    expect(sessionSlots('2026-12-23', 5)).toHaveLength(78);
    expect(sessionSlots('2026-12-24', 5)).toHaveLength(42); // 1 pm close
    expect(sessionSlots('2026-11-27', 5)).toHaveLength(42);
    expect(sessionSlots('2025-07-03', 5)).toHaveLength(42);
    expect(sessionSlots('2026-12-23', 1)).toHaveLength(390);
    expect(sessionSlots('2026-12-23', 60).slice(0, 3)).toEqual([[9, 30], [10, 0], [11, 0]].map(([h, m]) => newYorkTime('2026-12-23', h, m)));
    expect(sessionSlots('2026-12-23', 60)).toHaveLength(7);
    expect(sessionSlots('2026-12-25', 5)).toEqual([]);
  });
  it('follows the clock changes', () => {
    expect(sessionSlots('2026-03-06', 60)[0]).toBe(utc(2026, 3, 6, 14, 30));
    expect(sessionSlots('2026-03-09', 60)[0]).toBe(utc(2026, 3, 9, 13, 30));
    expect(sessionSlots('2026-10-30', 60)[0]).toBe(utc(2026, 10, 30, 13, 30));
    expect(sessionSlots('2026-11-02', 60)[0]).toBe(utc(2026, 11, 2, 14, 30));
  });
});

describe('tradeDate', () => {
  it('is the New York date until 8 pm, then the next trading day', () => {
    expect(tradeDate(utc(2026, 12, 23, 14, 30))).toBe('2026-12-23');
    expect(tradeDate(utc(2026, 12, 24, 0, 59))).toBe('2026-12-23'); // 7:59 pm ET on the 23rd
    expect(tradeDate(utc(2026, 12, 24, 1, 30))).toBe('2026-12-24'); // 8:30 pm ET on the 23rd
    expect(tradeDate(utc(2026, 12, 25, 1, 0))).toBe('2026-12-28'); // 8 pm ET on the 24th
    expect(tradeDate(utc(2026, 7, 8, 0, 0))).toBe('2026-07-08'); // 8 pm ET in summer time
  });
});
