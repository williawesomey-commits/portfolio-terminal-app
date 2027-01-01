import { basisOf, changeOver, daysIn, label, spanOf } from '../data/read';
import { nameOf } from '../data/quote-cells';
import { awaited, grown, percent, short, widget } from './widget';

export default widget({
  title: 'Sectors',
  category: 'Market monitoring',
  about: 'US sector funds, ranked',
  choices: [{ key: 'period', label: 'Period', options: ['1D', '1M', '3M', '1Y'], first: '1D' }],
  size: { w: 6, h: 6 },
  least: { w: 4, h: 3 },
  heading: ({ choice }) => `Sectors ${choice.period}`,
  data({ source, choice }) {
    const list = source.lists().Sectors ?? [];
    const all = list.map((symbol) => ({ symbol, change: changeOver(source, symbol, daysIn(source, choice.period, symbol), choice.period === '1D') })).sort((a, b) => (b.change ?? -Infinity) - (a.change ?? -Infinity) || 0);
    const most = Math.max(0, ...all.map((s) => Math.abs(s.change ?? 0)));
    return {
      kind: 'table',
      basis: choice.period === '1D' ? short(basisOf(source, list, `${spanOf('1D')}, price change of each sector's fund`), awaited(source, list)) : grown(source, list, basisOf(source, list, `${spanOf(choice.period)}, change of each sector's fund`), awaited(source, list)),
      columns: [{ key: 'name', title: 'Sector', wide: 15, keep: 1, left: true }, { key: 'bar', title: '', wide: 12, keep: 2, grow: true }, { key: 'change', title: 'Change', wide: 8, keep: 1 }],
      rows: all.map((s) => ({ id: s.symbol, name: { symbol: s.symbol }, cells: [{ as: 'text', text: nameOf(source, s.symbol) || label(s.symbol) }, { as: 'bar', n: s.change ?? 0, most, toned: true }, percent(s.change, true)] })),
      empty: 'No sectors to show',
    };
  },
});
