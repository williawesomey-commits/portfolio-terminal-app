import { describe, expect, it } from 'vitest';
import type { Cell, Name, Row } from '../src/data/shapes';
import { order, reached } from '../src/draw/Table';

const row = (id: string, name?: Name, inside?: true): Row => ({ id, name, inside, cells: [] });
const nasdaq: Name = { symbol: 'QQQ', idea: 'nasdaq' };
const amd: Name = { symbol: 'AMD', idea: 'amd' };
const hedge: Name = { symbol: 'IWM', idea: 'hedge' };
/** Presses an arrow key until nothing more happens, and says which names were reached. */
function walk(rows: readonly Row[], from: Name, by: 1 | -1): string[] {
  let now = from;
  const seen: string[] = [];
  for (let k = 0; k < 10; k++) {
    const next = reached(rows, (n) => n?.idea === now.idea, by)!.name!;
    if (next === now) return seen;
    now = next;
    seen.push(now.idea!);
  }
  return [...seen, 'and round again'];
}

describe('the arrow keys in a list', () => {
  // A list of dates has a name once for each date.
  const dates = [row('1', nasdaq), row('2', amd), row('3', nasdaq), row('4', amd), row('5', hedge)];
  it('reach the last row, though a name is there twice', () => {
    expect(walk(dates, nasdaq, 1)).toEqual(['amd', 'hedge']);
  });
  it('come back up the same way', () => {
    expect(walk(dates, hedge, -1)).toEqual(['amd', 'nasdaq']);
  });
  it('pass over the holdings inside an idea, and rows without a name', () => {
    expect(walk([row('1', nasdaq), row('2', nasdaq, true), row('3', amd), row('4', amd, true), row('total')], nasdaq, 1)).toEqual(['amd']);
  });
  it('start at the top when nothing in the list is picked', () => {
    expect(reached(dates, () => false, 1)!.id).toBe('1');
  });
  it('tell two positions in one ticker apart', () => {
    const caps: Name = { symbol: 'IWM', idea: 'small' };
    expect(walk([row('1', caps), row('2', hedge)], caps, 1)).toEqual(['hedge']);
  });
});

describe('sorting a column', () => {
  const rows = (cells: Cell[]): Row[] => cells.map((c, k) => ({ id: String(k), cells: [c] }));
  const sorted = (cells: Cell[], down: boolean) => order(rows(cells), 0, down, '2026-12-24').map((r) => Number(r.id));
  const words = (...all: string[]): Cell[] => all.map((text) => ({ as: 'text', text }));
  it('puts a row without a figure last, whichever way it goes', () => {
    const cells: Cell[] = [{ as: 'usual', n: null }, { as: 'usual', n: 2 }, { as: 'usual', n: 1 }];
    expect(sorted(cells, true)).toEqual([1, 2, 0]);
    expect(sorted(cells, false)).toEqual([2, 1, 0]);
  });
  it('reads words that stand for a number', () => {
    expect(sorted(words('4.5% left', '0.6% past', '', '12.0% left'), false)).toEqual([1, 0, 3, 2]);
    expect(sorted(words('Jan 27', 'Dec 30', 'Dec 18'), false)).toEqual([2, 1, 0]);
    expect(sorted(words('Nov', 'Q3', 'Today'), true)).toEqual([2, 0, 1]);
  });
  it('keeps the holdings under their idea', () => {
    const all: Row[] = [{ id: 'a', cells: [{ as: 'number', n: 1, style: 'money' }] }, { id: 'a1', inside: true, cells: [{ as: 'number', n: 9, style: 'money' }] }, { id: 'b', cells: [{ as: 'number', n: 5, style: 'money' }] }];
    expect(order(all, 0, true, '2026-12-24').map((r) => r.id)).toEqual(['b', 'a', 'a1']);
  });
});
