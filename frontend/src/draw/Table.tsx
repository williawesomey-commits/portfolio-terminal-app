import { useMemo, useRef, type KeyboardEvent } from 'react';
import { DOTS, write } from '../data/format';
import type { Cell, Column, Name, Row, Table as Shape } from '../data/shapes';
import { Drop, Mark } from '../app/parts';
import type { DrawProps } from './props';

/** A character and a cell's padding, as multiples of body text. */
const CHARACTER = 0.56;
const PADDING = 0.86;

/** The columns there is room for. The least needed go first. */
export function room(columns: readonly Column[], width: number, rem: number): number[] {
  const wide = (k: number): number => (columns[k].wide * CHARACTER + PADDING) * rem;
  const shown = columns.map((_, k) => k);
  while (shown.reduce((t, k) => t + wide(k), 0) > width) {
    const next = shown.filter((k) => columns[k].keep > 1).sort((a, b) => columns[b].keep - columns[a].keep || b - a)[0];
    if (next === undefined) break;
    shown.splice(shown.indexOf(next), 1);
  }
  return shown;
}

const weigh = (c: Cell): number | string => ('n' in c ? c.n ?? -Infinity : c.as === 'spark' ? c.values[c.values.length - 1] / c.values[0] : 'text' in c ? c.text : '');
/** Sorted by one column. Rows inside another row stay with it, and totals stay last. */
export function sorted(rows: readonly Row[], k: number, down: boolean): Row[] {
  const groups: Row[][] = [];
  for (const r of rows) if (r.inside && groups.length) groups[groups.length - 1].push(r); else groups.push([r]);
  const free = groups.filter(([r]) => !r.total);
  free.sort(([a], [b]) => { const [x, y] = [weigh(a.cells[k]), weigh(b.cells[k])]; return (typeof x === 'string' ? x.localeCompare(String(y)) : (x as number) - (y as number)) * (down ? -1 : 1); });
  return [...free, ...groups.filter(([r]) => r.total)].flat();
}

/** The row an arrow key goes to. A list of dates can have a name twice, and both its rows are marked at once, so each name counts once. */
export function reached<R extends Pick<Row, 'name' | 'inside'>>(rows: readonly R[], picked: (name: Name | undefined) => boolean, by: 1 | -1): R | undefined {
  const id = (r: R): string | undefined => (r.inside ? undefined : r.name?.idea ?? r.name?.symbol);
  const names = rows.filter((r, k) => id(r) !== undefined && rows.findIndex((o) => id(o) === id(r)) === k);
  const now = names.findIndex((r) => picked(r.name));
  return names[Math.max(0, Math.min(names.length - 1, now < 0 ? 0 : now + by))];
}

const tone = (n: number | null): string => (n === null || Math.abs(n) < 1e-9 ? '' : n > 0 ? 'up' : 'down');

/** A figure that isn't there, and why when that is known. */
const Missing = ({ priced }: { priced?: true }) => <span className="none" title={priced ? 'No price today' : 'Missing'}>–</span>;

function Spark({ values, rem, wide }: { values: readonly number[]; rem: number; wide: number }) {
  if (values.length < 2) return <Missing />;
  const [w, h] = [wide * CHARACTER * rem, 1.3 * rem];
  const [lo, hi] = [Math.min(...values), Math.max(...values)];
  const y = (v: number) => h - 1 - ((v - lo) / (hi - lo || 1)) * (h - 2);
  return <svg className={`spark ${tone(values[values.length - 1] - values[0])}`} width={w} height={h} aria-hidden="true"><path d={values.map((v, i) => `${i ? 'L' : 'M'}${((i / (values.length - 1)) * (w - 1) + 0.5).toFixed(1)} ${y(v).toFixed(1)}`).join('')} /></svg>;
}
/** Zero sits where the numbers put it, from 0 at the left to 1. */
function Bar({ n, most, zero, toned }: { n: number; most: number; zero: number; toned?: boolean }) {
  const long = Math.min(1, Math.abs(n) / (most || 1)) * Math.max(zero, 1 - zero) * 100;
  return <span className={`bar ${zero ? 'mixed' : ''}`} style={{ ['--zero' as string]: zero }}><i className={toned ? tone(n) : 'plain'} style={{ width: `${long}%`, ...(n < 0 ? { right: `${(1 - zero) * 100}%` } : { left: `${zero * 100}%` }) }} /></span>;
}
/** The track is two normal days long, with a tick at one. */
function Usual({ n, priced }: { n: number | null; priced?: true }) {
  if (n === null) return <span className="usual none" title={priced ? 'No price today' : 'Missing'}><span className="track" />–</span>;
  return <span className={`usual ${n >= 2 ? 'odd' : n >= 1 ? 'full' : 'calm'}`} title={`${n.toFixed(1)} times a normal day`}><span className="track"><i style={{ width: `${Math.min(1, n / 2) * 100}%` }} /></span>{n.toFixed(1)}×</span>;
}
/** The tick sits in the same place on every row, so whatever runs past it stands out. */
const TICK = 78;
function Limit({ used, level }: { used: number | null; level: string }) {
  if (used === null) return <span className="limit" title="No price today"><b /></span>;
  const end = Math.min(100, used * TICK);
  return <span className={`limit ${level}`}><i style={{ width: `${Math.min(TICK, end)}%` }} />{end > TICK && <u style={{ left: `${TICK}%`, width: `${Math.max(1.6, end - TICK)}%` }} />}<b /></span>;
}

/** A figure, with an amount of your own hidden when you asked for that. */
const written = (c: Extract<Cell, { as: 'number' }>, hide: boolean): string => (hide && (c.style === 'money' || c.style === 'change') ? `${c.style === 'change' ? (c.n! < 0 ? '−' : '+') : ''}${DOTS}` : write(c.n!, c.style, c.places));

function Inside({ cell, column, rem, zero, hide }: { cell: Cell; column: Column; rem: number; zero: number; hide: boolean }) {
  switch (cell.as) {
    case 'text': return <>{hide && column.amount ? cell.text.replace(/\d[\d,.]*(?!x)/, DOTS) : cell.text}</>;
    case 'term': return <Drop label={`${cell.text}: what it means`} className="known" align="left" face={cell.text}>{() => <p className="meaning">{cell.about}</p>}</Drop>;
    case 'number': return cell.n === null ? <Missing priced={cell.priced} /> : <>{written(cell, hide)}</>;
    case 'heat': return cell.n === null ? <Missing priced /> : <>{write(cell.n, cell.style, 1)}</>;
    case 'spark': return <Spark values={cell.values} rem={rem} wide={column.wide} />;
    case 'bar': return <Bar n={cell.n} most={cell.most} zero={zero} toned={cell.toned} />;
    case 'state': return <span className={`state ${cell.level}`}>{cell.text}</span>;
    case 'usual': return <Usual n={cell.n} priced={cell.priced} />;
    case 'limit': return <Limit used={cell.used} level={cell.level} />;
  }
}
/** A change in points, not percent, says so, because it keeps room for the sign it lacks. */
const dress = (c: Cell): string => (c.as === 'number' && c.toned ? `${tone(c.n)} ${c.style === 'points' ? 'points' : ''}` : (c.as === 'text' && c.soft) || c.as === 'term' ? 'soft' : c.as === 'heat' ? `heat ${tone(c.n)}` : '');
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** Words that stand for a number: the room to a limit, a share, a time of day, a date, taken as the one nearest today, and a period, taken as the last one to end. */
const READ: ((t: string, today: string) => number | null)[] = [
  (t) => { const m = /^([\d.]+)% (left|past)$/.exec(t); return m && Number(m[1]) * (m[2] === 'past' ? -1 : 1); },
  (t) => { const m = /^(−?)([\d.]+)%$/.exec(t); return m && Number(m[2]) * (m[1] ? -1 : 1); },
  (t) => { const m = /^(\d+):(\d\d)$/.exec(t); return m && Number(m[1]) * 60 + Number(m[2]); },
  (t, today) => {
    const m = /([A-Z][a-z]{2}) (\d+)$/.exec(t);
    if (!m || !MONTHS.includes(m[1])) return null;
    const away = [-1, 0, 1].map((y) => Date.UTC(Number(today.slice(0, 4)) + y, MONTHS.indexOf(m[1]), Number(m[2])) - Date.parse(today));
    return away.reduce((a, b) => (Math.abs(b) < Math.abs(a) ? b : a));
  },
  (t, today) => {
    if (t === 'Today') return 0;
    const month = MONTHS.indexOf(t) + 1 || Number(/^Q([1-4])$/.exec(t)?.[1] ?? 0) * 3;
    const ends = [0, -1].map((y) => Date.UTC(Number(today.slice(0, 4)) + y, month, 0) - Date.parse(today));
    return month ? ends.find((d) => d <= 0)! : null;
  },
];
/** An idea and its legs are sorted as one. Words that stand for numbers are sorted by the numbers, and a row with nothing to say comes last both ways. */
export function order(rows: readonly Row[], k: number, down: boolean, today: string): Row[] {
  const words = (c: Cell | undefined): string => (c?.as === 'text' || c?.as === 'state' ? c.text : '');
  const read = READ.find((f) => rows.some((r) => f(words(r.cells[k]), today) !== null));
  const last = down ? -Infinity : Infinity;
  // An idea with several holdings has blanks in a column of numbers.
  const figures = rows.some((r) => 'n' in (r.cells[k] ?? {}));
  // \uffff is sorted after every word there is.
  const none: Cell = { as: 'text', text: down ? '' : '\uffff' };
  const n = (c: Cell): number | undefined => ('n' in c ? c.n ?? last : c.as === 'limit' ? c.used ?? last : c.as === 'spark' && c.values.length < 2 ? last : (read || figures) && (c.as === 'text' || c.as === 'state') ? read?.(c.text, today) ?? last : undefined);
  return sorted(rows.map((r) => ({ ...r, cells: r.cells.map((c): Cell => { const v = n(c); return v !== undefined ? { as: 'number', n: v, style: 'times' } : (c.as === 'text' || c.as === 'state') && !c.text ? none : c; }) })), k, down).map((r) => rows.find((x) => x.id === r.id)!);
}

export function Table({ shape, size, rem, hide, today, picked, pick, kept, keep }: DrawProps<Shape>) {
  const scroller = useRef<HTMLDivElement>(null);
  const shown = useMemo(() => room(shape.columns, size.w, rem), [shape.columns, size.w, rem]);
  const [by, way] = (kept.sort ?? '').split(' ');
  const at = shape.columns.findIndex((c) => c.key === by);
  const rows = useMemo(() => (at < 0 ? shape.rows : order(shape.rows, at, way !== 'up', today)), [shape.rows, at, way, today]);
  /** Zero sits where the numbers put it, so a column that hardly goes below it doesn't keep half its width for that. */
  const zero = shape.columns.map((_, k) => { const all = shape.rows.flatMap((r) => { const c = r.cells[k]; return c?.as === 'bar' ? [c.n] : []; }); const [low, high] = [Math.max(0, ...all.map((n) => -n)), Math.max(0, ...all)]; return low ? low / (low + high) : 0; });
  const grows = shown.findIndex((k) => shape.columns[k].grow);
  if (!rows.length) return <p className="empty">{shape.empty ?? 'Nothing to show'}</p>;
  /** The first column's width, when the others have theirs. */
  const first = size.w - shown.slice(1).reduce((t, k) => t + (shape.columns[k].wide * CHARACTER + PADDING) * rem, 0);
  const beside = (c: Cell): number => Math.max(5, first / rem - ('text' in c ? c.text.length : 0) * CHARACTER - 3 * PADDING) * rem;
  const sortBy = (k: number) => { const { key } = shape.columns[k]; keep('sort', at !== k ? `${key} down` : way === 'up' ? '' : `${key} up`); };
  /** The arrow keys walk through the names, and everything linked follows. */
  const walk = (e: KeyboardEvent) => {
    const by = e.key === 'ArrowDown' ? 1 : e.key === 'ArrowUp' ? -1 : 0;
    const next = by && reached(rows, picked, by);
    if (!next) return;
    e.preventDefault();
    pick(next.name!);
    scroller.current?.querySelector(`[data-row="${CSS.escape(next.id)}"]`)?.scrollIntoView({ block: 'nearest' });
  };
  return (
    <div className="scroller" ref={scroller} tabIndex={0} onKeyDown={walk}>
      <table className={shape.bare ? 'table bare' : 'table'}>
        {!shape.bare && <thead><tr>{shown.map((k, i) => { const c = shape.columns[k]; return (
          <th key={c.key} className={`${c.left ? 'left' : ''} ${i === grows ? 'grows' : ''}`} aria-sort={at === k ? (way === 'up' ? 'ascending' : 'descending') : undefined}>
            {c.title && <button className={c.about ? 'known' : undefined} title={c.about} onClick={() => sortBy(k)}>{c.title}</button>}</th>); })}</tr></thead>}
        <tbody>{rows.map((r) => (
          <tr key={r.id} data-row={r.id} className={`${r.name ? 'name' : ''} ${r.inside ? 'inside' : ''} ${r.total ? 'total' : ''} ${r.lead ? 'lead' : ''}`} aria-selected={r.name ? picked(r.name) : undefined} onClick={r.name && (() => pick(r.name!))}>
            {shown.map((k, i) => { const c = shape.columns[k]; const cell = r.cells[k]; return (
              <td key={c.key} className={`${c.left ? 'left' : ''} ${i === grows ? 'grows' : ''} ${dress(cell)}`} style={cell.as === 'heat' && cell.n !== null ? { ['--share' as string]: `${Math.round(Math.min(1, Math.abs(cell.n) / cell.most) * 100)}%` } : undefined} title={cell.as === 'text' && cell.text.length > c.wide && !(hide && c.amount) ? cell.text : undefined}>
                <Inside cell={cell} column={c} rem={rem} zero={zero[k]} hide={hide} />{i === 0 && r.mark && <Mark text={r.mark} most={beside(cell)} />}</td>); })}
          </tr>))}</tbody>
      </table>
    </div>
  );
}
