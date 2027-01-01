import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { renderToString } from 'react-dom/server';
import { accountFigures, market, pricesNote } from '../src/app/figures';
import { get, openBoard, reset, restore, savedSettings, set, showAccount, startWith } from '../src/app/store';
import { FIRST_PICK, firstPick, readyMade, SAYS, toDecide } from '../src/boards';
import { RATIOS, ratiosFor } from '../src/data/ratios';
import { read } from '../src/data/read';
import type { Lines, Price, Table } from '../src/data/shapes';
import type { Source } from '../src/data/source';
import { Feed } from '../src/live/feed';
import { paused, sourceFrom, type Snapshot } from '../src/live/source';
import type { linesOf } from '../src/draw/savedLines';
import { sample } from '../src/sample';
import { firstChoice, widgets } from '../src/widgets';
import snapshot from './fixtures/snapshot.json';

const real = snapshot as Snapshot;
const live = sourceFrom(real);
const nothing: Snapshot = { ...real, positions: [], history: [], dates: [], account: { ...real.account, exposures: [], uncounted: [], exposure: 0 } };
/** Everything a widget says, whatever kind it is. */
const drawn = (id: string, source: Source, name = firstPick(source).A, choice: Record<string, string> = {}) => widgets[id].data({ source, name, choice: { ...firstChoice(widgets[id]), ...choice } });

describe('a source made from the server\'s snapshot', () => {
  it('draws every widget on all eight boards from a real-shaped source', () => {
    for (const source of [live, sourceFrom(nothing)]) for (const b of readyMade(true)) for (const p of b.places) {
      const w = widgets[p.widget];
      expect(() => w.data({ source, name: p.name ?? firstPick(source).A, choice: { ...firstChoice(w), ...p.choice } }), `${b.name} ${p.widget}`).not.toThrow();
    }
  });
  it('shows what is held, and what it is worth by day', () => {
    const { rows } = drawn('ideas', live) as Table;
    expect(rows.filter((r) => r.lead).map((r) => r.id)).toEqual(['qld-margin', 'xiu.to-tfsa', 'pton-margin', 'qqq-margin-270319c500', 'cash', 'accrued']);
    const { lines } = drawn('account-value', live, undefined, { period: 'All' }) as Lines;
    expect(lines.map((l) => l.points.map((p) => p.value))).toEqual([[15_000, 18_000, 18_000, 18_000], [15_000, 19_500, 20_500, 20_827]]);
    expect(SAYS.account(live, firstPick(live).A).map((l) => l.figure)).toEqual(['20,827', '18,000']);
    expect(toDecide(live)).toEqual([]);
  });
  it('never carries a made-up number', () => {
    expect(live.name).toBe('IBKR');
    expect(live.headlines()).toEqual([]);
    expect(live.shocks()).toBeNull();
    expect(live.reading('gdp')).toBeNull();
    for (const { symbol } of sample.listed()) { expect(live.quote(symbol), symbol).toBeNull(); expect(live.bars(symbol, 'Day'), symbol).toBeNull(); }
    expect([live.lists(), live.listed()]).toEqual([{}, []]);
  });
  it('gives the prices it is handed, and candles from whoever has them', () => {
    const priced = sourceFrom({ ...real, quotes: { SPY: { last: 2, before: 1, stale: false } } }, { bars: (symbol, frame) => (symbol === 'SPY' && frame === 'Day' ? [] : null), why: () => null });
    expect([priced.quote('SPY')?.last, priced.quote('QQQ')]).toEqual([2, null]);
    expect([priced.bars('SPY', 'Day'), priced.bars('SPY', '5m')]).toEqual([[], null]);
  });
  it('says when it is paused, and why', () => {
    const stopped = sourceFrom({ ...real, link: 'paused', clock: '2:05 pm, paused', problem: 'TWS is closed.' });
    expect(market(stopped).time).toBe('14:05 New York, paused');
    expect(stopped.problem).toBe('TWS is closed.');
    expect(live.problem).toBeNull();
  });
  it('doesn\'t say whether the market is open once its numbers have stopped', () => {
    expect(market(live).state).toBe('Open until 16:00');
    // Its date is as old as its clock, so both agree that it is still that morning.
    const old = { ...real, today: '2026-12-24', pricedOn: '2026-12-24', clock: '11:05 am, paused', problem: 'TWS is closed.' };
    expect(market(sourceFrom(old))).toEqual({ day: 'Thu Dec 24', time: '11:05 New York, paused', state: null });
    expect(market(sourceFrom({ ...old, clock: '7:05 pm, paused' })).state).toBeNull();
  });
  it('marks a position without a thesis, and doesn\'t ask you to decide on it', () => {
    expect(new Set(live.positions().map((p) => p.state.level))).toEqual(new Set(['none']));
    expect(toDecide(live)).toEqual([]);
    const [first, second, ...rest] = real.positions;
    const some = sourceFrom({ ...real, positions: [first, { ...second, state: { text: 'Past limit', level: 'bad' } }, ...rest] });
    expect(toDecide(some).map((p) => p.state.text)).toEqual(['Past limit']);
    expect(sample.positions().find((p) => p.state.text === 'No thesis')!.state.level).toBe('todo');
  });
});

describe('one account at a time', () => {
  const [margin, tfsa] = ['Margin', 'TFSA'].map((n) => live.accounts!.of(n));
  it('offers each account, and starts on all of them', () => {
    expect([live.accounts!.names, live.accounts!.shown]).toEqual([['Margin', 'TFSA'], null]);
    expect([margin.accounts!.shown, tfsa.accounts!.shown]).toEqual(['Margin', 'TFSA']);
    expect(sample.accounts).toBeUndefined();
    const { accounts: _, ...older } = real;
    expect(sourceFrom(older).accounts).toBeUndefined();
    expect(sourceFrom({ ...real, accounts: [] }).accounts).toBeUndefined();
  });
  it('goes from one to the other and back to all of them', () => {
    expect(margin.accounts!.of('TFSA').account()).toBe(tfsa.account());
    for (const none of [null, 'Gone']) { const all = tfsa.accounts!.of(none); expect([all.account(), all.accounts!.shown]).toEqual([live.account(), null]); }
  });
  it('changes the holdings, the value, its history and the dates', () => {
    const ids = (s: Source) => (drawn('ideas', s) as Table).rows.filter((r) => r.lead).map((r) => r.id);
    expect(ids(margin)).toEqual(['qld-margin', 'pton-margin', 'qqq-margin-270319c500', 'cash']);
    expect(ids(tfsa)).toEqual(['xiu.to-tfsa', 'cash', 'accrued']);
    expect([margin, tfsa].map((s) => s.account().value)).toEqual([11_120, 9_707]);
    expect([margin, tfsa].map((s) => s.history().at(-1)!.value)).toEqual([11_120, 9_707]);
    expect([margin, tfsa].map((s) => s.dates().length)).toEqual([1, 0]);
    expect(margin.name).toBe('IBKR');
  });
  it('keeps the margin figures to the margin account', () => {
    expect(accountFigures(margin, false)[1].value).toBe('20%');
    const [, cushion] = accountFigures(tfsa, false);
    expect(cushion.value).toBe('–');
    expect(cushion.about).toContain('A TFSA can\'t borrow, so it has none');
    expect(accountFigures(margin, false)[1].about).not.toContain('TFSA');
    const marks = (drawn('account', margin) as Table).rows.map((r) => r.mark);
    expect(marks).not.toContain('margin account');
  });
  it('draws every widget on all eight boards for each', () => {
    for (const source of [margin, tfsa]) for (const b of readyMade(true)) for (const p of b.places) {
      const w = widgets[p.widget];
      expect(() => w.data({ source, name: p.name ?? firstPick(source).A, choice: { ...firstChoice(w), ...p.choice } }), `${b.name} ${p.widget}`).not.toThrow();
    }
  });
  it('stops with the rest', () => { expect(sourceFrom(paused(real, 'TWS is closed.')).accounts!.of('TFSA').problem).toBe('TWS is closed.'); });
  it('moves the pick to a position in the account it shows', () => {
    const picked = (A: { symbol: string; idea?: string }) => set((s) => ({ picked: { ...s.picked, A } }));
    picked({ symbol: 'QLD', idea: 'qld-margin' });
    showAccount(live, 'TFSA');
    expect([get().account, get().picked.A]).toEqual(['TFSA', { symbol: 'XIU.TO', idea: 'xiu.to-tfsa' }]);
    showAccount(tfsa, null);
    expect([get().account, get().picked.A]).toEqual([null, { symbol: 'XIU.TO', idea: 'xiu.to-tfsa' }]);
    // A ticker that isn't a position is nobody's.
    picked({ symbol: 'SPY' });
    showAccount(live, 'Margin');
    expect(get().picked.A).toEqual({ symbol: 'SPY' });
    showAccount(live, null);
  });
  it('keeps only the ticker when the account holds nothing', () => {
    const empty = sourceFrom({ ...real, accounts: real.accounts!.map((a) => (a.name === 'TFSA' ? { ...a, positions: [] } : a)) });
    set((s) => ({ picked: { ...s.picked, A: { symbol: 'QLD', idea: 'qld-margin' } } }));
    showAccount(empty, 'TFSA');
    expect(get().picked.A).toEqual({ symbol: 'QLD' });
    showAccount(live, null);
  });
  it('comes back to the account it was on', () => {
    expect(restore(JSON.stringify({ boards: readyMade(true), account: 'TFSA' })).account).toBe('TFSA');
    expect(restore(JSON.stringify({ boards: readyMade(true) })).account).toBeNull();
    expect(restore(JSON.stringify({ boards: readyMade(true), account: 3 })).account).toBeNull();
  });
});

describe('the boards on live numbers', () => {
  const placed = (of: ReturnType<typeof readyMade>) => of.flatMap((b) => b.places.map((p) => `${b.id} ${p.id} ${p.widget} ${p.x} ${p.y} ${p.w} ${p.h}`));
  it('has no ratio charts on Reasons', () => { expect(readyMade(true).find((b) => b.id === 'reasons')!.places.some((p) => p.widget === 'gauge')).toBe(false); });
  it('moves nothing else', () => {
    const [all, left] = [placed(readyMade()), placed(readyMade(true))];
    expect(all.filter((p) => !left.includes(p)).map((p) => p.split(' ').slice(0, 3).join(' '))).toEqual(['reasons reasons-3 gauge', 'reasons reasons-4 gauge', 'reasons reasons-5 gauge', 'reasons reasons-6 gauge']);
    expect(left.every((p) => all.includes(p))).toBe(true);
    expect(readyMade(false)).toEqual(readyMade());
  });
  it('starts on your largest position, long or short', () => {
    expect(firstPick(live)).toEqual({ ...FIRST_PICK, A: { symbol: 'QLD', idea: 'qld-margin' } });
    const short = { ...real, positions: real.positions.map((p) => (p.id === 'pton-margin' ? { ...p, exposure: -99_000 } : p)) };
    expect(firstPick(sourceFrom(short)).A).toEqual({ symbol: 'PTON', idea: 'pton-margin' });
    const unknown = { ...real, positions: real.positions.map((p) => ({ ...p, exposure: null })) };
    expect(firstPick(sourceFrom(unknown)).A.idea).toBe(real.positions[0].id);
  });
  it('picks nothing when nothing is held, and names nobody else\'s ticker', () => {
    const source = sourceFrom(nothing);
    expect(firstPick(source).A).toEqual({ symbol: '' });
    for (const id of ['chart', 'against', 'thesis']) expect(widgets[id].heading!({ source, name: { symbol: '' }, choice: {} }), id).toBe('');
    expect(accountFigures(source, false)[0].about).toBe('Daily P&L since the last close.');
  });
  it('says nothing about headlines that aren\'t there', () => {
    expect(drawn('headlines', live).basis.window).not.toMatch(/[Pp]laceholder/);
    expect(drawn('headlines', sample).basis.window).toMatch(/Placeholder/);
  });
  it('has every ready ratio priced in the sample, and none without prices', () => {
    // Search only offers those that can be read.
    expect(RATIOS.filter((r) => 'problem' in read(sample, r.text))).toEqual([]);
    expect(RATIOS.filter((r) => !('problem' in read(live, r.text)))).toEqual([]);
  });
});

describe('widgets on real prices', () => {
  const lists = { Sectors: ['XLK', 'XLF'], Indices: ['SPY', 'QQQ'] };
  const day = (k: number) => Date.UTC(2026, 9, 1 + k) / 1000;
  const bars = (s: string) => Array.from({ length: 80 }, (_, k) => 100 + k * s.charCodeAt(2)).map((close, k) => ({ time: day(k), open: close, high: close, low: close, close, volume: 0 }));
  const prices = { problem: null, pricedOn: '2026-12-28', clock: '1:50 pm', delayed: true, running: true };
  /** The lists are followed, and only those named have come. */
  const having = (here: readonly string[], more: Partial<Snapshot> = {}) => sourceFrom(
    { ...real, lists, prices, listed: ['SPY', 'QQQ', 'XLK', 'XLF'].map((symbol) => ({ symbol, name: symbol, type: 'Fund', from: 'IBKR' })), quotes: Object.fromEntries(here.map((s) => [s, { last: 179, before: 178, stale: false }])), ...more },
    { bars: (s, f) => (here.includes(s) && f === 'Day' ? bars(s) : null), why: (s, f) => (here.includes(s) && f === 'Day' ? null : { text: '', coming: true }) },
  );
  const all = ['SPY', 'QQQ', 'XLK', 'XLF', 'QLD', 'XIU.TO', 'PTON'];

  it('say they are on their way, and never that there are none', () => {
    const none = having([]);
    expect(drawn('chart', none, { symbol: 'SPY' })).toMatchObject({ points: [], empty: 'Getting prices for SPY' });
    expect(drawn('chart', having(all), { symbol: 'SPY' }, { frame: '5m' })).toMatchObject({ bars: [], empty: 'Getting 5m candles for SPY' });
    expect(drawn('against', having(all), { symbol: 'XLK' }, { frame: '1h' })).toMatchObject({ points: [], empty: 'Getting 1h candles for XLK and SPY' });
    expect(drawn('watchlist', none, undefined, { list: 'Indices' }).basis.lacks).toBe('getting 2 of 2');
    expect(drawn('returns', having(['SPY']), undefined, { list: 'Indices' }).basis.lacks).toBe('getting 1 of 2');
    expect(drawn('sectors', none).basis.lacks).toBe('getting 2 of 2');
    expect(drawn('movers', none)).toMatchObject({ rows: [], empty: 'Getting prices', basis: { lacks: 'getting 4 of 4' } });
    expect(drawn('heat-map', none, undefined, { of: 'Sectors' }).basis.lacks).toBe('getting 2 of 2');
    expect(drawn('compare', having(['SPY']), undefined, { lines: '0SPY|1TLT' }).basis.lacks).toBe('getting 1 of 2');
    expect(drawn('compare', none, undefined, { lines: '0SPY|1TLT' })).toMatchObject({ empty: 'Getting prices for SPY, TLT' });
    for (const id of ['watchlist', 'returns', 'sectors', 'compare', 'movers', 'heat-map']) expect(drawn(id, having(all), undefined, { list: 'Indices', of: 'Sectors', lines: '0SPY' }).basis.lacks, id).toBeUndefined();
  });
  it('say what is done with dividends, and never of a price or a day', () => {
    const paying = (withDividends: boolean, sure = true): Source => ({ ...having(all), withDividends, dividends: () => ({ steps: [], sure }) });
    const shown = (id: string, source: Source, choice = {}) => drawn(id, source, { symbol: 'XLK' }, { list: 'Indices', lines: '0SPY|1QQQ', ...choice }).basis;
    for (const [id, choice] of [['returns', {}], ['compare', {}], ['against', {}], ['sectors', { period: '1Y' }]] as const) {
      expect(shown(id, paying(true), choice).window, id).toContain(', dividends included');
      expect(shown(id, paying(false), choice).window, id).toContain(', dividends left out');
      expect(shown(id, paying(true, false), choice).lacks, id).toMatch(/^dividends may be missing for /);
      expect(shown(id, paying(true), choice).lacks, id).toBeUndefined();
      expect(shown(id, having(all), choice).window, id).not.toContain('dividends');
    }
    expect(shown('returns', paying(true)).window).toBe('Change over each period, in percent, dividends included. 1D is the price alone');
    // A board's line has no room for that, so it waits.
    expect(SAYS.one(paying(true), { symbol: 'XLK' }).map((l) => l.name)).toEqual(['XLK today', '3 months with dividends', 'From 1Y high']);
    expect(SAYS.one(paying(false), { symbol: 'XLK' })[1].name).toBe('3 months');
    expect(SAYS.one(paying(true, false), { symbol: 'XLK' })).toEqual([]);
    for (const [id, choice] of [['chart', {}], ['watchlist', {}], ['sectors', { period: '1D' }]] as const) {
      expect(shown(id, paying(true, false), choice).window, id).not.toContain('dividends');
      expect(shown(id, paying(true, false), choice).lacks, id).toBeUndefined();
    }
  });
  it('name a sector by its ticker until its name is here', () => {
    const source = having([], { listed: [] });
    expect((drawn('sectors', source) as Table).rows.map((r) => r.cells[0])).toMatchObject([{ text: 'XLK' }, { text: 'XLF' }]);
  });
  it('say that an option\'s market figures are those of what it is written on', () => {
    const marks = (id: string, source: Source) => (drawn(id, source) as Table).rows.filter((r) => r.mark && !r.total).map((r) => r.mark);
    for (const id of ['portfolio', 'today-by-position']) {
      expect(marks(id, having(all)), id).toEqual(['QQQ prices']);
      expect(marks(id, sample).filter((m) => /prices/.test(m!)), id).toEqual([]);
    }
    expect(drawn('portfolio', having(['QQQ', 'QLD', 'XIU.TO'])).basis.lacks).toBe('getting 1 of 4');
  });
  it('say how late the market\'s prices are, and never the account\'s figures', () => {
    const source = having(all);
    for (const id of ['chart', 'against', 'watchlist', 'returns', 'sectors', 'compare', 'movers', 'heat-map']) expect(drawn(id, source, { symbol: 'SPY' }, { list: 'Indices' }).basis, id).toMatchObject({ source: 'IBKR', late: '15 min delayed' });
    for (const id of ['ideas', 'account', 'options', 'dates', 'exposure', 'account-value', 'thesis']) { const { late, window } = drawn(id, source).basis; expect([late, /delayed/.test(window!)], id).toEqual([undefined, false]); }
    // Where both stand in one table, it says which of them are late.
    expect(drawn('portfolio', source).basis).toEqual({ source: 'IBKR', window: 'Prices since the last close. Exposure counts fund leverage and option delta. Last, Day and Usual: 15 min delayed' });
    expect(drawn('limits', source).basis.window).toMatch(/Last: 15 min delayed$/);
    expect(drawn('today-by-position', source).basis.window).toMatch(/Usual: 15 min delayed$/);
  });
  it('never call a share\'s prices the Treasury\'s before the first one has come', () => {
    const source = having(all, { prices: { problem: null, pricedOn: null, clock: null, delayed: false, running: true } });
    expect(drawn('chart', source, { symbol: 'SPY' }).basis).toMatchObject({ source: 'IBKR', late: 'no prices yet' });
    expect(drawn('chart', source, { symbol: 'US10Y' }).basis).toMatchObject({ source: 'US Treasury', late: 'once a day' });
  });
  it('say beside their title that prices have stopped, and nobody else does', () => {
    const limited = real.positions.map((p, k) => (k ? p : { ...p, thesis: { limit: 1, room: 5, until: '2027-01-01', why: '', rule: '' } })) as Snapshot['positions'];
    const stopped = (more: object = {}) => having(all, { positions: limited, prices: { ...prices, clock: '1:00 pm', problem: 'TWS is closed.', pricedOn: real.today, ...more } });
    const SHOW_PRICES = ['chart', 'against', 'gauge', 'watchlist', 'returns', 'sectors', 'compare', 'movers', 'heat-map', 'portfolio', 'limits', 'today-by-position'];
    const lacks = (source: Source) => Object.fromEntries(Object.keys(widgets).map((id) => [id, drawn(id, source, { symbol: 'SPY' }, { list: 'Indices', of: 'Sectors', ...(id === 'compare' && { lines: '0SPY' }) }).basis.lacks]));
    const [marks, before] = [lacks(stopped()), lacks(having(all, { positions: limited }))];
    for (const id of Object.keys(widgets)) expect(marks[id], id).toBe(SHOW_PRICES.includes(id) ? 'stopped 1:00 pm' : before[id]);
    for (const id of Object.keys(widgets)) expect(before[id] ?? '', id).not.toMatch(/stopped/);
    expect(lacks(stopped({ pricedOn: '2026-12-23' })).watchlist).toBe('stopped Dec 23');
    expect(lacks(stopped({ pricedOn: null, clock: null })).watchlist).toBe('no prices yet');
    // What is left out for good is still said, but not what won't come now.
    expect(drawn('compare', stopped(), undefined, { lines: '0SPY|1TLT' }).basis.lacks).toBe('stopped 1:00 pm');
    expect(drawn('chart', stopped(), { symbol: 'US10Y' }).basis.lacks).toBeUndefined();
  });
  it('give a chart\'s title the reason its candles stopped at', () => {
    const wrong = sourceFrom({ ...real, prices, quotes: { SPY: { last: 179, before: 178, stale: false } } }, { bars: (s) => (s === 'SPY' ? bars(s) : null), why: () => ({ text: 'Too many requests.', coming: false }) });
    const shape = drawn('chart', wrong, { symbol: 'SPY' }, { frame: '5m' });
    expect(shape).toMatchObject({ basis: { lacks: 'Too many requests' } });
    expect((shape as Price).bars).toHaveLength(80);
  });
  it('are said once on every board to be late, while they still come, or to have stopped', () => {
    const note = (more: object) => pricesNote(having(all, { prices: { ...prices, pricedOn: real.today, ...more } }));
    expect(note({})).toBe('Prices 15 min delayed');
    expect(note({ running: false })).toBeNull();
    expect(note({ delayed: false })).toBeNull();
    expect(note({ problem: 'TWS is closed.', clock: '1:00 pm', running: false })).toBe('Prices stopped 1:00 pm');
    expect(note({ problem: 'TWS is closed.', clock: '1:00 pm', pricedOn: '2026-12-23' })).toBe('Prices stopped Dec 23 1:00 pm');
    expect(note({ problem: 'Connecting.', clock: null, pricedOn: null })).toBe('No prices yet');
    expect([pricesNote(sample), pricesNote(live)]).toEqual([null, null]);
  });
  it('count nothing in Limits when there are no limits', () => expect(drawn('limits', having([])).basis.lacks).toBeUndefined());
  it('call every price old once the server is gone, and say since when', () => {
    const gone = paused({ ...real, quotes: { SPY: { last: 2, before: 1, stale: false } }, prices }, 'The app\'s server isn\'t answering.');
    const source = sourceFrom(gone);
    expect(source.quote('SPY')).toEqual({ last: 2, before: 1, stale: true });
    expect(drawn('watchlist', source).basis.late).toBe('stopped 1:50 pm: The app\'s server isn\'t answering');
    expect(paused(real, 'x').prices).toBeUndefined();
  });
  it('say which year it is before the new one has a close', () => {
    const early = having(all, { today: '2027-01-02', prices: { ...prices, pricedOn: '2026-12-31' } });
    expect((drawn('returns', early, undefined, { list: 'Indices' }) as Table).columns.map((c) => c.title)).toEqual(['Ticker', '1D', '1W', '1M', '3M', '2026', '1Y']);
    expect(drawn('compare', early, undefined, { period: 'YTD' }).basis.window).toMatch(/^Since the start of 2026,/);
    expect((drawn('returns', having(all), undefined, { list: 'Indices' }) as Table).columns.map((c) => c.title)).toContain('YTD');
  });
  it('offers a ratio that tests a reason only to whoever has that reason', () => {
    expect(ratiosFor(live).map((r) => r.text)).toEqual(['QQQ/SPY', 'RSP/SPY', 'IWM/SPY', 'XLY/XLP', 'HYG/IEI', 'CPER/GLD', 'US10Y-US2Y']);
    expect(ratiosFor(sample)).toEqual(RATIOS);
  });
  it('and Search offers no other', async () => {
    // All of them could be charted. Only the reason is missing.
    const source = having([...new Set(RATIOS.flatMap((r) => r.text.split(/[-/]/)))]);
    expect(RATIOS.filter((r) => 'problem' in read(source, r.text))).toEqual([]);
    const { Search } = await import('../src/app/Search');
    const { SourceContext } = await import('../src/app/ui');
    set({ search: { place: null } });
    const page = renderToString(createElement(SourceContext.Provider, { value: source }, createElement(Search)));
    set({ search: null });
    for (const r of RATIOS) expect(page.includes(r.name.replaceAll('&', '&amp;')), r.text).toBe(!r.tests);
  });
});

// Last to touch the store, because it stays on live numbers afterwards.
describe('starting the store on a live source', () => {
  const kept = new Map<string, string>();
  beforeEach(() => {
    kept.clear();
    vi.stubGlobal('localStorage', { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v) });
    vi.resetModules();
  });
  afterEach(() => { vi.unstubAllGlobals(); });
  const afresh = () => import('../src/app/store');
  it('keeps its boards under a key of their own, and leaves the sample\'s alone', async () => {
    const made = await afresh();
    made.adjust({ theme: 'Dark' });
    const before = kept.get('terminal-2');
    expect(before).toContain('Dark');
    kept.set('feels-f6da579a', before!);
    vi.resetModules();
    const store = await afresh();
    store.startWith('terminal-live-1', live);
    expect(store.get().settings.theme).toBe('Light');
    expect(store.get().picked.A).toEqual({ symbol: 'QLD', idea: 'qld-margin' });
    store.adjust({ hide: true });
    expect(kept.get('terminal-2')).toBe(before);
    expect(JSON.parse(kept.get('terminal-live-1')!).settings.hide).toBe(true);
    expect(store.savedSettings('terminal-live-1')).toMatchObject({ hide: true, theme: 'Light' });
  });
  it('comes back to what was saved there, but for what was picked, which names a holding', async () => {
    const store = await afresh();
    store.startWith('terminal-live-1', live);
    store.adjust({ hide: true });
    store.pick('A', { symbol: 'PTON', idea: 'pton-margin' });
    store.set({ tab: 'Markets' });
    expect(store.get().picked.A.idea).toBe('pton-margin');
    expect(JSON.parse(kept.get('terminal-live-1')!)).not.toHaveProperty('picked');
    vi.resetModules();
    const again = await afresh();
    again.startWith('terminal-live-1', live);
    expect(again.get()).toMatchObject({ tab: 'Markets', settings: { hide: true }, picked: { A: { symbol: 'QLD', idea: 'qld-margin' } } });
  });
  it('picks your largest position once you hold one, though an empty account was saved', async () => {
    const store = await afresh();
    store.startWith('terminal-live-1', sourceFrom(nothing));
    store.adjust({ hide: true });
    vi.resetModules();
    const again = await afresh();
    again.startWith('terminal-live-1', live);
    expect(again.get().picked.A.idea).toBe('qld-margin');
  });
  it('forgets a pick that an earlier version saved there, at once', async () => {
    const { get: made } = await afresh();
    const { tab, open, boards, settings } = made();
    const saved = { tab, open, boards, settings: { ...settings, hide: true }, picked: { A: { symbol: 'PTON', idea: 'pton-margin' } } };
    kept.set('terminal-live-1', JSON.stringify(saved));
    vi.resetModules();
    const store = await afresh();
    store.startWith('terminal-live-1', live);
    const { picked: _, ...rest } = saved;
    expect(JSON.parse(kept.get('terminal-live-1')!)).toEqual(rest);
    expect(store.get()).toMatchObject({ settings: { hide: true }, picked: { A: { symbol: 'QLD', idea: 'qld-margin' } } });
  });
  it('starts on what can\'t be read, and on nothing, without saving anything', async () => {
    for (const text of ['nonsense', 'null', '7', null]) {
      kept.clear();
      if (text) kept.set('terminal-live-1', text);
      vi.resetModules();
      const store = await afresh();
      store.startWith('terminal-live-1', live);
      expect(store.get().picked.A.idea).toBe('qld-margin');
      expect(kept.get('terminal-live-1') ?? null).toBe(text);
    }
  });
  it('goes on remembering what was picked on the made-up account', async () => {
    const store = await afresh();
    store.pick('A', { symbol: 'GLD', idea: 'gold' });
    vi.resetModules();
    expect((await afresh()).get().picked.A).toEqual({ symbol: 'GLD', idea: 'gold' });
  });
  it('starts a new Compare on the market alone, not on the names the made-up account holds', async () => {
    const store = await afresh();
    const lines = () => store.openBoard(store.get()).places.at(-1)!.choice.lines;
    store.add('compare');
    expect(lines()).toBeUndefined();
    store.startWith('terminal-live-1', live);
    store.add('compare');
    expect(lines()).toBe('0SPY');
  });
  it('keeps trend lines apart from the ones on the made-up account', async () => {
    const line = (id: string) => ({ id, symbol: 'SPY', style: {} }) as unknown as Parameters<ReturnType<typeof linesOf>['save']>[0];
    const store = await afresh();
    const { linesOf: lines } = await import('../src/draw/savedLines');
    const drawnOn = lines('a chart', 'SPY', 'blue');
    drawnOn.save(line('made up'));
    store.startWith('terminal-live-1', live);
    expect(drawnOn.load('SPY')).toEqual([]);
    drawnOn.save(line('real'));
    expect(drawnOn.load('SPY').map((d) => d.id)).toEqual(['real']);
    expect(JSON.parse(kept.get('terminal-lines-1')!)).toHaveLength(1);
    expect(kept.get('terminal-lines-1')).toContain('made up');
  });
  it('resets Reasons to the live board, without the ratio charts', () => {
    startWith('terminal-live-1', live);
    set({ tab: 'Portfolio', open: { ...get().open, Portfolio: 'reasons' } });
    reset();
    expect(openBoard(get()).places.map((p) => p.widget)).toEqual(['limits', 'thesis', 'dates', 'chart', 'portfolio']);
    expect(restore(null).boards).toEqual(readyMade(true));
    expect(savedSettings('nothing there')).toEqual(restore(null).settings);
  });
});

/** The browser's connection, in our hands. */
class Line {
  readyState = 0;
  private readonly told = new Map<string, ((e: { data: string }) => void)[]>();
  constructor(readonly url: string) {}
  addEventListener(name: string, tell: (e: { data: string }) => void) { this.told.set(name, [...(this.told.get(name) ?? []), tell]); }
  close() { this.readyState = 2; }
  say(name: string, body: unknown = {}) { this.told.get(name)?.forEach((tell) => tell({ data: JSON.stringify(body) })); }
  fail(state: number) { this.readyState = state; this.say('error'); }
}

describe('the connection to the server', () => {
  let lines: Line[];
  let sources: Source[];
  let problems: (string | null)[];
  let feed: Feed;
  const line = () => lines.at(-1)!;
  beforeEach(() => {
    vi.useFakeTimers();
    [lines, sources, problems] = [[], [], []];
    feed = new Feed((url) => { lines.push(new Line(url)); return line() as unknown as EventSource; });
    feed.onSource((s) => sources.push(s));
    feed.onProblem((p) => problems.push(p));
  });
  afterEach(() => { feed.close(); vi.useRealTimers(); });
  const SILENT = 'The app\'s server isn\'t answering.';

  it('gives a new source for each snapshot, and pauses when the server goes quiet', () => {
    expect(line().url).toMatch(/^\/api\/stream\?page=[\w-]{8,40}$/);
    line().say('snapshot', real);
    line().say('snapshot', { ...real, clock: '2:06 pm' });
    expect(sources.map((s) => s.clock)).toEqual(['2:05 pm', '2:06 pm']);
    expect(sources[0]).not.toBe(sources[1]);
    vi.advanceTimersByTime(19_999);
    expect(sources).toHaveLength(2);
    vi.advanceTimersByTime(1);
    expect([sources[2].clock, sources[2].problem]).toEqual(['2:06 pm, paused', SILENT]);
    expect(market(sources[2]).state).toBeNull();
    expect(sources[2].account()).toEqual(real.account);
    vi.advanceTimersByTime(60_000);
    expect(sources, 'said once').toHaveLength(3);
  });
  it('stays live for as long as the server says it is there', () => {
    line().say('snapshot', real);
    for (let k = 0; k < 10; k++) { vi.advanceTimersByTime(10_000); line().say('here', { problem: null }); }
    expect(sources).toHaveLength(1);
  });
  it('is live again at the next word from the server, whichever it is', () => {
    line().say('snapshot', real);
    vi.advanceTimersByTime(20_000);
    line().say('here', { problem: null });
    expect(sources.map((s) => s.clock)).toEqual(['2:05 pm', '2:05 pm, paused', '2:05 pm']);
    expect(sources[2].problem).toBeNull();
    vi.advanceTimersByTime(20_000);
    line().say('snapshot', { ...real, clock: '2:07 pm' });
    expect(sources.at(-1)!.clock).toBe('2:07 pm');
  });
  it('says paused once for a snapshot that already was, and gives the server\'s reason back', () => {
    const paused: Snapshot = { ...real, link: 'paused', clock: '2:05 pm, paused', problem: 'TWS is closed.' };
    line().say('snapshot', paused);
    vi.advanceTimersByTime(20_000);
    expect([sources[1].clock, sources[1].problem]).toEqual(['2:05 pm, paused', SILENT]);
    line().say('here', { problem: null });
    expect([sources[2].clock, sources[2].problem]).toEqual(['2:05 pm, paused', 'TWS is closed.']);
  });
  it('doesn\'t call old numbers live when a server that has none of its own comes back', () => {
    line().say('snapshot', real);
    line().say('here', { problem: 'TWS is closed.' });
    expect([sources[1].clock, sources[1].problem]).toEqual(['2:05 pm, paused', 'TWS is closed.']);
    line().say('snapshot', { ...real, clock: '2:09 pm' });
    expect([sources[2].clock, sources[2].problem]).toEqual(['2:09 pm', null]);
  });
  it('pauses the numbers while the server has stopped reading, and is live again when it goes on', () => {
    line().say('snapshot', real);
    for (let k = 0; k < 3; k++) { vi.advanceTimersByTime(10_000); line().say('here', { problem: 'The app has stopped reading your account.' }); }
    line().say('here', { problem: null });
    expect(sources.map((s) => [s.clock, s.problem])).toEqual([['2:05 pm', null], ['2:05 pm, paused', 'The app has stopped reading your account.'], ['2:05 pm', null]]);
  });
  it('passes on why there is nothing yet, until there is', () => {
    line().say('here', { problem: 'Waiting for the first numbers from TWS.' });
    line().say('here', { problem: 'TWS is closed.' });
    line().say('here', { problem: 'TWS is closed.' });
    vi.advanceTimersByTime(20_000);
    expect(problems).toEqual(['Waiting for the first numbers from TWS.', 'TWS is closed.', SILENT]);
    line().say('snapshot', real);
    vi.advanceTimersByTime(20_000);
    expect(problems).toHaveLength(3);
    expect(sources).toHaveLength(2);
  });
  it('opens a new one when the browser has given up, a few seconds later', () => {
    line().fail(2);
    expect(lines).toHaveLength(1);
    vi.advanceTimersByTime(3_000);
    expect(lines).toHaveLength(2);
    line().fail(2);
    vi.advanceTimersByTime(3_000);
    expect(lines).toHaveLength(3);
    line().say('snapshot', real);
    expect(sources).toHaveLength(1);
  });
  it('leaves it to the browser while that is still trying, until the server has been silent too long', () => {
    line().fail(0);
    vi.advanceTimersByTime(19_999);
    expect(lines).toHaveLength(1);
    vi.advanceTimersByTime(1);
    expect(lines).toHaveLength(2);
  });
  it('keeps trying with a new connection when an open one goes silent, and never holds two', () => {
    line().readyState = 1;
    line().say('snapshot', real);
    for (const tries of [2, 3, 4]) {
      vi.advanceTimersByTime(20_000);
      expect(lines).toHaveLength(tries);
      expect(lines.filter((l) => l.readyState !== 2)).toEqual([line()]);
      line().readyState = 1;
    }
    line().say('snapshot', { ...real, clock: '2:09 pm' });
    expect(sources.map((s) => s.clock)).toEqual(['2:05 pm', '2:05 pm, paused', '2:09 pm']);
    vi.advanceTimersByTime(19_999);
    expect(lines).toHaveLength(4);
  });
  it('opens one, not two, when the silence ends its wait to try again', () => {
    vi.advanceTimersByTime(18_000);
    line().fail(2);
    vi.advanceTimersByTime(2_000);
    expect(lines).toHaveLength(2);
    vi.advanceTimersByTime(19_999);
    expect(lines).toHaveLength(2);
  });
  it('goes on trying when whoever listens fails', () => {
    line().say('snapshot', real);
    feed.onSource(() => { throw new Error('a board broke'); });
    expect(() => vi.advanceTimersByTime(20_000)).toThrow('a board broke');
    expect(lines).toHaveLength(2);
    vi.advanceTimersByTime(20_000);
    expect(lines).toHaveLength(3);
  });
  it('stops for good when it is closed', () => {
    line().say('snapshot', real);
    line().fail(2);
    feed.close();
    vi.advanceTimersByTime(60_000);
    expect([lines.length, sources.length, line().readyState]).toEqual([1, 1, 2]);
  });
});
