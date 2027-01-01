import type { Point } from '../charts/formula';
import type { Bar } from '../charts/priceChart';

/**
 * The contract between the two jobs. Anything that works something out returns one of these shapes,
 * and anything that draws only ever sees one of them. A shape can't be made without saying what it is
 * built from, so nothing can reach the screen without a basis.
 */

/** Something you can click. Widgets about one name switch to it, and everything else highlights it. */
export interface Name {
  /** A ticker or a formula, such as AMD or AMD/SMH. */
  symbol: string;
  /** The position it belongs to, when you hold it. */
  idea?: string;
}

export interface Basis {
  /** Where the numbers come from. */
  source: string;
  /** How late they are, or since when they have stopped, when that isn't the account's own time. */
  late?: string;
  /** The stretch of time, or the rule, behind them. */
  window?: string;
  /** What is missing today, such as "3 of 4 priced". It shows beside the title. */
  lacks?: string;
}

/** `todo` waits for you, and `none` has nothing to judge it by yet. Both are drawn as a hollow ring. */
export type Level = 'bad' | 'warn' | 'todo' | 'ok' | 'none';
export type NumberStyle = 'price' | 'percent' | 'change' | 'money' | 'times' | 'points' | 'count';

export type Cell =
  | { as: 'text'; text: string; soft?: boolean }
  /** `toned` colours it by its sign, which it always shows as well. `priced` is a market's own price or move, so a gap means no price has come today. */
  | { as: 'number'; n: number | null; style: NumberStyle; places?: number; toned?: boolean; priced?: true }
  | { as: 'spark'; values: readonly number[] }
  /** A bar from the middle for a mix of signs, or from the left when nothing is negative. Only a gain or a loss is `toned`. */
  | { as: 'bar'; n: number; most: number; toned?: boolean }
  | { as: 'heat'; n: number | null; most: number; style: NumberStyle }
  | { as: 'state'; text: string; level: Level }
  /** A figure's name, with what it means one click behind it. */
  | { as: 'term'; text: string; about: string }
  /** Today's move as a multiple of a normal day. */
  | { as: 'usual'; n: number | null; priced?: true }
  /** How much of the room to a limit is used up: 1 at the limit, and more once it is broken. */
  | { as: 'limit'; used: number | null; level: Level };

export interface Column {
  key: string;
  title: string;
  /** How wide it is, in characters. */
  wide: number;
  /** Takes the space that is left. When none of them does, they share it. */
  grow?: true;
  /** 1 always shows. Higher numbers go first when the widget is narrow. */
  keep: number;
  /** Words read from the left, numbers from the right. */
  left?: true;
  /** What the figure means, behind a dotted line. */
  about?: string;
  /** Your own amounts, such as how many shares, so they can be hidden. */
  amount?: true;
}

export interface Row {
  id: string;
  name?: Name;
  /** Rows with the same section sit under its heading. */
  section?: string;
  /** Belongs to the row above it. */
  inside?: true;
  /** An idea with its holdings beneath. */
  lead?: true;
  total?: true;
  /** A few words beside the first cell, such as what a total leaves out. */
  mark?: string;
  cells: Cell[];
}

export interface Table {
  kind: 'table';
  basis: Basis;
  columns: Column[];
  rows: Row[];
  /** Leaves out the column headings, for a plain list of figures. */
  bare?: true;
  /** What to say when there are no rows. */
  empty?: string;
}

export type Frame = '1m' | '5m' | '1h' | 'Day' | 'Week';

/** One name over time. Candles when it has them, a line when it is a yield or a formula. */
export interface Price {
  kind: 'price';
  basis: Basis;
  name: Name;
  frame: Frame;
  bars?: readonly Bar[];
  points?: readonly Point[];
  last: number;
  places: number;
  /** The day's change, written out. Null when no price has come today. */
  change: { text: string; sign: number } | null;
  /** Prices worth a line, each with what it is. */
  levels: { price: number; label: string; level: Level }[];
  trades: { date: string; side: 'buy' | 'sell' }[];
  /** What to say when there is nothing to draw. */
  empty?: string;
}

export interface Lines {
  kind: 'lines';
  basis: Basis;
  style: NumberStyle;
  /** What to say when there is nothing to draw. */
  empty?: string;
  lines: { label: string; name?: Name; points: readonly Point[]; /** Its fixed colour, 0 to 4. */ colour: number; /** Moves in steps, like money paid in. */ steps?: true }[];
}

export interface Tiles {
  kind: 'tiles';
  basis: Basis;
  /** The value that gets the strongest colour. */
  most: number;
  tiles: { id: string; label: string; name?: Name; size: number; value: number | null; text: string }[];
}

/** Your own words, with the facts that test them. */
export interface Note {
  kind: 'note';
  basis: Basis;
  name: Name;
  state: { text: string; level: Level };
  words: string | null;
  facts: { label: string; value: string; level?: Level }[];
}

/** How often a number about the economy comes out. */
export type Every = 'day' | 'month' | 'quarter';

/** One number about the economy in several countries, over the same months. */
export interface Pair {
  kind: 'pair';
  basis: Basis;
  places: number;
  target?: { value: number; label: string };
  /** The months across. Each has its place, even when nothing came out for it. */
  months: readonly number[];
  lines: { label: string; every: Every; latest: number; points: readonly Point[]; /** Its fixed colour, 0 to 4. */ colour: number }[];
}

/** The account's profit or loss against a one-day move in a market. */
export interface Falls {
  kind: 'falls';
  basis: Basis;
  /** What moves, such as the Nasdaq-100. */
  market: string;
  /** The value of the account, in C$. */
  worth: number;
  /** In order, each a market move in percent and the change in C$. */
  curve: readonly { move: number; change: number }[];
  /** Where the account no longer covers its margin. Null when no move here gets there. */
  gone: { move: number; change: number } | null;
}

/** Who makes or loses what at the same move. */
export interface Losses {
  kind: 'losses';
  basis: Basis;
  worth: number;
  ideas: readonly { id: string; label: string; name: Name; /** In C$, one for each move. */ changes: readonly number[] }[];
  moves: readonly number[];
}

export type Shape = Table | Price | Lines | Tiles | Note | Pair | Falls | Losses;

export type { Bar, Point };
