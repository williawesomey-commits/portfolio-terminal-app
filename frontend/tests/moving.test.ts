import { describe, expect, it } from 'vitest';
import { newYorkTime, sessionSlots } from '../src/charts/calendar';
import { sample } from '../src/sample';
import { Moving } from '../src/sample/moving';

const START = newYorkTime('2026-12-24', 11, 20);
const FRAMES = ['1m', '5m', '1h', 'Day', 'Week'] as const;

describe('made-up prices that move', () => {
  it('start as the sample itself', () => {
    const { source } = new Moving(sample);
    for (const f of FRAMES) expect(source.bars('AMD', f)).toEqual(sample.bars('AMD', f));
    expect(source.quote('AMD')).toEqual(sample.quote('AMD'));
  });
  it('hand over a new source each time, and leave the one before as it was', () => {
    const feed = new Moving(sample);
    const before = feed.source;
    const [list, text] = [before.bars('AMD', '5m')!, JSON.stringify(before.bars('AMD', '5m'))];
    feed.tick(1);
    expect(feed.source).not.toBe(before);
    expect(feed.source.bars('AMD', '5m')).not.toBe(list);
    expect(JSON.stringify(list)).toBe(text);
    expect(before.quote('AMD')).toEqual(sample.quote('AMD'));
  });
  it('move only the last bar, inside its own high and low', () => {
    const feed = new Moving(sample);
    feed.tick(1);
    for (const f of FRAMES) {
      const [was, now] = [sample.bars('AMD', f)!, feed.source.bars('AMD', f)!];
      expect(now.length, f).toBe(was.length);
      expect(now.slice(0, -1), f).toEqual(was.slice(0, -1));
      const [a, b] = [was.at(-1)!, now.at(-1)!];
      expect(b.close, f).not.toBe(a.close);
      expect([b.time, b.open], f).toEqual([a.time, a.open]);
      expect(b.high, f).toBe(Math.max(a.high, b.close));
      expect(b.low, f).toBe(Math.min(a.low, b.close));
    }
  });
  it('end every interval on the last price, also when an interval is first asked for later', () => {
    const feed = new Moving(sample);
    feed.source.bars('AMD', '5m');
    for (let k = 0; k < 400; k++) feed.tick(2);
    const { last } = feed.source.quote('AMD')!;
    for (const f of FRAMES) expect(feed.source.bars('AMD', f)!.at(-1)!.close, f).toBe(last);
    const other = new Moving(sample);
    for (let k = 0; k < 400; k++) { other.tick(2); other.source.bars('AMD', '5m'); }
    expect(other.source.bars('AMD', '5m')).toEqual(feed.source.bars('AMD', '5m'));
  });
  it('swing about as much as that ticker did before', () => {
    const feed = new Moving(sample);
    for (let k = 0; k < 4 * 3600; k++) feed.tick(0.25);
    for (const symbol of ['SPY', 'AMD', 'USDCAD']) {
      const list = feed.source.bars(symbol, '5m')!;
      const typical = (from: number, to?: number) => { const r = list.slice(from, to).map((b) => b.high / b.low - 1).sort((a, b) => a - b); return r[Math.floor(r.length / 2)]; };
      const ratio = typical(-11, -1) / typical(-120, -20);
      expect(ratio, symbol).toBeGreaterThan(0.4);
      expect(ratio, symbol).toBeLessThan(2.5);
    }
  });
  it('start a new bar when its time comes', () => {
    const feed = new Moving(sample);
    feed.tick(299);
    expect(feed.source.bars('AMD', '5m')!.at(-1)!.time).toBe(START);
    feed.tick(1);
    const bar = feed.source.bars('AMD', '5m')!.at(-1)!;
    expect(bar.time).toBe(START + 300);
    expect([bar.open, bar.high, bar.low]).toEqual([bar.close, bar.close, bar.close]);
    expect(feed.source.clock).toBe('11:25 am');
  });
  it('start a new one-minute bar every minute', () => {
    const feed = new Moving(sample);
    const first = feed.source.bars('AMD', '1m')!.length;
    for (let k = 1; k <= 60 * 4; k++) feed.tick(0.25);
    expect(feed.source.bars('AMD', '1m')!.slice(first - 1).map((b) => b.time)).toEqual([START, START + 60]);
    for (let k = 1; k <= 9 * 60; k++) feed.tick(1);
    expect(feed.source.bars('AMD', '1m')!.slice(first - 1).map((b) => (b.time - START) / 60)).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
  });
  it('stop when the market closes, at 1 pm that day', () => {
    const feed = new Moving(sample);
    feed.tick(3 * 3600);
    const { source } = feed;
    expect(source.bars('AMD', '5m')!.at(-1)!.time).toBe(sessionSlots('2026-12-24', 5).at(-1));
    feed.tick(60);
    expect(feed.source.quote('AMD')).toEqual(source.quote('AMD'));
  });
  it('leave a market with no price today where it is', () => {
    const feed = new Moving(sample);
    feed.tick(60);
    expect(feed.source.quote('MCL')).toEqual(sample.quote('MCL'));
    expect(feed.source.bars('MCL', '5m')).toEqual(sample.bars('MCL', '5m'));
  });
  it('can correct an older bar, and can change nothing at all', () => {
    const feed = new Moving(sample);
    feed.correct('AMD', '5m', 30, 1.01);
    const [was, now] = [sample.bars('AMD', '5m')!, feed.source.bars('AMD', '5m')!];
    expect(now.flatMap((b, k) => (b.close === was[k].close ? [] : [k]))).toEqual([was.length - 1 - 30]);
    const before = feed.source;
    feed.same();
    expect(feed.source).not.toBe(before);
    expect(feed.source.bars('AMD', '5m')).toEqual(before.bars('AMD', '5m'));
  });
});
