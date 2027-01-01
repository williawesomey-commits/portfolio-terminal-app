import { basis, part, text, times, widget } from './widget';

export default widget({
  title: 'Exposure',
  category: 'Portfolio & risk',
  about: 'Size after leverage and delta',
  size: { w: 6, h: 6 },
  least: { w: 4, h: 3 },
  data({ source }) {
    const { value, exposures, uncounted } = source.account();
    const all = [...exposures].sort((x, y) => y.exposure - x.exposure).map((e) => ({ ...e, size: part(e.exposure, value) }));
    const most = Math.max(0, ...all.map((e) => Math.abs(e.size ?? 0)));
    return {
      kind: 'table',
      basis: basis(source, 'After fund leverage and option delta, as a multiple of the account'),
      columns: [{ key: 'name', title: 'Position', wide: 12, keep: 1, left: true }, { key: 'bar', title: '', wide: 14, keep: 2, grow: true }, { key: 'size', title: 'Of account', wide: 9, keep: 1 }],
      rows: [
        ...all.map((e) => ({ id: e.idea, name: { symbol: e.symbol, idea: e.idea }, cells: [text(e.name), { as: 'bar' as const, n: e.size ?? 0, most }, times(e.size)] })),
        // The holdings left out of it each have a dash.
        ...uncounted.map((name, k) => ({ id: `without ${k}`, cells: [text(name), text(''), times(null)] })),
      ],
    };
  },
});
