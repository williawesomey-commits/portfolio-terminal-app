import { label } from '../data/read';
import { basis, widget } from './widget';

export default widget({
  title: 'Headlines',
  category: 'Research & news',
  about: 'News by ticker',
  size: { w: 8, h: 6 },
  least: { w: 5, h: 3 },
  data({ source }) {
    const all = source.headlines();
    return {
      kind: 'table',
      basis: basis(source, all.length ? 'Placeholders until a news source is chosen' : 'No news source is chosen yet'),
      columns: [{ key: 'time', title: 'Time', wide: 6, keep: 2, left: true }, { key: 'ticker', title: 'Ticker', wide: 7, keep: 1, left: true }, { key: 'title', title: 'Headline', wide: 26, keep: 1, left: true, grow: true }],
      rows: all.map((h, k) => ({ id: String(k), name: h.symbol ? { symbol: h.symbol } : undefined, cells: [{ as: 'text', text: h.time, soft: true }, { as: 'text', text: h.symbol ? label(h.symbol) : '' }, { as: 'text', text: h.title }] })),
      empty: 'No headlines',
    };
  },
});
