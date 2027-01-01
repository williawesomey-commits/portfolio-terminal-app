import { basisOf, coming, daysIn, growth, label, PERIODS, points, spanOf } from '../data/read';
import { awaited, grown, less, widget } from './widget';

/** Named by what sets it apart from the one beside it. */
const SETS: Record<string, string> = { 'XLC XLF XLI XLK XLY': 'Growth and cyclicals', 'XLB XLE XLP XLU XLV': 'Defensives and resources', 'CPER GLD HYG SPY TLT': 'Asset classes' };

export default widget({
  title: 'Compare',
  category: 'Market monitoring',
  about: 'Up to five names, percent change',
  lines: '0QQQ|1SPY|2IWM|3XIU.TO|4GLD',
  choices: [{ key: 'period', label: 'Period', options: PERIODS.slice(2), first: '3M' }],
  size: { w: 8, h: 6 },
  least: { w: 5, h: 4 },
  heading: ({ choice }) => SETS[(choice.lines ?? '').split('|').map((t) => t.slice(1)).sort().join(' ')] ?? 'Compare',
  data({ source, choice }) {
    // Each line keeps its colour when another one goes, so the colour is written beside the ticker.
    const kept = choice.lines.split('|').filter((t) => t.trim()).map((t) => ({ colour: Number(t[0]), text: t.slice(1) }));
    const texts = kept.map((l) => l.text);
    const late = awaited(source, texts);
    const without = source.why && !late ? texts.filter((t) => points(source, t, 'Day').length < 2).map(label) : [];
    return {
      kind: 'lines',
      style: 'percent',
      basis: grown(source, texts, basisOf(source, texts, `${spanOf(choice.period, source)}, as a percent change from its first close`), late, less(without)),
      ...(source.why && texts.length > 0 && { empty: late ? `Getting prices for ${coming(source, texts).map(label).join(', ')}` : 'No prices for these' }),
      lines: kept.map(({ colour, text }) => {
        const list = growth(source, text).slice(-daysIn(source, choice.period, text) - 1);
        return { label: label(text), name: { symbol: text }, colour, points: list.map((p) => ({ time: p.time, value: (p.value / list[0].value - 1) * 100 })) };
      }),
    };
  },
});
