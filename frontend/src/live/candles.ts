import { equal } from '../data/change';
import { isYield } from '../data/read';
import type { Bar, Frame } from '../data/shapes';
import type { Dividends, Lack } from '../data/source';

/** How long a wish has to last, so that typing NVDA doesn't look up N, NV and NVD. */
const WISH = 400;
/** How long the page gets to ask a new source for what it shows. */
const READ = 100;
/** Lists that come together are shown together. */
const SOON = 50;
const AGAIN = 3_000;
const MINUTE = 60_000;
/** Days that nobody asks for any more are followed this much longer, so that a board you go back to is there at once. */
const LINGER = 5 * MINUTE;
/** As in backend/app/markets/plan.py and candles.py. */
const MOST_INTRADAY = 10;
const MOST = 200;
const TICKER = /^[A-Z][A-Z0-9]*(\.[A-Z0-9]+)*$/;

type Row = [time: number, open: number | null, high: number | null, low: number | null, close: number, volume: number | null];
/** An answer to /api/bars, and the event of the same name. */
export interface Sent { symbol: string; frame: Frame; bars: Row[]; /** What they took off the closes, the same for every frame. */ dividends: Dividends; problem: string | null; coming: boolean; /** All there is, to take in place of what is held. Otherwise it is the end of the list. */ whole: boolean }
export type Ask = (url: string, init?: RequestInit) => Promise<Response>;

interface Chart {
  symbol: string;
  frame: Frame;
  state: 'new' | 'asked' | 'answered';
  /** The number of its latest request. An answer to any other is an old one. */
  load: number;
  bars: Bar[] | null;
  problem: string | null;
  coming: boolean;
  /** What the stream said while the answer was on its way. */
  early?: { bars: Bar[]; problem: string | null; coming: boolean; whole: boolean };
  /** When it was last asked for, and how many sources in a row it wasn't. */
  last: number;
  missed: number;
}

/** It has to be asked for again, and whatever is still on its way no longer counts. */
const renew = (chart: Chart): void => { Object.assign(chart, { state: 'new', load: chart.load + 1, early: undefined }); };

const inside = (frame: Frame): boolean => frame !== 'Day' && frame !== 'Week';
const keyOf = (symbol: string, frame: Frame): string => `${symbol} ${frame}`;
/** Why it is no use asking the server. */
const useless = (symbol: string, frame: Frame): string | null => (symbol.length > 20 || !TICKER.test(symbol) ? `IBKR has no ${symbol.slice(0, 20)}` : inside(frame) && isYield(symbol) ? 'Yields come once a day' : null);

/**
 * The one place where a gap in a candle is settled. One made from a price alone has no open, so it is drawn flat at that price and says so.
 * A currency has no volume, and nothing here shows any.
 */
const barOf = ([time, open, high, low, close, volume]: Row): Bar => (open === null ? { time, open: close, high: close, low: close, close, volume: volume ?? 0, closeOnly: true } : { time, open, high: high ?? close, low: low ?? close, close, volume: volume ?? 0 });

/** The list with a new end. Whatever comes before that stays the same objects. */
function joined(held: readonly Bar[], end: readonly Bar[]): Bar[] {
  if (!end.length) return held as Bar[];
  let k = held.length;
  while (k > 0 && held[k - 1].time >= end[0].time) k--;
  return [...held.slice(0, k), ...end];
}

/** The candles the page shows: asks the server for them, and keeps them up to date. What is watched is what the last sources were asked for. */
export class Candles {
  private readonly charts = new Map<string, Chart>();
  /** By ticker. */
  private readonly dividend = new Map<string, Dividends>();
  /** Asked for, but not for long enough yet. */
  private readonly wishes = new Map<string, { symbol: string; frame: Frame; since: number }>();
  /** The oldest charts inside a day, when there are too many. */
  private over = new Set<string>();
  /** What the newest source was asked for, and whether the page has read it at all. */
  private readonly asked = new Set<string>();
  private isRead = false;
  /** What the server knows this page by, here and on its stream. */
  readonly page = crypto.randomUUID();
  private told = '[]';
  private telling: Promise<boolean> = Promise.resolve(true);
  private readonly timers: Partial<Record<'wish' | 'read' | 'soon' | 'again', ReturnType<typeof setTimeout>>> = {};
  private readonly minute = setInterval(() => { if (this.told !== '[]') void this.tell(); }, MINUTE);

  constructor(private readonly ask: Ask, private readonly give: () => void) {}

  close(): void {
    clearInterval(this.minute);
    Object.values(this.timers).forEach(clearTimeout);
  }

  /** A new source is about to be handed over. */
  given(): void {
    clearTimeout(this.timers.soon);
    this.timers.soon = undefined;
    this.asked.clear();
    this.isRead = false;
    this.after('read', READ, () => this.settle());
  }
  /** The page has taken anything at all from the newest source. */
  read(): void { this.isRead = true; }

  bars(symbol: string, frame: Frame): readonly Bar[] | null {
    this.read();
    if (useless(symbol, frame)) return null;
    const key = keyOf(symbol, frame);
    this.asked.add(key);
    const chart = this.charts.get(key);
    if (!chart && !this.wishes.has(key)) {
      this.wishes.set(key, { symbol, frame, since: Date.now() });
      this.timers.wish ??= setTimeout(() => this.wake(), WISH);
    }
    return chart?.bars ?? null;
  }

  why(symbol: string, frame: Frame): Lack | null {
    const never = useless(symbol, frame) ?? (this.over.has(keyOf(symbol, frame)) ? 'Only ten intraday charts at once' : null);
    if (never) return { text: never, coming: false };
    const chart = this.charts.get(keyOf(symbol, frame));
    if (chart?.bars) return chart.problem ? { text: chart.problem, coming: false } : null;
    return { text: chart?.problem ?? '', coming: chart?.coming ?? true };
  }

  dividends(symbol: string): Dividends | null { return this.dividend.get(symbol) ?? null; }
  /** What says the same stays the same object, so nothing is worked out again for it. */
  private take(symbol: string, now: Dividends | undefined): void { if (now && !equal(now, this.dividend.get(symbol))) this.dividend.set(symbol, now); }

  /** The stream says that something moved, or what is wrong. */
  heard({ symbol, frame, bars, dividends, problem, coming, whole }: Sent): void {
    const key = keyOf(symbol, frame);
    const chart = this.charts.get(key);
    if (!chart || this.over.has(key)) return;
    this.take(symbol, dividends);
    const end = bars.map(barOf);
    if (chart.state !== 'answered') chart.early = { bars: joined(whole ? [] : chart.early?.bars ?? [], end), problem, coming, whole: whole || !!chart.early?.whole };
    else Object.assign(chart, { problem, coming });
    if (whole) chart.bars = end.length ? end : null;
    else if (end.length && (chart.bars || chart.state === 'answered')) chart.bars = joined(chart.bars ?? [], end);
    this.soon();
  }

  /** The connection is new, so whatever moved before it was missed. */
  again(): void {
    if (!this.charts.size) return;
    this.told = '';
    // What the old one said came before the answer that is asked for now.
    for (const chart of this.charts.values()) renew(chart);
    this.fetch();
  }

  private after(name: keyof Candles['timers'], ms: number, act: () => void): void {
    clearTimeout(this.timers[name]);
    this.timers[name] = setTimeout(() => { this.timers[name] = undefined; act(); }, ms);
  }
  private soon(): void { if (!this.timers.soon) this.after('soon', SOON, () => this.give()); }
  /** A new source shows which wishes are still there. */
  private wake(): void { this.timers.wish = undefined; this.give(); }

  /** The page has had its time with the newest source: what it asked for is what is watched. */
  private settle(): void {
    if (!this.isRead) return this.after('read', 5 * READ, () => this.settle());
    const now = Date.now();
    for (const [key, chart] of this.charts) {
      if (this.asked.has(key)) { chart.last = now; chart.missed = 0; continue; }
      // Twice, because a slow page can be only half done with one.
      if (++chart.missed >= 2 && (inside(chart.frame) || !chart.bars || now - chart.last > LINGER)) this.charts.delete(key);
    }
    let next = Infinity;
    for (const [key, { symbol, frame, since }] of this.wishes) {
      const left = since + WISH - now;
      if (this.asked.has(key) && left > 0) { next = Math.min(next, left); continue; }
      this.wishes.delete(key);
      if (this.asked.has(key)) this.charts.set(key, { symbol, frame, state: 'new', load: 0, bars: null, problem: null, coming: true, last: now, missed: 0 });
    }
    if (next < Infinity && !this.timers.wish) this.timers.wish = setTimeout(() => this.wake(), next);

    const was = this.over;
    this.over = new Set([...this.charts].filter(([, c]) => inside(c.frame)).map(([key]) => key).slice(0, -MOST_INTRADAY));
    // Nobody follows these any more, so what is there would only get old.
    for (const key of this.over) { const chart = this.charts.get(key)!; renew(chart); chart.bars = null; }
    if (!equal([...was], [...this.over])) this.soon();
    this.fetch();
  }

  private watched(): Chart[] { return [...this.charts].filter(([key]) => !this.over.has(key)).map(([, chart]) => chart).slice(-MOST); }

  /** Says what is watched, and then asks for what isn't here. In that order, or a move between the two would be lost. */
  private fetch(): void {
    const all = this.watched();
    const isTold = JSON.stringify(all.map((c) => [c.symbol, c.frame])) === this.told;
    const missing = all.filter((c) => c.state === 'new');
    if (isTold && !missing.length) return;
    missing.forEach((c) => { c.state = 'asked'; });
    void (isTold ? this.telling : this.tell()).then((isTaken) => missing.forEach((c) => { if (isTaken) void this.load(c); else c.state = 'new'; }));
  }

  /** Whether the server has taken it. Without that nothing would keep the candles up to date, so none are asked for. */
  private tell(): Promise<boolean> {
    const all = this.watched();
    const bars = all.map((c) => [c.symbol, c.frame]);
    this.told = JSON.stringify(bars);
    const body = JSON.stringify({ symbols: [...new Set(all.map((c) => c.symbol))], bars, page: this.page });
    // One after the other, so that an old one never comes last.
    return (this.telling = this.telling.then(() => this.ask('/api/watching', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body })).then((reply) => reply.ok, () => false).then((isTaken) => {
      if (!isTaken) { this.told = ''; this.retry(); }
      return isTaken;
    }));
  }

  private async load(chart: Chart): Promise<void> {
    const mine = ++chart.load;
    try {
      const reply = await this.ask(`/api/bars?symbol=${encodeURIComponent(chart.symbol)}&frame=${chart.frame}`);
      if (!reply.ok) throw new Error(String(reply.status));
      const { bars, dividends, problem, coming } = (await reply.json()) as Sent;
      if (chart.load !== mine) return;
      // The stream is never behind an answer, so what it said meanwhile stands.
      if (!chart.early) this.take(chart.symbol, dividends);
      const { early } = chart;
      const all = early?.whole ? early.bars : joined(bars.map(barOf), early?.bars ?? []);
      if (all.length && !equal(all, chart.bars)) chart.bars = all;
      Object.assign(chart, { state: 'answered', ...(early ? { problem: early.problem, coming: early.coming } : { problem, coming }), early: undefined });
      this.soon();
    } catch {
      if (chart.load !== mine) return;
      chart.state = 'new';
      this.retry();
    }
  }
  private retry(): void { if (!this.timers.again) this.after('again', AGAIN, () => this.fetch()); }
}
