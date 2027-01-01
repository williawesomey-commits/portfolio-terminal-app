import { describe, expect, it } from 'vitest';
import { INDICATORS } from '../src/data/indicators';
import { sample } from '../src/sample';

const sum = (xs: (number | null)[]) => xs.reduce<number>((a, b) => a + (b ?? 0), 0);

describe('the made-up portfolio', () => {
  const a = sample.account();
  const all = sample.positions();
  it('adds up, so two widgets can never disagree', () => {
    expect(a.value).toBeCloseTo(a.cash + sum(all.map((p) => p.value)), 6);
    expect(a.day).toBeCloseTo(sum(all.flatMap((p) => p.legs.map((l) => l.day))), 6);
    for (const p of all) expect(p.value).toBeCloseTo(sum(p.legs.map((l) => l.value)), 6);
  });
  it('says what each position made today, and where its thesis stands', () => {
    expect(Math.round(a.day!)).toBe(-253);
    expect(a.exposure).toBeCloseTo(2.05, 2);
    expect(Object.fromEntries(all.map((p) => [p.id, p.day === null ? null : Math.round(p.day)]))).toEqual({ nasdaq: 290, amd: -641, small: 70, canada: 17, gold: -29, oil: null, peloton: 66, hedge: -26 });
    expect(Object.fromEntries(all.map((p) => [p.id, p.state.text]))).toEqual({ nasdaq: '6.0% left', amd: '4.5% left', small: 'No thesis', canada: 'Due Dec 18', gold: '0.6% past', oil: 'No price', peloton: '14.5% left', hedge: 'Review Mar 19' });
  });
  // Worked out by hand, apart from the code.
  it('knows a normal day, and what the broker asks for', () => {
    expect(Math.abs(a.normal! - 1_473)).toBeLessThan(1);
    expect(Math.abs(a.keep! - 47_369)).toBeLessThan(30);
  });
  it('loses its cushion between the fall with calm options and the one with fearful options', () => {
    const { gone, steps } = sample.shocks()!;
    expect(-gone!.move).toBeGreaterThan(5.6);
    expect(-gone!.move).toBeLessThan(6.3);
    expect(steps.map((s) => s.move)).toEqual(Array.from({ length: 61 }, (_, k) => k / 2 - 20));
    expect(sum(Object.values(steps.find((s) => s.move === 0)!.changes))).toBeCloseTo(0, 6);
    // The short and the hedge gain when the rest falls.
    const ten = steps.find((s) => s.move === -10)!.changes;
    expect(Object.keys(ten).filter((id) => ten[id] > 0).sort()).toEqual(['hedge', 'peloton']);
  });
  it('has every number about the economy, in both countries', () => {
    for (const { id } of INDICATORS) for (const r of Object.values(sample.reading(id)!)) {
      expect(r.points.at(-1)!.value, id).toBeCloseTo(r.latest, 6);
      expect(r.points.length, id).toBeGreaterThan(30);
    }
    expect(sample.reading('AMD')).toBeNull();
  });
  it('has a history that ends at today\'s value, and moved by today\'s result', () => {
    const h = sample.history();
    expect(h.at(-1)!.value).toBeCloseTo(a.value, 6);
    expect(h.at(-1)!.value - h.at(-2)!.value).toBeCloseTo(a.day!, 6);
    expect(h.every((p) => p.value > 0 && Number.isFinite(p.value))).toBe(true);
  });
});

describe('the made-up prices', () => {
  it('has every interval for every ticker, in order and without a hole', () => {
    for (const { symbol } of sample.listed()) for (const frame of ['1m', '5m', '1h', 'Day', 'Week'] as const) {
      const list = sample.bars(symbol, frame)!;
      expect(list.length, `${symbol} ${frame}`).toBeGreaterThan(100);
      expect(list.every((b, i) => Number.isFinite(b.close) && b.high >= Math.max(b.open, b.close) - 1e-9 && b.low <= Math.min(b.open, b.close) + 1e-9 && (!i || b.time > list[i - 1].time)), `${symbol} ${frame}`).toBe(true);
    }
  });
  it('ends every interval on the same price', () => {
    for (const { symbol } of sample.listed()) {
      const last = sample.quote(symbol)!.last;
      for (const frame of ['1m', '5m', '1h', 'Week'] as const) expect(sample.bars(symbol, frame)!.at(-1)!.close / last, `${symbol} ${frame}`).toBeCloseTo(1, 6);
    }
  });
  it('has one-minute candles that add up to the five-minute ones', () => {
    for (const symbol of ['AMD', 'SPY', 'US10Y', 'USDCAD', 'MCL']) {
      const five = sample.bars(symbol, '5m')!;
      const minutes = sample.bars(symbol, '1m')!.filter((b) => b.time >= five[five.length - 300].time);
      for (const f of five.slice(-300)) {
        const inside = minutes.filter((b) => b.time >= f.time && b.time < f.time + 300);
        expect(inside.length, `${symbol} ${f.time}`).toBe(f === five.at(-1) && symbol !== 'MCL' ? 1 : 5);
        expect([inside[0].open, inside.at(-1)!.close, Math.max(...inside.map((b) => b.high)), Math.min(...inside.map((b) => b.low))]).toEqual([f.open, f.close, f.high, f.low]);
      }
    }
  });
  it('shows no price today for oil, and says so', () => {
    expect(sample.quote('MCL')!.stale).toBe(true);
    expect(sample.quote('AMD')!.stale).toBe(false);
  });
  it('reads a Toronto ticker with or without its ending', () => {
    expect(sample.quote('XIU')).toEqual(sample.quote('XIU.TO'));
    expect(sample.quote('NOPE')).toBeNull();
  });
});
