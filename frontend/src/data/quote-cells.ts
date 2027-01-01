import { placesFor } from './format';
import { isYield, move } from './read';
import type { Cell } from './shapes';
import type { Source } from './source';

/** How many places a price is written with, by what kind of thing it is. */
export function placesOf(source: Source, text: string, value: number): number {
  const type = source.listed().find((l) => l.symbol === text)?.type;
  return text.split(/[-+*/^()]/).filter(Boolean).every(isYield) ? 2 : type === 'Currency' ? 4 : type ? 2 : placesFor(value);
}

/** The last price and the day's change, as every list shows them. */
export function quoteCells(source: Source, text: string): [Cell, Cell] {
  const m = move(source, text);
  if (!m) return [{ as: 'number', n: null, style: 'price', priced: true }, { as: 'number', n: null, style: 'percent', priced: true }];
  const places = placesOf(source, text, m.last);
  return [{ as: 'number', n: m.last, style: 'price', places }, { as: 'number', n: m.stale ? null : m.change, style: m.style, places: m.style === 'points' ? Math.min(places, 3) : 2, toned: true, priced: true }];
}

/** A ticker's full name, or nothing when that would only repeat the ticker. */
export const nameOf = (source: Source, text: string): string => { const name = source.listed().find((l) => l.symbol === text)?.name; return !name || name === text ? '' : name; };
