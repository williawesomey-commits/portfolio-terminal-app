import type { Level } from '../data/shapes';
import { shortDate } from '../data/format';
import type { Account, Dated, Leg, Position, Shock, Shocks } from '../data/source';
import { bars, TODAY } from './prices';

// A made-up portfolio. No number here comes from a real account.
// Every total is worked out from the holdings below, so two widgets can't disagree.

const FX = 1.38; // C$ for one US$
const RATE = 0.035;
const CASH = 5_140;
const REALISED = 4_310;

interface Holding {
  name: string;
  detail: string;
  kind: 'fund' | 'call' | 'put' | 'future';
  qty: number;
  mult: number;
  /** Now and at the last close. Options are priced from what they follow. */
  price?: number;
  prev?: number;
  cost: number;
  /** Priced in C$. Everything else is in US$. */
  cad?: true;
  leverage?: number;
  strike?: number;
  days?: number;
  vol?: number;
  /** The share of its value the broker asks you to keep. */
  margin?: number;
}

interface Thesis { why: string; until: string; limit: { below: boolean; price: number } | null; words?: string; confirmed: string }
interface Idea {
  id: string;
  name: string;
  side: 'Long' | 'Short' | 'Hedge';
  symbol: string;
  now: number;
  prev: number;
  /** Its move for each 1% on the Nasdaq-100. */
  beta: number;
  /** A normal day's move, in percent. */
  normal: number;
  noPrice?: true;
  legs: Holding[];
  test: string | null;
  thesis: Thesis | null;
  trades: string[];
}

const ideas: Idea[] = [
  {
    id: 'nasdaq', name: 'Nasdaq-100', side: 'Long', symbol: 'QQQ', now: 636.1, prev: 632.4, beta: 1, normal: 1.2, test: 'QQQ/SPY', trades: ['2026-09-29', '2026-11-17'],
    legs: [
      { name: 'QLD', detail: '85 shares, 2x fund', kind: 'fund', qty: 85, mult: 1, price: 142.3, prev: 140.66, cost: 128.83, leverage: 2, margin: 0.3 },
      { name: 'QQQ Feb 19 585 put', detail: '1 contract sold', kind: 'put', qty: -1, mult: 100, strike: 585, days: 57, vol: 0.23, cost: 9.2 },
    ],
    thesis: { why: 'Large tech keeps growing profits faster than the rest of the index, and the trend since September is intact.', until: '2027-02-26', limit: { below: true, price: 598 }, confirmed: '2026-12-11' },
  },
  {
    id: 'amd', name: 'AMD', side: 'Long', symbol: 'AMD', now: 214.6, prev: 219.1, beta: 1.7, normal: 2.9, test: 'AMD/SMH', trades: ['2026-10-27', '2026-11-24'],
    legs: [
      { name: 'AMDL', detail: '95 shares, 2x fund', kind: 'fund', qty: 95, mult: 1, price: 61.4, prev: 64.05, cost: 64.19, leverage: 2, margin: 0.3 },
      { name: 'AMD Mar 19 230 call', detail: '1 contract', kind: 'call', qty: 1, mult: 100, strike: 230, days: 85, vol: 0.44, cost: 13.6 },
    ],
    thesis: { why: 'Data-centre orders are running ahead of what the price assumes. I expect the February report to show it.', until: '2027-02-05', limit: { below: true, price: 205 }, confirmed: '2026-12-09' },
  },
  {
    id: 'small', name: 'US small caps', side: 'Long', symbol: 'IWM', now: 251.8, prev: 250.9, beta: 0.85, normal: 1.4, test: null, trades: ['2026-12-14'],
    legs: [{ name: 'UWM', detail: '150 shares, 2x fund', kind: 'fund', qty: 150, mult: 1, price: 48.2, prev: 47.86, cost: 49.6, leverage: 2, margin: 0.3 }],
    thesis: null,
  },
  {
    id: 'canada', name: 'Canada', side: 'Long', symbol: 'XIU.TO', now: 46.8, prev: 46.71, beta: 0.5, normal: 0.8, test: null, trades: ['2026-08-11'],
    legs: [{ name: 'XIU', detail: '190 units', kind: 'fund', qty: 190, mult: 1, price: 46.8, prev: 46.71, cost: 45.1, cad: true, margin: 0.3 }],
    thesis: { why: 'A steady core in my own currency, with banks and energy that the rest of the book lacks.', until: '2026-12-18', limit: { below: true, price: 43.5 }, confirmed: '2026-11-12' },
  },
  {
    id: 'gold', name: 'Gold', side: 'Long', symbol: 'GLD', now: 402.6, prev: 404.1, beta: 0.05, normal: 0.9, test: 'US10R', trades: ['2026-11-05'],
    legs: [{ name: 'GLD', detail: '14 shares', kind: 'fund', qty: 14, mult: 1, price: 402.6, prev: 404.1, cost: 411, margin: 0.3 }],
    thesis: { why: 'Central banks keep buying, and real yields should fall into the spring.', until: '2027-03-31', limit: { below: true, price: 405 }, confirmed: '2026-12-02' },
  },
  {
    id: 'oil', name: 'Crude oil', side: 'Long', symbol: 'MCL', now: 61.2, prev: 61.2, beta: 0.3, normal: 2.1, noPrice: true, test: null, trades: ['2026-12-15'],
    legs: [{ name: 'MCL Feb', detail: '1 micro future', kind: 'future', qty: 1, mult: 100, price: 61.2, prev: 61.2, cost: 59.8 }],
    thesis: { why: 'Stocks are low for the time of year, and a cold January would show up here first.', until: '2027-01-14', limit: { below: true, price: 57 }, confirmed: '2026-12-15' },
  },
  {
    id: 'peloton', name: 'Peloton', side: 'Short', symbol: 'PTON', now: 8.65, prev: 8.81, beta: 1.5, normal: 4.6, test: 'PTON/XLY', trades: ['2026-10-08'],
    legs: [{ name: 'PTON', detail: '300 shares short', kind: 'fund', qty: -300, mult: 1, price: 8.65, prev: 8.81, cost: 10.35, margin: 1 }],
    thesis: { why: 'Subscribers are still shrinking, and the debt due next year will cost more to replace.', until: '2027-02-12', limit: { below: false, price: 9.9 }, confirmed: '2026-12-10' },
  },
  {
    id: 'hedge', name: 'Crash hedge', side: 'Hedge', symbol: 'IWM', now: 251.8, prev: 250.9, beta: 0.85, normal: 1.4, test: null, trades: ['2026-11-17'],
    legs: [{ name: 'IWM Mar 19 225 put', detail: '1 contract', kind: 'put', qty: 1, mult: 100, strike: 225, days: 85, vol: 0.27, cost: 4.9 }],
    thesis: { why: 'Pays off in the kind of fall that would hurt the leveraged funds most.', until: '2027-03-19', limit: null, words: 'I no longer hold the leveraged funds', confirmed: '2026-12-11' },
  },
];

function normalBelow(x: number): number {
  const t = 1 / (1 + 0.2316419 * Math.abs(x));
  const tail = Math.exp((-x * x) / 2) * 0.3989423 * t * (0.31938153 + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429))));
  return x > 0 ? 1 - tail : tail;
}

/** An option's price and delta, by Black and Scholes, with its volatility up by `more`. */
function option(h: Holding, under: number, days = h.days!, more = 0): { price: number; delta: number } {
  const years = Math.max(days, 0.01) / 365;
  const vol = h.vol! + more;
  const spread = vol * Math.sqrt(years);
  const d1 = (Math.log(under / h.strike!) + (RATE + vol ** 2 / 2) * years) / spread;
  const strike = h.strike! * Math.exp(-RATE * years);
  const call = under * normalBelow(d1) - strike * normalBelow(d1 - spread);
  return h.kind === 'call' ? { price: call, delta: normalBelow(d1) } : { price: call - under + strike, delta: normalBelow(d1) - 1 };
}

const isOption = (h: Holding): boolean => h.kind === 'call' || h.kind === 'put';
const inCad = (h: Holding): number => h.qty * h.mult * (h.cad ? 1 : FX);

function leg(idea: Idea, h: Holding) {
  const now = isOption(h) ? option(h, idea.now) : null;
  const price = now?.price ?? h.price!;
  const before = isOption(h) ? option(h, idea.prev, h.days! + 1).price : h.prev!;
  const size = inCad(h);
  return {
    name: h.name, detail: h.detail, price, cost: h.cost,
    value: h.kind === 'future' ? 0 : size * price,
    day: idea.noPrice ? null : size * (price - before),
    dayPercent: idea.noPrice ? null : (price / before - 1) * 100,
    gain: size * (price - h.cost),
    exposure: now ? size * now.delta * idea.now : size * price * (h.leverage ?? 1),
    option: now ? { days: h.days!, delta: now.delta, decay: size * (option(h, idea.now, h.days! - 1).price - now.price) } : null,
  } satisfies Leg;
}

const daysBetween = (a: string, b: string): number => Math.round((Date.parse(b) - Date.parse(a)) / 86_400_000);

/** Where a thesis stands. Its words give the room left, or what it waits for: "4.5% left" says more than "Near limit", and takes no more space. */
function stateOf(i: Idea, room: number | null): { text: string; level: Level } {
  const t = i.thesis;
  if (!t) return { text: 'No thesis', level: 'todo' };
  // Tested at the last close, so today's price can't break it yet.
  if (t.limit && (t.limit.below ? i.prev < t.limit.price : i.prev > t.limit.price)) return { text: room !== null && room < 0 ? `${Math.abs(room).toFixed(1)}% past` : 'Past at the close', level: 'bad' };
  if (t.limit && i.noPrice) return { text: 'No price', level: 'todo' };
  const left = room === null ? `Review ${shortDate(t.until)}` : `${room.toFixed(1)}% left`;
  if (room !== null && room / i.normal <= 2) return { text: left, level: 'warn' };
  if (t.until < TODAY) return { text: `Due ${shortDate(t.until)}`, level: 'todo' };
  if (daysBetween(t.confirmed, TODAY) > 30) return { text: 'Review due', level: 'todo' };
  return { text: left, level: 'ok' };
}

const add = (xs: readonly (number | null)[]): number => xs.reduce<number>((a, b) => a + (b ?? 0), 0);

/** Nothing made up is missing, so its figures can be added up as they are. */
export const positions = ideas.map((i) => {
  const legs = i.legs.map((h) => leg(i, h));
  const limit = i.thesis?.limit ?? null;
  const room = limit && !i.noPrice ? (limit.price / i.now - 1) * 100 * (limit.below ? -1 : 1) : null;
  const tested = i.legs[0].kind === 'future' ? 'trades' : 'closes';
  return {
    id: i.id, name: i.name, symbol: i.symbol, side: i.side, legs,
    value: add(legs.map((l) => l.value)), day: i.noPrice ? null : add(legs.map((l) => l.day)), gain: add(legs.map((l) => l.gain)), exposure: add(legs.map((l) => l.exposure)),
    trades: i.trades.map((date) => ({ date, side: i.side === 'Short' ? 'sell' as const : 'buy' as const })),
    test: i.test,
    thesis: i.thesis && { why: i.thesis.why, until: i.thesis.until, rule: limit ? `${i.symbol.replace('.TO', '')} ${tested} ${limit.below ? 'below' : 'above'} ${limit.price.toFixed(2)}` : i.thesis.words!, limit: limit?.price ?? null, room },
    state: stateOf(i, room),
  } satisfies Position;
});

/** What the broker asks you to keep for a holding worth `value`, when what it follows is at `under`. Unconfirmed rates. */
function asks(h: Holding, under: number, value: number): number {
  if (h.kind === 'future') return 900;
  // An option you bought can't be borrowed against. One you sold asks for more as the price nears it.
  if (isOption(h)) return h.qty > 0 ? value : Math.abs(inCad(h)) * Math.max(0.25 * under - Math.max(0, under - h.strike!), 0.1 * h.strike!);
  return Math.abs(value) * (h.margin ?? 0) * (h.leverage ?? 1);
}

/** A normal day for the Nasdaq-100, in percent. */
const NASDAQ_DAY = 1.2;
/** How far the account moves on a normal day. What each market does by itself is taken as unrelated to the others, and positions in the same market are netted first. */
const normal = (() => {
  const own = new Map<string, number>();
  let market = 0;
  ideas.forEach((i, k) => {
    const each = positions[k].exposure / 100;
    market += each * i.beta * NASDAQ_DAY;
    own.set(i.symbol, (own.get(i.symbol) ?? 0) + each * Math.sqrt(Math.max(0, i.normal ** 2 - (i.beta * NASDAQ_DAY) ** 2)));
  });
  return Math.hypot(market, ...own.values());
})();

export const account = (() => {
  const value = CASH + add(positions.map((p) => p.value));
  const keep = add(ideas.flatMap((i, k) => i.legs.map((h, n) => asks(h, i.now, positions[k].legs[n].value))));
  return {
    value, keep, normal, cash: CASH, accrued: 0, realised: REALISED, realisedTo: null, spare: value - keep, power: (value - keep) * 3.33,
    cushion: (1 - keep / value) * 100, marginRule: 'In Canadian dollars. Margin uses rates still to be confirmed with the broker',
    day: add(positions.map((p) => p.day)), gain: add(positions.map((p) => p.gain)), exposure: add(positions.map((p) => p.exposure)) / value,
    uncounted: [], exposures: positions.map((p) => ({ symbol: p.symbol, name: p.name, idea: p.id, exposure: p.exposure })), doubts: [],
  } satisfies Account;
})();

/** Points of option volatility added for each 1% the market falls. */
const FEAR = 0.8;
/** What a one-day Nasdaq-100 move does to each position, and to what the broker asks you to keep. */
function shock(move: number): Shock & { covered: boolean } {
  const more = move < 0 ? (-move * FEAR) / 100 : 0;
  let needed = 0;
  const changes = Object.fromEntries(ideas.map((i, k) => {
    const own = (i.beta * move) / 100;
    const under = i.now * (1 + own);
    return [i.id, add(i.legs.map((h, n) => {
      const then = isOption(h) ? option(h, under, h.days, more).price : Math.max(0, h.price! * (1 + (h.leverage ?? 1) * own));
      needed += asks(h, under, inCad(h) * then);
      return inCad(h) * (then - positions[k].legs[n].price);
    }))];
  }));
  return { move, changes, covered: account.value + add(Object.values(changes)) >= needed };
}
export const shocks: Shocks = (() => {
  const steps = Array.from({ length: 61 }, (_, k) => shock(k / 2 - 20));
  let fall = 0;
  while (fall <= 50 && shock(-fall).covered) fall += 0.1;
  return { market: 'Nasdaq-100', rule: 'Each idea moves by its usual share of the Nasdaq-100\'s move, 2x funds by twice that. Options are repriced, with volatility up 0.8 points for each 1% fall', steps, gone: fall > 50 ? null : shock(-fall) };
})();

/** Money put in, by the day it arrived. */
const PAID: [string, number][] = [['', 20_000], ['2026-03-17', 12_000], ['2026-06-16', 8_000], ['2026-09-22', 6_600]];
const LAST_YEAR = 1_300;

/** The account's worth on each of its 380 trading days. It wanders as the Nasdaq did, and is pinned to the real totals at both ends. */
export const history = (() => {
  const list = bars('QQQ', 'Day')!.slice(-381);
  const dates = list.map((b) => new Date(b.time * 1000).toISOString().slice(0, 10));
  const turn = dates.findIndex((d) => d >= '2026') - 1;
  const end = list.length - 1;
  const paidBy = (d: string) => PAID.reduce((t, [from, much]) => t + (d >= from ? much : 0), 0);
  const total = account.value - paidBy(TODAY);
  const wander = (k: number, a: number, b: number, size: number) => size * (Math.log(list[k].close / list[a].close) - ((k - a) / (b - a)) * Math.log(list[b].close / list[a].close));
  const out = list.map((b, k) => {
    const gain = k <= turn ? (LAST_YEAR * k) / turn + wander(k, 0, turn, 22_000) : LAST_YEAR + ((total - LAST_YEAR) * (k - turn)) / (end - turn) + wander(k, turn, end, 52_000);
    const paid = paidBy(dates[k]);
    return { time: b.time, value: paid + gain, paid };
  });
  out[end - 1].value = account.value - account.day;
  return out;
})();

export const dates: Dated[] = [
  { date: '2026-12-30', what: 'Goes ex-dividend', idea: 'canada' },
  { date: '2027-01-14', what: 'Future rolls to March', idea: 'oil' },
  { date: '2027-01-27', what: 'Fed decision', idea: 'nasdaq' },
  { date: '2027-02-02', what: 'Earnings, estimated date', idea: 'amd' },
  { date: '2027-02-04', what: 'Earnings, estimated date', idea: 'peloton' },
  { date: '2027-02-19', what: '585 put expires', idea: 'nasdaq' },
  { date: '2027-03-19', what: '230 call expires', idea: 'amd' },
  { date: '2027-03-19', what: '225 put expires', idea: 'hedge' },
];
