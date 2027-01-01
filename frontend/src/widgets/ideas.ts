import type { Cell, Row } from '../data/shapes';
import { dayPercent } from '../data/read';
import type { Leg } from '../data/source';
import { basis, blank, byExposure, COST, EXPOSURE, gain, lacking, LAST, money, part, partly, percent, price, text, THESIS, times, widget } from './widget';

const share = (n: number | null): Cell => (n === null ? percent(n) : text(`${n < 0 ? '−' : ''}${Math.abs(n * 100).toFixed(0)}%`));
const holding = (l: Leg): Cell[] => [text(l.detail, true), price(l.price), percent(l.dayPercent), { as: 'number', n: l.cost, style: 'price' }];

/** Every idea with its holdings beneath, so nothing is listed twice. */
export default widget({
  title: 'Ideas and holdings',
  category: 'Portfolio & risk',
  about: 'Each idea with its shares, funds and options',
  leads: true,
  size: { w: 16, h: 12 },
  least: { w: 6, h: 4 },
  data({ source }) {
    const a = source.account();
    const rows = byExposure(source).flatMap((p): Row[] => {
      const name = { symbol: p.symbol, idea: p.id };
      const whole = (first: Cell[]): Cell[] => [text(p.name), ...first, money(p.value), share(part(p.value, a.value)), gain(p.day), gain(p.gain), times(part(p.exposure, a.value)), { as: 'state', ...p.state }];
      // An idea with one holding is one row, with the holding's name beside it.
      if (p.legs.length === 1) return [{ id: p.id, name, lead: true, mark: p.legs[0].name === p.name ? undefined : p.legs[0].name, cells: whole(holding(p.legs[0])) }];
      return [
        { id: p.id, name, lead: true, mark: partly(p), cells: whole([blank, blank, blank, blank]) },
        ...p.legs.map((l, k): Row => ({ id: `${p.id} ${k}`, name, inside: true, cells: [text(l.name), ...holding(l), money(l.value), share(part(l.value, a.value)), gain(l.day), gain(l.gain), times(part(l.exposure, a.value)), blank] })),
      ];
    });
    const own = (id: string, name: string, n: number): Row => ({ id, lead: true, cells: [text(name), blank, blank, blank, blank, money(n), share(part(n, a.value)), blank, blank, blank, blank] });
    return {
      kind: 'table',
      basis: basis(source, 'Prices since the last close. Cost is the average paid'),
      columns: [
        { key: 'name', title: 'Idea', wide: 27, keep: 1, left: true }, { key: 'detail', title: 'Size', wide: 16, keep: 6, left: true, amount: true }, { key: 'last', title: 'Last', wide: 7, keep: 4, about: LAST }, { key: 'percent', title: 'Day', wide: 8, keep: 3 }, { key: 'cost', title: 'Cost', wide: 7, keep: 7, about: COST },
        { key: 'value', title: 'Value, C$', wide: 9, keep: 1 }, { key: 'share', title: 'Of account', wide: 9, keep: 6 }, { key: 'day', title: 'Day, C$', wide: 8, keep: 1 }, { key: 'gain', title: 'Gain, C$', wide: 8, keep: 2 }, { key: 'exposure', title: 'Exposure', wide: 8, keep: 4, about: EXPOSURE }, { key: 'state', title: 'Thesis', wide: 11, keep: 2, left: true, about: THESIS },
      ],
      rows: [
        ...rows,
        own('cash', 'Cash', a.cash), ...(a.accrued ? [own('accrued', 'Accrued', a.accrued)] : []),
        { id: 'total', total: true, mark: lacking(source), cells: [text('Account'), blank, blank, percent(dayPercent(a)), blank, money(a.value), share(1), gain(a.day), gain(a.gain), times(a.exposure), blank] },
      ],
    };
  },
});
