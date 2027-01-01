import { basisOf, label, points, usual } from '../data/read';
import { nameOf, quoteCells } from '../data/quote-cells';
import { pricedOf, short, text, USUAL, widget } from './widget';

/** Names the way a desk writes them, so none is cut in a quarter of the window. */
const SHORT: Record<string, string> = { IEI: 'Treasuries 3-7y', IEF: 'Treasuries 7-10y', TLT: 'Treasuries 20y+', LQD: 'Investment grade', HYG: 'High yield', US2Y: 'US 2y yield', US10Y: 'US 10y yield', US10R: 'US 10y real yield', 'US10Y-US2Y': '2s10s', USDCAD: 'US dollar in C$', UUP: 'US dollar index', 'HYG/IEI': 'HY / Treasuries', 'CPER/GLD': 'Copper / gold', 'XLK/SPY': 'Tech / S&P 500', 'IWM/SPY': 'Small / large', VIXY: 'VIX futures', RSP: 'S&P equal weight', USO: 'Crude oil fund' };

export default widget({
  title: 'Watchlist',
  category: 'Market monitoring',
  about: 'Last, day, usual, 30 days',
  choices: [{ key: 'list', label: 'List', options: ['My watchlist', 'Indices', 'Rates and currencies', 'Commodities', 'Bonds', 'Sectors'], first: 'My watchlist' }],
  size: { w: 6, h: 6 },
  least: { w: 4, h: 3 },
  heading: ({ choice }) => choice.list,
  titled: 'list',
  data({ source, choice }) {
    const list = source.lists()[choice.list] ?? [];
    return {
      kind: 'table',
      basis: short(basisOf(source, list, 'Change since the last close. The line is the last 30 trading days'), pricedOf(source, list)),
      columns: [{ key: 'ticker', title: 'Ticker', wide: 9, keep: 1, left: true }, { key: 'name', title: 'Name', wide: 14, keep: 5, left: true, grow: true }, { key: 'last', title: 'Last', wide: 7, keep: 2 }, { key: 'day', title: 'Day', wide: 7, keep: 1 }, { key: 'usual', title: 'Usual', wide: 9, keep: 3, about: USUAL }, { key: 'trend', title: '30 days', wide: 8, keep: 4 }],
      rows: list.map((t) => ({ id: t, name: { symbol: t }, cells: [text(label(t)), text(SHORT[t] ?? nameOf(source, t), true), ...quoteCells(source, t), { as: 'usual', n: usual(source, t), priced: true }, { as: 'spark', values: points(source, t, 'Day').slice(-30).map((p) => p.value) }] })),
      empty: 'This list is empty',
    };
  },
});
