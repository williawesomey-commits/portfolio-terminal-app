import { indicator, INDICATORS } from '../data/indicators';
import { pairOf, YEARS } from './economy';
import { widget, type Ask } from './widget';

const of = ({ name }: Ask) => indicator(name.symbol) ?? INDICATORS[0];

/** Whichever number is picked in Latest numbers. */
export default widget({
  title: 'Picked indicator',
  category: 'Market monitoring',
  about: 'The indicator picked in Latest numbers',
  economy: true,
  follows: true,
  choices: [YEARS],
  size: { w: 10, h: 8 },
  least: { w: 4, h: 3 },
  heading: (ask) => of(ask).name,
  data: (ask) => pairOf(ask, of(ask)),
});
