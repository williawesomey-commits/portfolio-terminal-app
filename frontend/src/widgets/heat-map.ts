import { basisOf, label, move } from '../data/read';
import { write } from '../data/format';
import { awaited, less, short, widget } from './widget';

export default widget({
  title: 'Heat map',
  category: 'Market monitoring',
  about: 'Today\'s changes as tiles',
  choices: [{ key: 'of', label: 'Of', options: ['Positions', 'Sectors', 'Markets'], first: 'Positions' }],
  size: { w: 6, h: 6 },
  least: { w: 4, h: 3 },
  data({ source, choice }) {
    const mine = choice.of === 'Positions';
    const lists = source.lists();
    const without = less(source.account().uncounted);
    // A tile needs a size, so a position without an exposure has none.
    const untiled = mine ? source.positions().filter((p) => p.side !== 'Hedge' && p.exposure === null) : [];
    const of = mine
      ? source.positions().filter((p) => p.side !== 'Hedge').map((p) => ({ id: p.id, label: p.name, name: { symbol: p.symbol, idea: p.id }, size: Math.abs(p.exposure ?? 0), symbol: p.symbol }))
      : [...new Set(choice.of === 'Sectors' ? lists.Sectors ?? [] : ['Indices', 'Commodities', 'Bonds'].flatMap((l) => lists[l] ?? []).filter((s) => !s.includes('/')))].map((symbol) => ({ id: symbol, label: label(symbol), name: { symbol }, size: 1, symbol }));
    return {
      kind: 'tiles',
      basis: short(basisOf(source, of.map((t) => t.symbol), `Colour is the change since the last close, strongest at 2%. ${mine ? `Size is exposure${without ? `, ${without}` : ''}` : 'Every tile is the same size'}`), awaited(source, [...new Set(of.map((t) => t.symbol))]), less(untiled.map((p) => p.name))),
      most: 2,
      tiles: of.map(({ symbol, ...tile }) => { const m = move(source, symbol); return { ...tile, value: !m || m.stale ? null : m.change, text: !m ? '–' : m.stale ? 'No price' : write(m.change, 'percent') }; }),
    };
  },
});
