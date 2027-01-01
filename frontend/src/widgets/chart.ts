import { basisOf, dividendsIn, isYield, label, lacking, move, points, read } from '../data/read';
import { symbolsIn } from '../charts/formula';
import { placesOf } from '../data/quote-cells';
import type { Frame, Name, Price } from '../data/shapes';
import type { Source } from '../data/source';
import { write } from '../data/format';
import { grown, short, widget } from './widget';

export const FRAMES = { key: 'frame', label: 'Interval', options: ['1m', '5m', '1h', 'Day', 'Week'], first: 'Day' } as const;
const SPAN: Record<Frame, string> = { '1m': 'One-minute bars', '5m': 'Five-minute bars', '1h': 'Hourly bars', Day: 'Daily bars', Week: 'Weekly bars' };

/** One ticker or formula over time, with your trades and the price that proves you wrong. */
export function priceOf(source: Source, name: Name, frame: Frame): Price {
  const reading = read(source, name.symbol);
  const base = { kind: 'price' as const, name, frame, basis: basisOf(source, [name.symbol], SPAN[frame]), levels: [], trades: [] };
  // A source that has all it will ever have needs no more said than that there is nothing.
  if ('problem' in reading) return { ...base, points: [], last: 0, places: 2, change: null, ...(source.why && name.symbol && { empty: reading.problem }) };
  const symbols = symbolsIn(reading.formula);
  const wrong = source.why && symbols.map((s) => source.why!(s, frame)).find((w) => w && !w.coming)?.text;
  const bad = wrong ? wrong.replace(/\.$/, '') : undefined;
  const m = move(source, name.symbol)!;
  const places = placesOf(source, name.symbol, m.last);
  const own = source.positions().find((p) => (name.idea ? p.id === name.idea : p.side !== 'Hedge') && p.symbol === reading.formula.single);
  // Yields and formulas have no open, high or low of their own, so they are lines.
  const line = !reading.single || isYield(name.symbol) || /^[A-Z]{6}$/.test(name.symbol);
  return {
    ...base,
    ...(source.why && { empty: lacking(source, symbols, frame)?.problem ?? 'Nothing to chart' }),
    basis: reading.single ? short(base.basis, undefined, bad) : grown(source, [name.symbol], { ...base.basis, window: `${base.basis.window}${dividendsIn(source, [name.symbol]) === 'dividends included' ? '. The day\'s change is the price alone' : ''}` }, undefined, bad),
    ...(line ? { points: points(source, name.symbol, frame) } : { bars: source.bars(name.symbol, frame) ?? [] }),
    last: m.last, places,
    change: m.stale ? null : { text: write(m.change, m.style, m.style === 'points' ? Math.min(places, 3) : 2), sign: Math.sign(m.change) },
    levels: own?.thesis?.limit ? [{ price: own.thesis.limit, label: 'Limit', level: own.state.level === 'bad' ? 'bad' : 'warn' }] : [],
    trades: own && own.side !== 'Hedge' ? own.trades : [],
  };
}

export default widget({
  title: 'Price chart',
  category: 'Market monitoring',
  about: 'Candles for a ticker, a line for a formula',
  follows: true,
  searched: true,
  choices: [FRAMES],
  size: { w: 8, h: 6 },
  least: { w: 4, h: 3 },
  heading: ({ name }) => label(name.symbol),
  data: ({ source, name, choice }) => priceOf(source, name, choice.frame as Frame),
});
