import { dayFromNumber, dayNumber, type YMD } from './calendar';
import { TIMEFRAMES, type Timeframe } from './timeMap';

/** One end of a drawing: a date and a price, so it means the same on any chart in any library. */
export interface Anchor {
  date: YMD;
  ts: number | null;
  price: number;
}

export interface Drawing {
  version: 1;
  id: string;
  symbol: string;
  /** A level line has one price, from one side of the chart to the other. */
  tool: 'trend-line' | 'horizontal-line';
  timeframe: Timeframe;
  points: [Anchor, Anchor];
  style: { color: string; width: number };
}

export interface DrawingStore {
  load(symbol: string): Drawing[];
  save(d: Drawing): void;
  remove(id: string): void;
}

const isObject = (x: unknown): x is Record<string, unknown> => typeof x === 'object' && x !== null;
const isText = (x: unknown): x is string => typeof x === 'string' && x !== '';
const isDate = (x: unknown): x is YMD => {
  if (typeof x !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(x)) return false;
  const day = dayNumber(x);
  return Number.isFinite(day) && dayFromNumber(day) === x;
};

function parseAnchor(raw: unknown): Anchor | null {
  if (!isObject(raw)) return null;
  const { date, ts, price } = raw;
  if (!isDate(date) || !(ts === null || Number.isFinite(ts)) || !Number.isFinite(price)) return null;
  return { date, ts: ts as number | null, price: price as number };
}

/** Check a saved drawing. The reason is shown to the user, so nothing goes missing in silence. */
export function parseDrawing(raw: unknown): Drawing | { unreadable: true; reason: string } {
  const unreadable = (reason: string) => ({ unreadable: true as const, reason });
  if (!isObject(raw)) return unreadable('A saved drawing is empty or damaged.');
  const { version, id, symbol, tool, timeframe, points, style } = raw;
  if (version === undefined) return unreadable('A saved drawing does not say which format it is in.');
  if (version !== 1) return unreadable('A saved drawing was made by a different version of this app.');
  if (tool !== 'trend-line' && tool !== 'horizontal-line') return unreadable('A saved drawing uses a tool this version does not have.');
  if (!isText(id) || !isText(symbol)) return unreadable('A saved drawing does not say what it belongs to.');
  if (!TIMEFRAMES.includes(timeframe as Timeframe)) {
    return unreadable('A saved drawing was made on a timeframe this version does not have.');
  }
  const ends = Array.isArray(points) ? points.map(parseAnchor) : [];
  const [start, end] = ends;
  if (ends.length !== 2 || !start || !end) return unreadable('A saved line is missing a date or a price.');
  if (!isObject(style) || !isText(style.color) || !(Number(style.width) > 0)) {
    return unreadable('A saved line is missing its colour or width.');
  }
  return {
    version,
    id,
    symbol,
    tool,
    timeframe: timeframe as Timeframe,
    points: [start, end],
    style: { color: style.color, width: Number(style.width) },
  };
}

export function distanceToSegment(px: number, py: number, x1: number, y1: number, x2: number, y2: number): number {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const length2 = dx * dx + dy * dy;
  const along = length2 === 0 ? 0 : Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / length2));
  return Math.hypot(px - (x1 + along * dx), py - (y1 + along * dy));
}
