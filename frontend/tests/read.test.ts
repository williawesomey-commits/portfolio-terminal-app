import { describe, expect, it } from 'vitest';
import { basisOf, changeOver, coming, daysIn, label, looked, move, points, read, spanOf, usual, dividendsIn, growth, unsure } from '../src/data/read';
import type { Bar, Frame } from '../src/data/shapes';
import type { Lack, Prices, Source, Step } from '../src/data/source';
import { placesFor, shortDate, write } from '../src/data/format';
import { told } from '../src/draw/told';
import { sample } from '../src/sample';
import compare from '../src/widgets/compare';

describe('reading a ticker or a formula', () => {
  it('gives a price its change in percent', () => {
    const m = move(sample, 'AMD')!;
    expect(m.style).toBe('percent');
    expect(m.change).toBeCloseTo((214.6 / 219.1 - 1) * 100, 6);
  });
  it('gives a yield, or a gap between two, its change in points', () => {
    expect(move(sample, 'US2Y')).toMatchObject({ style: 'points' });
    expect(move(sample, 'US2Y')!.change).toBeCloseTo(-0.02, 6);
    expect(move(sample, 'US10Y-US2Y')!.style).toBe('points');
  });
  it('works a ratio out day by day', () => {
    const list = points(sample, 'AMD/SMH', 'Day');
    expect(list.at(-1)!.value).toBeCloseTo(214.6 / 352.6, 6);
    expect(points(sample, 'AMD/SMH', '5m').length).toBeGreaterThan(500);
  });
  it('says plainly why something can\'t be charted', () => {
    expect(read(sample, 'NOPE/SPY')).toEqual({ problem: 'No prices here for NOPE' });
    expect(read(sample, 'SPY/SPY')).toEqual({ problem: 'This never changes, so there is nothing to chart' });
    expect(move(sample, 'NOPE')).toBeNull();
  });
  it('marks a formula stale when any part of it has no price today', () => {
    expect(move(sample, 'USO/SPY')!.stale).toBe(true);
  });
  it('measures a change from the last close before the period', () => {
    const list = points(sample, 'SPY', 'Day');
    expect(changeOver(sample, 'SPY', 1)).toBeCloseTo((list.at(-1)!.value / list.at(-2)!.value - 1) * 100, 9);
    const n = daysIn(sample, 'YTD', 'SPY');
    expect(new Date(list[list.length - 1 - n].time * 1000).toISOString().slice(0, 4)).toBe('2025');
    expect(new Date(list[list.length - n].time * 1000).toISOString().slice(0, 4)).toBe('2026');
  });
});

describe('writing numbers', () => {
  it('always signs a change, with a true minus', () => {
    expect(write(-2.054, 'percent')).toBe('−2.05%');
    expect(write(0.59, 'percent')).toBe('+0.59%');
    expect(write(-1234.4, 'change')).toBe('−1,234');
    expect(write(0.001, 'percent')).toBe('0.00%');
  });
  it('leaves plain amounts without a plus', () => {
    expect(write(54899.4, 'money')).toBe('54,899');
    expect(write(-0.07, 'times')).toBe('−0.07×');
  });
  it('shows more places for a smaller ratio', () => {
    expect([placesFor(120), placesFor(12), placesFor(1.2), placesFor(0.41), placesFor(0.02)]).toEqual([1, 2, 3, 4, 5]);
  });
  it('writes dates and tickers the short way', () => {
    expect(shortDate('2026-12-30')).toBe('Dec 30');
    expect(label('XIU.TO/SPY')).toBe('XIU/SPY');
    expect(label('MCL.F/XIU.TO')).toBe('MCL/XIU');
    expect(label('BRK.B/BF.FX')).toBe('BRK.B/BF.FX');
    expect(label('US10Y-US2Y')).toBe('US10Y−US2Y');
  });
});

/** Five closes of a real pair, invented, before enough others for a chart. */
const DATES = ['2026-12-18', '2026-12-21', '2026-12-22', '2026-12-23', '2026-12-24'];
const XLY = [120, 121.5, 119.7, 122.4, 123];
const XLP = [80, 81, 79.8, 80, 82];
const at = (date: string): number => Date.parse(date) / 1000;
const bar = (time: number, close: number): Bar => ({ time, open: close, high: close, low: close, close, volume: 0 });
const listOf = (closes: readonly number[], dates = DATES): Bar[] => [...Array.from({ length: 40 }, (_, k) => bar(at(dates[0]) - (40 - k) * 86_400, closes[0] * (1 + (k % 5) / 100))), ...closes.map((c, k) => bar(at(dates[k]), c))];
const PRICES: Prices = { problem: null, pricedOn: '2026-12-24', clock: '1:00 pm', delayed: true, running: false };
const FROM: Record<string, string> = { XLY: 'IBKR', XLP: 'IBKR', SPY: 'IBKR', US10Y: 'US Treasury', US2Y: 'US Treasury' };
/** A source like the live one, with these lists and nothing else. */
function real(lists: Record<string, readonly Bar[]>, more: Partial<Source> = {}, why: (symbol: string, frame: Frame) => Lack | null = () => ({ text: '', coming: true })): Source {
  const quote = (s: string) => { const l = lists[s]; return l ? { last: l.at(-1)!.close, before: l.at(-2)!.close, stale: false } : null; };
  return { ...sample, name: 'IBKR', today: '2026-12-24', pricedOn: '2026-12-24', clock: '1:00 pm', prices: PRICES, quote, bars: (s, f) => (f === 'Day' ? lists[s] ?? null : null), why: (s, f) => (lists[s] && f === 'Day' ? null : why(s, f)), listed: () => Object.keys(lists).map((symbol) => ({ symbol, name: symbol, type: 'Fund', from: FROM[symbol] })), ...more };
}
const pair = { XLY: listOf(XLY), XLP: listOf(XLP) };

describe('reading real prices', () => {
  it('works a ratio out as you would by hand', () => {
    const last = points(real(pair), 'XLY/XLP', 'Day').slice(-5);
    expect(last.map((p) => p.time)).toEqual(DATES.map(at));
    [1.5, 1.5, 1.5, 1.53, 1.5].forEach((by, k) => expect(last[k].value).toBeCloseTo(by, 12));
  });
  /** XLP goes without a dividend of 0.5% on December 21, and one of 1% on December 23. */
  const steps: Record<string, Step[]> = { XLY: [], XLP: [[at(DATES[1]), 0.995], [at(DATES[3]), 0.99]] };
  const paying = (more: Partial<Source> = {}, lists: Record<string, readonly Bar[]> = pair) => real(lists, { withDividends: true, dividends: (s) => ({ steps: steps[s] ?? [], sure: true }), ...more });
  it('works a ratio out by hand with dividends counted in', () => {
    // 80 × 0.995 × 0.99, then 81 × 0.99 and 79.8 × 0.99, and the last two as they are.
    const byHand = [120 / 78.804, 121.5 / 80.19, 119.7 / 79.002, 122.4 / 80, 123 / 82];
    expect(points(paying(), 'XLY/XLP', 'Day').slice(-5).map((p) => p.value)).toEqual(byHand.map((v) => expect.closeTo(v, 12)));
    // And without, as they were traded.
    for (const source of [paying({ withDividends: false }), real(pair)]) expect(points(source, 'XLY/XLP', 'Day').slice(-5).map((p) => p.value)).toEqual([1.5, 1.5, 1.5, 1.53, 1.5].map((v) => expect.closeTo(v, 12)));
  });
  it('counts dividends into a change over a period, and never into a price or a day', () => {
    const source = paying();
    expect(points(source, 'XLP', 'Day').slice(-5).map((p) => p.value)).toEqual(XLP);
    expect(changeOver(source, 'XLP', 4)).toBeCloseTo((82 / 78.804 - 1) * 100, 10);
    expect(changeOver(paying({ withDividends: false }), 'XLP', 4)).toBeCloseTo(2.5, 10);
    expect(growth(source, 'XLP').at(-5)!.value).toBeCloseTo(78.804, 10);
    // An ex-day: 0.25% up by price, and 1.27% with the dividend.
    const until = Object.fromEntries(Object.entries(pair).map(([s, l]) => [s, l.slice(0, -1)]));
    const ex = paying({}, until);
    expect(move(ex, 'XLP')!.change).toBeCloseTo((80 / 79.8 - 1) * 100, 10);
    expect(changeOver(ex, 'XLP', 1, true)).toBeCloseTo((80 / 79.8 - 1) * 100, 10);
    // On the first day of a year the year is one day long, and still a period.
    expect(changeOver(ex, 'XLP', 1)).toBeCloseTo((80 / 79.002 - 1) * 100, 10);
    expect(move(ex, 'XLY/XLP')!.change).toBeCloseTo((1.53 / 1.5 - 1) * 100, 10);
    expect(move(source, 'XLY/XLP')!.last).toBeCloseTo(points(source, 'XLY/XLP', 'Day').at(-1)!.value, 12);
    expect(usual(source, 'XLP')).toBe(usual(real(pair), 'XLP'));
  });
  it('knows which weeks and minutes came before an ex-day', () => {
    const monday = at('2026-12-14');
    const weeks = [0, 7, 14].map((d) => bar(monday + d * 86_400, 100));
    const minutes = ['2026-12-22T20:59:00Z', '2026-12-23T14:30:00Z'].map((t) => bar(Date.parse(t) / 1000, 100));
    const lists: Partial<Record<Frame, Bar[]>> = { Week: weeks, '1h': minutes };
    const source = paying({ bars: (s, f) => (f === 'Day' ? pair[s as 'XLP'] : lists[f] ?? null) });
    // The week of December 21 closes after both. The one before it closes before both.
    expect(points(source, '1*XLP', 'Week').map((p) => p.value)).toEqual([expect.closeTo(98.505, 10), 100, 100]);
    expect(points(source, '1*XLP', '1h').map((p) => p.value)).toEqual([expect.closeTo(99, 10), 100]);
  });
  it('ends at the price itself while the ex-day is still to come', () => {
    const early = paying({ dividends: () => ({ steps: [[at('2026-12-28'), 0.98]], sure: true }) });
    expect(points(early, 'XLY/XLP', 'Day').at(-1)!.value).toBeCloseTo(1.5, 12);
    expect(points(early, '1*XLP', 'Day').at(-1)!.value).toBe(82);
    // One of the two has its ex-day's price, and the other has none of that day.
    const half = paying({ dividends: (s) => ({ steps: s === 'XLP' ? [[at('2026-12-28'), 0.98]] : [], sure: true }) }, { ...pair, XLP: [...pair.XLP, bar(at('2026-12-28'), 80)] });
    expect(points(half, 'XLY/XLP', 'Day').at(-1)!.value).toBeCloseTo(1.5, 12);
    expect(points(half, '1*XLP', 'Day').slice(-2).map((p) => p.value)).toEqual([expect.closeTo(82 * 0.98, 12), 80]);
  });
  it('works it out again when a dividend is found, and not otherwise', () => {
    const none = { steps: [], sure: true }, one = { steps: [[at(DATES[3]), 0.99]] as Step[], sure: true };
    const [a, b, c] = [none, none, one].map((d) => points(paying({ dividends: () => d }), 'XLY/XLP', 'Day'));
    expect(b).toBe(a);
    expect(c).not.toBe(a);
  });
  it('says what is done with dividends, and which can be missing', () => {
    expect([dividendsIn(paying(), ['XLY/XLP']), dividendsIn(paying({ withDividends: false }), ['XLY']), dividendsIn(real(pair), ['XLY'])]).toEqual(['dividends included', 'dividends left out', null]);
    expect(dividendsIn(paying({ listed: () => [{ symbol: 'US10Y', name: '', type: 'Rate' }] }), ['US10Y'])).toBeNull();
    const old = (more: Partial<Source> = {}) => paying({ dividends: (s) => (s === 'XLY' ? { steps: [], sure: true } : null), ...more });
    expect([unsure(paying(), ['XLY/XLP']), unsure(old(), ['XLY/XLP', 'NVDA']), unsure(old({ withDividends: false }), ['XLP'])]).toEqual([undefined, 'dividends may be missing for XLP', undefined]);
  });
  it('works nothing out again for a new source with the same candles', () => {
    const [a, b] = [points(real(pair), 'XLY/XLP', 'Day'), points(real(pair), 'XLY/XLP', 'Day')];
    expect(b).toBe(a);
    const moved = points(real({ ...pair, XLP: [...pair.XLP.slice(0, -1), bar(at(DATES[4]), 100)] }), 'XLY/XLP', 'Day');
    expect([moved.at(-1)!.value, a.at(-1)!.value]).toEqual([1.23, 1.5]);
  });
  it('says it is coming until it is here, and only then that there is none', () => {
    const none = real({});
    expect(read(none, 'NVDA')).toEqual({ problem: 'Looking up NVDA', coming: true });
    expect(read(real(pair), 'XLY/NVDA')).toEqual({ problem: 'Looking up NVDA', coming: true });
    expect(coming(real(pair), ['XLY', 'NVDA', 'XLY/XLP', '1+'])).toEqual(['NVDA']);
    expect(coming(sample, ['NOPE'])).toEqual([]);
    expect(read(real({}, { listed: () => [{ symbol: 'XIU.TO', name: 'Canada', type: 'Fund' }] }), 'XIU.TO')).toEqual({ problem: 'Getting prices for XIU', coming: true });
    expect(read(real({}, { prices: { ...PRICES, problem: 'TWS is closed.' } }), 'NVDA')).toEqual({ problem: 'Waiting for prices', coming: true });
    expect(read(real({}, {}, () => ({ text: 'Too many requests.', coming: true })), 'NVDA')).toEqual({ problem: 'Too many requests', coming: true });
    expect(read(real({}, {}, () => ({ text: 'IBKR has no NVDZ', coming: false })), 'NVDZ')).toEqual({ problem: 'IBKR has no NVDZ' });
    expect(read(real(pair, { quote: () => null }), 'XLY')).toEqual({ problem: 'No price now for XLY' });
    expect(read(real({ XLY: listOf(XLY).slice(-5) }), 'XLY')).toEqual({ problem: 'Too few days to chart yet' });
  });
  it('looks up one ticker that isn\'t followed, and nothing else', () => {
    const source = real(pair);
    expect(looked(source, ' nvda ')).toEqual({ problem: 'Looking up NVDA', coming: true });
    for (const typed of ['', 'xly', 'XLY/NVDA', 'Consumer staples', '12']) expect(looked(source, typed), typed).toBeNull();
    expect(looked(sample, 'NOPE')).toBeNull();
  });
  it('says whose prices they are, and how late', () => {
    const source = real({ ...pair, US10Y: listOf([4, 4, 4, 4, 4.1]), US2Y: listOf([3, 3, 3, 3, 3.1]) });
    expect(basisOf(source, ['US10Y-US2Y'], 'Daily bars')).toEqual({ source: 'US Treasury', window: 'Daily bars', late: 'once a day' });
    expect(basisOf(source, ['XLY/XLP', 'XLY'])).toEqual({ source: 'IBKR', window: undefined, late: '15 min delayed' });
    expect(basisOf(source, ['US10Y', 'XLY'])).toMatchObject({ source: 'IBKR and US Treasury', late: 'IBKR 15 min delayed' });
    // Before the Treasury's have come, and for a ticker nobody has looked up.
    expect(basisOf(real({}), ['US10Y'])).toMatchObject({ source: 'US Treasury' });
    expect(basisOf(real({}), ['NVDA'])).toMatchObject({ source: 'IBKR' });
    expect(basisOf(real({}), ['1+'])).toMatchObject({ source: 'IBKR' });
    expect(basisOf(sample, ['US10Y', 'AMD'], 'x')).toEqual({ source: 'Sample data', window: 'x' });
  });
  it('says why and since when prices have stopped, but never of a yield', () => {
    const stopped = (more: Partial<Prices>) => real(pair, { today: '2026-12-28', prices: { ...PRICES, problem: 'TWS is closed.', ...more } });
    expect(basisOf(stopped({}), ['XLY']).late).toBe('stopped Dec 24 1:00 pm: TWS is closed');
    expect(basisOf(stopped({ pricedOn: '2026-12-28' }), ['XLY']).late).toBe('stopped 1:00 pm: TWS is closed');
    expect(basisOf(stopped({ pricedOn: null, clock: null }), ['XLY']).late).toBe('no prices yet: TWS is closed');
    expect(basisOf(stopped({}), ['US10Y']).late).toBe('once a day');
    expect(basisOf(real(pair, { prices: { ...PRICES, delayed: false } }), ['XLY']).late).toBe('1:00 pm');
  });
  it('counts a year from the day of the last prices', () => {
    const dates = ['2025-12-30', '2025-12-31', '2026-01-02', '2026-12-30', '2026-12-31'];
    const closes = [90, 100, 101, 118, 120];
    const source = (today: string, pricedOn: string, more = closes, on = dates) => real({ SPY: listOf(more, on) }, { today, prices: { ...PRICES, pricedOn } });
    // January 2, before the first close: the whole of 2026, and it says so.
    const early = source('2027-01-02', '2026-12-31');
    expect([daysIn(early, 'YTD', 'SPY'), spanOf('YTD', early)]).toEqual([3, 'Since the start of 2026']);
    expect(changeOver(early, 'SPY', daysIn(early, 'YTD', 'SPY'))).toBeCloseTo(20, 9);
    const after = source('2027-01-04', '2027-01-04', [...closes.slice(1), 126], [...dates.slice(1), '2027-01-04']);
    expect([daysIn(after, 'YTD', 'SPY'), spanOf('YTD', after)]).toEqual([1, 'Since the start of the year']);
    expect(changeOver(after, 'SPY', 1)).toBeCloseTo(5, 9);
    // A price has come, but not this ticker's: missing, and not a change of nothing.
    const between = source('2027-01-04', '2027-01-04');
    expect(changeOver(between, 'SPY', daysIn(between, 'YTD', 'SPY'))).toBeNull();
  });
  it('starts a year at each ticker\'s own last close before it, however many days each has had since', () => {
    // Toronto was closed on one of these days, and a currency is priced on one when both markets are.
    const on = { SPY: ['12-31', '01-02', '01-05', '01-06', '01-07'], 'XIU.TO': ['12-31', '01-02', '01-05', '01-07'], USDCAD: ['12-31', '01-01', '01-02', '01-05', '01-06', '01-07'] };
    const dates = (s: keyof typeof on) => on[s].map((d) => `${d[0] === '1' ? 2025 : 2026}-${d}`);
    const closes = (s: keyof typeof on, last: number) => [100, ...on[s].slice(2).map(() => 150), last];
    const lists = { SPY: listOf(closes('SPY', 110), dates('SPY')), 'XIU.TO': listOf(closes('XIU.TO', 120), dates('XIU.TO')), USDCAD: listOf(closes('USDCAD', 90), dates('USDCAD')) };
    const source = real({ ...lists, NEW: Array.from({ length: 35 }, (_, k) => bar(at('2026-01-02') + k * 3_600, 5 + k)) }, { prices: { ...PRICES, pricedOn: '2026-01-07' } });
    const year = (text: string) => changeOver(source, text, daysIn(source, 'YTD', text));
    expect([year('SPY'), year('XIU.TO'), year('USDCAD')].map((n) => Math.round(n!))).toEqual([10, 20, -10]);
    expect(year('XIU.TO/SPY')).toBeCloseTo((1.2 / 1.1 - 1) * 100, 9);
    // It has no close from before this year to start from.
    expect(year('NEW')).toBeNull();
    const { lines } = compare.data({ source, name: { symbol: '' }, choice: { period: 'YTD', lines: '0SPY|1XIU.TO|2USDCAD' } });
    expect(lines.map((l) => [new Date(l.points[0].time * 1000).toISOString().slice(0, 10), Math.round(l.points.at(-1)!.value)])).toEqual([['2025-12-31', 10], ['2025-12-31', 20], ['2025-12-31', -10]]);
  });
  it('gives a formula a day\'s move only from one session to the next, on every side of it', () => {
    const upTo = (dates: string[], step: number) => listOf(dates.map((_, k) => 100 + k * step), dates);
    // On December 28 New York trades, Toronto is closed, and the Treasury hasn't published yet.
    const [ny, toronto] = [[...DATES, '2026-12-28', '2026-12-29'], [...DATES, '2026-12-29']];
    const on = (date: string) => { const by = (dates: string[], step: number) => upTo(dates.filter((d) => d <= date), step); return real({ SPY: by(ny, 1), XLY: by(ny, 2), 'XIU.TO': by(toronto, 3), US10Y: by(DATES, 4), US2Y: by(DATES, 5) }, { prices: { ...PRICES, pricedOn: date } }); };
    const isMove = (date: string, text: string) => !move(on(date), text)!.stale;
    expect(['2026-12-24', '2026-12-28', '2026-12-29'].map((d) => isMove(d, 'XIU.TO/SPY'))).toEqual([true, false, false]);
    expect([isMove('2026-12-24', 'SPY*US10Y'), isMove('2026-12-28', 'SPY*US10Y')]).toEqual([true, false]);
    // The value is still there, and so are the longer periods.
    const late = on('2026-12-29');
    expect(move(late, 'XIU.TO/SPY')!.last).toBeCloseTo(late.quote('XIU.TO')!.last / late.quote('SPY')!.last, 12);
    expect([usual(late, 'XIU.TO/SPY'), changeOver(late, 'XIU.TO/SPY', 1)]).toEqual([null, null]);
    expect(changeOver(late, 'XIU.TO/SPY', 3)).not.toBeNull();
    // One market alone, and yields alone, which keep the Treasury's calendar.
    for (const text of ['SPY', 'XIU.TO', 'XLY/SPY', 'US10Y-US2Y']) expect(isMove('2026-12-29', text), text).toBe(true);
  });
  it('reads out only the close of a candle made from a price alone', () => {
    const say = (n: number) => n.toFixed(2);
    const whole = { time: 0, open: 1, high: 3, low: 0.5, close: 2, volume: 0 };
    expect(told(whole, say)).toBe('O 1.00   H 3.00   L 0.50   C 2.00');
    expect(told({ ...whole, closeOnly: true }, say)).toBe('C 2.00');
    expect(told({ time: 0, value: 2 }, say)).toBe('2.00');
  });
  it('has no change for today while no price has come today', () => {
    const quote = () => ({ last: 123, before: 123, stale: true });
    expect(changeOver(real(pair, { quote }), 'XLY', 1)).toBeNull();
    expect(changeOver(real(pair, { quote }), 'XLY', 3)).not.toBeNull();
  });
});
