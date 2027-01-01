import { basisOf, changeOver, daysIn, dividendsIn, label, lastYear, PERIODS } from '../data/read';
import { awaited, grown, widget } from './widget';

/** The change that gets the strongest colour in each column, so one long period can't drown the short ones. */
const MOST: Record<string, number> = { '1D': 2, '1W': 4, '1M': 8, '3M': 15, YTD: 30, '1Y': 40 };

export default widget({
  title: 'Returns',
  category: 'Market monitoring',
  about: 'One day to one year, by ticker',
  choices: [{ key: 'list', label: 'List', options: ['Indices', 'Sectors', 'My watchlist', 'Commodities', 'Bonds'], first: 'Indices' }],
  size: { w: 8, h: 6 },
  least: { w: 5, h: 3 },
  data({ source, choice }) {
    const list = source.lists()[choice.list] ?? [];
    return {
      kind: 'table',
      basis: grown(source, list, basisOf(source, list, `Change over each period, in percent${dividendsIn(source, list) === 'dividends included' ? '. 1D is the price alone' : ''}`), awaited(source, list)),
      columns: [{ key: 'ticker', title: 'Ticker', wide: 9, keep: 1, left: true }, ...PERIODS.map((p, k) => ({ key: p, title: (p === 'YTD' && lastYear(source)) || p, wide: 7, keep: [2, 4, 1, 3, 2, 5][k] }))],
      rows: list.map((text) => ({ id: text, name: { symbol: text }, cells: [{ as: 'text', text: label(text) }, ...PERIODS.map((p) => ({ as: 'heat' as const, n: changeOver(source, text, daysIn(source, p, text), p === '1D'), most: MOST[p], style: 'percent' as const }))] })),
    };
  },
});
