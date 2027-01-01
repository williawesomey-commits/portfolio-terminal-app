import { evaluate, parseFormula, symbolsIn, type Formula } from '../charts/formula';
import { isoDate, shortDate } from './format';
import type { Bar, Basis, Frame, Point } from './shapes';
import type { Account, Quote, Source, Step } from './source';

/** Reading a ticker or a formula, such as AMD or AMD/SMH, from any source. */

export const isYield = (symbol: string): boolean => /^US\d+[YR]$/.test(symbol);
/** Tickers as the screen writes them: without .TO for Toronto or .F for a future. */
export const label = (text: string): string => text.replace(/\.(TO|F)\b/g, '').replaceAll('-', '−').replaceAll('*', '×');

/** What was worked out from some lists of candles, for as long as the first of them is held. A new source with the same candles works nothing out again. */
const made = new WeakMap<readonly Bar[], Map<string, { from: readonly unknown[]; points: Point[] }>>();
const NONE: Point[] = [];
const NO_STEPS: readonly Step[] = [];
/** From a week's Monday to its close on Friday. */
const TO_FRIDAY = 4 * 86_400;
/** Closes, with every dividend since then taken off the ones before it. So a fall that was only a dividend is no fall, and the latest close is the price itself. */
function closesOf(bars: readonly Bar[], steps: readonly Step[], frame: Frame, until: number): Point[] {
  let [by, k] = [1, steps.length - 1];
  // One of a day that isn't here yet would move the latest close too.
  while (k >= 0 && steps[k][0] > until) k--;
  const out: Point[] = new Array(bars.length);
  for (let n = bars.length - 1; n >= 0; n--) {
    const { time, close } = bars[n];
    for (; k >= 0 && steps[k][0] > time + (frame === 'Week' ? TO_FRIDAY : 0); k--) by *= steps[k][1];
    out[n] = { time, value: close * by };
  }
  return out;
}
/** `whole` counts dividends in, when that is switched on. */
function worked(source: Source, f: Formula, frame: Frame, whole: boolean): Point[] {
  const symbols = symbolsIn(f);
  const from = symbols.map((s) => source.bars(s, frame));
  const steps = symbols.map((s) => (whole && source.withDividends ? source.dividends?.(s)?.steps ?? NO_STEPS : NO_STEPS));
  const [first] = from;
  if (!first) return NONE;
  const kept = made.get(first) ?? made.set(first, new Map()).get(first)!;
  const key = `${frame} ${f.text}${whole ? ' whole' : ''}`;
  const all = [...from, ...steps];
  const was = kept.get(key);
  if (was && was.from.every((list, k) => list === all[k])) return was.points;
  const until = Math.min(...from.map((list) => list?.at(-1)?.time ?? Infinity)) + (frame === 'Week' ? 6 * 86_400 : 0);
  const closes = new Map(symbols.map((s, k) => [s, from[k] && closesOf(from[k], steps[k], frame, until)]));
  const points = evaluate(f, (s) => closes.get(s) ?? null).points;
  kept.set(key, { from: all, points });
  return points;
}

export interface Reading { text: string; formula: Formula; /** One ticker on its own, not a sum. */ single: boolean }
export interface Problem { problem: string; /** It is on its way, so there is nothing wrong yet. */ coming?: true }
const and = (list: readonly string[]): string => list.join(' and ');
/** Every ticker in these, once. */
const tickersIn = (texts: readonly string[]): string[] => [...new Set(texts.flatMap((t) => { const f = parseFormula(t); return 'problem' in f ? [] : symbolsIn(f); }))];

/** Why these tickers can't be shown at this interval, or null when all of them can. Asking is also what brings them. */
export function lacking(source: Source, symbols: readonly string[], frame: Frame): Problem | null {
  const gone = symbols.filter((s) => !source.bars(s, frame) || (frame === 'Day' && !source.quote(s)));
  if (!gone.length) return null;
  const why = gone.map((s) => source.why?.(s, frame));
  const never = why.find((w) => w && !w.coming);
  if (!source.why || never) return { problem: never?.text || `No prices here for ${and(gone)}` };
  // The server holds back a price it isn't sure of, such as one that looks split.
  const unsure = gone.filter((s) => source.bars(s, frame));
  if (unsure.length) return { problem: `No price now for ${and(unsure.map(label))}` };
  const known = new Set(source.listed().map((l) => l.symbol));
  const unknown = gone.filter((s) => !known.has(s) && !isYield(s));
  const wrong = why.find((w) => w?.text)?.text;
  // With no prices coming at all, nothing is on its way.
  const text = wrong?.replace(/\.$/, '') ?? (source.prices?.problem ? 'Waiting for prices' : unknown.length ? `Looking up ${and(unknown)}` : `Getting ${frame === 'Day' ? 'prices' : `${frame === 'Week' ? 'weekly' : frame} candles`} for ${and(gone.map(label))}`);
  return { problem: text, coming: true };
}

/** Reads what was typed, or says in plain words why it can't be charted. */
export function read(source: Source, text: string): Reading | Problem {
  const formula = parseFormula(text);
  if ('problem' in formula) return formula;
  const symbols = symbolsIn(formula);
  const lacks = source.why ? lacking(source, symbols, 'Day') : null;
  if (lacks) return lacks;
  const missing = symbols.filter((s) => !source.quote(s));
  if (missing.length) return { problem: `No prices here for ${and(missing)}` };
  const values = worked(source, formula, 'Day', false);
  if (values.length < 30) return { problem: values.length ? 'Too few days to chart yet' : 'This has no answer on any day' };
  if (values.every((p) => Math.abs(p.value - values[0].value) < 1e-9)) return { problem: 'This never changes, so there is nothing to chart' };
  return { text: formula.text, formula, single: formula.single !== null };
}
/** What came of looking up one ticker that isn't listed. Null when it is, or when nothing can look one up. */
export function looked(source: Source, typed: string): Problem | null {
  const formula = parseFormula(typed);
  if (!source.why || 'problem' in formula || !formula.single || source.listed().some((l) => l.symbol === formula.single)) return null;
  const r = read(source, formula.single);
  return 'problem' in r ? r : null;
}
/** The ones that are still on their way. */
export const coming = (source: Source, texts: readonly string[]): string[] => (source.why ? texts.filter((t) => { const r = read(source, t); return 'problem' in r && r.coming; }) : []);

/** The prices of one ticker as they were traded, and a formula with dividends counted in. */
export function points(source: Source, text: string, frame: Frame): Point[] {
  const r = read(source, text);
  return 'problem' in r ? [] : worked(source, r.formula, frame, !r.single);
}
/** What it did over time, day by day. Dividends are counted in for one ticker too. */
export function growth(source: Source, text: string): Point[] {
  const r = read(source, text);
  return 'problem' in r ? [] : worked(source, r.formula, 'Day', true);
}

/** Whether these have anything to do with dividends, and what is done with them. Null for yields and currencies, and for a source that knows of none. */
export function dividendsIn(source: Source, texts: readonly string[]): 'dividends included' | 'dividends left out' | null {
  const pay = new Set(source.listed().filter((l) => l.type === 'Stock' || l.type === 'Fund').map((l) => l.symbol));
  if (!source.dividends || !tickersIn(texts).some((s) => pay.has(s))) return null;
  return source.withDividends ? 'dividends included' : 'dividends left out';
}
/** What to say beside a title when a dividend can be missing from its figures. */
export function unsure(source: Source, texts: readonly string[]): string | undefined {
  if (!source.withDividends || !source.dividends) return undefined;
  const all = tickersIn(texts).filter((s) => source.bars(s, 'Day'));
  const gone = all.filter((s) => !source.dividends!(s)?.sure);
  return gone.length ? `dividends may be missing for ${gone.length > 2 ? `${gone.length} of ${all.length}` : and(gone.map(label))}` : undefined;
}

export interface Move extends Quote {
  /** Percent for prices. Points for yields, for gaps, and for anything that can reach zero, where a percentage can point the wrong way. */
  style: 'percent' | 'points';
  change: number;
}
/** Whether the last two values are from the latest session and the one before it, for every ticker in the formula. Markets close on different days, and then the two values are further apart than a day. */
function isOneDay(source: Source, names: readonly string[], list: readonly Point[]): boolean {
  // A formula has only days that all of them have. So where the ones before the last are the same, the last ones are too.
  return names.every((s) => source.bars(s, 'Day')!.at(-2)?.time === list[list.length - 2].time);
}
/** What a ticker or a formula last was, and its day's change, without any dividend, as brokers show it. That one is stale when it isn't today's. */
export function move(source: Source, text: string): Move | null {
  const r = read(source, text);
  if ('problem' in r) return null;
  const list = worked(source, r.formula, 'Day', false);
  const names = symbolsIn(r.formula);
  const [last, before] = [list[list.length - 1].value, list[list.length - 2].value];
  const inPoints = names.every(isYield) || r.formula.text.includes('-') || list.some((p) => p.value <= 0);
  return { last, before, stale: names.some((s) => source.quote(s)!.stale) || !isOneDay(source, names, list), style: inPoints ? 'points' : 'percent', change: inPoints ? last - before : (last / before - 1) * 100 };
}

/** The change over the last so many trading days, in percent, with dividends counted in unless it is the `day`'s own change. Null for none of them, and for today's while no price has come. */
export function changeOver(source: Source, text: string, days: number, day = false): number | null {
  const r = read(source, text);
  if ('problem' in r) return null;
  // One day's is the same as in every list of prices.
  const list = worked(source, r.formula, 'Day', !day);
  const from = list[list.length - 1 - days];
  if (days === 1 && source.prices && move(source, text)?.stale) return null;
  return from && days > 0 ? (list[list.length - 1].value / from.value - 1) * 100 : null;
}

/** The day the market's last prices are from. */
export const pricedOn = (source: Source): string => source.prices?.pricedOn ?? source.pricedOn;

/** How many days this ticker or formula has had since its own last close before a date. Markets close on different days, so one's count is no use for another. None while it hasn't had one, and no end to them without a close to start from. */
function daysSince(source: Source, text: string, start: string): number {
  const list = points(source, text, 'Day');
  const first = list.findIndex((p) => isoDate(p.time) >= start);
  return first < 0 ? 0 : first === 0 ? Infinity : list.length - first;
}

/** The periods every widget offers, and how many of a ticker's own trading days each one is. */
export const PERIODS = ['1D', '1W', '1M', '3M', 'YTD', '1Y'] as const;
export function daysIn(source: Source, period: string, text: string): number {
  return { '1D': 1, '1W': 5, '1M': 21, '3M': 63, '1Y': 252 }[period] ?? daysSince(source, text, `${pricedOn(source).slice(0, 4)}-01-01`);
}
/** The day a period starts, by the calendar: so many months before its last day, or January 1. A shorter month gives its own last day. */
export function startOf(until: string, period: string): string {
  const [year, month, day] = until.split('-').map(Number);
  const back = { '1M': 1, '3M': 3, '1Y': 12 }[period];
  if (!back) return `${year}-01-01`;
  const last = new Date(Date.UTC(year, month - back, 0)).getUTCDate();
  return isoDate(Date.UTC(year, month - 1 - back, Math.min(day, last)) / 1000);
}
const SPAN: Record<string, string> = { '1D': 'Today', '1W': 'One week', '1M': 'One month', '3M': 'Three months', YTD: 'Since the start of the year', '1Y': 'One year' };
/** In words. Until this year has had a price, the year shown is still the last one, and it says which. */
export const spanOf = (period: string, source?: Source): string => { const old = source && lastYear(source); return period === 'YTD' && old ? `Since the start of ${old}` : SPAN[period] ?? period; };
export const lastYear = (source: Source): string | null => { const year = pricedOn(source).slice(0, 4); return year === source.today.slice(0, 4) ? null : year; };

const spreads = new WeakMap<Point[], number>();
/** A normal day for a ticker or a formula: one standard deviation of its daily moves over the past year, up to yesterday. Points for yields and gaps, percent for the rest. */
function normalMove(source: Source, text: string, style: Move['style']): number {
  const r = read(source, text);
  const list = 'problem' in r ? NONE : worked(source, r.formula, 'Day', false);
  if (!spreads.has(list)) {
    const all = list.slice(-253, -1).map((p) => p.value);
    const moves = all.slice(1).map((v, k) => (style === 'points' ? v - all[k] : (v / all[k] - 1) * 100));
    const mean = moves.reduce((a, b) => a + b, 0) / moves.length;
    spreads.set(list, Math.sqrt(moves.reduce((t, m) => t + (m - mean) ** 2, 0) / moves.length));
  }
  return spreads.get(list)!;
}
/** Today's move as a multiple of a normal day. Null when no price has come. */
export function usual(source: Source, text: string): number | null {
  const m = move(source, text);
  const normal = m && normalMove(source, text, m.style);
  return !m || m.stale || !normal ? null : Math.abs(m.change) / normal;
}

/** The account's day in percent of what it was worth before it. */
export const dayPercent = ({ day, value }: Account): number | null => (day === null || value - day <= 0 ? null : (day / (value - day)) * 100);
/** What the money put in is called, which says so when it is only known from some day on. */
export const paidIn = (source: Source): string => (source.paidFrom ? `Paid in from ${shortDate(source.paidFrom)}` : 'Paid in');

/** The first of each of the last so many months, this one included. */
export function monthsTo(today: string, n: number): number[] {
  const [year, month] = today.split('-').map(Number);
  return Array.from({ length: n }, (_, k) => Date.UTC(year, month - n + k, 1) / 1000);
}

const TREASURY = 'US Treasury';
/** Since when prices have stopped, in a few words. Null while they come, and for a source that has none of its own. In short, for a title, an earlier day goes without its time. */
export function stopped(source: Source, inShort = false): string | null {
  const p = source.prices;
  if (!p?.problem) return null;
  const day = p.pricedOn && p.pricedOn !== source.today ? shortDate(p.pricedOn) : null;
  return p.clock ? `stopped ${[day, inShort && day ? null : p.clock].filter(Boolean).join(' ')}` : 'no prices yet';
}
/** When the market's prices are from, or why and since when there are none. Nothing for a source whose prices are as old as its other figures. */
export function lateness(source: Source): string | null {
  const p = source.prices;
  if (!p) return null;
  if (!p.problem) return p.delayed ? '15 min delayed' : p.clock ?? 'no prices yet';
  return `${stopped(source)}: ${p.problem.replace(/\.$/, '')}`;
}
/** Whose market prices these are, how late, and beside the title that they have stopped. A yield is the Treasury's, and comes once a day. */
export function basisOf(source: Source, texts: readonly string[], window?: string): Basis {
  const symbols = tickersIn(texts);
  if (!source.prices) return { source: source.name, window };
  const listed = new Map(source.listed().map((l) => [l.symbol, l.from]));
  const from = new Set(symbols.map((s) => listed.get(s) ?? (isYield(s) ? TREASURY : source.name)));
  const both = from.size > 1;
  const names = [source.name, ...[...from].filter((n) => n !== source.name)];
  const whose = !from.size || both ? names : [...from];
  const late = whose.includes(source.name) ? lateness(source) : null;
  const lacks = late && stopped(source, true);
  return { source: whose.join(' and '), window, late: late ? `${both ? `${source.name} ` : ''}${late}` : 'once a day', ...(lacks && { lacks }) };
}
