import { usual } from '../data/read';
import { gain, mixed, text, USUAL, widget, written } from './widget';

export default widget({
  title: 'Today by position',
  category: 'Portfolio & risk',
  about: 'Daily P&L, largest first',
  size: { w: 6, h: 6 },
  least: { w: 4, h: 3 },
  data({ source }) {
    const all = [...source.positions()].sort((x, y) => Math.abs(y.day ?? 0) - Math.abs(x.day ?? 0));
    const most = Math.max(...all.map((p) => Math.abs(p.day ?? 0)));
    return {
      kind: 'table',
      basis: mixed(source, 'Usual', 'Since the last close, in Canadian dollars'),
      columns: [{ key: 'name', title: 'Position', wide: 12, keep: 1, left: true }, { key: 'bar', title: '', wide: 14, keep: 2, grow: true }, { key: 'day', title: 'C$', wide: 7, keep: 1 }, { key: 'usual', title: 'Usual', wide: 11, keep: 2, about: USUAL }],
      rows: all.map((p) => ({ id: p.id, name: { symbol: p.symbol, idea: p.id }, mark: written(source, p), cells: [text(p.name), { as: 'bar', n: p.day ?? 0, most, toned: true }, gain(p.day), { as: 'usual', n: usual(source, p.symbol), priced: true }] })),
    };
  },
});
