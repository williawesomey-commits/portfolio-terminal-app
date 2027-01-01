import { newYorkOffset } from '../charts/calendar';
import type { Every, NumberStyle } from './shapes';

/** One for each number of places, because making one takes far longer than using it, and live prices write hundreds a second. */
const writers: Intl.NumberFormat[] = [];
const fixed = (n: number, places: number): string => (writers[places] ??= new Intl.NumberFormat('en-CA', { minimumFractionDigits: places, maximumFractionDigits: places })).format(Math.abs(n));
/** A true minus, and no sign on something that rounds to zero. */
const sign = (n: number, places: number, plus: boolean): string => (Number(Math.abs(n).toFixed(places)) === 0 ? '' : n < 0 ? '−' : plus ? '+' : '');

const PLACES: Record<NumberStyle, number> = { price: 2, percent: 2, change: 0, money: 0, times: 2, points: 2, count: 0 };
/** Changes always carry a sign, so colour is never the only way to tell a gain from a loss. */
export function write(n: number, style: NumberStyle, places = PLACES[style]): string {
  const signed = style === 'percent' || style === 'change' || style === 'points';
  return `${sign(n, places, signed)}${fixed(n, places)}${style === 'percent' ? '%' : style === 'times' ? '×' : ''}`;
}

/** More places when a number is small, for ratios and other formulas. */
export const placesFor = (v: number): number => { const a = Math.abs(v); return a >= 100 ? 1 : a >= 10 ? 2 : a >= 1 ? 3 : a >= 0.1 ? 4 : 5; };

const on = (d: string, o: Intl.DateTimeFormatOptions): string => new Date(`${d}T00:00:00Z`).toLocaleDateString('en-US', { timeZone: 'UTC', ...o });
export const shortDate = (d: string): string => on(d, { month: 'short', day: 'numeric' });
export const month = (d: string): string => on(d, { month: 'short' });
/** A moment as TradingView marks it on the time axis: Thu 10 Dec '26, with the New York time on a chart within a day. */
export function marked({ date, ts }: { date: string; ts: number | null }): string {
  const [weekday, day] = [on(date, { weekday: 'short' }), on(date, { day: '2-digit' })];
  return `${weekday} ${day} ${month(date)} '${date.slice(2, 4)}${ts === null ? '' : `   ${new Date((ts + newYorkOffset(ts)) * 1000).toISOString().slice(11, 16)}`}`;
}
export const isoDate = (time: number): string => new Date(time * 1000).toISOString().slice(0, 10);
/** What a stretch of time is called: Nov 2026, or Q3 2026. */
export const called = (time: number, every: Every): string => { const d = new Date(time * 1000); return `${every === 'quarter' ? `Q${Math.floor(d.getUTCMonth() / 3) + 1}` : month(isoDate(time))} ${d.getUTCFullYear()}`; };

/** Stands in for an amount of your own money when you would rather not show it. Percentages, multiples and market prices stay. */
export const DOTS = '•••';
export const cad = (n: number, plus = false): string => `${n < 0 ? '−' : plus ? '+' : ''}C$${write(Math.abs(n), 'money')}`;
export const veil = (text: string, hide: boolean): string => (hide ? text.replace(/([−+]?)C\$[\d,]+/g, `$1C$${DOTS}`) : text);
