import { shortDate } from '../data/format';
import { mixed, price, text, widget } from './widget';

/** The bar starts at the left with this much room, in percent, and meets the tick when there is none. */
const ROOM = 15;

export default widget({
  title: 'Limits',
  category: 'Portfolio & risk',
  about: 'Last price against each limit',
  size: { w: 8, h: 6 },
  least: { w: 5, h: 3 },
  data({ source }) {
    const all = source.positions().filter((p) => p.thesis?.limit).sort((x, y) => (x.thesis!.room ?? 99) - (y.thesis!.room ?? 99));
    return {
      kind: 'table',
      basis: mixed(source, 'Last', `The tick is the limit in each thesis. The bar is how close the last price is to it, starting ${ROOM}% away`, all),
      columns: [
        { key: 'name', title: 'Position', wide: 12, keep: 1, left: true }, { key: 'last', title: 'Last', wide: 7, keep: 3 }, { key: 'limit', title: 'Limit', wide: 7, keep: 2 }, { key: 'used', title: 'To the limit', wide: 11, keep: 2, left: true, grow: true },
        { key: 'state', title: 'Room', wide: 9, keep: 1, left: true }, { key: 'until', title: 'Review', wide: 9, keep: 4, left: true },
      ],
      rows: all.map((p) => {
        const { room, limit, until } = p.thesis!;
        return { id: p.id, name: { symbol: p.symbol, idea: p.id }, cells: [
          text(p.name), price(source.quote(p.symbol)?.last ?? null), { as: 'number', n: limit, style: 'price' }, { as: 'limit', used: room === null ? null : Math.max(0.02, 1 - room / ROOM), level: p.state.level },
          room === null ? { as: 'state', level: 'todo', text: 'No price' } : { as: 'state', level: p.state.level === 'todo' ? 'ok' : p.state.level, text: `${Math.abs(room).toFixed(1)}% ${room < 0 ? 'past' : 'left'}` },
          until < source.today ? { as: 'state', level: 'todo', text: `Due ${shortDate(until)}` } : text(shortDate(until)),
        ] };
      }),
      empty: 'No limits set',
    };
  },
});
