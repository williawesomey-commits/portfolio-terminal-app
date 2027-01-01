import { describe, expect, it } from 'vitest';
import { newYorkTime } from '../src/charts/calendar';
import { marked } from '../src/data/format';
import { apart } from '../src/draw/marks';

describe('the date beside the time axis', () => {
  it('is written as TradingView writes it', () => {
    expect(marked({ date: '2026-12-10', ts: null })).toBe("Thu 10 Dec '26");
    expect(marked({ date: '2026-08-03', ts: null })).toBe("Mon 03 Aug '26");
  });
  it('has the New York time on a chart within a day', () => {
    expect(marked({ date: '2026-12-24', ts: newYorkTime('2026-12-24', 11, 20) })).toBe("Thu 24 Dec '26   11:20");
    expect(marked({ date: '2026-07-01', ts: newYorkTime('2026-07-01', 9, 30) })).toBe("Wed 01 Jul '26   09:30");
  });
});

describe('labels on the price axis', () => {
  it('stand at their price when there is room', () => {
    expect(apart([20, 60], 12, 100)).toEqual([20, 60]);
  });
  it('move apart until none covers another, and stay in order', () => {
    expect(apart([50, 52], 12, 100)).toEqual([45, 57]);
    expect(apart([52, 50], 12, 100)).toEqual([57, 45]);
  });
  it('stay whole at both ends of the axis', () => {
    expect(apart([1], 12, 100)).toEqual([6]);
    expect(apart([99, 98], 12, 100)).toEqual([94, 82]);
  });
  it('go once their price is out of sight', () => {
    expect(apart([-20, 50, null], 12, 100)).toEqual([null, 50, null]);
  });
});
