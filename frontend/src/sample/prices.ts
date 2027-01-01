import { addTradingDays, isTradingDay, newYorkTime, sessionSlots, type YMD } from '../charts/calendar';
import type { Bar } from '../charts/priceChart';
import type { Frame } from '../data/shapes';
import type { Listed, SymbolType } from '../data/source';
import { dateOf, random, stamp, weeklyBars } from '../trial/sampleData';

// Made-up prices, shaped to fit the made-up portfolio and to end at its prices.

export const TODAY: YMD = '2026-12-24';
/** The last price came at 11:20 am. The market closes at 1:00 pm that day. */
export const NOW = newYorkTime(TODAY, 11) + 20 * 60;
export const CLOCK = '11:20 am, 15 min delayed';

interface Path {
  name: string;
  now: number;
  prev: number;
  beta: number;
  /** Its own daily noise, in percent. */
  own: number;
  /** [trading days ago, price] that the path passes through. */
  through: [number, number][];
  /** Picks another random path. */
  seed?: number;
  /** Worked out from another series instead, such as a yield from a bond fund. */
  from?: (closes: (symbol: string) => number[]) => number[];
}

/** A fund that makes twice the day's move, every day, less its fee and borrowing. */
function twice(closes: number[], last: number): number[] {
  const out = [1];
  for (let i = 1; i < closes.length; i++) out.push(out[i - 1] * (1 + 2 * (closes[i] / closes[i - 1] - 1) - 0.0525 / 252));
  return out.map((x) => (x / out[out.length - 1]) * last);
}

const PATHS: Record<string, Path> = {
  XLK: { name: 'Technology', now: 291.4, prev: 289.0, beta: 1.05, own: 0.5, through: [[15, 284], [45, 271], [110, 252], [250, 214], [620, 148]] },
  XLF: { name: 'Financials', now: 57.3, prev: 56.9, beta: 0.55, own: 0.6, through: [[20, 55.1], [60, 54.8], [130, 52.2], [250, 48], [620, 36]] },
  XLV: { name: 'Health care', now: 148.2, prev: 148.9, beta: 0.35, own: 0.6, through: [[25, 154], [70, 149], [150, 139], [260, 137], [620, 131]] },
  XLY: { name: 'Consumer discretionary', now: 238.6, prev: 237.7, beta: 1.0, own: 0.6, through: [[18, 244], [60, 236], [140, 221], [260, 212], [620, 163]] },
  XLP: { name: 'Consumer staples', now: 79.1, prev: 78.98, beta: 0.2, own: 0.5, through: [[30, 77.2], [80, 80.4], [160, 81.6], [260, 79], [620, 71]] },
  XLE: { name: 'Energy', now: 88.7, prev: 88.1, beta: 0.35, own: 1.1, through: [[22, 91.8], [70, 86], [150, 84.5], [260, 90], [620, 86]] },
  XLI: { name: 'Industrials', now: 158.9, prev: 158.2, beta: 0.6, own: 0.5, through: [[20, 155], [70, 152], [150, 146], [260, 131], [620, 105]] },
  XLB: { name: 'Materials', now: 91.5, prev: 91.6, beta: 0.5, own: 0.7, through: [[25, 89.2], [80, 90.4], [150, 88], [260, 85], [620, 80]] },
  XLU: { name: 'Utilities', now: 86.2, prev: 85.4, beta: 0.25, own: 0.7, through: [[25, 88.9], [70, 87], [150, 82], [260, 76], [620, 62]] },
  SPY: { name: 'S&P 500', now: 698.4, prev: 696.2, beta: 0.72, own: 0.15, through: [[20, 688], [60, 672], [140, 640], [260, 590], [620, 440]] },
  QQQ: { name: 'Nasdaq-100', now: 636.1, prev: 632.4, beta: 1, own: 0.1, through: [[8, 628], [22, 612], [27, 603], [60, 588], [130, 556], [260, 512], [620, 365]] },
  IWM: { name: 'US small caps', now: 251.8, prev: 250.9, beta: 0.85, own: 0.96, seed: 1, through: [[8, 255], [30, 244], [70, 241], [150, 222], [260, 221], [620, 178]] },
  'XIU.TO': { name: 'Canada', now: 46.8, prev: 46.71, beta: 0.5, own: 0.53, seed: 1, through: [[20, 46.2], [60, 45.7], [95, 45.1], [160, 42.5], [260, 38], [620, 30.5]] },
  VT: { name: 'World shares', now: 142.7, prev: 142.3, beta: 0.65, own: 0.2, through: [[25, 140], [80, 136], [160, 129], [260, 118], [620, 95]] },
  IEF: { name: 'US Treasuries, 7 to 10 years', now: 96.4, prev: 96.2, beta: -0.05, own: 0.35, through: [[25, 95.2], [80, 96.9], [160, 95.1], [260, 93], [620, 94]] },
  UUP: { name: 'US dollar index fund', now: 27.6, prev: 27.65, beta: -0.1, own: 0.35, through: [[25, 27.9], [80, 27.4], [160, 28.1], [260, 29.4], [620, 28]] },
  GLD: { name: 'Gold', now: 402.6, prev: 404.1, beta: 0.05, own: 0.9, through: [[3, 408], [6, 411], [10, 414], [14, 421], [19, 419], [24, 417], [30, 414], [34, 411], [60, 392], [130, 351], [260, 262], [620, 178]] },
  USO: { name: 'Crude oil fund', now: 72.8, prev: 72.8, beta: 0.3, own: 2.07, through: [[7, 70.9], [25, 69], [70, 74], [150, 77], [260, 74], [620, 73]] },
  AMD: { name: 'AMD', now: 214.6, prev: 219.1, beta: 1.7, own: 2.06, seed: 16, through: [[3, 226], [9, 236], [16, 229], [21, 224], [26, 218], [32, 214], [37, 216], [41, 213], [48, 203], [60, 192], [130, 161], [260, 128], [620, 141]] },
  PTON: { name: 'Peloton', now: 8.65, prev: 8.81, beta: 1.5, own: 4.23, seed: 1, through: [[8, 9.1], [14, 9.4], [25, 9.8], [40, 10.2], [54, 10.35], [80, 9.4], [150, 7.8], [260, 9.2], [620, 6.1]] },
  NVDA: { name: 'Nvidia', now: 186.2, prev: 184.6, beta: 1.6, own: 1.3, through: [[15, 181], [45, 172], [110, 158], [250, 131], [620, 62]] },
  MSFT: { name: 'Microsoft', now: 512.4, prev: 508.9, beta: 0.85, own: 0.7, through: [[20, 505], [70, 498], [150, 470], [250, 430], [620, 372]] },
  AAPL: { name: 'Apple', now: 268.1, prev: 266.9, beta: 0.85, own: 0.8, through: [[20, 272], [70, 251], [150, 228], [250, 232], [620, 190]] },
  SMH: { name: 'Chip makers', now: 352.6, prev: 349.9, beta: 1.45, own: 0.7, through: [[10, 361], [20, 344], [45, 322], [110, 296], [250, 236], [620, 158]] },
  RSP: { name: 'S&P 500, equal weight', now: 196.3, prev: 195.8, beta: 0.55, own: 0.25, through: [[20, 194], [60, 193], [140, 187], [260, 180], [620, 148]] },
  XLC: { name: 'Communications', now: 118.2, prev: 117.6, beta: 0.85, own: 0.5, through: [[20, 116], [60, 113], [140, 106], [260, 97], [620, 72]] },
  EEM: { name: 'Emerging markets', now: 54.6, prev: 54.4, beta: 0.6, own: 0.6, through: [[20, 53.8], [60, 53.1], [140, 49], [260, 44], [620, 40]] },
  HYG: { name: 'High-yield bonds', now: 80.9, prev: 80.85, beta: 0.14, own: 0.12, through: [[12, 81.4], [25, 81.6], [80, 81.2], [160, 80.1], [260, 79], [620, 75.5]] },
  IEI: { name: 'US Treasuries, 3 to 7 years', now: 119.2, prev: 119.05, beta: -0.03, own: 0.2, through: [[25, 118.6], [80, 119.4], [160, 118.2], [260, 116.4], [620, 115.9]] },
  LQD: { name: 'Company bonds', now: 111.8, prev: 111.5, beta: 0.02, own: 0.32, through: [[25, 110.6], [80, 112.3], [160, 109.8], [260, 108], [620, 107]] },
  TLT: { name: 'US Treasuries, 20 years', now: 88.6, prev: 88.1, beta: -0.05, own: 0.75, through: [[25, 86.4], [80, 89.9], [160, 86.8], [260, 87.5], [620, 94]] },
  CPER: { name: 'Copper', now: 31.2, prev: 31.1, beta: 0.35, own: 1.0, through: [[20, 32.1], [60, 31.5], [140, 29], [260, 26.4], [620, 23]] },
  VIXY: { name: 'Volatility, near futures', now: 38.4, prev: 38.9, beta: -2.4, own: 1.6, through: [[8, 36.5], [27, 45], [60, 42], [140, 47], [260, 58], [620, 105]] },
  USDCAD: { name: 'US dollar in Canadian dollars', now: 1.38, prev: 1.3815, beta: -0.08, own: 0.3, through: [[25, 1.391], [80, 1.374], [160, 1.386], [260, 1.41], [620, 1.35]] },
  US2Y: { name: 'US 2-year yield', now: 3.52, prev: 3.54, beta: 0.05, own: 0.9, through: [[25, 3.6], [80, 3.55], [160, 3.85], [260, 4.2], [620, 4.7]] },
  US10Y: { name: 'US 10-year yield', now: 4.12, prev: 0, beta: 0, own: 0, through: [], from: (c) => { const p = c('IEF'); const last = p[p.length - 1]; return p.map((x) => 4.12 - (Math.log(x / last) / 7.5) * 100); } },
  US10R: { name: 'US 10-year yield after inflation', now: 1.84, prev: 0, beta: 0, own: 0, through: [], from: (c) => { const y = c('US10Y'); const g = c('CPER'); const l = y.length - 1; return y.map((x, i) => x - 2.28 - Math.log(g[i] / g[l]) * 0.55); } },
  QLD: { name: '2x Nasdaq-100 fund', now: 142.3, prev: 0, beta: 0, own: 0, through: [], from: (c) => twice(c('QQQ'), 142.3) },
  AMDL: { name: '2x AMD fund', now: 61.4, prev: 0, beta: 0, own: 0, through: [], from: (c) => twice(c('AMD'), 61.4) },
  UWM: { name: '2x small-cap fund', now: 48.2, prev: 0, beta: 0, own: 0, through: [], from: (c) => twice(c('IWM'), 48.2) },
  MCL: { name: 'Crude oil', now: 61.2, prev: 61.2, beta: 0.3, own: 2.07, through: [[7, 59.8], [25, 58.4], [70, 63], [150, 67], [260, 70], [620, 76]] },
};

/** No price has come for these today, so their last one is yesterday's close. */
export const stale = (symbol: string): boolean => symbol === 'MCL' || symbol === 'USO';

const typeOf = (s: string): SymbolType => (['AMD', 'PTON', 'NVDA', 'MSFT', 'AAPL'].includes(s) ? 'Stock' : s === 'MCL' ? 'Future' : s === 'USDCAD' ? 'Currency' : /^US\d+[YR]$/.test(s) ? 'Rate' : 'Fund');
export const listed: Listed[] = Object.entries(PATHS).map(([symbol, p]) => ({ symbol, name: p.name, type: typeOf(symbol) }));
/** Toronto tickers are read with or without their ending. */
export const known = (symbol: string): string | null => (symbol in PATHS ? symbol : `${symbol}.TO` in PATHS ? `${symbol}.TO` : null);

const COUNT = 640;
const days: YMD[] = [];
for (let d: YMD = isTradingDay(TODAY) ? TODAY : addTradingDays(TODAY, -1); days.length < COUNT; d = addTradingDays(d, -1)) days.unshift(d);

/** Roughly bell-shaped, with a spread of 1. */
const bell = (next: () => number): number => (next() + next() + next() + next() - 2) * 1.73;
const marketNext = random(20);
const market = days.map(() => 1.2 * bell(marketNext));

function remember<T>(make: (symbol: string) => T): (symbol: string) => T {
  const made = new Map<string, T>();
  return (symbol) => { if (!made.has(symbol)) made.set(symbol, make(symbol)); return made.get(symbol)!; };
}

const daily: (symbol: string) => Bar[] = remember((symbol) => {
  const p = PATHS[symbol];
  const next = random([...symbol].reduce((n, c) => n * 31 + c.charCodeAt(0), 7) + (p.seed ?? 0));
  const given = p.from?.((other) => daily(other).map((b) => b.close));
  // A free random path, then bent so that it passes through the given prices.
  const free: number[] = [];
  let level = 0;
  for (let i = 0; i < COUNT; i++) free.push((level += (p.beta * market[i] + p.own * bell(next)) / 100));
  const pins: [number, number][] = [[0, p.now] as [number, number], [1, p.prev] as [number, number], ...p.through].map(([ago, price]): [number, number] => [COUNT - 1 - ago, Math.log(price)]).sort((a, b) => a[0] - b[0]);
  const closes = given ?? free.map((f, i) => {
    const right = pins.findIndex(([at]) => at >= i);
    const [bAt, b] = pins[Math.max(right, 0)];
    const [aAt, a] = pins[Math.max(right - 1, 0)];
    const share = bAt === aAt ? 1 : (i - aAt) / (bAt - aAt);
    const had = free[aAt] + (free[bAt] - free[aAt]) * share;
    return Math.exp(right <= 0 ? f - free[bAt] + b : f - had + a + (b - a) * share);
  });
  const reach = given ? 0.004 : (Math.abs(p.beta) * 0.6 + p.own * 0.7) / 100;
  return closes.map((close, i) => {
    const before = i ? closes[i - 1] : close;
    const open = before * (1 + reach * 0.5 * bell(next));
    return { time: stamp(days[i]), open, close, high: Math.max(open, close) * (1 + reach * next()), low: Math.min(open, close) * (1 - reach * next()), volume: Math.round(1_000_000 * (0.6 + next() + 14 * Math.abs(close / before - 1))) };
  });
});

/** Five-minute bars that open, close, peak and dip where each day's own bar does. Today's stop at the last price. */
const fiveMinutes: (symbol: string) => Bar[] = remember((symbol) => {
  const next = random([...symbol].reduce((n, c) => n * 33 + c.charCodeAt(0), 11));
  const small = () => next() + next() + next() - 1.5;
  return daily(symbol).slice(-45).flatMap((d) => {
    const slots = sessionSlots(dateOf(d.time), 5).filter((t) => t <= NOW);
    const free = [0];
    slots.forEach(() => free.push(free[free.length - 1] + small()));
    const wander = free.map((f, i) => f - (free[slots.length] * i) / slots.length);
    const reach = Math.max(...wander.map(Math.abs)) || 1;
    const room = Math.max(d.high - Math.max(d.open, d.close), Math.min(d.open, d.close) - d.low, 0.002 * d.open);
    const at = (i: number) => d.open + ((d.close - d.open) * i) / slots.length + (wander[i] / reach) * room;
    return slots.map((time, i) => {
      const [open, close, tail] = [at(i), at(i + 1), 0.0006 * d.open];
      return { time, open, close, high: Math.max(open, close) + tail * next(), low: Math.min(open, close) - tail * next(), volume: 0 };
    });
  });
});

/** One-minute bars of the last five days. The five in each five-minute bar open, close, peak and dip where it does. */
const minutes: (symbol: string) => Bar[] = remember((symbol) => {
  const next = random([...symbol].reduce((n, c) => n * 35 + c.charCodeAt(0), 5));
  return fiveMinutes(symbol).slice(-78 * 5).flatMap((f) => {
    const slots = Array.from({ length: 5 }, (_, k) => f.time + k * 60).filter((t) => t <= NOW);
    const inside = (p: number) => Math.max(f.low, Math.min(f.high, p));
    const path = [f.open, ...slots.slice(1).map((_, k) => inside(f.open + ((f.close - f.open) * (k + 1)) / slots.length + (f.high - f.low) * 0.6 * (next() - 0.5))), f.close];
    const list = slots.map((time, k) => {
      const [open, close, tail] = [path[k], path[k + 1], 0.12 * (f.high - f.low)];
      return { time, open, close, high: inside(Math.max(open, close) + tail * next()), low: inside(Math.min(open, close) - tail * next()), volume: 0 };
    });
    list.reduce((a, b) => (b.high > a.high ? b : a)).high = f.high;
    list.reduce((a, b) => (b.low < a.low ? b : a)).low = f.low;
    return list;
  });
});

const hourly: (symbol: string) => Bar[] = remember((symbol) => {
  const out: Bar[] = [];
  let slots: number[] = [];
  let date = '';
  for (const b of fiveMinutes(symbol)) {
    const d = new Date((b.time - 5 * 3600) * 1000).toISOString().slice(0, 10);
    if (d !== date) { date = d; slots = sessionSlots(d, 60); }
    const start = slots.filter((s) => s <= b.time).at(-1) ?? b.time;
    const last = out.at(-1);
    if (last?.time === start) Object.assign(last, { high: Math.max(last.high, b.high), low: Math.min(last.low, b.low), close: b.close });
    else out.push({ ...b, time: start });
  }
  return out;
});

export function bars(symbol: string, frame: Frame): readonly Bar[] | null {
  const s = known(symbol);
  if (!s) return null;
  // A market with no price today stops at its last close, on every interval.
  const cut = (list: Bar[]) => (stale(s) ? list.filter((b) => b.time < stamp(TODAY)) : list);
  if (frame === '1m') return cut(minutes(s));
  if (frame === '5m') return cut(fiveMinutes(s)).slice(-78 * 12);
  if (frame === '1h') return cut(hourly(s));
  return frame === 'Week' ? weeklyBars(cut(daily(s))) : cut(daily(s));
}
