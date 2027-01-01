import { describe, expect, it } from 'vitest';
import { frameStats, viewAt } from '../src/trial/speed';

const repeat = (value: number, count: number) => Array.from({ length: count }, () => value);

describe('frameStats', () => {
  it('ignores the slowest one in twenty', () => {
    const stats = frameStats([...repeat(50, 5), ...repeat(16, 95)]);
    expect(stats).toEqual({ frames: 100, p50: 16, p95: 16, pass: true });
  });
  it('sees one more slow frame than that', () => {
    expect(frameStats([...repeat(16, 94), ...repeat(50, 6)])).toMatchObject({ p95: 50, pass: false });
  });
  it.each([
    ['exactly', (ms: number) => ms],
    ['to a tenth of a millisecond', (ms: number) => Math.round(ms * 10) / 10],
    ['to a millisecond', Math.round],
  ])('passes a steady 30 frames a second when the clock counts %s', (_, clock) => {
    const times = Array.from({ length: 301 }, (_, i) => clock(1000 + (i * 1000) / 30));
    expect(frameStats(times.slice(1).map((t, i) => t - times[i])).pass).toBe(true);
  });
  it('fails one screen refresh more than that, at 120 and at 60 a second', () => {
    expect(frameStats(repeat(1000 / 24, 10)).pass).toBe(false);
    expect(frameStats(repeat(50, 10)).pass).toBe(false);
  });
  it('sorts by size, not as text', () => {
    expect(frameStats([9, 100, 20]).p50).toBe(20);
  });
  it('fails without any frames, and shows no number for them', () => {
    const stats = frameStats([]);
    expect(stats).toMatchObject({ frames: 0, pass: false });
    expect(stats.p95).toBeNaN();
  });
});

describe('viewAt', () => {
  it('pans and zooms between a few months and the whole history without leaving it', () => {
    let narrowest = Infinity;
    let widest = 0;
    let leftmost = Infinity;
    for (let s = 0; s < 40; s += 0.05) {
      const { from, to } = viewAt(s, 5000);
      expect(from).toBeGreaterThanOrEqual(0);
      expect(to).toBeLessThanOrEqual(5010);
      narrowest = Math.min(narrowest, to - from);
      widest = Math.max(widest, to - from);
      leftmost = Math.min(leftmost, from);
    }
    expect(narrowest).toBeLessThan(130);
    expect(widest).toBeGreaterThan(4900);
    expect(leftmost).toBeLessThan(200);
  });
});
