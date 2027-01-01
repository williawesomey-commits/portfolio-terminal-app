import { describe, expect, it } from 'vitest';
import { SAYS, toDecide } from '../src/boards';
import { room } from '../src/draw/Table';
import { sample } from '../src/sample';
import { CATEGORIES, firstChoice, widgets, type Widget } from '../src/widgets';

const names = [{ symbol: 'AMD', idea: 'amd' }, { symbol: 'IWM', idea: 'hedge' }, { symbol: 'SPY' }, { symbol: 'US10Y-US2Y' }, { symbol: 'MCL', idea: 'oil' }];
const choices = (w: Widget): Record<string, string>[] => (w.choices ?? []).reduce<Record<string, string>[]>((all, c) => all.flatMap((a) => c.options.map((o) => ({ ...a, [c.key]: o }))), [firstChoice(w)]);

describe('every widget', () => {
  it('sits in one of your three categories, and each category has some', () => {
    for (const w of Object.values(widgets)) expect(CATEGORIES).toContain(w.category);
    for (const c of CATEGORIES) expect(Object.values(widgets).filter((w) => w.category === c).length, c).toBeGreaterThan(1);
  });
  for (const [id, w] of Object.entries(widgets)) {
    it(`${id} says what its numbers are built from, whatever is picked`, () => {
      for (const name of w.follows ? names : names.slice(0, 1)) for (const choice of choices(w)) {
        const shape = w.data({ source: sample, name, choice });
        expect(shape.basis.source).toBe('Sample data');
        expect(shape.basis.window, 'what it covers').toBeTruthy();
        if (shape.kind === 'table') for (const row of shape.rows) {
          expect(row.cells, `${row.id} has a cell for each column`).toHaveLength(shape.columns.length);
          for (const c of row.cells) if ('n' in c && c.n !== null) expect(Number.isFinite(c.n), `${row.id} ${JSON.stringify(c)}`).toBe(true);
        }
        if (shape.kind === 'price') expect((shape.bars ?? shape.points)!.length).toBeGreaterThan(50);
        if (shape.kind === 'pair') expect(shape.lines.map((l) => l.points.length > 5 && l.points.every((p) => shape.months.includes(p.time)))).toEqual([true, true]);
        if (shape.kind === 'falls') expect(shape.curve.length).toBe(61);
        if (shape.kind === 'losses') expect(shape.ideas.every((i) => i.changes.length === shape.moves.length)).toBe(true);
        if (shape.kind === 'lines') expect(shape.lines.every((l) => l.points.length > 5 && l.points.every((p) => Number.isFinite(p.value)))).toBe(true);
      }
    });
    it(`${id} starts no smaller than it can be read at`, () => {
      expect(w.size.w).toBeGreaterThanOrEqual(w.least.w);
      expect(w.size.h).toBeGreaterThanOrEqual(w.least.h);
      // One line in the library's window.
      expect(w.about.length, 'a few words in the library').toBeLessThan(46);
    });
  }
});

describe('sharing one source', () => {
  it('leaves every list in the order it came, so one widget can\'t reorder another', () => {
    const order = () => JSON.stringify([sample.positions().map((p) => p.id), sample.dates(), sample.headlines(), sample.lists(), sample.listed().map((l) => l.symbol)]);
    const steps: [string, () => void][] = [
      ...Object.entries(widgets).map(([id, w]): [string, () => void] => [id, () => choices(w).forEach((choice) => w.data({ source: sample, name: names[0], choice }))]),
      ['what to decide', () => toDecide(sample)], ...Object.entries(SAYS).map(([id, say]): [string, () => void] => [`the line on ${id}`, () => say(sample, names[0])]),
    ];
    for (const [name, step] of steps) { const before = order(); step(); expect(order(), name).toBe(before); }
  });
  it('puts the position that needs you most first', () => {
    const rank = { bad: 0, warn: 1, todo: 2, ok: 3, none: 4 };
    const levels = toDecide(sample).map((p) => rank[p.state.level]);
    expect(levels).toEqual([...levels].sort());
    expect(levels[0]).toBe(0);
  });
});

describe('the portfolio in a narrow widget', () => {
  it('always keeps the state of the thesis', () => {
    const shape = widgets.portfolio.data({ source: sample, name: names[0], choice: {} });
    if (shape.kind !== 'table') throw new Error('not a table');
    // A quarter of a laptop's window, at the size the app opens at.
    const shown = room(shape.columns, 337, 28 / 3).map((k) => shape.columns[k].key);
    expect(shown).toContain('state');
    expect(shown).toContain('day');
  });
});

describe('the wall between design and analytics', () => {
  const source = import.meta.glob<string>('../src/**/*.{ts,tsx}', { query: '?raw', import: 'default', eager: true });
  const files = (dir: string) => Object.entries(source).filter(([path]) => path.startsWith(`../src/${dir}/`)).map(([path, text]) => ({ f: path.slice(7), text }));
  const imports = (text: string) => [...text.matchAll(/from '([^']+)'/g)].map((m) => m[1]);
  it('keeps the frame and the drawing free of any one data source or widget', () => {
    for (const { f, text } of [...files('app'), ...files('draw')]) for (const i of imports(text)) {
      expect(i.includes('/sample'), `${f} imports ${i}`).toBe(false);
      expect(/\/widgets\/(?!widget$|index$)/.test(i), `${f} imports ${i}`).toBe(false);
    }
  });
  it('never names a widget or a ticker in the frame or the drawing', () => {
    const tickers = sample.listed().map((l) => l.symbol);
    for (const { f, text } of [...files('app'), ...files('draw')]) {
      // `picked` is also what the store calls the names you have picked.
      const quoted = [...text.replace(/placeholder="[^"]*"|^const KEPT = .*$/gm, '').matchAll(/'([^'\n]*)'/g)].map((m) => m[1]);
      for (const q of quoted) expect(tickers.includes(q) || q in widgets, `${f} names ${q}`).toBe(false);
    }
  });
  it('keeps widgets free of the frame, the drawing code and the made-up data', () => {
    expect(files('widgets').length).toBeGreaterThan(15);
    for (const { f, text } of files('widgets')) for (const i of imports(text)) expect(/\/app\/|\/sample|\/draw\/|^react|lightweight/.test(i), `${f} imports ${i}`).toBe(false);
  });
});
