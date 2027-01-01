import { isoDate, shortDate } from '../data/format';
import { paidIn, PERIODS, spanOf, startOf } from '../data/read';
import { basis, widget } from './widget';

export default widget({
  title: 'Account value',
  category: 'Portfolio & risk',
  about: 'Net liquidation value and money paid in',
  choices: [{ key: 'period', label: 'Period', options: [...PERIODS.slice(2), 'All'], first: 'YTD' }],
  size: { w: 6, h: 6 },
  least: { w: 4, h: 3 },
  data({ source, choice }) {
    const all = source.history();
    const whole = choice.period === 'All';
    // Counted back from the day of the last prices. So on January 2 the year shown is still the last one, and it says which.
    const start = startOf(source.pricedOn, choice.period);
    const year = source.pricedOn.slice(0, 4);
    const span = choice.period === 'YTD' && year !== source.today.slice(0, 4) ? `Since the start of ${year}` : spanOf(choice.period);
    // By date, because the days recorded needn't be the market's. From the last one before the period, or else the first there is.
    const list = whole ? all : all.slice(Math.max(0, all.findLastIndex((p) => isoDate(p.time) < start)));
    return {
      kind: 'lines',
      style: 'money',
      basis: basis(source, `${whole ? (source.paidFrom ? `Since ${shortDate(source.paidFrom)}` : 'Since the account opened') : span}, in Canadian dollars at each close`),
      lines: [{ label: paidIn(source), colour: 1, steps: true, points: list.map((p) => ({ time: p.time, value: p.paid })) }, { label: 'Worth', colour: 0, points: list.map((p) => ({ time: p.time, value: p.value })) }],
    };
  },
});
