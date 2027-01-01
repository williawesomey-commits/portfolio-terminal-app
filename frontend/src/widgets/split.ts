import { basis, less, unshocked, widget } from './widget';

/** The same loss as If markets fall, at the move being pointed at there. */
export default widget({
  title: 'By idea',
  category: 'Portfolio & risk',
  about: 'The same loss, position by position',
  size: { w: 12, h: 6 },
  least: { w: 4, h: 4 },
  data({ source }) {
    const s = source.shocks();
    const without = unshocked(source);
    return {
      kind: 'losses', basis: { ...basis(source, s?.rule ?? 'Nothing works this out yet'), lacks: less(without.map((p) => p.name)) }, worth: source.account().value, moves: s?.steps.map((x) => x.move) ?? [],
      ideas: source.positions().filter((p) => !without.includes(p)).map((p) => ({ id: p.id, label: p.name, name: { symbol: p.symbol, idea: p.id }, changes: s?.steps.map((x) => x.changes[p.id]) ?? [] })),
    };
  },
});
