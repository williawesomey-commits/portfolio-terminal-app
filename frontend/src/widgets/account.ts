import type { NumberStyle, Row } from '../data/shapes';
import { shortDate } from '../data/format';
import { basis, EXPOSURE, less, text, widget } from './widget';

/** The four that need a word of explanation have one behind them. */
const MEANS: Record<string, string> = {
  exposure: EXPOSURE,
  keep: 'The least the broker lets the account hold against these positions. Below it, the broker can sell them.',
  spare: 'As the broker works it out.',
  power: 'What the margin still free could buy.',
};
const row = (id: string, name: string, n: number | null, style: NumberStyle, mark?: string): Row => ({ id, mark, cells: [MEANS[id] ? { as: 'term', text: name, about: MEANS[id] } : text(name), { as: 'number', n, style, toned: style === 'change' }] });

/** The broker's own figures. */
export default widget({
  title: 'Account',
  category: 'Portfolio & risk',
  about: 'Value, cash, margin, liquidity',
  size: { w: 6, h: 6 },
  least: { w: 4, h: 3 },
  data({ source }) {
    const a = source.account();
    const doubt = (of: 'value' | 'day') => (a.doubts.includes(of) ? 'Not reconciled' : undefined);
    const only = a.marginOnly && 'margin account';
    return {
      kind: 'table',
      bare: true,
      basis: basis(source, a.marginRule),
      columns: [{ key: 'what', title: '', wide: 18, keep: 1, left: true }, { key: 'much', title: 'C$', wide: 10, keep: 1 }],
      rows: [
        row('value', 'Net liquidation value', a.value, 'money', doubt('value')), row('cash', 'Cash', a.cash, 'money'), row('day', 'Daily P&L', a.day, 'change', doubt('day')), row('gain', 'Unrealized P&L', a.gain, 'change'), row('realised', 'Realized P&L this year', a.realised, 'change', a.realisedTo && a.realisedTo !== source.today ? `to ${shortDate(a.realisedTo)}` : undefined),
        row('exposure', 'Exposure', a.exposure, 'times', less(a.uncounted)), row('keep', 'Maintenance margin', a.keep, 'money', only), row('spare', 'Excess liquidity', a.spare, 'money', only), row('power', 'Buying power', a.power, 'money', only),
      ],
    };
  },
});
