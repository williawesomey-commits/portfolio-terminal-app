import { basis, widget } from './widget';

export default widget({
  title: 'Options',
  category: 'Portfolio & risk',
  about: 'Days, delta, theta, value',
  size: { w: 8, h: 4 },
  least: { w: 5, h: 3 },
  data({ source }) {
    const all = source.positions().flatMap((p) => p.legs.flatMap((l, k) => (l.option ? [{ p, l, k, o: l.option }] : []))).sort((a, b) => a.o.days - b.o.days);
    return {
      kind: 'table',
      basis: basis(source, 'Delta and decay from each option\'s price model, for one day'),
      columns: [{ key: 'name', title: 'Contract', wide: 19, keep: 1, left: true }, { key: 'days', title: 'Days left', wide: 8, keep: 1 }, { key: 'delta', title: 'Delta', wide: 6, keep: 2 }, { key: 'decay', title: 'Theta, C$', wide: 9, keep: 2 }, { key: 'value', title: 'Value, C$', wide: 9, keep: 3 }, { key: 'gain', title: 'Gain, C$', wide: 8, keep: 4 }],
      rows: all.map(({ p, l, k, o }) => ({
        // By its place in the position, because two accounts can hold the same contract.
        id: `${p.id} ${k}`, name: { symbol: p.symbol, idea: p.id },
        cells: [{ as: 'text', text: l.name }, { as: 'number', n: o.days, style: 'count' }, { as: 'number', n: o.delta, style: 'price' }, { as: 'number', n: o.decay, style: 'change', toned: true }, { as: 'number', n: l.value, style: 'money' }, { as: 'number', n: l.gain, style: 'change', toned: true }],
      })),
      empty: 'No options held',
    };
  },
});
