import type { Bar, Every, Frame, Level, Point } from './shapes';

/**
 * What a source of data has to offer. The made-up one is in ../sample, and the broker's in ../live. Another
 * could be added, and no widget knows which one it is talking to.
 */

export type SymbolType = 'Stock' | 'Fund' | 'Future' | 'Currency' | 'Rate';
export interface Listed { symbol: string; name: string; type: SymbolType; /** Whose its prices are, when that isn't the source's own name. */ from?: string }
export interface Quote { last: number; /** The last close before today. */ before: number; /** No price has come today. */ stale: boolean }

/** Why there are no candles, or what is wrong with those there are. */
export interface Lack { /** A few words, or nothing when they are simply not here yet. */ text: string; /** They can still come. */ coming: boolean }
/** The first day a price is without a dividend, by the time of its candle, and what the closes before it are multiplied by to be without it too. */
export type Step = readonly [time: number, by: number];
export interface Dividends { /** The oldest first. */ steps: readonly Step[]; /** None can be missing. */ sure: boolean }
/** The state of the market's prices, where that isn't the account's: why none come, when the last ones did, and whether they are 15 minutes late. */
export interface Prices { problem: string | null; pricedOn: string | null; clock: string | null; delayed: boolean; /** A US session is open, or the last of its late prices are still to come. */ running: boolean }

/** Any figure here can be null when the source doesn't have it. It is never sent as zero. */
export interface Leg {
  name: string;
  detail: string;
  price: number | null;
  cost: number | null;
  value: number | null;
  /** Null when no price has come today. */
  day: number | null;
  dayPercent: number | null;
  gain: number | null;
  exposure: number | null;
  option: { days: number; delta: number | null; decay: number | null } | null;
}

export interface Position {
  id: string;
  name: string;
  /** What its chart and its limit follow. */
  symbol: string;
  side: 'Long' | 'Short' | 'Hedge';
  legs: Leg[];
  value: number | null;
  day: number | null;
  gain: number | null;
  /** The sum of its legs' exposure, less any leg that has none. Null when none has. */
  exposure: number | null;
  trades: { date: string; side: 'buy' | 'sell' }[];
  /** The formula that tests its reason, such as AMD/SMH. */
  test: string | null;
  thesis: { why: string; until: string; rule: string; limit: number | null; /** Percent left before the limit. */ room: number | null } | null;
  state: { text: string; level: Level };
}

export interface Account {
  value: number;
  cash: number;
  /** Interest and dividends on their way. */
  accrued: number;
  day: number | null;
  gain: number | null;
  /** This year's. */
  realised: number | null;
  /** The last day the realised figure covers, named beside it when that isn't today. Null when there is no figure, and in the made-up data. */
  realisedTo: string | null;
  keep: number | null;
  /** Excess liquidity as the broker works it out, which isn't always value less keep. */
  spare: number | null;
  power: number | null;
  exposure: number | null;
  /** Holdings the exposure leaves out, by name. */
  uncounted: readonly string[];
  /** Exposure added up by what it follows, in C$, so Nvidia counts NVDA and NVDL together. */
  exposures: readonly { symbol: string; name: string; idea: string; exposure: number }[];
  /** Excess liquidity over value, in percent. This and the margin figures are the margin account's alone. */
  cushion: number | null;
  /** What the margin figures rest on. */
  marginRule: string;
  /** The margin figures leave out an account that can't borrow. */
  marginOnly?: true;
  /** Figures that don't add up with the holdings behind them. */
  doubts: readonly ('value' | 'day')[];
  /** A normal day's profit or loss for today's positions: one standard deviation. Null when nothing works it out. */
  normal: number | null;
  /** The broker is about to sell positions. */
  selling?: true;
}

/** One number about the economy, in one country. */
export interface Reading {
  every: Every;
  points: readonly Point[];
  latest: number;
  /** The reading before that one. Null when it was never published. */
  before: number | null;
  /** The month, quarter or day it describes, and the day it came out. */
  covers: string;
  out: string;
  /** Who publishes it. */
  from: string;
}

/** What a one-day move in a market, in percent, would do to each position, in C$ by its id. */
export interface Shock { move: number; changes: Record<string, number> }
export interface Shocks {
  market: string;
  /** How they were worked out. */
  rule: string;
  /** From the biggest fall to the biggest rise. */
  steps: readonly Shock[];
  /** The smallest fall after which the account no longer covers its margin. */
  gone: Shock | null;
}

/** The accounts that the figures can be of one at a time. */
export interface Accounts {
  names: readonly string[];
  /** The one these figures are of. Null when they are of all of them together. */
  shown: string | null;
  /** The same moment with only that account's figures. Prices stay the same. All of them, for null or a name that isn't there. */
  of(name: string | null): Source;
}

export interface Dated { date: string; what: string; idea: string }
export interface Headline { time: string; title: string; symbol?: string }

/** A source never changes once it is handed over. New prices come as a new one, and what was worked out from the old one is dropped with it. */
export interface Source {
  /** Shown wherever its numbers are. */
  name: string;
  /** Today's date, and the time of its last price with any delay. */
  today: string;
  clock: string;
  /** The day its last prices are from. */
  pricedOn: string;
  /** Why its numbers have stopped, in a sentence. */
  problem?: string | null;
  /** Left out when the prices are as old as the account's figures. */
  prices?: Prices;
  /** Left out when there is only one account, or no way to tell them apart. */
  accounts?: Accounts;
  listed(): readonly Listed[];
  quote(symbol: string): Quote | null;
  bars(symbol: string, frame: Frame): readonly Bar[] | null;
  /** What dividends took off a ticker's price, for every list of bars(). Null when nobody has said yet. Left out by a source that knows of none. */
  dividends?(symbol: string): Dividends | null;
  /** Ratios and changes over a period count dividends in. Prices and a day's change never do. */
  withDividends?: boolean;
  /** Null when nothing is wrong. Left out by a source that has all it will ever have. For one that hasn't, asking for bars() is what brings them. */
  why?(symbol: string, frame: Frame): Lack | null;
  /** Every widget shares these lists, so copy one before sorting it. */
  positions(): readonly Position[];
  account(): Account;
  /** Each day's value, and the money put in by then. */
  history(): readonly { time: number; value: number; paid: number }[];
  /** The first day of history(), when the money paid in before it isn't known. */
  paidFrom: string | null;
  dates(): readonly Dated[];
  headlines(): readonly Headline[];
  /** A number from ./indicators, by its id. Null when this source doesn't have it. */
  reading(indicator: string): { us: Reading; canada: Reading } | null;
  /** Null when nothing works them out. */
  shocks(): Shocks | null;
  /** Short lists of tickers, by name. */
  lists(): Record<string, readonly string[]>;
}
