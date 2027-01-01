import { describe, expect, it } from 'vitest';
import { change, equal } from '../src/data/change';

const bar = (time: number, close = time) => ({ time, close });
const held = [1, 2, 3, 4].map((t) => bar(t));

describe('how a list of bars differs from the one a chart holds', () => {
  it('is nothing when every bar is the same, whether or not it is the same list', () => {
    expect(change(held, held)).toBeNull();
    expect(change(held, held.map((b) => ({ ...b })))).toBeNull();
  });
  it('is the last bar when only that has moved', () => {
    expect(change(held, [...held.slice(0, 3), bar(4, 9)])).toEqual({ next: [bar(4, 9)], gone: 0 });
  });
  it('is the new bars when some were added', () => {
    expect(change(held, [...held, bar(5), bar(6)])).toEqual({ next: [bar(5), bar(6)], gone: 0 });
  });
  it('is both when the last bar closed at another price before the next began', () => {
    expect(change(held, [...held.slice(0, 3), bar(4, 9), bar(5)])).toEqual({ next: [bar(4, 9), bar(5)], gone: 0 });
  });
  it('says how many of the oldest bars have gone from a list that moves on', () => {
    expect(change(held, [...held.slice(2), bar(5)])).toEqual({ next: [bar(5)], gone: 2 });
    expect(change(held, held.slice(1))).toEqual({ next: [], gone: 1 });
  });
  it('is everything when an older bar was corrected, added in front, left out or put in between', () => {
    for (const now of [
      [bar(1), bar(2, 9), bar(3), bar(4)], [bar(0), ...held], [bar(1), bar(3), bar(4)], [bar(1), bar(2), bar(2.5), bar(3), bar(4)], held.slice(0, 3), [bar(8), bar(9)], [],
    ]) expect(change(held, now), JSON.stringify(now)).toBe('all');
  });
  it('is everything when the last bar has another time, as a week in progress does each day', () => {
    expect(change(held, [...held.slice(0, 3), bar(4.5)])).toBe('all');
  });
  it('is everything when the chart holds nothing yet', () => {
    expect(change([], held)).toBe('all');
    expect(change([], [])).toBeNull();
  });
});

describe('whether two shapes say the same', () => {
  const shape = () => ({ kind: 'price', name: { symbol: 'AMD' }, bars: held.map((b) => ({ ...b })), change: null, basis: { source: 'x', window: undefined } });
  it('goes by what is in them', () => {
    expect(equal(shape(), shape())).toBe(true);
    expect(equal(shape(), { ...shape(), bars: [...held.slice(0, 3), bar(4, 9)] })).toBe(false);
    expect(equal(shape(), { ...shape(), change: { sign: 1 } })).toBe(false);
    expect(equal(shape(), { ...shape(), levels: [] })).toBe(false);
    expect(equal([1, 2], [1, 2, 3])).toBe(false);
    expect(equal([], {})).toBe(false);
    expect(equal(null, shape())).toBe(false);
  });
  it('takes a figure that could not be worked out as the same as itself', () => {
    expect(equal({ n: NaN }, { n: NaN })).toBe(true);
  });
});
