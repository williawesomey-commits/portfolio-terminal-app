import { basisOf, label, move } from '../data/read';
import { nameOf } from '../data/quote-cells';
import { awaited, short, widget } from './widget';

export default widget({
  title: 'Movers',
  category: 'Market monitoring',
  about: 'Largest changes today',
  size: { w: 6, h: 6 },
  least: { w: 4, h: 3 },
  data({ source }) {
    const followed = source.listed().filter((l) => l.type === 'Stock' || l.type === 'Fund');
    const late = awaited(source, followed.map((l) => l.symbol));
    const all = followed.flatMap((l) => { const m = move(source, l.symbol); return !m || m.stale ? [] : [{ symbol: l.symbol, change: m.change }]; }).sort((a, b) => Math.abs(b.change) - Math.abs(a.change)).slice(0, 20);
    const most = Math.abs(all[0]?.change ?? 0);
    return {
      kind: 'table',
      basis: short(basisOf(source, followed.map((l) => l.symbol), 'Since the last close, among the tickers followed here'), late),
      columns: [{ key: 'ticker', title: 'Ticker', wide: 7, keep: 1, left: true }, { key: 'name', title: 'Name', wide: 16, keep: 4, left: true }, { key: 'bar', title: '', wide: 12, keep: 2, grow: true }, { key: 'change', title: 'Day', wide: 8, keep: 1 }],
      rows: all.map((s) => ({ id: s.symbol, name: { symbol: s.symbol }, cells: [{ as: 'text', text: label(s.symbol) }, { as: 'text', text: nameOf(source, s.symbol), soft: true }, { as: 'bar', n: s.change, most, toned: true }, { as: 'number', n: s.change, style: 'percent', toned: true }] })),
      empty: late && !source.prices?.problem ? 'Getting prices' : 'No prices yet today',
    };
  },
});
