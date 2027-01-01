import { useEffect, useSyncExternalStore, type PointerEvent } from 'react';
import { cad, veil, write } from '../data/format';
import type { Falls as FallsShape, Losses as LossesShape, Row, Table as TableShape } from '../data/shapes';
import { small } from './dress';
import type { DrawProps } from './props';
import { Table } from './Table';

/** The market move being pointed at, in percent. Every widget about the fall shows the same one, and a fall of 10% when nobody points. */
const REST = -10;
let at = REST;
const told = new Set<() => void>();
const setMove = (m: number | null): void => { at = m ?? REST; told.forEach((l) => l()); };
const useMove = (): number => useSyncExternalStore((l) => (told.add(l), () => void told.delete(l)), () => at);

const moved = (m: number): string => `${m < 0 ? '−' : m > 0 ? '+' : ''}${Math.abs(m).toFixed(1)}%`;
const nearest = (moves: readonly number[], m: number): number => moves.reduce((best, x, k) => (Math.abs(x - m) < Math.abs(moves[best] - m) ? k : best), 0);

/** Market move across, change in the account up: the form the broker's own risk tool uses. What it adds is where the cushion above margin runs out. */
export function Falls({ shape: { curve, worth, gone, market }, size, rem, hide, read }: DrawProps<FallsShape>) {
  const move = useMove();
  const share = (v: number): string => write((v / worth) * 100, 'percent', 1);
  const [low, high] = [curve[0]?.move, curve[curve.length - 1]?.move];
  const now = curve[nearest(curve.map((p) => p.move), move)];
  useEffect(() => { read(now ? veil(`${moved(now.move)}   ${cad(now.change, true)}   ${share(now.change)} of the account`, hide) : null); }, [now, hide]);
  useEffect(() => () => read(null), []);
  if (!now) return <p className="empty">No data</p>;
  const font = small(rem);
  const box = { l: 1 * rem, r: size.w - 4.4 * rem, t: 1.2 * rem, b: size.h - 2.3 * rem };
  const values = curve.map((p) => (p.change / worth) * 100);
  const [least, most] = [Math.min(...values) * 1.04, Math.max(...values) * 1.08];
  const x = (m: number): number => box.l + ((m - low) / (high - low)) * (box.r - box.l);
  const y = (v: number): number => box.t + ((most - v) / (most - least)) * (box.b - box.t);
  const point = (e: PointerEvent<SVGSVGElement>) => { const px = e.clientX - e.currentTarget.getBoundingClientRect().left; setMove(Math.round(Math.max(low, Math.min(high, low + ((px - box.l) / (box.r - box.l)) * (high - low))) * 2) / 2); };
  const step = (most - least) / Math.max(2, (box.b - box.t) / (3.6 * rem)) > 10 ? 20 : 10;
  const ups = Array.from({ length: 20 }, (_, k) => (k - 12) * step).filter((v) => v > least && v < most);
  const ten = curve[nearest(curve.map((p) => p.move), REST)];
  return (
    <svg className="fall" width={size.w} height={size.h} style={{ fontSize: font }} role="img" aria-label={`A ${Math.abs(ten.move)}% fall costs ${share(ten.change)} of the account.${gone ? ` The cushion is gone at ${moved(gone.move)}.` : ''}`} onPointerMove={point} onPointerLeave={() => setMove(null)}>
      {ups.map((v) => <g key={v}><line className={v === 0 ? 'zero' : 'grid'} x1={box.l} x2={box.r} y1={y(v)} y2={y(v)} /><text className="axis" x={box.r + 0.9 * rem} y={y(v) + font * 0.34}>{v < 0 ? '−' : v > 0 ? '+' : ''}{Math.abs(v)}%</text></g>)}
      {Array.from({ length: Math.floor((high - low) / 5) + 1 }, (_, k) => low + k * 5).map((m) => <text key={m} className={`axis ${m === low ? '' : 'mid'}`} x={m === low ? x(m) - 0.4 * rem : x(m)} y={size.h - 0.8 * rem}>{m === 0 ? `${market} unchanged` : `${m < 0 ? '−' : '+'}${Math.abs(m)}%`}</text>)}
      {gone && <line className="edge" x1={x(gone.move)} x2={x(gone.move)} y1={box.t} y2={box.b} />}
      <path className="curve" d={curve.map((p, k) => `${k ? 'L' : 'M'}${x(p.move).toFixed(1)} ${y(values[k]).toFixed(1)}`).join('')} />
      {gone && <circle className="edge-dot" cx={x(gone.move)} cy={y((gone.change / worth) * 100)} r={0.36 * rem} />}
      <line className="cross" x1={x(now.move)} x2={x(now.move)} y1={box.t} y2={box.b} /><circle className="dot" cx={x(now.move)} cy={y((now.change / worth) * 100)} r={0.36 * rem} />
      {gone && <text className="edge-name" x={x(gone.move) + 0.7 * rem} y={box.b - 0.8 * rem}>Cushion gone at {moved(gone.move)}</text>}
    </svg>
  );
}

/** Who loses what at that same move. */
export function Losses(props: DrawProps<LossesShape>) {
  const { basis, worth, ideas, moves } = props.shape;
  const move = useMove();
  const k = nearest(moves, move);
  const some = moves.length > 0;
  useEffect(() => { props.read(some ? `At ${moved(moves[k])}` : null); }, [k, some]);
  useEffect(() => () => props.read(null), []);
  const all = some ? ideas.map((i) => ({ ...i, v: i.changes[k] })).sort((a, b) => a.v - b.v) : [];
  const most = Math.max(...all.map((r) => Math.abs(r.v)));
  const cells = (name: string, v: number, bar: boolean): Row['cells'] => [{ as: 'text', text: name }, bar ? { as: 'bar', n: v, most, toned: true } : { as: 'text', text: '' }, { as: 'number', n: v, style: 'change', toned: true }, { as: 'number', n: (v / worth) * 100, style: 'percent', places: 1, toned: true }];
  const shape: TableShape = {
    kind: 'table', basis, empty: 'No data',
    columns: [{ key: 'name', title: 'Idea', wide: 12, keep: 1, left: true }, { key: 'bar', title: '', wide: 14, keep: 2, grow: true }, { key: 'loss', title: 'C$', wide: 8, keep: 1 }, { key: 'share', title: 'Of account', wide: 9, keep: 3 }],
    rows: all.length ? [...all.map((r): Row => ({ id: r.id, name: r.name, cells: cells(r.label, r.v, true) })), { id: 'total', total: true, cells: cells('Account', all.reduce((t, r) => t + r.v, 0), false) }] : [],
  };
  return <Table {...props} shape={shape} />;
}
