import { describe, expect, it } from 'vitest';
import { COLS, drop, fit, overlaps, pull, reading, reflow, ROWS, seams, settle, swap, take, tidy, type Box } from '../src/app/layout';
import { boxes as boxesOf, mend } from '../src/app/store';
import { readyMade } from '../src/boards';

const box = (id: string, x: number, y: number, w: number, h: number): Box => ({ id, x, y, w, h });
const least = () => ({ w: 3, h: 3 });
const at = (boxes: Box[] | undefined, id: string) => { const b = boxes!.find((o) => o.id === id)!; return [b.x, b.y, b.w, b.h]; };
const sound = (boxes: Box[]) => boxes.every((a, i) => a.x >= 0 && a.y >= 0 && a.x + a.w <= COLS && a.w >= 1 && a.h >= 1 && boxes.every((b, k) => k <= i || !overlaps(a, b)));
const area = (boxes: Box[]) => boxes.reduce((t, b) => t + b.w * b.h, 0);

// a a b
// a a c
// d e e
const board = [box('a', 0, 0, 16, 16), box('b', 16, 0, 8, 8), box('c', 16, 8, 8, 8), box('d', 0, 16, 8, 8), box('e', 8, 16, 16, 8)];
/** A board of three columns, whose rows never line up across them. */
const columns = [box('l1', 0, 0, 10, 5), box('l2', 0, 5, 10, 8.6), box('l3', 0, 13.6, 10, 10.4), box('m1', 10, 0, 8, 7), box('m2', 10, 7, 8, 5.8), box('m3', 10, 12.8, 8, 11.2), box('r1', 18, 0, 6, 11), box('r2', 18, 11, 6, 13)];

describe('taking a widget off the board', () => {
  it('lets the neighbour that fits exactly fill the space', () => {
    const next = take(board, 'c');
    expect(at(next, 'b')).toEqual([16, 0, 8, 16]);
    expect(sound(next)).toBe(true);
    expect(area(next)).toBe(COLS * ROWS);
  });
  it('lets several neighbours fill it together', () => {
    const next = take(board, 'a');
    expect(at(next, 'b')).toEqual([0, 0, 24, 8]);
    expect(at(next, 'c')).toEqual([0, 8, 24, 8]);
  });
  it('leaves a gap when no side fits, and never moves anyone else', () => {
    // A pinwheel: no neighbour's edge matches the middle square's.
    const wheel = [box('n', 0, 0, 16, 8), box('e', 16, 0, 8, 16), box('s', 8, 16, 16, 8), box('w', 0, 8, 8, 16), box('m', 8, 8, 8, 8)];
    expect(take(wheel, 'm')).toEqual(wheel.filter((b) => b.id !== 'm'));
  });
});

describe('dragging the line between widgets', () => {
  const line = (boxes: Box[], before: string, after: string) => seams(boxes).find((s) => s.before.includes(before) && s.after.includes(after))!;

  it('gives what one side gains to the other, so nothing is pushed off the board', () => {
    const next = pull(board, line(board, 'd', 'e'), 4, least);
    expect(at(next, 'd')).toEqual([0, 16, 12, 8]);
    expect(at(next, 'e')).toEqual([12, 16, 12, 8]);
    expect(at(next, 'a')).toEqual([0, 0, 16, 16]);
    expect(area(next)).toBe(COLS * ROWS);
  });
  it('moves every widget that shares the line', () => {
    const next = pull(board, line(board, 'a', 'b'), -4, least);
    expect(at(next, 'a')).toEqual([0, 0, 12, 16]);
    expect(at(next, 'b')).toEqual([12, 0, 12, 8]);
    expect(at(next, 'c')).toEqual([12, 8, 12, 8]);
  });
  it('stops at the smallest size a widget can still be read at', () => {
    const next = pull(board, line(board, 'd', 'e'), -20, least);
    expect(at(next, 'd')).toEqual([0, 16, 3, 8]);
    expect(at(next, 'e')).toEqual([3, 16, 21, 8]);
  });
  it('treats two lines that only meet end to end as separate', () => {
    const cross = [box('a', 0, 0, 12, 12), box('b', 12, 0, 12, 12), box('c', 0, 12, 12, 12), box('d', 12, 12, 12, 12)];
    const next = pull(cross, line(cross, 'a', 'b'), 5, least);
    expect(at(next, 'a')).toEqual([0, 0, 17, 12]);
    expect(at(next, 'c')).toEqual([0, 12, 12, 12]);
    expect(sound(next)).toBe(true);
  });
  it('grows a widget into empty space, and no further than the next widget', () => {
    const gap = [box('a', 0, 0, 6, 12), box('b', 14, 0, 10, 12)];
    const edge = seams(gap).find((s) => s.axis === 'x' && s.before[0] === 'a' && !s.after.length)!;
    expect(at(pull(gap, edge, 30, least), 'a')).toEqual([0, 0, 14, 12]);
  });
  it('makes the board longer when the lowest edge is pulled down', () => {
    const edge = seams(board).find((s) => s.axis === 'y' && s.before.includes('e') && !s.after.length)!;
    expect(at(pull(board, edge, 6, least), 'e')).toEqual([8, 16, 16, 14]);
  });
  it('has no handles on the outside of the board', () => {
    expect(seams(board).some((s) => s.at === 0 || (s.axis === 'x' && s.at === COLS))).toBe(false);
  });
  it('goes exactly as far as it is pulled, with no steps', () => {
    const next = pull(board, line(board, 'd', 'e'), 0.137, least);
    expect(at(next, 'd')).toEqual([0, 16, 8.137, 8]);
    expect(at(next, 'e')).toEqual([8.137, 16, 15.863, 8]);
    expect(at(pull(board, line(board, 'd', 'e'), -7.999, least), 'd')).toEqual([0, 16, 3, 8]);
  });
  it('lets a widget that is already too small grow, but never shrink', () => {
    const tight = [box('a', 0, 0, 2, 24), box('b', 2, 0, 22, 24)];
    const s = line(tight, 'a', 'b');
    expect(at(pull(tight, s, -1, least), 'a')).toEqual([0, 0, 2, 24]);
    expect(at(pull(tight, s, 5, least), 'a')).toEqual([0, 0, 7, 24]);
  });
});

describe('any place at all', () => {
  /** The same made-up drags every time. */
  const dice = (seed: number) => () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  /** On a full board every line has a widget on both sides, and every edge belongs to exactly one line. Rounding would split them. */
  const joined = (boxes: Box[]) => {
    const all = seams(boxes);
    const once = (axis: 'x' | 'y', side: 'before' | 'after', id: string, edge: number, last: number) => all.filter((s) => s.axis === axis && s[side].includes(id)).length === (edge < 0.001 || (axis === 'x' && edge > last - 0.001) ? 0 : 1);
    return all.every((s) => s.before.length > 0 && (s.after.length > 0 || (s.axis === 'y' && Math.abs(s.at - ROWS) < 0.001)))
      && boxes.every((b) => once('x', 'before', b.id, b.x + b.w, COLS) && once('x', 'after', b.id, b.x, COLS) && once('y', 'before', b.id, b.y + b.h, ROWS) && once('y', 'after', b.id, b.y, ROWS));
  };

  for (const b of readyMade()) it(`${b.name} (${b.tab}) stays whole through 300 drags`, () => {
    const random = dice(b.id.length * 7919);
    let now = boxesOf(b);
    expect(joined(now)).toBe(true);
    for (let k = 0; k < 300; k++) {
      const inside = seams(now).filter((s) => s.before.length && s.after.length);
      now = pull(now, inside[Math.floor(random() * inside.length)], (random() - 0.5) * 14, least);
      expect(sound(now), `drag ${k}`).toBe(true);
      expect(area(now), `drag ${k}`).toBeCloseTo(COLS * ROWS, 6);
      expect(joined(now), `drag ${k}`).toBe(true);
    }
    // Saving and coming back must not move anything, not even by a hair.
    const saved = { ...b, places: b.places.map((p) => ({ ...p, ...now.find((o) => o.id === p.id)! })) };
    expect(mend(JSON.parse(JSON.stringify(saved)))).toEqual(saved);
    // Every other thing you can do still works from here.
    for (const { id } of now) {
      expect(sound(take(now, id))).toBe(true);
      for (let k = 0; k < 12; k++) { const next = drop(now, id, { x: random() * COLS, y: random() * ROWS }, least); if (next) expect(sound(next.boxes), `${id} ${next.kind}`).toBe(true); }
    }
    expect(sound(tidy(now))).toBe(true);
    const seat = fit(now, { w: 6, h: 6 }, { w: 3, h: 3 });
    expect(now.some((o) => overlaps(o, seat))).toBe(false);
  });

  it('keeps each line between columns in one piece', () => {
    const lines = seams(columns).filter((s) => s.axis === 'x');
    expect(lines.map((s) => [s.at, s.from, s.to])).toEqual([[10, 0, ROWS], [18, 0, ROWS]]);
  });

  it('lines up with the line it nearly reached when you let go, and only then', () => {
    const cross = [box('a', 0, 0, 12, 12), box('b', 12, 0, 12, 12), box('c', 0, 12, 12, 12), box('d', 12, 12, 12, 12)];
    const top = seams(cross).find((s) => s.before.includes('a') && s.after.includes('b'))!;
    const close = pull(cross, top, 0.04, least);
    expect(at(close, 'a')[2]).toBe(12.04);
    expect(at(settle(close, top, 0.05, least), 'a')[2]).toBe(12);
    const apart = pull(cross, top, 0.3, least);
    expect(settle(apart, top, 0.05, least)).toEqual(apart);
  });
});

describe('dropping a widget', () => {
  it('swaps places when it lands in the middle of another', () => {
    const next = drop(board, 'd', { x: 8, y: 8 }, least)!;
    expect(next.kind).toBe('swap');
    expect(next.boxes).toEqual(swap(board, 'd', 'a'));
    expect(at(next.boxes, 'a')).toEqual([0, 16, 8, 8]);
    expect(at(next.boxes, 'd')).toEqual([0, 0, 16, 16]);
  });
  it('sits beside another when it lands near its edge, and the space it left is filled', () => {
    const next = drop(board, 'c', { x: 0.5, y: 8 }, least)!;
    expect(next.kind).toBe('beside');
    expect(at(next.boxes, 'c')).toEqual([0, 0, 8, 16]);
    expect(at(next.boxes, 'a')).toEqual([8, 0, 8, 16]);
    expect(at(next.boxes, 'b')).toEqual([16, 0, 8, 16]);
    expect(area(next.boxes)).toBe(COLS * ROWS);
  });
  it('swaps instead when half would be too small to read', () => {
    // Taking c away widens b, not a, so a stays five wide and half of it is two.
    const small = [box('a', 0, 0, 5, 24), box('b', 5, 0, 10, 24), box('c', 15, 0, 9, 24)];
    expect(drop(small, 'c', { x: 0.2, y: 12 }, least)!.kind).toBe('swap');
  });
  it('does nothing over its own place', () => {
    expect(drop(board, 'a', { x: 8, y: 8 }, least)).toBeNull();
  });
  it('goes into empty space at its own size, or smaller if it has to', () => {
    const gap = [box('a', 0, 0, 8, 24), box('b', 8, 0, 16, 12)];
    expect(at(drop(gap, 'a', { x: 12, y: 20 }, least)!.boxes, 'a')).toEqual([8, 12, 8, 12]);
  });
  it('always leaves a sound board', () => {
    for (const b of board) for (let x = 0.5; x < COLS; x += 2) for (let y = 0.5; y < ROWS; y += 2) {
      const next = drop(board, b.id, { x, y }, least);
      if (next) expect(sound(next.boxes), `${b.id} at ${x}, ${y}`).toBe(true);
      if (next) expect(next.boxes).toHaveLength(board.length);
    }
  });
});

describe('adding a widget', () => {
  it('uses the first gap that is big enough', () => {
    expect(fit([box('a', 0, 0, 12, 24)], { w: 8, h: 10 }, { w: 3, h: 3 })).toEqual({ x: 12, y: 0, w: 8, h: 10 });
  });
  it('shrinks to fit a smaller gap before it makes the board longer', () => {
    expect(fit([box('a', 0, 0, 24, 18)], { w: 8, h: 10 }, { w: 3, h: 3 })).toEqual({ x: 0, y: 18, w: 8, h: 6 });
  });
  it('goes underneath a full board', () => {
    expect(fit(board, { w: 8, h: 8 }, { w: 3, h: 3 })).toEqual({ x: 0, y: 24, w: 8, h: 8 });
  });
});

describe('tidying', () => {
  it('closes the gaps, and leaves every widget where you put it', () => {
    const messy = [box('a', 0, 0, 10, 6), box('b', 14, 2, 8, 6), box('c', 3, 9, 9, 6)];
    const next = tidy(messy);
    expect(sound(next)).toBe(true);
    expect(area(next)).toBeCloseTo(COLS * 15, 6);
    for (const m of messy) { const n = next.find((o) => o.id === m.id)!; expect(n.x <= m.x && n.y <= m.y && n.x + n.w >= m.x + m.w && n.y + n.h >= m.y + m.h, `${m.id} only grew`).toBe(true); }
  });
  it('leaves a full board exactly as it is, whatever its shape', () => {
    expect(tidy(board)).toEqual(board);
    for (const b of readyMade()) expect(tidy(boxesOf(b)), b.name).toEqual(boxesOf(b));
  });
});

describe('a narrow window', () => {
  it('shows the same widgets in fewer columns, in the same order, without touching the saved board', () => {
    const before = structuredClone(board);
    const next = reflow(board, 12);
    expect(board).toEqual(before);
    expect(next.map((b) => b.id).sort()).toEqual(['a', 'b', 'c', 'd', 'e']);
    expect(next.every((b) => b.x + b.w <= 12)).toBe(true);
    expect(next.every((a, i) => next.every((b, k) => k <= i || !overlaps(a, b)))).toBe(true);
    expect(at(next, 'a')).toEqual([0, 0, 12, 16]);
  });
  it('reads a board of columns one column at a time, so a theme made by placement survives', () => {
    const order = [...reflow(columns, 12)].sort((p, q) => p.y - q.y || p.x - q.x).map((b) => 'lmr'.indexOf(b.id[0]));
    expect(order).toEqual([...order].sort());
  });
  it('puts the one that leads first', () => {
    const next = reflow(board, 12, 'c');
    expect(at(next, 'c').slice(0, 2)).toEqual([0, 0]);
    expect(sound(next.map((b) => ({ ...b, w: Math.min(b.w, 12) })))).toBe(true);
  });
  it('still reads a board of rows across', () => {
    const rows = [box('d', 0, 12, 12, 12), box('b', 12, 0, 12, 12), box('a', 0, 0, 12, 12), box('e', 12, 12, 12, 12)];
    expect(reading(rows).map((b) => b.id)).toEqual(['a', 'b', 'd', 'e']);
  });
});
