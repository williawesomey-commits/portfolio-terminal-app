/** Tells what a new set of numbers changes, so that a drawing only touches that. */

/** Whether two values say the same thing, however deep. For plain data, as every shape is. */
export function equal(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (typeof a !== 'object' || typeof b !== 'object' || !a || !b || Array.isArray(a) !== Array.isArray(b)) return false;
  const [x, y] = [a as Record<string, unknown>, b as Record<string, unknown>];
  const keys = Object.keys(x);
  return keys.length === Object.keys(y).length && keys.every((k) => k in y && equal(x[k], y[k]));
}

export interface Tail<T> {
  /** The last bar if it moved, then any new ones. */
  next: T[];
  /** How many of the oldest bars are no longer in the list. */
  gone: number;
}

/**
 * How a list of bars differs from the one a chart holds: not at all, only at its end, or in some way that means starting again.
 * A list may drop its oldest bars as it moves on, so the two are lined up by time and not by place.
 */
export function change<T extends { time: number }>(held: readonly T[], now: readonly T[]): Tail<T> | 'all' | null {
  if (held === now || (!held.length && !now.length)) return null;
  const gone = now.length ? held.findIndex((b) => b.time === now[0].time) : -1;
  // The number of bars in both. The last of them may have moved.
  const both = held.length - gone;
  if (gone < 0 || now.length < both || now[both - 1].time !== held[held.length - 1].time) return 'all';
  for (let k = 0; k < both - 1; k++) if (!equal(held[gone + k], now[k])) return 'all';
  const next = now.slice(equal(held[held.length - 1], now[both - 1]) ? both : both - 1);
  return next.length || gone ? { next, gone } : null;
}
