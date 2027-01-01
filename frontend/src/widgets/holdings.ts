import { dayPercent } from '../data/read';
import type { Row } from '../data/shapes';
import { basis, blank, caveats, COST, gain, LAST, money, part, percent, price, text, times, widget } from './widget';

export default widget({
  title: 'Holdings',
  category: 'Portfolio & risk',
  about: 'Quantity, cost, value, gain',
  size: { w: 16, h: 8 },
  least: { w: 7, h: 4 },
  data({ source }) {
    const a = source.account();
    const own = (id: string, name: string, n: number): Row => ({ id, cells: [text(name), blank, blank, blank, blank, money(n), times(part(n, a.value)), blank, blank, blank] });
    return {
      kind: 'table',
      basis: basis(source, 'Prices since the last close. Cost is the average paid'),
      columns: [
        { key: 'name', title: 'Holding', wide: 19, keep: 1, left: true }, { key: 'detail', title: 'Size', wide: 18, keep: 4, left: true, amount: true }, { key: 'last', title: 'Last', wide: 7, keep: 2, about: LAST }, { key: 'percent', title: 'Day', wide: 8, keep: 2 },
        { key: 'cost', title: 'Cost', wide: 7, keep: 5, about: COST }, { key: 'value', title: 'Value, C$', wide: 9, keep: 1 }, { key: 'share', title: 'Of account', wide: 9, keep: 5 }, { key: 'day', title: 'Day, C$', wide: 8, keep: 1 }, { key: 'gain', title: 'Gain, C$', wide: 8, keep: 3 }, { key: 'exposure', title: 'Exposure', wide: 8, keep: 4 },
      ],
      rows: [
        ...source.positions().flatMap((p) => p.legs.map((l, k): Row => ({
          id: `${p.id} ${k}`, name: { symbol: p.symbol, idea: p.id },
          cells: [
            text(l.name), text(l.detail, true), price(l.price), percent(l.dayPercent), { as: 'number', n: l.cost, style: 'price' }, money(l.value), times(part(l.value, a.value)),
            gain(l.day), gain(l.gain), times(part(l.exposure, a.value)),
          ],
        }))),
        own('cash', 'Cash', a.cash), ...(a.accrued ? [own('accrued', 'Accrued', a.accrued)] : []),
        { id: 'total', total: true, mark: caveats(a), cells: [text('Account'), blank, blank, percent(dayPercent(a)), blank, money(a.value), times(1), gain(a.day), gain(a.gain), times(a.exposure)] },
      ],
    };
  },
});
