import { newYorkTime, sessionHours, type YMD } from '../charts/calendar';
import { cad, veil, write } from '../data/format';
import { indicator } from '../data/indicators';
import { placesOf } from '../data/quote-cells';
import { dayPercent, label, move, stopped } from '../data/read';
import type { Source } from '../data/source';
import { attempt, useSource } from './ui';
import { led, openBoard, useStore } from './store';

/** Names in a sentence: A, B and C. */
const listed = new Intl.ListFormat('en-GB');
const tone = (n: number | null): string => (n === null ? '' : n > 0 ? 'up' : n < 0 ? 'down' : '');

/** The date and time of the last price, and whether the market it came from is open, or null once the numbers have stopped, because their own clock has too. On the 24-hour clock the charts use. */
export function market(source: Source): { day: string; time: string; state: string | null } {
  const date = source.pricedOn as YMD;
  const day = new Date(`${date}T00:00:00Z`).toLocaleDateString('en-US', { timeZone: 'UTC', weekday: 'short', month: 'short', day: 'numeric' }).replace(',', '');
  const [, hour, minute, half, late] = /(\d+):(\d+) (am|pm)(.*)/.exec(source.clock) ?? [];
  const h = (Number(hour) % 12) + (half === 'pm' ? 12 : 0);
  const now = newYorkTime(date, h) + Number(minute) * 60;
  const hours = sessionHours(date);
  const clock = (t: number): string => new Date(t * 1000).toLocaleTimeString('en-GB', { timeZone: 'America/New_York', hour: '2-digit', minute: '2-digit' });
  return { day, time: `${h}:${minute} New York${late ?? ''}`, state: source.problem ? null : hours && date === source.today && now >= hours.open && now < hours.close ? `Open until ${clock(hours.close)}` : 'Closed' };
}

/** What every board says once about the market's prices, apart from the account's own time: that they have stopped, or that those still coming are late. */
export function pricesNote(source: Source): string | null {
  const [p, since] = [source.prices, stopped(source)];
  if (since) return p!.clock ? `Prices ${since}` : 'No prices yet';
  return p?.delayed && p.running ? 'Prices 15 min delayed' : null;
}

/** What the board is looking at: its name, its ticker when that differs, and its figures. */
export function usePick(): { group: string; name: string; of: string | null; figures: { of?: string; text: string; tone?: string }[] } {
  const source = useSource();
  const group = useStore((s) => { const b = openBoard(s); return led(b) ?? b.places.find((p) => p.group)?.group ?? 'A'; });
  const at = useStore((s) => s.picked[group]);
  const number = indicator(at.symbol);
  const reading = number && source.reading(number.id);
  const m = number ? null : attempt(() => move(source, at.symbol));
  // Two positions can share a ticker, so one you hold goes by its own name first. An indicator goes without its unit.
  const held = number ? undefined : source.positions().find((p) => p.id === at.idea);
  const ticker = label(at.symbol);
  const name = number ? number.name.replace(/(, %| per ).*$/, '') : held?.name ?? ticker;
  const figures = number ? (reading ? [{ of: 'US ', text: write(reading.us.latest, 'price', number.places) }, { of: 'Canada ', text: write(reading.canada.latest, 'price', number.places) }] : [])
    : m ? [{ text: write(m.last, 'price', placesOf(source, at.symbol, m.last)) }, { text: m.stale ? 'No price' : write(m.change, m.style, 2), tone: m.stale ? '' : tone(m.change) }] : [];
  return { group, name, of: held && name !== ticker ? ticker : null, figures };
}

/** The account's two figures, and what each one means. */
export function accountFigures(source: Source, hide: boolean): { label: string; value: string; more?: string; className: string; about: string }[] {
  const a = source.account();
  const { cushion } = a;
  const share = dayPercent(a);
  const today = hide ? share !== null && write(share, 'percent') : a.day !== null && cad(a.day, true);
  const doubted = a.doubts.includes('day');
  const left = (a.day === null ? [] : source.positions()).filter((p) => p.day === null).map((p) => p.name);
  return [
    { label: 'Today', className: tone(a.day), value: today || '–', more: doubted ? 'not reconciled' : a.day !== null && a.normal ? `${(Math.abs(a.day) / a.normal).toFixed(1)}× usual` : undefined, about: veil(`Daily P&L since the last close.${doubted ? ' Not reconciled: it doesn\'t match what your holdings add up to.' : ''}${left.length ? ` No figure yet for ${listed.format(left)}.` : ''}${a.normal ? ` Usual is ${cad(a.normal)}: one standard deviation of a day, over the past year, for today's positions.` : ''}`, hide) },
    { label: 'Cushion', className: a.selling ? 'sold' : cushion === null ? '' : cushion <= 0 ? 'gone' : cushion <= 10 ? 'thin' : '', value: cushion === null ? '–' : `${Math.round(cushion)}%`, more: a.selling ? 'about to be sold' : undefined, about: `Excess liquidity over net liquidation value, in the margin account.${a.cushion === null && source.accounts?.shown === 'TFSA' ? ' A TFSA can\'t borrow, so it has none.' : ''} The broker's own screen turns yellow at 10%, orange when it is gone, and red when positions are about to be sold.` },
  ];
}
