import { label } from '../data/read';
import chart from './chart';
import { widget } from './widget';

/** The price chart with a plain word in front of its ticker, so a ratio says what it is there for. Nobody reads a macro ratio by the minute, so it has two intervals. */
export default widget({
  ...chart,
  title: 'Ratio chart',
  about: 'A ratio by day or week',
  choices: [{ key: 'frame', label: 'Interval', options: ['Day', 'Week'], first: 'Day' }],
  heading: ({ name, choice }) => `${choice.as ? `${choice.as}: ` : ''}${label(name.symbol)}`,
});
