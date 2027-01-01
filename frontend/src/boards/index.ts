import { write } from '../data/format';
import { indicator } from '../data/indicators';
import { changeOver, dividendsIn, label, move, paidIn, points, unsure } from '../data/read';
import type { Name } from '../data/shapes';
import type { Position, Source } from '../data/source';
import { byExposure, less } from '../widgets/widget';
import { NUMBERS, type Board, type Group, type Place, type Tab } from './board';

type Spot = [x: number, y: number, w: number, h: number];
type Extra = Partial<Pick<Place, 'group' | 'name' | 'choice'>>;

const board = (id: string, tab: Tab, name: string, group: Group, list: [widget: string, spot: Spot, extra?: Extra][]): Board => ({
  id, tab, name, places: list.map(([widget, [x, y, w, h], extra], k) => ({ id: `${id}-${k}`, widget, x, y, w, h, group, choice: {}, ...extra })),
});
const chosen = (choice: Record<string, string>): Extra => ({ choice });
const frame = (name: string): Extra => chosen({ frame: name });
const fixed = (symbol: string, choice: Record<string, string> = {}): Extra => ({ group: null, name: { symbol }, choice });
const number = (id: string): Extra => chosen({ of: indicator(id)!.name });
/** Your positions sit in the bottom right corner. */
const HOME: Spot = [12, 18, 12, 6];

/** The eight boards you start with. Each fills a 24 by 24 grid, and answers one question about the portfolio or watches one part of the market. The app itself never changes one. */
const eight = (): Board[] => [
  // What moved my money today, and why? What, why and the news on top, then the one you pick against its benchmark, beside the market's own day.
  board('today', 'Portfolio', 'Today', 'A', [
    ['today-by-position', [0, 0, 9, 6]], ['held-why', [9, 0, 6, 6]], ['headlines', [15, 0, 9, 6]],
    ['chart', [0, 6, 12, 9], frame('5m')], ['against', [0, 15, 12, 9], frame('5m')],
    ['chart', [12, 6, 12, 6], fixed('SPY', { frame: '5m' })], ['chart', [12, 12, 12, 6], fixed('QQQ', { frame: '5m' })], ['portfolio', HOME],
  ]),
  // How much could I lose? The account against a fall and who loses what in it, then what bears on the answer.
  board('risk', 'Portfolio', 'Risk', 'A', [
    ['fall', [0, 0, 12, 9]], ['exposure', [12, 0, 6, 6]], ['account', [18, 0, 6, 6]],
    ['split', [0, 9, 12, 6]], ['chart', [12, 6, 12, 12], frame('Week')], ['options', [0, 15, 12, 3.5]], ['limits', [0, 18.5, 12, 5.5]], ['portfolio', HOME],
  ]),
  // Are my reasons still true? Every limit and every test on the left. The one you pick on the right, its words above its chart.
  board('reasons', 'Portfolio', 'Reasons', 'A', [
    ['limits', [0, 0, 12, 5.5]], ['thesis', [12, 0, 6, 5.5]], ['dates', [18, 0, 6, 5.5]],
    ['gauge', [0, 5.5, 6, 9.25], fixed('QQQ/SPY', { as: 'Nasdaq-100' })], ['gauge', [6, 5.5, 6, 9.25], fixed('AMD/SMH', { as: 'AMD' })],
    ['gauge', [0, 14.75, 6, 9.25], fixed('US10R', { as: 'Gold' })], ['gauge', [6, 14.75, 6, 9.25], fixed('PTON/XLY', { as: 'Peloton' })],
    ['chart', [12, 5.5, 12, 12.5]], ['portfolio', HOME],
  ]),
  // What do I own, and what is it worth? Every holding is listed once, under its idea.
  board('account', 'Portfolio', 'Account', 'A', [
    ['ideas', [0, 0, 16, 8.7]], ['account', [16, 0, 8, 5.4]], ['options', [16, 5.4, 8, 3.3]],
    ['dates', [0, 8.7, 12, 5.4]], ['exposure', [12, 8.7, 12, 5.4]], ['account-value', [0, 14.1, 24, 9.9]],
  ]),
  // What is the economy doing? Every number in one table, then growth, jobs, spending and housing on the left, prices and rates on the right.
  board('data', 'Markets', 'Macro data', NUMBERS, [
    ['numbers', [0, 0, 12, 8]], ['picked', [12, 0, 12, 8]],
    ['economy', [0, 8, 6, 8], number('gdp')], ['economy', [6, 8, 6, 8], number('unemployment')], ['economy', [0, 16, 6, 8], number('retail')], ['economy', [6, 16, 6, 8], number('starts')],
    ['economy', [12, 8, 6, 10], number('inflation')], ['economy', [18, 8, 6, 10], number('policy')], ['portfolio', HOME, { group: 'A' }],
  ]),
  // What are markets pricing in? One column each for growth, rates, credit and commodities: today's moves on top, its ratio underneath. It has a pick of its own, or a sector picked next door would turn up on it.
  board('macro', 'Markets', 'Macro markets', 'D', [
    ['watchlist', [0, 0, 6, 5.25], chosen({ list: 'Indices' })], ['watchlist', [6, 0, 6, 5.25], chosen({ list: 'Rates and currencies' })], ['watchlist', [12, 0, 6, 5.25], chosen({ list: 'Bonds' })], ['watchlist', [18, 0, 6, 5.25], chosen({ list: 'Commodities' })],
    ['gauge', [0, 5.25, 6, 8.25], fixed('XLY/XLP', { as: 'Growth' })], ['gauge', [6, 5.25, 6, 8.25], fixed('US10Y-US2Y', { as: 'Rates' })], ['gauge', [12, 5.25, 6, 8.25], fixed('HYG/IEI', { as: 'Credit' })], ['gauge', [18, 5.25, 6, 8.25], fixed('CPER/GLD', { as: 'Commodities' })],
    ['chart', [0, 13.5, 12, 10.5]], ['compare', [12, 13.5, 12, 4.5], chosen({ lines: '0SPY|1TLT|2HYG|3GLD|4CPER' })], ['portfolio', HOME],
  ]),
  // Which sectors are leading, and which are fading? Three months beside one month, then all ten from one start.
  board('sectors', 'Markets', 'Sectors', 'B', [
    ['sectors', [0, 0, 8, 6.5], chosen({ period: '3M' })], ['sectors', [8, 0, 8, 6.5], chosen({ period: '1M' })], ['returns', [16, 0, 8, 6.5], chosen({ list: 'Sectors' })],
    ['compare', [0, 6.5, 12, 8.5], chosen({ lines: '0XLK|1XLC|2XLY|3XLF|4XLI' })], ['compare', [0, 15, 12, 9], chosen({ lines: '0XLE|1XLB|2XLV|3XLP|4XLU' })],
    ['chart', [12, 6.5, 12, 5.5]], ['against', [12, 12, 12, 6]], ['portfolio', HOME],
  ]),
  // Is this worth a closer look?
  board('one', 'Markets', 'One name', 'A', [
    ['chart', [0, 0, 12, 9], frame('Week')], ['chart', [12, 0, 12, 9]], ['chart', [0, 9, 12, 9], frame('1h')], ['chart', [12, 9, 12, 9], frame('5m')],
    ['watchlist', [0, 18, 6, 6]], ['against', [6, 18, 6, 6]], ['portfolio', HOME],
  ]),
];

/** On live numbers Reasons has no ratio charts. They were about the made-up positions, and their place waits for your own reasons. */
export const readyMade = (live = false): Board[] => eight().map((b) => (live && b.id === 'reasons' ? { ...b, places: b.places.filter((p) => p.widget !== 'gauge') } : b));

/** What each group looks at before you pick anything, in the made-up account. */
export const FIRST_PICK: Record<Group, Name> = { A: { symbol: 'AMD', idea: 'amd' }, B: { symbol: 'XLK' }, C: { symbol: 'pay' }, D: { symbol: 'TLT' } };
/** The same in yours: your largest position, or nothing while you hold none. */
export function firstPick(source: Source): Record<Group, Name> {
  const [largest] = byExposure(source);
  return { ...FIRST_PICK, A: largest ? { symbol: largest.symbol, idea: largest.id } : { symbol: '' } };
}

/** The positions waiting for you, the most pressing first, and the board that shows why. */
export const DECIDE_ON = 'reasons';
const PRESSING = { bad: 0, warn: 1, todo: 2, ok: 3, none: 4 } as const;
export const toDecide = (source: Source): { name: Name; label: string; state: Position['state'] }[] => source.positions().filter((p) => PRESSING[p.state.level] < PRESSING.ok).sort((a, b) => PRESSING[a.state.level] - PRESSING[b.state.level]).map((p) => ({ name: { symbol: p.symbol, idea: p.id }, label: p.name, state: p.state }));

/** A name and its figure. One of your own amounts is marked, so it can be hidden. */
export interface Said { name: string; figure: string; mine?: true }
const mine = (name: string, n: number, style: 'change' | 'money' = 'change'): Said => ({ name, figure: write(n, style), mine: true });
const percent = (n: number, places = 1): string => write(n, 'percent', places);
/** Without the prices for it, or while a dividend can be missing, there is no line at all. A missing change isn't a change of nothing. */
const over = (s: Source, text: string, days: number): number => { const change = changeOver(s, text, days); if (change === null || unsure(s, [text])) throw new Error(`No prices for ${text}`); return change; };
const level = (n: number, places = 1): string => `${n.toFixed(places)}%`;

/** The one line of text a board carries: names and figures, the most pressing first, so a narrow window loses the least. */
const LINES: Record<string, (source: Source, name: Name) => Said[]> = {
  // The day's result is in the top row, so the board says what is behind it.
  today: (s) => { const [top] = s.positions().filter((p) => p.day !== null).sort((a, b) => Math.abs(b.day!) - Math.abs(a.day!)); const { day } = s.account(); return [mine(top.name, top.day!), ...(day === null ? [] : [mine('Rest', day - top.day!)])]; },
  risk: (s) => {
    const [a, all] = [s.account(), s.shocks()];
    // A fall that wasn't worked out for every position isn't the account's.
    const ten = all?.steps.find((x) => x.move === -10 && s.positions().every((p) => x.changes[p.id] !== undefined));
    return [...(ten ? [{ name: `If ${all!.market} falls 10%`, figure: percent((Object.values(ten.changes).reduce((t, v) => t + v, 0) / a.value) * 100) }] : []), ...(all?.gone ? [{ name: 'Cushion gone at', figure: percent(all.gone.move) }] : []), { name: ['Exposure', less(a.uncounted)].filter(Boolean).join(' '), figure: a.exposure === null ? '–' : write(a.exposure, 'times') }];
  },
  reasons: (s) => {
    const all = s.positions().filter((p) => p.thesis?.limit && p.thesis.room !== null).sort((a, b) => a.thesis!.room! - b.thesis!.room!);
    const next = all.find((p) => p.state.level !== 'bad');
    return [...all.filter((p) => p.state.level === 'bad').map((p) => ({ name: `${p.name} past limit`, figure: level(Math.abs(p.thesis!.room!)) })), ...(next ? [{ name: `${next.name} to limit`, figure: level(next.thesis!.room!) }] : [])];
  },
  account: (s) => [mine('Net liquidation value', s.account().value, 'money'), mine(paidIn(s), s.history().at(-1)!.paid, 'money')],
  data: (s) => ['unemployment', 'inflation'].flatMap((id) => { const x = s.reading(id); return x ? [{ name: `${id === 'inflation' ? 'Inflation' : 'Unemployment'} US`, figure: level(x.us.latest) }, { name: 'Canada', figure: level(x.canada.latest) }] : []; }),
  macro: (s) => ['XLY/XLP', 'HYG/IEI', 'CPER/GLD'].map((t, k) => ({ name: k ? t : `3 months${dividendsIn(s, [t]) === 'dividends included' ? ' with dividends' : ''} ${t}`, figure: percent(over(s, t, 63)) })),
  sectors: (s) => {
    const [quarter, last] = [63, 21].map((n) => over(s, 'SPY', n));
    const ahead = s.lists().Sectors.filter((x) => over(s, x, 63) > quarter);
    const slipping = ahead.filter((x) => over(s, x, 21) <= last);
    return [{ name: 'Ahead of SPY, 3M and 1M', figure: ahead.filter((x) => over(s, x, 21) > last).join(' ') || 'None' }, ...(slipping.length ? [{ name: 'Slipping', figure: slipping.join(' ') }] : [])];
  },
  one: (s, name) => { const m = move(s, name.symbol); if (!m) return []; const year = points(s, name.symbol, 'Day').slice(-252).map((p) => p.value); return [{ name: `${label(name.symbol)} today`, figure: m.stale ? 'No price' : write(m.change, m.style, 2) }, { name: dividendsIn(s, [name.symbol]) === 'dividends included' ? '3 months with dividends' : '3 months', figure: percent(over(s, name.symbol, 63)) }, { name: 'From 1Y high', figure: percent((m.last / Math.max(...year) - 1) * 100) }]; },
};
/** A line can need a figure that a source doesn't have. Then the board simply has no line. */
export const SAYS: typeof LINES = Object.fromEntries(Object.entries(LINES).map(([id, line]) => [id, (source, name) => { try { return line(source, name); } catch { return []; } }]));
