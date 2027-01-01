import { shortDate } from '../data/format';
import { basis, widget } from './widget';

export default widget({
  title: 'Dates ahead',
  category: 'Research & news',
  about: 'Earnings, dividends, expiries, rolls',
  size: { w: 6, h: 6 },
  least: { w: 4, h: 3 },
  data({ source }) {
    const all = source.positions();
    return {
      kind: 'table',
      basis: basis(source, 'The next three months'),
      columns: [{ key: 'date', title: 'Date', wide: 7, keep: 1, left: true }, { key: 'name', title: 'Position', wide: 12, keep: 1, left: true }, { key: 'what', title: 'What', wide: 22, keep: 2, left: true, grow: true }, { key: 'days', title: 'Days', wide: 5, keep: 3 }],
      rows: source.dates().map((d, k) => {
        const p = all.find((x) => x.id === d.idea)!;
        return { id: `${d.date} ${k}`, name: { symbol: p.symbol, idea: p.id }, cells: [{ as: 'text', text: shortDate(d.date) }, { as: 'text', text: p.name }, { as: 'text', text: d.what, soft: true }, { as: 'number', n: Math.round((Date.parse(d.date) - Date.parse(source.today)) / 86_400_000), style: 'count' }] };
      }),
      empty: 'Nothing due',
    };
  },
});
