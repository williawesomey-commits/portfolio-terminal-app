import { coming, dividendsIn, label, lateness, move, stopped, unsure } from '../data/read';
import type { Basis, Cell, Name, Shape } from '../data/shapes';
import type { Account, Position, Source } from '../data/source';

export const CATEGORIES = ['Portfolio & risk', 'Market monitoring', 'Research & news'] as const;
export type Category = (typeof CATEGORIES)[number];

/** Something you can switch in a widget's title bar, such as its period. */
export interface Choice { key: string; label: string; options: readonly string[]; first: string }

export interface Ask {
  source: Source;
  /** The name picked in its group, or the one it is pinned to. */
  name: Name;
  choice: Record<string, string>;
}

/**
 * One widget. To add one, add a file here that says this much. The library, the boards, linking,
 * resizing, search and themes take care of themselves.
 */
export interface Widget<S extends Shape = Shape> {
  title: string;
  category: Category;
  /** A few words for the library. Never shown on the widget. */
  about: string;
  /** It is about one name, so it switches when you pick another. */
  follows?: true;
  /** Its names are numbers about the economy. No price chart can follow one, so they have a pick of their own. */
  economy?: true;
  /** It leads when a narrow window shows the board as one column. */
  leads?: true;
  /** A place kept for something that nothing works out yet. */
  held?: true;
  /** Its title opens the search, to change what it shows. */
  searched?: true;
  /** Its lines can be added and taken away. These are the first ones, each a colour from 0 to 4 and then a ticker or formula. */
  lines?: string;
  choices?: readonly Choice[];
  /** Its first and its smallest size. A board is 24 wide, and 24 high fills the window. */
  size: { w: number; h: number };
  least: { w: number; h: number };
  /** The title, when it depends on what is shown. */
  heading?: (ask: Ask) => string;
  /** The choice that is its title, such as which list a watchlist shows. */
  titled?: string;
  data(ask: Ask): S;
}

export const widget = <S extends Shape>(w: Widget<S>): Widget<S> => w;
/** What a widget starts with, before you choose anything in it. */
export const firstChoice = (w: Widget): Record<string, string> => ({ ...Object.fromEntries((w.choices ?? []).map((c) => [c.key, c.first])), ...(w.lines ? { lines: w.lines } : {}) });
/** For the account's own figures, and whatever is no market price. Those have basisOf(), in ../data/read. */
export const basis = (source: Source, window?: string): Basis => ({ source: source.name, window });
/** The positions beside a few of the market's figures for them. How late those are is said of them alone. */
export function mixed(source: Source, prices: string, window: string, shown = source.positions()): Basis {
  const [late, lacks] = [lateness(source), shown.length ? stopped(source, true) : null];
  return short({ ...basis(source, late ? `${window}. ${prices}: ${late}` : window), ...(lacks && { lacks }) }, awaited(source, [...new Set(shown.map((p) => p.symbol))]));
}
/** What stands beside the title of the market's prices: that they have stopped, or else how many are still to come. What is left out for good goes with the first, and waits for the second. */
export function short(of: Basis, late: string | undefined, left?: string): Basis {
  const lacks = of.lacks ? [of.lacks, left].filter(Boolean).join(', ') : late ?? left;
  return lacks ? { ...of, lacks } : of;
}

/** The same, for figures over a period: whether dividends are in them, and which could be missing. */
export function grown(source: Source, texts: readonly string[], of: Basis, late: string | undefined, left?: string): Basis {
  const how = dividendsIn(source, texts);
  const [first, ...rest] = (of.window ?? '').split('. ');
  return short(how ? { ...of, window: [[first, how].filter(Boolean).join(', '), ...rest].join('. ') } : of, late, [left, unsure(source, texts)].filter(Boolean).join(', ') || undefined);
}

/** Figures that more than one widget shows, and what each one means. */
export const LAST = 'The latest price, in its own currency.';
export const COST = 'The average paid, in its own currency.';
export const USUAL = 'Today\'s move over a normal day: one standard deviation of daily moves in the past year.';
export const EXPOSURE = 'Market value after fund leverage and option delta, over the value of the account.';
export const THESIS = 'Room left to the price that proves the thesis wrong, or what the thesis is waiting for.';

export const text = (t: string, soft = false): Cell => ({ as: 'text', text: t, soft });
export const blank = text('');
/** A price from the market. */
export const price = (n: number | null): Cell => ({ as: 'number', n, style: 'price', priced: true });
export const money = (n: number | null): Cell => ({ as: 'number', n, style: 'money' });
/** A gain or a loss in C$. */
export const gain = (n: number | null): Cell => ({ as: 'number', n, style: 'change', toned: true });
export const times = (n: number | null): Cell => ({ as: 'number', n, style: 'times' });
export const percent = (n: number | null, priced?: true): Cell => ({ as: 'number', n, style: 'percent', toned: true, priced });
/** A part of the account. Missing when the part is, or when the account isn't worth anything. */
export const part = (n: number | null, whole: number): number | null => (n === null || whole <= 0 ? null : n / whole);
/** The biggest exposure first, and those without one last. */
export const byExposure = (source: Source): Position[] => [...source.positions()].sort((x, y) => Math.abs(y.exposure ?? 0) - Math.abs(x.exposure ?? 0));

/** Beside an option that is held by itself: the market's figures in its row are those of what it is written on. */
export const written = (source: Source, p: Position): string | undefined => (source.prices && p.legs.every((l) => l.option) ? `${label(p.symbol)} prices` : undefined);
/** What a sum leaves out, by name. */
export const less = (names: readonly string[]): string | undefined => (names.length ? `less ${names.join(', ')}` : undefined);
export const exposureLess = (names: readonly string[]): string | undefined => (names.length ? `exposure ${less(names)}` : undefined);
/** The holdings missing from a position's own exposure, when it has one without them. */
export const partly = (p: Position): string | undefined => (p.exposure === null ? undefined : exposureLess(p.legs.filter((l) => l.exposure === null).map((l) => l.name)));
/** What has to be said beside the account's row: the figures that are in doubt first, because a long mark is cut at its end, and then what it leaves out. */
export const caveats = (a: Account, ...others: (string | undefined)[]): string | undefined => [...a.doubts.map((d) => `${d} not reconciled`), ...others, exposureLess(a.uncounted)].filter(Boolean).join(', ') || undefined;
export const lacking = (source: Source): string | undefined => caveats(source.account(), priced(source));
/** The positions that nobody worked a fall out for. */
export const unshocked = (source: Source): Position[] => { const s = source.shocks(); return s ? source.positions().filter((p) => s.steps.some((x) => x.changes[p.id] === undefined)) : []; };
/** How many positions have a price today. */
export const priced = (source: Source): string | undefined => { const all = source.positions(); const n = all.filter((p) => p.day !== null).length; return n === all.length ? undefined : `${n} of ${all.length} priced`; };
/** How many of these tickers are still on their way. */
export const awaited = (source: Source, list: readonly string[]): string | undefined => { const n = coming(source, list).length; return n ? `getting ${n} of ${list.length}` : undefined; };
/** The same for a list of tickers, once they are all here. */
export const pricedOf = (source: Source, list: readonly string[]): string | undefined => { const late = awaited(source, list); if (late) return late; const n = list.filter((t) => move(source, t)?.stale === false).length; return n < list.length ? `${n} of ${list.length} priced` : undefined; };
