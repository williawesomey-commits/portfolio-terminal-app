import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Bar } from '../src/data/shapes';
import type { Source } from '../src/data/source';
import { points, read } from '../src/data/read';
import { Feed } from '../src/live/feed';
import type { Snapshot } from '../src/live/source';
import snapshot from './fixtures/snapshot.json';

const DAY = 86_400;
const START = Date.UTC(2026, 9, 1) / 1000;
type Row = [number, number | null, number | null, number | null, number, number | null];
const row = (k: number, close: number): Row => [START + k * DAY, close, close, close, close, 5];
const days = (first: number, n = 40): Row[] => Array.from({ length: n }, (_, k) => row(k, first + k));
const quotes = Object.fromEntries(['SPY', 'AMD', 'QQQ'].map((s) => [s, { last: 139, before: 138, stale: false }]));
const real = { ...snapshot, quotes, prices: { problem: null, pricedOn: '2026-12-28', clock: '2:05 pm', delayed: true, running: true } } as unknown as Snapshot;

/** The browser's connection, in our hands. */
class Line {
  readyState = 0;
  private readonly told = new Map<string, ((e: { data: string }) => void)[]>();
  addEventListener(name: string, tell: (e: { data: string }) => void) { this.told.set(name, [...(this.told.get(name) ?? []), tell]); }
  close() { this.readyState = 2; }
  say(name: string, body: unknown = {}) { this.told.get(name)?.forEach((tell) => tell({ data: JSON.stringify(body) })); }
}

describe('candles from the server', () => {
  let line: Line;
  let feed: Feed;
  /** What the server has, by symbol and frame. */
  let has: Record<string, Partial<{ bars: Row[]; dividends: object; problem: string | null; coming: boolean }>>;
  let asked: string[];
  let watched: { symbols: string[]; bars: string[][]; page: string }[];
  let source: Source;
  let given: number;
  /** What the page draws, and so asks each new source for. */
  let draw: (s: Source) => void;
  let fails: boolean;
  /** A page that is behind takes nothing from a source. */
  let reads: boolean;
  /** What the server says to a list of what is watched. */
  let status: number;
  /** Lets the candles come that the server is holding back. */
  let holds: Promise<void> | null;
  /** The same for its answer to what is watched. */
  let taking: Promise<void> | null;
  let url: string;
  const hold = () => { let go!: () => void; holds = new Promise((done) => { go = done; }); const mine = holds; return () => { if (holds === mine) holds = null; go(); return pass(200); }; };
  const bars = (symbol: string, frame: string, rows: Row[], more: object = {}) => { line.say('bars', { symbol, frame, bars: rows, problem: null, coming: false, whole: false, ...more }); return pass(100); };
  const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);

  beforeEach(() => {
    vi.useFakeTimers();
    [has, asked, watched, given, fails, reads] = [{}, [], [], 0, false, true];
    [status, holds, taking] = [204, null, null];
    draw = () => {};
    line = new Line();
    feed = new Feed((to) => { url = to; return line as unknown as EventSource; }, async (url, init) => {
      if (fails) throw new TypeError('Failed to fetch');
      if (init?.method === 'PUT') { watched.push(JSON.parse(init.body as string)); asked.push('watching'); await taking; return new Response(null, { status }); }
      const query = new URL(url, 'http://127.0.0.1').searchParams;
      const key = `${query.get('symbol')} ${query.get('frame')}`;
      asked.push(key);
      const answer = { bars: [], problem: null, coming: !has[key]?.bars, whole: true, ...has[key] };
      await holds;
      return new Response(JSON.stringify({ symbol: query.get('symbol'), frame: query.get('frame'), ...answer }));
    });
    // Every page reads the account, whatever else it shows.
    feed.onSource((s) => { source = s; given++; if (reads) { s.account(); draw(s); } });
  });
  afterEach(() => { feed.close(); vi.useRealTimers(); });
  const start = async (show: (s: Source) => void) => { draw = show; line.say('snapshot', real); await pass(1_000); };
  const times = (key: string) => asked.filter((a) => a === key).length;

  it('asks once for what is shown, and gives a new source when it comes', async () => {
    has['SPY Day'] = { bars: days(100) };
    let first: unknown;
    draw = (s) => { const got = s.bars('SPY', 'Day'); first ??= [got, s.why!('SPY', 'Day')]; };
    line.say('snapshot', real);
    expect(first).toEqual([null, { text: '', coming: true }]);
    await pass(399);
    expect(asked).toEqual([]);
    await pass(700);
    // Says first what it watches, or a move between the two would be lost.
    expect(asked).toEqual(['watching', 'SPY Day']);
    expect(watched).toMatchObject([{ symbols: ['SPY'], bars: [['SPY', 'Day']] }]);
    expect(source.bars('SPY', 'Day')).toHaveLength(40);
    expect(source.why!('SPY', 'Day')).toBeNull();
    for (let k = 0; k < 5; k++) { line.say('snapshot', { ...real, clock: `2:1${k} pm` }); await pass(1_000); }
    expect(asked).toEqual(['watching', 'SPY Day']);
  });
  it('looks up only what is left when the typing stops', async () => {
    let typed = '';
    await start((s) => { if (typed) read(s, typed); });
    for (typed of ['N', 'NV', 'NVD']) { draw(source); await pass(150); }
    // A snapshot in the middle of it changes nothing.
    line.say('snapshot', { ...real, clock: '2:06 pm' });
    await pass(1_000);
    expect(asked).toEqual(['watching', 'NVD Day']);
    expect(watched.map((w) => w.bars)).toEqual([[['NVD', 'Day']]]);
  });
  it('makes one request for each wish of a formula', async () => {
    Object.assign(has, { 'SPY Day': { bars: days(100) }, 'AMD Day': { bars: days(50) } });
    await start((s) => points(s, 'AMD/SPY', 'Day'));
    expect(asked).toEqual(['watching', 'AMD Day', 'SPY Day']);
    expect(points(source, 'AMD/SPY', 'Day')[0].value).toBe(0.5);
  });
  it('changes the last candle, adds the next, and keeps the ones before it as they were', async () => {
    has['SPY Day'] = { bars: days(100) };
    await start((s) => void s.bars('SPY', 'Day'));
    const before = source.bars('SPY', 'Day')!;
    line.say('bars', { symbol: 'SPY', frame: 'Day', bars: [row(39, 150), row(40, 151)], problem: null, coming: false });
    await pass(100);
    const after = source.bars('SPY', 'Day')!;
    expect(after.map((b) => b.close).slice(-3)).toEqual([138, 150, 151]);
    expect(after).not.toBe(before);
    for (let k = 0; k < 39; k++) expect(after[k]).toBe(before[k]);
    expect(before).toHaveLength(40);
  });
  it('has what dividends took off from the answer, and then from the stream', async () => {
    const said = (by: number, sure = true) => ({ steps: [[START, by]], sure });
    has['SPY Day'] = { bars: days(100), dividends: said(0.99) };
    await start((s) => void s.bars('SPY', 'Day'));
    expect([source.dividends!('SPY'), source.dividends!('AMD')]).toEqual([said(0.99), null]);
    const before = source.dividends!('SPY');
    await bars('SPY', 'Day', [row(39, 150)], { dividends: said(0.99) });
    expect(source.dividends!('SPY')).toBe(before);
    await bars('SPY', 'Day', [], { dividends: said(0.98) });
    expect(source.dividends!('SPY')).toEqual(said(0.98));
    expect(source.bars('SPY', 'Day')).toHaveLength(40);
  });
  it('gives the same list again when nothing in it moved', async () => {
    Object.assign(has, { 'SPY Day': { bars: days(100) }, 'QQQ Day': { bars: days(200) } });
    await start((s) => void points(s, 'SPY/QQQ', 'Day'));
    expect(points(source, 'SPY/QQQ', 'Day')).toHaveLength(40);
    const [bars, worked, quote] = [source.bars('SPY', 'Day'), points(source, 'SPY/QQQ', 'Day'), points(source, 'SPY', 'Day')];
    line.say('snapshot', { ...real, clock: '2:06 pm' });
    expect(source.bars('SPY', 'Day')).toBe(bars);
    expect(points(source, 'SPY', 'Day')).toBe(quote);
    expect(points(source, 'SPY/QQQ', 'Day')).toBe(worked);
    expect(source.lists()).toBe(source.lists());
  });
  it('keeps every part of a snapshot that says the same', async () => {
    line.say('snapshot', real);
    const before = source;
    line.say('snapshot', { ...real, clock: '2:06 pm', quotes: { ...real.quotes, SPY: { last: 140, before: 138, stale: false } } });
    expect([source.positions(), source.account(), source.lists(), source.listed(), source.history()]).toEqual([before.positions(), before.account(), before.lists(), before.listed(), before.history()]);
    expect(source.positions()).toBe(before.positions());
    expect(source.listed()).toBe(before.listed());
    expect(source.quote('AMD')).toBe(before.quote('AMD'));
    expect(source.quote('SPY')!.last).toBe(140);
  });
  it('takes candles that come later by the stream alone, and doesn\'t ask again', async () => {
    await start((s) => void s.bars('SPY', '5m'));
    expect(source.why!('SPY', '5m')).toEqual({ text: '', coming: true });
    await pass(30_000);
    line.say('bars', { symbol: 'SPY', frame: '5m', bars: days(100, 3), problem: null, coming: false });
    await pass(100);
    expect(source.bars('SPY', '5m')).toHaveLength(3);
    expect(times('SPY 5m')).toBe(1);
  });
  it('never takes the end of a list for all of it', async () => {
    has['AMD Day'] = { bars: days(100) };
    const letGo = hold();
    await start((s) => void s.bars('AMD', 'Day'));
    expect(asked).toEqual(['watching', 'AMD Day']);
    // It moves while the answer, which is older, is still on its way.
    await bars('AMD', 'Day', [row(39, 150)]);
    await bars('AMD', 'Day', [row(39, 151), row(40, 152)]);
    expect(source.bars('AMD', 'Day')).toBeNull();
    await letGo();
    expect(source.bars('AMD', 'Day')!.map((b) => b.close)).toEqual([...days(100, 39).map((r) => r[4]), 151, 152]);
  });
  it('takes a whole list in place of the one before, as after a split', async () => {
    has['SPY Day'] = { bars: Array.from({ length: 5 }, (_, k) => row(k, 200)) };
    await start((s) => void s.bars('SPY', 'Day'));
    const closes = () => source.bars('SPY', 'Day')?.map((b) => b.close);
    await bars('SPY', 'Day', [row(3, 100), row(4, 100)], { whole: true });
    expect(closes()).toEqual([100, 100]);
    // Let go of: there are none until they come again.
    await bars('SPY', 'Day', [], { whole: true, coming: true });
    expect([closes(), source.why!('SPY', 'Day')]).toEqual([undefined, { text: '', coming: true }]);
    await bars('SPY', 'Day', [row(4, 101)], { whole: true });
    await bars('SPY', 'Day', [row(5, 102)]);
    expect(closes()).toEqual([101, 102]);
  });
  it('takes a whole list over an answer that is still on its way', async () => {
    has['SPY Day'] = { bars: days(200) };
    const letGo = hold();
    await start((s) => void s.bars('SPY', 'Day'));
    await bars('SPY', 'Day', [row(3, 100), row(4, 100)], { whole: true });
    await bars('SPY', 'Day', [row(5, 101)]);
    await letGo();
    expect(source.bars('SPY', 'Day')!.map((b) => b.close)).toEqual([100, 100, 101]);
  });
  it('takes the fresh answer after a lost connection, not a list that came before it', async () => {
    let refuse!: () => void;
    holds = new Promise((_, no) => { refuse = () => { holds = null; no(new TypeError('Failed to fetch')); }; });
    await start((s) => void s.bars('SPY', 'Day'));
    await bars('SPY', 'Day', [row(0, 1), row(1, 2)], { whole: true });
    fails = true;
    refuse();
    await pass(1_000);
    [fails, has['SPY Day']] = [false, { bars: days(1, 4) }];
    line.say('open');
    await pass(200);
    expect(source.bars('SPY', 'Day')!.map((b) => b.close)).toEqual([1, 2, 3, 4]);
  });
  it.each(['before the server has taken what is watched', 'before the fresh one', 'after it'])('takes no answer from before a lost connection, if it comes %s', async (when) => {
    has['SPY Day'] = { bars: days(200) };
    const old = hold();
    await start((s) => void s.bars('SPY', 'Day'));
    has['SPY Day'] = { bars: days(1) };
    const fresh = hold();
    let take!: () => void;
    taking = new Promise((done) => { take = done; });
    line.say('open');
    if (when.startsWith('before the server')) await old();
    expect(source.bars('SPY', 'Day')).toBeNull();
    take();
    await pass(100);
    if (when === 'before the fresh one') await old();
    expect(source.bars('SPY', 'Day')).toBeNull();
    await fresh();
    if (when === 'after it') await old();
    expect(source.bars('SPY', 'Day')![0].close).toBe(1);
  });
  it('asks no second time because an old request failed', async () => {
    let refuse!: () => void;
    holds = new Promise((_, no) => { refuse = () => no(new TypeError('Failed to fetch')); });
    await start((s) => void s.bars('SPY', 'Day'));
    holds = null;
    has['SPY Day'] = { bars: days(1) };
    const fresh = hold();
    line.say('open');
    await pass(100);
    refuse();
    await pass(4_000);
    await fresh();
    expect(times('SPY Day')).toBe(2);
    expect(source.bars('SPY', 'Day')![0].close).toBe(1);
  });
  it('takes no answer from before a chart was dropped as the eleventh, once it is back', async () => {
    const eleven = 'ABCDEFGHIJK'.split('');
    has['A 5m'] = { bars: days(200) };
    const shown = ['A'];
    const old = hold();
    await start((s) => shown.forEach((x) => s.bars(x, '5m')));
    const turns = async () => { for (let k = 0; k < 3; k++) { line.say('snapshot', { ...real, clock: `${given}` }); await pass(1_000); } };
    shown.push(...eleven.slice(1));
    await turns();
    expect(source.why!('A', '5m')!.text).toBe('Only ten intraday charts at once');
    has['A 5m'] = { bars: days(1) };
    const fresh = hold();
    shown.pop();
    await turns();
    expect(times('A 5m')).toBe(2);
    await old();
    expect(source.bars('A', '5m')).toBeNull();
    await fresh();
    expect(source.bars('A', '5m')![0].close).toBe(1);
  });
  it('asks for candles only once the server has taken what is watched', async () => {
    has['SPY 5m'] = { bars: days(100) };
    status = 500;
    await start((s) => void s.bars('SPY', '5m'));
    await pass(4_000);
    expect(new Set(asked)).toEqual(new Set(['watching']));
    expect(asked.length).toBeGreaterThan(1);
    status = 204;
    await pass(4_000);
    expect(asked.slice(-2)).toEqual(['watching', 'SPY 5m']);
    expect(source.bars('SPY', '5m')).toHaveLength(40);
  });
  it('opens its stream under the name it watches by, so the server knows when it is gone', async () => {
    await start((s) => void s.bars('SPY', '5m'));
    expect(url).toBe(`/api/stream?page=${watched[0].page}`);
  });
  it('lets go of days that nobody has shown for five minutes', async () => {
    Object.assign(has, { 'SPY Day': { bars: days(100) }, 'AMD Day': { bars: days(100) } });
    await start((s) => { s.bars('SPY', 'Day'); s.bars('AMD', 'Day'); });
    draw = (s) => void s.bars('AMD', 'Day');
    const minutes = async (n: number) => { for (let k = 0; k < n * 6; k++) { line.say('snapshot', { ...real, clock: `${given}` }); await pass(10_000); } };
    await minutes(4.5);
    expect(watched.at(-1)!.symbols).toEqual(['SPY', 'AMD']);
    await minutes(1);
    expect(watched.at(-1)!.symbols).toEqual(['AMD']);
  });
  it('says why there are none, once the server has', async () => {
    has['NVDZ Day'] = { problem: 'IBKR has no NVDZ', coming: false };
    let seen: unknown;
    await start((s) => { seen = read(s, 'NVDZ'); });
    expect(seen).toEqual({ problem: 'IBKR has no NVDZ' });
    line.say('bars', { symbol: 'NVDZ', frame: 'Day', bars: [], problem: null, coming: true });
    await pass(100);
    expect(seen).toEqual({ problem: 'Looking up NVDZ', coming: true });
    expect(times('NVDZ Day')).toBe(1);
  });
  it('stops watching a chart inside a day soon after it is gone, but goes on with days', async () => {
    Object.assign(has, { 'SPY Day': { bars: days(100) }, 'SPY 5m': { bars: days(100) }, 'AMD 5m': { bars: days(100) } });
    await start((s) => { s.bars('SPY', 'Day'); s.bars('SPY', '5m'); });
    draw = (s) => void s.bars('AMD', '5m');
    draw(source);
    await pass(600);
    line.say('snapshot', { ...real, clock: '2:06 pm' });
    await pass(1_000);
    expect(watched.at(-1)!.bars).toEqual([['SPY', 'Day'], ['AMD', '5m']]);
    // Its candles stopped with it, so an old list never comes back as a new one.
    expect(source.bars('SPY', '5m')).toBeNull();
    expect(source.bars('SPY', 'Day')).toHaveLength(40);
  });
  it('changes nothing for sources that nobody read', async () => {
    has['SPY 5m'] = { bars: days(100) };
    await start((s) => void s.bars('SPY', '5m'));
    reads = false;
    for (let k = 0; k < 5; k++) { line.say('snapshot', { ...real, clock: `2:1${k} pm` }); await pass(1_000); }
    expect(asked).toEqual(['watching', 'SPY 5m']);
    expect(source.bars('SPY', '5m')).toHaveLength(40);
  });
  it('watches ten charts inside a day, says so of the one before them, and leaves it at that', async () => {
    const eleven = 'ABCDEFGHIJK'.split('');
    for (const s of eleven) has[`${s} 5m`] = { bars: days(100) };
    const shown = [...eleven];
    await start((s) => shown.forEach((x) => s.bars(x, '5m')));
    for (let k = 0; k < 5; k++) { line.say('snapshot', { ...real, clock: `2:1${k} pm` }); await pass(1_000); }
    expect(watched).toHaveLength(1);
    expect(watched[0].bars.map(([s]) => s)).toEqual(eleven.slice(1));
    expect([source.bars('A', '5m'), source.why!('A', '5m')]).toEqual([null, { text: 'Only ten intraday charts at once', coming: false }]);
    expect(times('A 5m')).toBe(0);
    shown.pop();
    for (let k = 0; k < 3; k++) { line.say('snapshot', { ...real, clock: `2:2${k} pm` }); await pass(1_000); }
    expect(source.bars('A', '5m')).toHaveLength(40);
  });
  it('never asks for what the server would refuse', async () => {
    await start((s) => { s.bars('US10Y', '5m'); s.bars('A'.repeat(21), 'Day'); });
    expect(asked).toEqual([]);
    expect(source.why!('US10Y', '5m')).toEqual({ text: 'Yields come once a day', coming: false });
    expect(source.why!('A'.repeat(21), 'Day')).toMatchObject({ coming: false });
  });
  it('says again what it watches, and asks for it all again, when the connection is back', async () => {
    has['SPY 5m'] = { bars: days(100) };
    await start((s) => void s.bars('SPY', '5m'));
    has['SPY 5m'] = { bars: days(200) };
    line.say('open');
    await pass(100);
    expect(asked).toEqual(['watching', 'SPY 5m', 'watching', 'SPY 5m']);
    expect(source.bars('SPY', '5m')![0].close).toBe(200);
  });
  it('says once a minute what it watches, so that a page that is gone can be told from one that isn\'t', async () => {
    await start((s) => void s.bars('SPY', '5m'));
    await pass(125_000);
    expect(times('watching')).toBe(3);
    expect(new Set(watched.map((w) => w.page)).size).toBe(1);
    expect(watched[0].page).toMatch(/^[\w-]{8,40}$/);
  });
  it('tries again in a while when the server didn\'t answer', async () => {
    has['SPY 5m'] = { bars: days(100) };
    fails = true;
    await start((s) => void s.bars('SPY', '5m'));
    expect(source.why!('SPY', '5m')).toMatchObject({ coming: true });
    fails = false;
    await pass(4_000);
    expect(source.bars('SPY', '5m')).toHaveLength(40);
  });
  it('gives forty lists that come together in a few sources, not forty', async () => {
    const all = Array.from({ length: 40 }, (_, k) => `S${k}`);
    for (const s of all) has[`${s} Day`] = { bars: days(100) };
    await start((s) => all.forEach((x) => s.bars(x, 'Day')));
    expect(source.bars('S39', 'Day')).toHaveLength(40);
    expect(given).toBeLessThan(6);
    const before = given;
    for (const s of all) line.say('bars', { symbol: s, frame: 'Day', bars: [row(39, 7)], problem: null, coming: false });
    await pass(200);
    expect(given).toBe(before + 1);
  });
  it('never passes a price off as the open, and has no figure that is missing', async () => {
    has['SPY 5m'] = { bars: [[START, 1, 3, 1, 2, null], [START + 300, null, 7, 3, 5, null]] };
    await start((s) => void s.bars('SPY', '5m'));
    const [whole, price] = source.bars('SPY', '5m') as Bar[];
    expect(whole).toEqual({ time: START, open: 1, high: 3, low: 1, close: 2, volume: 0 });
    expect(price).toEqual({ time: START + 300, open: 5, high: 5, low: 5, close: 5, volume: 0, closeOnly: true });
  });
});
