import { INDICATORS, type Indicator } from '../data/indicators';
import { monthsTo } from '../data/read';
import type { Pair } from '../data/shapes';
import { basis, widget, type Ask } from './widget';

export const YEARS = { key: 'years', label: 'Years', options: ['2Y', '5Y', '10Y'], first: '5Y' } as const;

/** One number in the US and Canada, over the years chosen. */
export function pairOf({ source, choice }: Ask, i: Indicator): Pair {
  const r = source.reading(i.id);
  const months = monthsTo(source.today, 12 * parseInt(choice.years, 10));
  const lines = r ? ([['US', r.us], ['Canada', r.canada]] as const).map(([label, { every, latest, points }], colour) => ({ label, colour, every, latest, points: points.filter((p) => p.time >= months[0]) })) : [];
  return { kind: 'pair', places: i.places, target: i.target, months, lines, basis: basis(source, r ? `${i.note ? `${i.note}. ` : ''}US figures: ${r.us.from}. Canadian ones: ${r.canada.from}` : 'This source has no such number') };
}

export default widget({
  title: 'Indicator',
  category: 'Market monitoring',
  about: 'One indicator, US and Canada',
  economy: true,
  choices: [{ key: 'of', label: 'Number', options: INDICATORS.map((i) => i.name), first: INDICATORS[0].name }, YEARS],
  titled: 'of',
  size: { w: 6, h: 8 },
  least: { w: 4, h: 3 },
  heading: ({ choice }) => choice.of,
  data: (ask) => pairOf(ask, INDICATORS.find((i) => i.name === ask.choice.of) ?? INDICATORS[0]),
});
