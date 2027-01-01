// Made-up economic numbers. They follow no real history on purpose, so that nobody takes them for readings.
import { called } from '../data/format';
import { INDICATORS } from '../data/indicators';
import { monthsTo } from '../data/read';
import type { Every } from '../data/shapes';
import type { Reading } from '../data/source';
import { random } from '../trial/sampleData';
import { TODAY } from './prices';

/** One point a month from January 2017 to this one, whatever a series does, so every chart has the same time axis. */
const COUNT = 120;
const grid = monthsTo(TODAY, COUNT);
const [SEP, OCT, NOV, DEC] = [COUNT - 4, COUNT - 3, COUNT - 2, COUNT - 1];

interface Recipe { now: number; swing: number; every: Every; last: number; out: string; from: string; /** How much of the two countries' shared cycle it follows. */ shared?: number; /** How much it jumps about from month to month. */ rough?: number; /** A month that was never published. */ never?: number }

/** Slow waves, a wander, and some noise that is gone the next month. */
function wave(seed: number, rough: number): number[] {
  const next = random(seed);
  const small = () => (next() + next() + next() - 1.5) * rough;
  const [a, b] = [next() * 2 * Math.PI, next() * 2 * Math.PI];
  let own = 0;
  return grid.map((_, k) => { own = own * 0.9 + small() * 0.7; return 0.7 * Math.sin((2 * Math.PI * k) / 67 + a) + 0.3 * Math.sin((2 * Math.PI * k) / 29 + b) + own + small() * 0.5; });
}
/** A central bank meets about every six weeks and moves a quarter point at a time, once the case is clear. */
function decided(want: readonly number[], now: number): number[] {
  let rate = Math.round(want[0] * 4) / 4;
  const path = want.map((w, k) => { if (k % 2 && Math.abs(w - rate) > 0.22) rate += Math.sign(w - rate) * (Math.abs(w - rate) > 0.7 ? 0.5 : 0.25); return rate; });
  return path.map((r) => r + now - path[path.length - 1]);
}

function side(seed: number, both: number[], r: Recipe, places: number): Reading {
  const share = r.shared ?? 0.6;
  const mine = wave(seed, r.every === 'day' ? 0 : r.rough ?? 0.45);
  const raw = grid.map((_, k) => (share * both[k] + (1 - share) * mine[k]) * r.swing);
  const all = r.every === 'day' ? decided(raw, r.now) : raw.map((v) => Math.round((r.now + v - raw[r.last]) * 10 ** places) / 10 ** places);
  const step = r.every === 'quarter' ? 3 : 1;
  const points = all.flatMap((value, k) => (k > r.last || k === r.never || (r.last - k) % step ? [] : [{ time: grid[k], value }]));
  // A policy rate is the same for months, so the one before is the last different one.
  const earlier = r.every === 'day' ? points.findLast((p) => p.value !== r.now)?.value ?? null : r.never === r.last - step ? null : points[points.length - 2].value;
  return { every: r.every, points, latest: r.now, before: earlier, covers: r.every === 'day' ? 'Today' : called(grid[r.last], r.every).split(' ')[0], out: r.out, from: r.from };
}

const [FRED, STATCAN, BANK] = ['FRED', 'Statistics Canada', 'the Bank of Canada'].map((who) => `made up, and would come from ${who}`);

const RECIPES: Record<string, [us: Recipe, canada: Recipe]> = {
  gdp: [{ now: 1.9, swing: 1.6, every: 'quarter', last: SEP, out: 'Dec 22', from: FRED }, { now: 1.2, swing: 1.7, every: 'quarter', last: SEP, out: 'Nov 27', from: STATCAN }],
  unemployment: [{ now: 4.9, swing: 1, every: 'month', last: NOV, out: 'Dec 4', from: FRED, rough: 0.35 }, { now: 6.2, swing: 1.3, every: 'month', last: NOV, out: 'Dec 4', from: STATCAN }],
  jobs: [{ now: 1.1, swing: 1.1, every: 'month', last: NOV, out: 'Dec 4', from: FRED }, { now: 0.8, swing: 1.3, every: 'month', last: NOV, out: 'Dec 4', from: STATCAN }],
  openings: [{ now: 4.8, swing: 0.9, every: 'month', last: OCT, out: 'Dec 8', from: FRED, never: SEP }, { now: 3.4, swing: 0.8, every: 'month', last: SEP, out: 'Nov 26', from: STATCAN }],
  inflation: [{ now: 2.6, swing: 1.1, every: 'month', last: NOV, out: 'Dec 23', from: FRED }, { now: 1.8, swing: 1.2, every: 'month', last: NOV, out: 'Dec 15', from: STATCAN }],
  core: [{ now: 2.9, swing: 0.8, every: 'month', last: NOV, out: 'Dec 23', from: FRED }, { now: 2.3, swing: 0.8, every: 'month', last: NOV, out: 'Dec 15', from: BANK }],
  pay: [{ now: 3.9, swing: 1, every: 'month', last: NOV, out: 'Dec 4', from: FRED }, { now: 3.1, swing: 1.4, every: 'month', last: NOV, out: 'Dec 4', from: STATCAN }],
  retail: [{ now: 1.7, swing: 2.4, every: 'month', last: NOV, out: 'Dec 15', from: FRED, rough: 0.7 }, { now: 0.4, swing: 2.6, every: 'month', last: OCT, out: 'Dec 18', from: STATCAN, rough: 0.7 }],
  saving: [{ now: 5.1, swing: 1.4, every: 'month', last: NOV, out: 'Dec 23', from: FRED }, { now: 3.8, swing: 1.9, every: 'quarter', last: SEP, out: 'Nov 27', from: STATCAN }],
  debt: [{ now: 10.6, swing: 0.7, every: 'quarter', last: SEP, out: 'Dec 18', from: FRED }, { now: 13.9, swing: 0.9, every: 'quarter', last: SEP, out: 'Dec 11', from: STATCAN }],
  starts: [{ now: 4.2, swing: 0.8, every: 'month', last: NOV, out: 'Dec 17', from: FRED, rough: 1.1 }, { now: 6.1, swing: 1.2, every: 'month', last: NOV, out: 'Dec 16', from: STATCAN, rough: 1.2 }],
  homes: [{ now: 3.3, swing: 3.4, every: 'month', last: OCT, out: 'Dec 22', from: FRED }, { now: -1.2, swing: 4, every: 'month', last: NOV, out: 'Dec 21', from: STATCAN }],
  policy: [{ now: 3.5, swing: 2.1, every: 'day', last: DEC, out: 'Dec 9', from: FRED, shared: 0.8 }, { now: 2.5, swing: 2, every: 'day', last: DEC, out: 'Dec 9', from: BANK, shared: 0.8 }],
};

const made = new Map(INDICATORS.map(({ id, places }) => {
  const seed = [...id].reduce((n, c) => n * 31 + c.charCodeAt(0), 5);
  const both = wave(seed, 0.08);
  const [us, canada] = RECIPES[id];
  return [id, { us: side(seed + 1, both, us, places), canada: side(seed + 2, both, canada, places) }];
}));
export const reading = (id: string): { us: Reading; canada: Reading } | null => made.get(id) ?? null;
