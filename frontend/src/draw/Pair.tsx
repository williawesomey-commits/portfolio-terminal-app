import { LineSeries, LineType, TickMarkType, type Time } from 'lightweight-charts';
import { useEffect, useRef } from 'react';
import { createDatedChart } from '../charts/dates';
import { LinkGroup } from '../charts/link';
import { TimeMap } from '../charts/timeMap';
import { called, isoDate, month, write } from '../data/format';
import type { Every, Pair as Shape, Point } from '../data/shapes';
import { css, dress, pointed, stroke } from './dress';
import { Marks } from './marks';
import type { DrawProps } from './props';

/** One crosshair for every chart of the economy on the board. */
const crosshairs = new LinkGroup({ crosshair: true, range: false });

/** A month that was never published leaves a break in the line, not a guess across it. */
function runs(points: readonly Point[], months: readonly number[], every: Every): Point[][] {
  const at = new Map(months.map((t, k) => [t, k]));
  const step = every === 'quarter' ? 3 : 1;
  const out: Point[][] = [];
  points.forEach((p, k) => { if (k && at.get(p.time)! - at.get(points[k - 1].time)! === step) out[out.length - 1].push(p); else out.push([p]); });
  return out;
}

function drawPair(element: HTMLElement, id: string, shape: Shape, rem: number, read: (t: string | null) => void, roomy: () => boolean): () => void {
  const { months, target, places } = shape;
  const chart = createDatedChart(element, { autoSize: true });
  dress(chart, rem);
  const say = (v: number): string => write(v, 'price', places);
  chart.applyOptions({
    handleScale: false, handleScroll: false,
    timeScale: { tickMarkFormatter: (t: Time, type: TickMarkType) => { const d = isoDate(t as number); return type === TickMarkType.Year ? d.slice(0, 4) : month(d); } },
    localization: { timeFormatter: (t: Time) => called(t as number, 'month'), priceFormatter: say },
  });

  // Holds every month open, so a quarterly line keeps the same time axis as a monthly one.
  const ruler = chart.addSeries(LineSeries, { visible: false, lastValueVisible: false, priceLineVisible: false });
  ruler.setData(months.map((time) => ({ time: time as never })));
  /** Each line is named where it ends, and at the month you point at. */
  const labels = shape.lines.map((l) => ({ price: l.latest, shown: true }));
  const drawn = shape.lines.map((l) => {
    const steps = l.every === 'day';
    const parts = runs(l.points, months, l.every).map((points) => {
      const line = chart.addSeries(LineSeries, {
        color: css(`--line-${l.colour}`), lineWidth: stroke(), lineType: steps ? LineType.WithSteps : LineType.Simple, priceLineVisible: false, lastValueVisible: false, crosshairMarkerRadius: 3,
        // The target is always in view.
        autoscaleInfoProvider: target && ((original: () => { priceRange: { minValue: number; maxValue: number } | null } | null) => { const got = original(); return got?.priceRange ? { ...got, priceRange: { minValue: Math.min(got.priceRange.minValue, target.value), maxValue: Math.max(got.priceRange.maxValue, target.value) } } : got; }),
      });
      // A step is as wide as its month, and the latest one gets its width too, or it ends in a bare upright.
      const end = points[points.length - 1];
      line.setData((steps && end.time === months[months.length - 1] ? [...points, { ...end, time: end.time + 30 * 86_400 }] : points).map((p) => ({ time: p.time as never, value: p.value })));
      return line;
    });
    return parts;
  });
  const [first] = drawn[0];
  if (Math.min(...shape.lines.flatMap((l) => l.points.map((p) => p.value))) < 0) {
    // Zero ends where the lines do, so the ground behind a name never cuts it.
    const zero = chart.addSeries(LineSeries, { color: css('--cross'), lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, autoscaleInfoProvider: () => null });
    zero.setData([months[0], months[months.length - 1]].map((time) => ({ time: time as never, value: 0 })));
    zero.setSeriesOrder(0);
  }
  if (target) first.createPriceLine({ price: target.value, color: css('--soft'), lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: '' });
  // A number on the axis makes way for a label that would cover half of it, wherever the labels are now. The library keeps the numbers it has written, so it is told once a label has moved far enough to matter.
  const taken = (): number[] => [...labels.flatMap((l) => (l.shown ? [l.price] : [])), ...(target ? [target.value] : [])].flatMap((v) => first.priceToCoordinate(v) ?? []);
  const across = (prices: number[]): string[] => { const at = taken(); return prices.map((v) => { const y = first.priceToCoordinate(v); return y !== null && at.some((t) => Math.abs(t - y) < 1.25 * rem) ? '' : say(v); }); };
  const renumber = () => chart.applyOptions({ localization: { tickmarksPriceFormatter: (p: number[]) => across(p) } });
  let cleared: number[] = [];
  const clear = () => { const at = taken(); if (at.length === cleared.length && at.every((y, k) => Math.abs(y - cleared[k]) < 0.3 * rem)) return; cleared = at; renumber(); };
  renumber();

  // Leaves room at the end of the lines for their names.
  const scale = chart.timeScale();
  const fit = () => { const wide = scale.width(); if (wide <= 0) return; const each = (wide - 4.6 * rem) / months.length; scale.setVisibleLogicalRange({ from: 0, to: months.length - 1 + (4.2 * rem) / each }); };
  scale.subscribeSizeChange(fit);
  fit();

  /** The latest reading by then. A quarter's number stands until the next one. */
  const by = (points: readonly Point[], time: number): Point | undefined => points.findLast((p) => p.time <= time);
  const tell = (index: number | null) => {
    const time = index === null ? undefined : months[index];
    const parts = shape.lines.map((l, k) => {
      const p = time === undefined ? undefined : by(l.points, time);
      const known = p && (p.time === time || (l.every === 'quarter' && time! - p.time < 80 * 86_400)) ? p : undefined;
      labels[k] = time === undefined ? { price: l.latest, shown: true } : { price: known?.value ?? l.latest, shown: !!known };
      return `${l.label} ${known ? say(known.value) : '–'}${known && l.every === 'quarter' ? ` (${called(known.time, 'quarter').split(' ')[0]})` : ''}`;
    });
    clear();
    marks.update();
    read(time !== undefined && roomy() ? `${called(time, 'month')}   ${parts.join('   ')}` : null);
  };
  const marks = new Marks({
    chart, rem, date: (i) => (months[i] === undefined ? null : `${month(isoDate(months[i]))} '${isoDate(months[i]).slice(2, 4)}`),
    tags: () => [...shape.lines.flatMap((l, k) => (labels[k].shown ? [{ price: labels[k].price, text: say(labels[k].price), colour: `--label-${l.colour}`, name: l.label }] : [])), ...(target ? [{ price: target.value, text: say(target.value), colour: '--tag', name: target.label }] : [])],
  });
  first.attachPrimitive(marks);
  const at = new Map(months.map((t, k) => [t, k]));
  chart.subscribeCrosshairMove((m) => tell(m.time === undefined ? null : at.get(m.time as number) ?? null));
  crosshairs.add({ id, chart, series: drawn[0][drawn[0].length - 1], map: new TimeMap('1M', months), element, valueAt: (i) => by(shape.lines[0].points, months[i])?.value ?? null, marked: (i) => { marks.follow(i, 0); tell(i); } });
  const unpoint = pointed(element, (on) => marks.show(on));
  return () => { unpoint(); crosshairs.remove(id); chart.remove(); };
}

export function Pair({ shape, id, rem, look, read, size }: DrawProps<Shape>) {
  const host = useRef<HTMLDivElement>(null);
  const say = useRef({ read, wide: size.w });
  say.current = { read, wide: size.w };
  const drawable = shape.lines.length > 0 && shape.lines.every((l) => l.points.length > 0);
  useEffect(() => {
    if (!drawable) return;
    // A small chart has no room for the reading in its title bar. Its labels already give it.
    const stop = drawPair(host.current!, id, shape, rem, (t) => say.current.read(t), () => say.current.wide > 55 * rem);
    return () => { stop(); say.current.read(null); };
  }, [shape, id, rem, look, drawable]);
  return drawable ? <div className="chart" ref={host} /> : <p className="empty">No data</p>;
}
