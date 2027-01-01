import { useEffect, useMemo, useState } from 'react';
import type { Tiles as Shape } from '../data/shapes';
import { mix, textOn, tileShare } from './colour';
import type { DrawProps } from './props';

interface Laid<T> { item: T; x: number; y: number; w: number; h: number }

/** Fills a box with tiles whose areas match their sizes, keeping them close to square. */
export function treemap<T extends { size: number }>(items: readonly T[], w: number, h: number): Laid<T>[] {
  const list = items.filter((t) => t.size > 0).sort((a, b) => b.size - a.size);
  const out: Laid<T>[] = [];
  let left = list.reduce((t, i) => t + i.size, 0);
  let rest = { x: 0, y: 0, w, h };
  for (let i = 0; i < list.length;) {
    const area = (rest.w * rest.h) / left;
    const short = Math.min(rest.w, rest.h);
    let row: T[] = [];
    let sum = 0;
    let worst = Infinity;
    for (const next of list.slice(i)) {
      const side = ((sum + next.size) * area) / short;
      const ratio = Math.max(...[...row, next].map((t) => { const long = (t.size * area) / side; return Math.max(long / side, side / long); }));
      if (ratio > worst) break;
      row = [...row, next];
      sum += next.size;
      worst = ratio;
    }
    const side = (sum * area) / short;
    const across = rest.w >= rest.h;
    let along = 0;
    for (const item of row) {
      const long = (item.size * area) / side;
      out.push(across ? { item, x: rest.x, y: rest.y + along, w: side, h: long } : { item, x: rest.x + along, y: rest.y, w: long, h: side });
      along += long;
    }
    rest = across ? { ...rest, x: rest.x + side, w: rest.w - side } : { ...rest, y: rest.y + side, h: rest.h - side };
    left -= sum;
    i += row.length;
  }
  return out;
}

const css = (name: string): string => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/** The shape the tiles are arranged for. While a widget is being resized they keep their arrangement and stretch with it, and find a new one once it stops. */
function useSettled(size: { w: number; h: number }): { w: number; h: number } {
  const [settled, settle] = useState(size);
  useEffect(() => { const timer = setTimeout(settle, 140, size); return () => clearTimeout(timer); }, [size]);
  return settled;
}

export function Tiles({ shape, size, rem, look, picked, pick }: DrawProps<Shape>) {
  const at = useSettled(size);
  const laid = useMemo(() => treemap(shape.tiles, at.w, at.h), [shape.tiles, at]);
  const ink = useMemo(() => ({ none: css('--tile'), up: css('--up-tag'), down: css('--down-tag'), text: [css('--deep'), css('--paper')] }), [look]);
  return (
    <div className="tiles">
      {laid.map(({ item: t, x, y, ...tile }) => {
        const [w, h] = [(tile.w / at.w) * size.w, (tile.h / at.h) * size.h];
        const back = !t.value ? ink.none : mix(t.value > 0 ? ink.up : ink.down, ink.none, tileShare(t.value, shape.most));
        const short = h < 3.2 * rem;
        // The figure is never cut. A slim tile gives up its margins for it, then the name gives way.
        const [figure, name] = [t.text.length * 0.55 * rem, t.label.length * 0.6 * rem];
        const slim = w < figure + 1.6 * rem;
        const roomy = w >= figure + 0.5 * rem && h > 1.6 * rem;
        // Too narrow to read across, but tall enough to read upwards.
        const upright = !roomy && w > 1.5 * rem && h >= figure + 0.8 * rem;
        return (
          <button key={t.id} className={`tile ${upright ? 'upright' : `${short ? 'short' : ''} ${slim ? 'slim' : ''}`}`} aria-pressed={picked(t.name)} title={`${t.label}, ${t.text}`} onClick={() => t.name && pick(t.name)}
            style={{ left: `${(x / at.w) * 100}%`, top: `${(y / at.h) * 100}%`, width: `${(tile.w / at.w) * 100}%`, height: `${(tile.h / at.h) * 100}%`, background: back, color: textOn(back, ink.text) }}>
            {upright && <><b>{t.label}</b><span>{t.text}</span></>}{roomy && <>{(!short || w >= figure + Math.min(name, 2.4 * rem) + 1.5 * rem) && <b>{t.label}</b>}<span>{t.text}</span></>}
          </button>
        );
      })}
    </div>
  );
}
