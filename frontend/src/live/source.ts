import { equal } from '../data/change';
import type { Bar, Frame } from '../data/shapes';
import type { Account, Dated, Dividends, Lack, Listed, Position, Prices, Quote, Source } from '../data/source';

/** One account's figures, or those of all of them. */
interface Figures {
  account: Account;
  positions: Position[];
  history: { time: number; value: number; paid: number }[];
  paidFrom: string | null;
  dates: Dated[];
}

/** What the server sends, as backend/app/snapshot.py makes it. */
export interface Snapshot extends Figures {
  version: 1;
  name: string;
  link: 'live' | 'paused';
  /** Why it is paused, in a sentence. */
  problem: string | null;
  today: string;
  pricedOn: string;
  clock: string;
  /** Each account by itself, in the order to show them. Left out by a snapshot stored before there were any. */
  accounts?: (Figures & { name: string })[];
  lists: Record<string, string[]>;
  quotes: Record<string, Quote>;
  listed: Listed[];
  /** The market prices' own state, where `link` and `clock` are the account's. */
  prices?: Prices;
}

/** Who has the candles. */
export interface Bars {
  bars(symbol: string, frame: Frame): readonly Bar[] | null;
  why(symbol: string, frame: Frame): Lack | null;
  dividends?(symbol: string): Dividends | null;
  /** Anything at all was taken from the source. */
  read?(): void;
}

/** The real account, with a gap for whatever nothing real gives yet. No made-up number may ever come in here. */
export function sourceFrom(whole: Snapshot, candles?: Bars, shown: string | null = null): Source {
  const one = whole.accounts?.find((a) => a.name === shown);
  const s: Snapshot = one ? { ...whole, ...one, name: whole.name } : whole;
  return {
    ...(whole.accounts?.length && { accounts: { names: whole.accounts.map((a) => a.name), shown: one?.name ?? null, of: (name) => sourceFrom(whole, candles, name) } }),
    name: s.name, today: s.today, clock: s.clock, pricedOn: s.pricedOn, problem: s.problem, paidFrom: s.paidFrom, prices: s.prices,
    listed: () => s.listed,
    quote: (symbol) => s.quotes[symbol] ?? null,
    bars: (symbol, frame) => candles?.bars(symbol, frame) ?? null,
    why: candles && ((symbol, frame) => candles.why(symbol, frame)),
    ...(candles?.dividends && { dividends: (symbol) => candles.dividends!(symbol) }),
    positions: () => s.positions,
    account: () => { candles?.read?.(); return s.account; },
    history: () => s.history,
    dates: () => s.dates,
    lists: () => s.lists,
    headlines: () => [],
    reading: () => null,
    shocks: () => null,
  };
}

/** The new snapshot, with every part that says the same as in the one before still the same object. So nothing is worked out or compared again for it. */
export function kept(before: Snapshot | null, now: Snapshot): Snapshot {
  const same = <T extends object>(a: T, b: T): T => Object.fromEntries(Object.entries(b).map(([k, v]) => [k, equal(a[k as keyof T], v) ? a[k as keyof T] : v])) as T;
  return before ? same(before, { ...now, quotes: same(before.quotes, now.quotes) }) : now;
}

/** The same numbers and the same time, and why they stopped. No price in it is of now any more. */
export const paused = (s: Snapshot, problem: string): Snapshot => ({
  ...s, link: 'paused', problem, clock: `${s.clock.split(',')[0]}, paused`,
  quotes: Object.fromEntries(Object.entries(s.quotes).map(([symbol, q]) => [symbol, { ...q, stale: true }])),
  ...(s.prices && { prices: { ...s.prices, problem } }),
});
