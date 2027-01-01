import { dayPercent, points, usual } from '../data/read';
import type { Row } from '../data/shapes';
import { blank, byExposure, EXPOSURE, gain, lacking, LAST, mixed, money, part, partly, price, percent, text, THESIS, times, USUAL, widget, written } from './widget';

export default widget({
  title: 'Portfolio',
  category: 'Portfolio & risk',
  about: 'Price, day, gain, exposure, thesis',
  leads: true,
  size: { w: 12, h: 6 },
  least: { w: 5, h: 3 },
  data({ source }) {
    const a = source.account();
    const rows = byExposure(source).map((p): Row => {
      const q = source.quote(p.symbol);
      return { id: p.id, name: { symbol: p.symbol, idea: p.id }, mark: [written(source, p), partly(p)].filter(Boolean).join(', ') || undefined, cells: [
        text(p.name), price(q && q.last), percent(!q || q.stale ? null : (q.last / q.before - 1) * 100, true), { as: 'usual', n: usual(source, p.symbol), priced: true }, gain(p.day), gain(p.gain), money(p.value), times(part(p.exposure, a.value)),
        { as: 'spark', values: points(source, p.symbol, 'Day').slice(-63).map((x) => x.value) }, { as: 'state', ...p.state },
      ] };
    });
    return {
      kind: 'table',
      basis: mixed(source, 'Last, Day and Usual', 'Prices since the last close. Exposure counts fund leverage and option delta'),
      columns: [
        { key: 'name', title: 'Position', wide: 13, keep: 1, left: true }, { key: 'last', title: 'Last', wide: 7, keep: 5, about: LAST }, { key: 'percent', title: 'Day', wide: 8, keep: 2 }, { key: 'usual', title: 'Usual', wide: 10, keep: 3, about: USUAL },
        { key: 'day', title: 'Day, C$', wide: 8, keep: 1 }, { key: 'gain', title: 'Gain, C$', wide: 8, keep: 6 }, { key: 'value', title: 'Value, C$', wide: 8, keep: 8 }, { key: 'exposure', title: 'Exposure', wide: 8, keep: 4, about: EXPOSURE },
        { key: 'trend', title: '3 months', wide: 9, keep: 7 }, { key: 'state', title: 'Thesis', wide: 11, keep: 2, left: true, about: THESIS },
      ],
      rows: [...rows, { id: 'total', total: true, mark: lacking(source), cells: [text('Account'), blank, percent(dayPercent(a)), { as: 'usual', n: a.day !== null && a.normal ? Math.abs(a.day) / a.normal : null }, gain(a.day), gain(a.gain), money(a.value), times(a.exposure), blank, blank] }],
    };
  },
});
