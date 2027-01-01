import { label } from '../data/read';
import type { Frame } from '../data/shapes';
import type { Ask } from './widget';
import { FRAMES, priceOf } from './chart';
import { widget } from './widget';

/** The formula written into its thesis, or else against the S&P 500. */
function formula({ source, name }: Ask): string {
  if (!name.symbol) return '';
  const own = source.positions().find((p) => (name.idea ? p.id === name.idea : p.symbol === name.symbol));
  return own?.test ?? (/[-+*/^]|^US\d/.test(name.symbol) ? name.symbol : name.symbol === 'SPY' ? 'SPY/RSP' : `${name.symbol}/SPY`);
}

export default widget({
  title: 'Relative chart',
  category: 'Market monitoring',
  about: 'A name divided by its benchmark',
  follows: true,
  choices: [FRAMES],
  size: { w: 6, h: 6 },
  least: { w: 4, h: 3 },
  heading: (ask) => label(formula(ask)),
  data: (ask) => priceOf(ask.source, { symbol: formula(ask) }, ask.choice.frame as Frame),
});
