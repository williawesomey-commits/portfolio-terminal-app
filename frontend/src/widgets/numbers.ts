import { INDICATORS } from '../data/indicators';
import { monthsTo } from '../data/read';
import type { Cell, Column } from '../data/shapes';
import type { Reading } from '../data/source';
import { basis, blank, text, widget } from './widget';

export default widget({
  title: 'Latest numbers',
  category: 'Market monitoring',
  about: 'Thirteen indicators, US and Canada',
  economy: true,
  size: { w: 12, h: 8 },
  least: { w: 5, h: 4 },
  data({ source }) {
    const [from] = monthsTo(source.today, 60);
    const half = (r: Reading | undefined, places: number): Cell[] => (r ? [
      { as: 'number', n: r.latest, style: 'price', places }, r.before === null ? text('–', true) : { as: 'number', n: r.before, style: 'price', places }, text(r.covers, true), text(r.out, true),
      { as: 'spark', values: r.points.filter((p) => p.time >= from).map((p) => p.value) },
    ] : [text('–', true), blank, blank, blank, blank]);
    const columns = (key: string, title: string): Column[] => [{ key, title, wide: 6, keep: 1 }, { key: `${key}-before`, title: 'Prior', wide: 6, keep: 3 }, { key: `${key}-covers`, title: 'Period', wide: 6, keep: 2 }, { key: `${key}-out`, title: 'Released', wide: 8, keep: 4 }, { key: `${key}-trend`, title: '5 years', wide: 10, keep: 5 }];
    return {
      kind: 'table',
      basis: basis(source, 'Period is the month or quarter a number describes'),
      columns: [{ key: 'topic', title: '', wide: 8, keep: 6, left: true }, { key: 'name', title: 'Indicator', wide: 29, keep: 1, left: true, grow: true }, ...columns('us', 'US'), ...columns('canada', 'Canada')],
      rows: INDICATORS.map((i) => { const r = source.reading(i.id); return { id: i.id, name: { symbol: i.id }, cells: [text(i.topic, true), text(i.name), ...half(r?.us, i.places), ...half(r?.canada, i.places)] }; }),
    };
  },
});
