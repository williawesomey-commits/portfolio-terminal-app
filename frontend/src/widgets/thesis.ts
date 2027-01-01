import { label } from '../data/read';
import { shortDate, write } from '../data/format';
import { basis, widget } from './widget';

export default widget({
  title: 'Thesis',
  category: 'Research & news',
  about: 'Reason, test, review date',
  follows: true,
  size: { w: 6, h: 6 },
  least: { w: 4, h: 4 },
  heading({ source, name }) { return source.positions().find((p) => (name.idea ? p.id === name.idea : p.symbol === name.symbol))?.name.concat(' thesis') ?? label(name.symbol); },
  data({ source, name }) {
    const p = source.positions().find((x) => (name.idea ? x.id === name.idea : x.symbol === name.symbol));
    const t = p?.thesis;
    const from = basis(source, 'Your own words, tested at each close');
    if (!p) return { kind: 'note', basis: from, name, state: { text: 'Not held', level: 'todo' }, words: null, facts: [] };
    const bought = p.trades.length ? [{ label: 'First bought', value: shortDate(p.trades[0].date) }] : [];
    if (!t) return { kind: 'note', basis: from, name, state: p.state, words: null, facts: bought };
    // The state gives the room to the limit when it can, and then it isn't said twice.
    const room = p.state.text.includes('%') ? [] : [{ label: 'To the limit', value: t.room === null ? 'Not tested' : write(t.room, 'percent', 1), level: p.state.level }];
    return { kind: 'note', basis: from, name, state: p.state, words: t.why, facts: [{ label: 'Wrong if', value: t.rule }, ...room, { label: 'Review by', value: shortDate(t.until) }, ...bought] };
  },
});
