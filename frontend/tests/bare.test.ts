import { describe, expect, it } from 'vitest';
import { FIRST_PICK, readyMade, SAYS, toDecide } from '../src/boards';
import type { Source } from '../src/data/source';
import { firstChoice, widgets } from '../src/widgets';

/** The barest source there could be: two tickers, no positions, no lists, and nothing due. */
const bars = Array.from({ length: 60 }, (_, i) => ({ time: 1_790_000_000 + i * 86_400, open: 10 + i, high: 12 + i, low: 9 + i, close: 11 + i, volume: 1 }));
const bare: Source = {
  name: 'Bare', today: '2026-12-24', clock: '9:31 am', pricedOn: '2026-12-24', paidFrom: null,
  listed: () => [{ symbol: 'AAA', name: 'First', type: 'Stock' }, { symbol: 'BBB', name: 'Second', type: 'Fund' }],
  quote: (s) => (s === 'AAA' || s === 'BBB' ? { last: 70, before: 69, stale: false } : null),
  bars: (s) => (s === 'AAA' || s === 'BBB' ? bars : null),
  positions: () => [], account: () => ({ value: 100, cash: 100, accrued: 0, day: 0, gain: 0, realised: 0, realisedTo: null, keep: 0, spare: 100, power: 0, exposure: 0, uncounted: [], exposures: [], cushion: 100, marginRule: 'None', doubts: [], normal: null }), history: () => [], dates: () => [], headlines: () => [], lists: () => ({}), reading: () => null, shocks: () => null,
};

describe('a source with almost nothing in it', () => {
  for (const [id, w] of Object.entries(widgets)) it(`${id} still returns something to draw`, () => {
    const choice = firstChoice(w);
    for (const name of [{ symbol: 'AAA' }, { symbol: 'NOPE' }, FIRST_PICK.A]) {
      const shape = w.data({ source: bare, name, choice });
      expect(shape.basis.source).toBe('Bare');
      expect(w.heading?.({ source: bare, name, choice }) ?? w.title).toBeTruthy();
    }
  });
  it('leaves every board\'s line short or empty, and nothing to decide', () => {
    for (const b of readyMade()) expect(Array.isArray(SAYS[b.id](bare, { symbol: 'AAA' })), b.name).toBe(true);
    expect(toDecide(bare)).toEqual([]);
  });
});
