/**
 * Where widgets sit on a board. A board is 24 across, and 24 down fills the window. Those are only units:
 * an edge can be anywhere between them. Every function here returns a new list and changes nothing.
 */

export const COLS = 24;
/** A board can be longer than this, and then it scrolls. */
export const ROWS = 24;

export interface Spot { x: number; y: number; w: number; h: number }
export interface Box extends Spot { id: string }
export interface Size { w: number; h: number }
type Least = (id: string) => Size;

/** A line between widgets that can be dragged. `before` ends on it and `after` starts on it. */
export interface Seam { axis: 'x' | 'y'; at: number; from: number; to: number; before: string[]; after: string[] }

export interface Drop { kind: 'swap' | 'beside' | 'move'; boxes: Box[]; at: Spot }

/** Edges are kept to a thousandth, about a twentieth of a pixel. Two that meet then hold the same number, however often they are dragged. */
export const keep = (n: number): number => Math.round(n * 1000) / 1000 + 0;
/** Anything smaller is only rounding. */
const HAIR = 0.0005;
const meets = (a: number, b: number): boolean => Math.abs(a - b) < HAIR;
/** Each edge once, from first to last. */
const edges = (values: number[]): number[] => values.sort((a, b) => a - b).filter((v, k, all) => !k || !meets(v, all[k - 1]));

/** Side by side for at least part of their height. */
const level = (a: Spot, b: Spot): boolean => a.y < b.y + b.h - HAIR && b.y < a.y + a.h - HAIR;
const above = (a: Spot, b: Spot): boolean => a.x < b.x + b.w - HAIR && b.x < a.x + a.w - HAIR;
export const overlaps = (a: Spot, b: Spot): boolean => level(a, b) && above(a, b);
const free = (s: Spot, boxes: readonly Box[]): boolean => !boxes.some((b) => overlaps(s, b));
export const bottom = (boxes: readonly Box[]): number => Math.max(0, ...boxes.map((b) => b.y + b.h));

/** Lets one piece of code handle both directions: a row seen sideways is a column. */
const turn = (b: Box): Box => ({ id: b.id, x: b.y, y: b.x, w: b.h, h: b.w });

export function swap(boxes: readonly Box[], a: string, b: string): Box[] {
  const [one, two] = [boxes.find((o) => o.id === a)!, boxes.find((o) => o.id === b)!];
  return boxes.map((o) => (o.id === a ? { ...two, id: a } : o.id === b ? { ...one, id: b } : o));
}

/** The widgets on one side of a space, if together they match that side exactly. */
function filled(boxes: readonly Box[], gap: Spot): Box[] | null {
  for (const [touches, grow] of [
    [(b: Box) => meets(b.x + b.w, gap.x), (b: Box) => ({ ...b, w: keep(b.w + gap.w) })],
    [(b: Box) => meets(b.x, gap.x + gap.w), (b: Box) => ({ ...b, x: gap.x, w: keep(b.w + gap.w) })],
  ] as const) {
    const side = boxes.filter((b) => touches(b) && level(b, gap));
    const inside = side.every((b) => b.y > gap.y - HAIR && b.y + b.h < gap.y + gap.h + HAIR);
    if (side.length && inside && meets(side.reduce((t, b) => t + b.h, 0), gap.h)) return boxes.map((b) => (side.includes(b) ? grow(b) : b));
  }
  return null;
}

/** Takes a widget off the board. Its neighbours fill the space when they fit it exactly. */
export function take(boxes: readonly Box[], id: string): Box[] {
  const gone = boxes.find((b) => b.id === id)!;
  const rest = boxes.filter((b) => b.id !== id);
  return filled(rest, gone) ?? filled(rest.map(turn), turn(gone))?.map(turn) ?? rest;
}

function linesAcross(boxes: readonly Box[], axis: 'x' | 'y'): Seam[] {
  const out: Seam[] = [];
  for (const at of edges(boxes.flatMap((b) => [b.x, b.x + b.w]))) {
    if (meets(at, 0) || (axis === 'x' && meets(at, COLS))) continue;
    const starts = (b: Box): boolean => meets(b.x, at);
    const left = new Set(boxes.filter((b) => meets(b.x + b.w, at) || starts(b)));
    while (left.size) {
      // Widgets share a line when they face each other across it. Meeting end to end is not enough.
      const group = [left.values().next().value!];
      left.delete(group[0]);
      for (let i = 0; i < group.length; i++) for (const b of left) if (starts(b) !== starts(group[i]) && level(b, group[i])) { group.push(b); left.delete(b); }
      out.push({
        axis, at: keep(at), from: Math.min(...group.map((b) => b.y)), to: Math.max(...group.map((b) => b.y + b.h)),
        before: group.filter((b) => !starts(b)).map((b) => b.id), after: group.filter(starts).map((b) => b.id),
      });
    }
  }
  return out;
}
export const seams = (boxes: readonly Box[]): Seam[] => [...linesAcross(boxes, 'x'), ...linesAcross(boxes.map(turn), 'y')];

/** Where a line is now. It may have moved since the seam was found. */
function place(boxes: readonly Box[], seam: Seam): number {
  const b = boxes.find((o) => o.id === (seam.before[0] ?? seam.after[0]))!;
  return seam.before.length ? b.x + b.w : b.x;
}

/** Moves a line by exactly `by`, or as far as it can go. What one side gains, the other gives up. */
export function pull(boxes: readonly Box[], seam: Seam, by: number, least: Least): Box[] {
  const flat = seam.axis === 'x';
  const from = flat ? [...boxes] : boxes.map(turn);
  const at = place(from, seam);
  const [growing, shrinking] = by > 0 ? [seam.before, seam.after] : [seam.after, seam.before];
  const still = from.filter((b) => !seam.before.includes(b.id) && !seam.after.includes(b.id));
  // A board can get longer, never wider.
  let most = Math.min(Math.abs(by), by < 0 ? at : flat ? COLS - at : Infinity);
  for (const b of from) {
    if (shrinking.includes(b.id)) most = Math.min(most, Math.max(0, b.w - (flat ? least(b.id).w : least(b.id).h)));
    // With nothing there to give way, it stops at the next widget.
    if (growing.includes(b.id)) for (const o of still) {
      const space = by > 0 ? o.x - at : at - o.x - o.w;
      if (level(b, o) && space > -HAIR) most = Math.min(most, Math.max(0, space));
    }
  }
  const go = keep(Math.sign(by) * most);
  const next = from.map((b) => (seam.before.includes(b.id) ? { ...b, w: keep(b.w + go) } : seam.after.includes(b.id) ? { ...b, x: keep(b.x + go), w: keep(b.w - go) } : b));
  return flat ? next : next.map(turn);
}

/** Once a line is let go, it joins another that is less than `reach` away, so edges that look level are level. */
export function settle(boxes: readonly Box[], seam: Seam, reach: number, least: Least): Box[] {
  const from = seam.axis === 'x' ? boxes : boxes.map(turn);
  const at = place(from, seam);
  const near = from.filter((b) => !seam.before.includes(b.id) && !seam.after.includes(b.id)).flatMap((b) => [b.x, b.x + b.w])
    .reduce((a, b) => (Math.abs(b - at) < Math.abs(a - at) ? b : a), Infinity);
  return Math.abs(near - at) < reach && !meets(near, at) ? pull(boxes, seam, near - at, least) : [...boxes];
}

/** Puts a widget beside another, which gives up half its place. Null when either half would be too small. */
function beside(boxes: readonly Box[], id: string, on: string, side: 'left' | 'right' | 'top' | 'bottom', least: Least): Drop | null {
  const across = side === 'left' || side === 'right';
  const rest = take(boxes, id).map((b) => (across ? b : turn(b)));
  const host = rest.find((b) => b.id === on)!;
  const half = keep(host.w / 2);
  const small = (who: string): number => (across ? least(who).w : least(who).h);
  if (half < small(id) || host.w - half < small(on)) return null;
  const first = side === 'left' || side === 'top';
  const mine: Box = { ...host, id, x: first ? host.x : keep(host.x + host.w - half), w: half };
  const theirs: Box = { ...host, x: first ? keep(host.x + half) : host.x, w: keep(host.w - half) };
  const next = [...rest.map((b) => (b.id === on ? theirs : b)), mine].map((b) => (across ? b : turn(b)));
  // Keep the order the board had, so nothing is drawn again without need.
  const order = boxes.map((b) => next.find((o) => o.id === b.id)!);
  return { kind: 'beside', boxes: order, at: order.find((b) => b.id === id)! };
}

/** Every empty space around a point that can't be made any bigger. */
function spaces(boxes: readonly Box[], at: { x: number; y: number }, end: number): Spot[] {
  const out: Spot[] = [];
  const tops = [0, ...boxes.map((b) => b.y + b.h)].filter((y) => y <= at.y);
  const ends = [end, ...boxes.map((b) => b.y)].filter((y) => y > at.y);
  for (const y of tops) for (const to of ends) {
    const beside = boxes.filter((b) => level(b, { x: 0, y, w: COLS, h: to - y }));
    const left = Math.max(0, ...beside.filter((b) => b.x <= at.x).map((b) => b.x + b.w));
    const right = Math.min(COLS, ...beside.filter((b) => b.x > at.x).map((b) => b.x));
    if (left <= at.x) out.push({ x: left, y, w: right - left, h: to - y });
  }
  return out;
}

/** What letting go of a widget here would do. */
export function drop(boxes: readonly Box[], id: string, at: { x: number; y: number }, least: Least): Drop | null {
  const me = boxes.find((b) => b.id === id)!;
  const under = boxes.find((b) => at.x >= b.x && at.x < b.x + b.w && at.y >= b.y && at.y < b.y + b.h);
  if (under?.id === id || at.x < 0 || at.y < 0 || at.x >= COLS) return null;
  if (!under) {
    const end = Math.max(ROWS, bottom(boxes));
    if (at.y >= end) return null;
    const small = least(id);
    let best: Spot | null = null;
    for (const s of spaces(boxes.filter((b) => b.id !== id), at, end)) {
      const [w, h] = [keep(Math.min(me.w, s.w)), keep(Math.min(me.h, s.h))];
      if (w < Math.min(small.w, me.w) || h < Math.min(small.h, me.h) || (best && w * h <= best.w * best.h)) continue;
      // Centred on the pointer, but never leaving a sliver between it and the edge of the space.
      const along = (point: number, from: number, room: number, size: number): number => { const p = Math.max(from, Math.min(from + room - size, point - size / 2)); return keep(p - from < 1 ? from : from + room - size - p < 1 ? from + room - size : p); };
      best = { x: along(at.x, s.x, s.w, w), y: along(at.y, s.y, s.h, h), w, h };
    }
    return best && { kind: 'move', boxes: boxes.map((b) => (b.id === id ? { ...best, id } : b)), at: best };
  }
  const u = (at.x - under.x) / under.w;
  const v = (at.y - under.y) / under.h;
  const middle = Math.abs(u - 0.5) < 0.25 && Math.abs(v - 0.5) < 0.25;
  if (!middle) {
    const sides = [['left', u], ['right', 1 - u], ['top', v], ['bottom', 1 - v]] as const;
    const next = beside(boxes, id, under.id, sides.reduce((a, b) => (b[1] < a[1] ? b : a))[0], least);
    if (next) return next;
  }
  return { kind: 'swap', boxes: swap(boxes, id, under.id), at: { x: under.x, y: under.y, w: under.w, h: under.h } };
}

/** The first empty place of this size, in reading order. It always touches something above it and on its left. */
function first(boxes: readonly Box[], { w, h }: Size, cols: number, end = Infinity): Spot | null {
  const xs = edges([0, ...boxes.map((b) => b.x + b.w)]);
  for (const y of edges([0, ...boxes.map((b) => b.y + b.h)])) for (const x of xs) if (x + w < cols + HAIR && y + h < end + HAIR && free({ x, y, w, h }, boxes)) return { x: keep(x), y: keep(y), w, h };
  return null;
}
/** How far a widget could reach to the right before it met another. Turn it for downwards. */
const reach = (s: Spot, others: readonly Box[], end: number): number => Math.min(end, ...others.filter((b) => b.x > s.x + s.w - HAIR && level(b, s)).map((b) => b.x)) - s.x;

/** Where a new widget goes: the first gap in view, then a smaller size in view, then underneath. */
export function fit(boxes: readonly Box[], want: Size, small: Size): Spot {
  const end = Math.max(ROWS, bottom(boxes));
  const whole = first(boxes, want, COLS, end);
  if (whole) return whole;
  const tight = first(boxes, { w: Math.min(small.w, want.w), h: Math.min(small.h, want.h) }, COLS, end);
  if (!tight) return { x: 0, y: keep(bottom(boxes)), ...want };
  tight.w = keep(Math.min(want.w, reach(tight, boxes, COLS)));
  tight.h = keep(Math.min(want.h, reach(turn({ ...tight, id: '' }), boxes.map(turn), end)));
  return tight;
}

/** Splits boxes wherever a line runs all the way between them from left to right. */
function bands(boxes: readonly Box[]): Box[][] {
  const out: Box[][] = [];
  let end = -Infinity;
  for (const b of [...boxes].sort((a, c) => a.y - c.y)) {
    if (b.y > end - HAIR) out.push([b]); else out[out.length - 1].push(b);
    end = Math.max(end, b.y + b.h);
  }
  return out;
}
/** The order you would read a board in: band by band when lines run right across it, or else column by column. */
export function reading(boxes: readonly Box[]): Box[] {
  if (boxes.length < 2) return [...boxes];
  const across = bands(boxes);
  if (across.length > 1) return across.flatMap(reading);
  const down = bands(boxes.map(turn));
  if (down.length > 1) return down.flatMap((c) => reading(c.map(turn)));
  return [...boxes].sort((a, b) => Math.round(a.y) - Math.round(b.y) || a.x - b.x);
}

/** Lets each widget grow until it meets another, or the edge. */
function grow(boxes: readonly Box[], cols: number): Box[] {
  const out = boxes.map((b) => ({ ...b }));
  const end = bottom(boxes);
  const flip = (b: Box, size: number): Box => ({ ...b, x: keep(size - b.x - b.w) });
  const stretch = (view: (b: Box) => Box, back: (b: Box) => Box, size: number): void => out.forEach((b, k) => { const s = view(b); out[k] = back({ ...s, w: keep(reach(s, out.filter((_, i) => i !== k).map(view), size)) }); });
  stretch((b) => b, (b) => b, cols);
  stretch((b) => flip(b, cols), (b) => flip(b, cols), cols);
  stretch(turn, turn, end);
  stretch((b) => flip(turn(b), end), (b) => turn(flip(b, end)), end);
  return out;
}

/** Closes the gaps on a board. Widgets only grow, so everything stays where you put it. */
export const tidy = (boxes: readonly Box[]): Box[] => grow(boxes, COLS);

/** The same widgets in fewer columns, for a narrow window, in the order you would read them, after the one that leads. Only ever shown, never saved. */
export function reflow(boxes: readonly Box[], cols: number, lead?: string): Box[] {
  const out: Box[] = [];
  for (const b of reading(boxes).sort((x, y) => Number(y.id === lead) - Number(x.id === lead))) out.push({ ...b, ...first(out, { w: Math.min(b.w, cols), h: b.h }, cols)! });
  return grow(out, cols);
}
