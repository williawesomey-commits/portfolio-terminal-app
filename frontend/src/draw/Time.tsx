import { createSeriesMarkers, LineSeries, LineStyle, LineType, TickMarkType, type IChartApi, type IPriceLine, type ISeriesApi, type SeriesType, type Time } from 'lightweight-charts';
import { useEffect, useRef, type DependencyList, type RefObject } from 'react';
import { newYorkOffset, type YMD } from '../charts/calendar';
import { clearStart, createDatedChart } from '../charts/dates';
import { DrawingController } from '../charts/drawingController';
import { LinkGroup } from '../charts/link';
import { PriceChart } from '../charts/priceChart';
import { TimeMap } from '../charts/timeMap';
import { change, equal } from '../data/change';
import { DOTS, isoDate, marked, month, shortDate, write } from '../data/format';
import type { Bar, Frame, Lines as LinesShape, Point, Price as PriceShape } from '../data/shapes';
import { clearOf, css, dress as dressed, pointed, small, stroke } from './dress';
import { Marks, type Tag } from './marks';
import type { DrawProps } from './props';
import { linesOf, listen } from './savedLines';
import { told as toldOf } from './told';

/** Every chart on the page marks the same moment, whatever its interval. Only the chart you drag moves. */
const crosshairs = new LinkGroup({ crosshair: true, range: false });

const TIMEFRAME = { '1m': '1m', '5m': '5m', '1h': '1h', Day: '1D', Week: '1W' } as const;
/** The room each bar gets at first, as a multiple of body text, and the fewest worth showing. Within a day a line gets what candles get, so a ratio under a price covers the same hours. */
const CANDLE: Record<Frame, [number, number]> = { '1m': [0.5, 60], '5m': [0.24, 78], '1h': [0.36, 56], Day: [0.5, 42], Week: [0.36, 52] };
const LINE: Record<Frame, [number, number]> = { ...CANDLE, Day: [0.13, 126], Week: [0.26, 78] };

const daily = (f: Frame): boolean => f === 'Day' || f === 'Week';

function newYork(t: number): { day: string; clock: string } {
  const d = new Date((t + newYorkOffset(t)) * 1000).toISOString();
  return { day: shortDate(d.slice(0, 10)), clock: d.slice(11, 16) };
}
/** A moment in words. The year shows only when it isn't the chart's latest one. */
const when = (t: number, f: Frame, last: number): string => {
  if (!daily(f)) return `${newYork(t).day} ${newYork(t).clock}`;
  const d = isoDate(t);
  return d.slice(0, 4) === isoDate(last).slice(0, 4) ? shortDate(d) : `${shortDate(d)}, ${d.slice(0, 4)}`;
};

/** Month names and full dates on the axis, never a bare day number. */
const tick = (f: Frame) => (time: Time, type: TickMarkType): string | null => {
  const t = time as number;
  if (!daily(f)) return type >= TickMarkType.Time ? newYork(t).clock : type === TickMarkType.DayOfMonth ? newYork(t).day : null;
  const d = isoDate(t);
  return type === TickMarkType.Year ? d.slice(0, 4) : type === TickMarkType.Month ? month(d) : shortDate(d);
};

function dress(chart: IChartApi, frame: Frame, rem: number, last: () => number): void {
  dressed(chart, rem);
  chart.applyOptions({
    handleScale: { mouseWheel: true, axisDoubleClickReset: true }, handleScroll: { mouseWheel: true },
    timeScale: { timeVisible: !daily(frame), secondsVisible: false, lockVisibleTimeRangeOnResize: true, tickMarkFormatter: tick(frame) },
    localization: { timeFormatter: (t: Time) => when(t as number, frame, last()) },
  });
}

/** A chart that is on screen. New numbers go into it, and it is only made again for another ticker, interval, size or theme. */
interface Drawn<S> { update(shape: S): void; stop(): void }

/**
 * Makes a chart, and passes it whatever changes. `again` holds what it has to be made again for.
 * A chart takes the latest numbers once a picture, however fast they come. The library shows a range it was given only at its
 * next picture, so a second change before that would start from where the chart no longer is.
 */
function useChart<S>(shape: S, make: (element: HTMLElement) => Drawn<S>, again: DependencyList): RefObject<HTMLDivElement | null> {
  const host = useRef<HTMLDivElement>(null);
  const live = useRef<Drawn<S> | null>(null);
  useEffect(() => {
    if (!host.current) return;
    const drawn = (live.current = make(host.current));
    return () => { live.current = null; drawn.stop(); };
  }, again);
  const due = useRef<{ shape: S; frame: number } | null>(null);
  useEffect(() => {
    if (due.current) { due.current.shape = shape; return; }
    due.current = { shape, frame: requestAnimationFrame(() => { const { shape: latest } = due.current!; due.current = null; live.current?.update(latest); }) };
  }, [shape]);
  useEffect(() => () => { if (due.current) cancelAnimationFrame(due.current.frame); due.current = null; }, []);
  return host;
}

/** Puts a whole new list of bars in a chart, and leaves it on the dates it showed. At the latest bar, it stays at the latest bar. */
function swapped(chart: IChartApi, map: TimeMap, swap: () => void): void {
  const scale = chart.timeScale();
  const range = scale.getVisibleLogicalRange();
  if (!range || !map.length) return swap();
  const [count, first] = [map.length, Math.round(range.from)];
  const left = map.momentAt(first);
  swap();
  if (!map.length) return;
  const by = range.to >= count - 1 ? map.length - count : map.indexOf(left, 'floor')! - first;
  scale.setVisibleLogicalRange({ from: range.from + by, to: range.to + by });
}

const SETTLE = 140;

/**
 * Shows as many bars as there is room for, until you move the chart yourself. A double-click puts it back.
 * While its widget is being resized, every bar keeps its width and the latest keeps its place: history only
 * appears or goes on the left. Once that stops, the chart glides the last bit to a clear start.
 */
function framed(element: HTMLElement, chart: IChartApi, times: () => readonly number[], frame: Frame, [space, fewest]: [number, number], rem: number, after: () => number): { added: () => void; stop: () => void } {
  const scale = chart.timeScale();
  let mine = true;
  /** The width of a bar when the chart last came to rest. Zero until it has been drawn. */
  let bar = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let gliding = 0;
  const room = (wide: number): { from: number; to: number } => {
    const each = Math.min(wide, scale.width() / fewest);
    const to = times().length - 1 + (after() * rem) / each;
    return { from: Math.max(0, to + 1 - scale.width() / each), to };
  };
  const stop = () => { clearTimeout(timer); cancelAnimationFrame(gliding); gliding = 0; };
  const rest = (slowly: boolean) => {
    if (!mine || scale.width() <= 0) return;
    const { from, to } = room(space * rem);
    // A hair past the bar, because the library rounds the first one down and would let the cut date back in.
    const goal = { from: clearStart(times(), Math.round(from), frame, scale.width() / (to + 1 - from), small(rem)) + 0.001, to };
    const was = (slowly && scale.getVisibleLogicalRange()) || goal;
    const start = performance.now();
    const step = (t: number) => {
      const left = was === goal ? 0 : (1 - Math.min(1, Math.max(0, t - start) / SETTLE)) ** 3;
      const now = { from: goal.from + (was.from - goal.from) * left, to: goal.to + (was.to - goal.to) * left };
      bar = scale.width() / (now.to - now.from + 1);
      scale.setVisibleLogicalRange(now);
      gliding = left > 0 && mine ? requestAnimationFrame(step) : 0;
    };
    step(start);
  };
  const resized = () => {
    stop();
    if (!mine || scale.width() <= 0) return;
    if (!bar) return rest(false);
    scale.setVisibleLogicalRange(room(bar));
    timer = setTimeout(rest, SETTLE, !matchMedia('(prefers-reduced-motion: reduce)').matches);
  };
  const moved = (e: Event) => { if ((e as PointerEvent).buttons) mine = false; };
  const back = () => { mine = true; stop(); rest(false); };
  // The library zooms and slides by itself, and nothing of ours comes between. This only hears that you moved the chart, and
  // turns the library's own setting while ⌘ is held: then the date under the pointer stays put instead of the right edge.
  let held = false;
  const swiped = (e: WheelEvent) => {
    mine = false;
    stop();
    if (held !== e.metaKey) scale.applyOptions({ rightBarStaysOnScroll: !(held = e.metaKey) });
  };
  element.addEventListener('wheel', swiped, { capture: true, passive: true });
  element.addEventListener('pointermove', moved, { capture: true });
  element.addEventListener('dblclick', back);
  // The right edge stays put in a zoom, as on TradingView. Half a pixel a bar is the library's own limit, and TradingView's.
  scale.applyOptions({ lockVisibleTimeRangeOnResize: false, rightBarStaysOnScroll: true, minBarSpacing: 0.5 });
  scale.subscribeSizeChange(resized);
  rest(false);
  return {
    // The library moves the chart along by itself. Only a glide is still on its way to where the last bar was.
    added: () => { if (gliding) { stop(); rest(false); } },
    stop: () => {
      stop();
      element.removeEventListener('wheel', swiped, { capture: true });
      element.removeEventListener('pointermove', moved, { capture: true });
      element.removeEventListener('dblclick', back);
      scale.unsubscribeSizeChange(resized);
    },
  };
}

const LEVEL = { bad: '--bad', warn: '--limit', todo: '--soft', ok: '--soft', none: '--soft' } as const;

/** What a price chart has to be made again for. */
const kindOf = ({ name, frame, bars }: PriceShape): string => `${name.symbol} ${name.idea ?? ''} ${frame} ${bars ? 'candles' : 'line'}`;

function drawPrice(element: HTMLElement, id: string, first: PriceShape, rem: number, on: Pick<DrawProps<PriceShape>, 'read' | 'placed'>): Drawn<PriceShape> & { draw: () => void } {
  const { frame } = first;
  let shape = first;
  /** Every bar on the chart. It holds on to the oldest ones when the source lets go of them, so that nothing moves by itself. */
  const list: (Bar | Point)[] = [...(shape.bars ?? shape.points!)];
  const last = () => list[list.length - 1].time;
  const times = () => list.map((p) => p.time);
  const candles = shape.bars ? new PriceChart(element, { timeframe: TIMEFRAME[frame], bars: shape.bars }) : null;
  const chart = candles?.chart ?? createDatedChart(element, { autoSize: true }, !daily(frame));
  const map = candles?.map ?? new TimeMap(TIMEFRAME[frame], times());
  dress(chart, frame, rem, last);
  const written = () => ({ type: 'price' as const, precision: shape.places, minMove: 10 ** -shape.places });
  const dot = (p: Point) => ({ time: p.time as never, value: p.value });
  let series: ISeriesApi<SeriesType>;
  if (candles) {
    const [up, down] = [css('--up-fill'), css('--down-fill')];
    candles.series.applyOptions({ upColor: up, downColor: down, wickUpColor: up, wickDownColor: down, lastValueVisible: false, priceFormat: written() });
    series = candles.series;
  } else {
    series = chart.addSeries(LineSeries, { color: css('--line-0'), lineWidth: stroke(), lastValueVisible: false, priceLineVisible: false, priceFormat: written() });
    series.setData((list as Point[]).map(dot));
  }

  // The label and its dotted line take today's colour, so they always agree with the change in the title.
  const lastColour = () => { const sign = shape.change?.sign ?? 0; return sign > 0 ? '--up-tag' : sign < 0 ? '--down-tag' : '--tag'; };
  const lineNow = () => ({ price: shape.last, color: css(lastColour()) });
  const lastLine = series.createPriceLine({ lineWidth: 1, lineStyle: LineStyle.SparseDotted, axisLabelVisible: false, title: '', ...lineNow() });
  let limits: IPriceLine[] = [];
  const limit = () => {
    limits.forEach((l) => series.removePriceLine(l));
    limits = shape.levels.map((l) => series.createPriceLine({ price: l.price, color: css(LEVEL[l.level]), lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: '' }));
  };
  limit();
  const say = (n: number) => write(n, 'price', shape.places);
  // The library keeps the numbers it has written, so it is told again whenever a tag moves.
  const number = () => chart.applyOptions({ localization: { tickmarksPriceFormatter: clearOf(series, [shape.last, ...shape.levels.map((l) => l.price)], say, rem) } });
  number();
  if (daily(frame)) series.applyOptions({
    // Bring a limit into view when it is close enough not to flatten the prices.
    autoscaleInfoProvider: (original: () => { priceRange: { minValue: number; maxValue: number } | null } | null) => {
      const got = original();
      if (!got?.priceRange || !shape.levels.length) return got;
      const { minValue: a, maxValue: b } = got.priceRange;
      const [low, high] = [Math.min(a, ...shape.levels.map((l) => l.price * 0.996)), Math.max(b, ...shape.levels.map((l) => l.price * 1.004))];
      return high - low > (b - a) * 2.6 ? got : { ...got, priceRange: { minValue: low, maxValue: high } };
    },
  });
  let trades: (PriceShape['trades'][number] & { at: number })[] = [];
  const arrows = createSeriesMarkers(series, [], { zOrder: 'top' });
  const trade = () => {
    trades = shape.trades.flatMap((t) => { const at = map.indexOf({ date: t.date as YMD, ts: null }, 'floor'); return at === null || at < 0 || at >= list.length ? [] : [{ ...t, at }]; });
    arrows.setMarkers(trades.map((t) => ({ time: map.timeAt(t.at) as Time, position: t.side === 'buy' ? 'belowBar' as const : 'aboveBar' as const, shape: t.side === 'buy' ? 'arrowUp' as const : 'arrowDown' as const, color: css('--ink'), size: 0.7 })));
  };
  trade();

  /** The bar being read out, by its time. */
  let told: number | null = null;
  /** Writes one bar out for the title bar. A chart that only follows another's crosshair does this too. */
  const tell = (index: number | null) => {
    const p = index === null ? undefined : list[index];
    told = p?.time ?? null;
    if (!p) return on.read(null);
    const traded = trades.find((t) => t.at === index);
    on.read(`${when(p.time, frame, last())}   ${toldOf(p, say)}${traded ? `   ${traded.side === 'buy' ? 'Bought' : 'Sold short'}` : ''}`);
  };
  let index = new Map(list.map((p, k) => [p.time, k]));
  chart.subscribeCrosshairMove((m) => tell(m.time === undefined ? null : index.get(m.time as number) ?? null));
  // Room on the right for half a date, so the last one on the axis is never cut, or for the name of a limit, so it never covers the days that reach it.
  const room = () => (shape.levels.some((l) => daily(frame) || Math.abs(l.price / shape.last - 1) < 0.015) ? 4.4 : 1.7);
  const view = framed(element, chart, times, frame, (candles ? CANDLE : LINE)[frame], rem, room);
  const tags = (): Tag[] => [
    { price: shape.last, text: say(shape.last), colour: lastColour() },
    ...shape.levels.map((l) => ({ price: l.price, text: say(l.price), colour: l.level === 'bad' ? '--down-tag' : '--limit-tag', name: l.label })),
    ...pen.lines.flatMap(({ drawing: d }) => (d.tool === 'horizontal-line' ? [{ price: d.points[0].price, text: say(d.points[0].price), colour: '--ink' }] : [])),
  ];
  crosshairs.add({ ...(candles?.linked(id) ?? { id, chart, series, map, element, valueAt: (i) => (list[i] as Point | undefined)?.value ?? null }), marked: (i) => { const p = i === null ? undefined : list[i]; marks.follow(i, p ? ('open' in p ? p.close : p.value) : null); tell(i); } });
  const pen = new DrawingController({ chart, series, element, map: () => map, symbol: shape.name.symbol, timeframe: TIMEFRAME[frame], store: linesOf(id, shape.name.symbol, css('--ink')), color: css('--ink'), width: 1.5, onPlaced: on.placed });
  const deaf = listen(id, shape.name.symbol, () => pen.refresh());
  const marks = new Marks({ chart, rem, tags, date: (i) => marked(map.momentAt(i)), price: say, plus: true });
  series.attachPrimitive(marks);
  const unpoint = pointed(element, (on) => marks.show(on));
  /** The plus draws a level line. Before anything else hears of the press, or it would also move the chart. */
  const press = (e: PointerEvent) => {
    const box = element.getBoundingClientRect();
    const price = e.button === 0 ? marks.plusAt(e.clientX - box.left, e.clientY - box.top) : null;
    if (price === null) return;
    e.stopPropagation();
    pen.addLevel(Number(price.toFixed(shape.places)));
  };
  element.addEventListener('pointerdown', press, { capture: true });

  /** One bar at the end: the last one again, or the next. */
  const put = (p: Bar | Point) => {
    const at = p.time === last() ? list.length - 1 : list.length;
    list[at] = p;
    index.set(p.time, at);
    if (candles) return candles.update(p as Bar);
    map.append(p.time);
    series.update(dot(p as Point));
  };
  const swap = (all: readonly (Bar | Point)[]) => swapped(chart, map, () => {
    list.splice(0, list.length, ...all);
    index = new Map(list.map((p, k) => [p.time, k]));
    if (candles) return candles.replace(all as readonly Bar[]);
    map.replace(times());
    series.setData((list as Point[]).map(dot));
  });
  const update = (next: PriceShape) => {
    if (next === shape) return;
    const was = shape;
    shape = next;
    const count = list.length;
    const bars = shape.bars ?? shape.points!;
    const news = change(list, bars);
    if (news === 'all') swap(bars); else news?.next.forEach(put);
    const added = list.length > count;
    if (added) view.added();

    const levels = !equal(was.levels, shape.levels);
    const [places, moved] = [was.places !== shape.places, was.last !== shape.last || was.change?.sign !== shape.change?.sign];
    if (places) series.applyOptions({ priceFormat: written() });
    if (moved) lastLine.applyOptions(lineNow());
    if (levels) limit();
    if (places || moved || levels) number();
    if (news === 'all' || added || !equal(was.trades, shape.trades)) trade();
    if (told !== null) tell(index.get(told) ?? null);
    crosshairs.refresh();
  };
  return { update, draw: () => pen.startTrendLine(), stop: () => { deaf(); view.stop(); unpoint(); element.removeEventListener('pointerdown', press, { capture: true }); crosshairs.remove(id); pen.destroy(); chart.remove(); } };
}

export function Price({ shape, id, rem, look, read, pen, placed }: DrawProps<PriceShape>) {
  const on = useRef({ read, placed });
  on.current = { read, placed };
  const empty = !(shape.bars ?? shape.points)?.length;
  const host = useChart(shape, (element) => {
    const drawn = drawPrice(element, id, shape, rem, { read: (t) => on.current.read(t), placed: () => on.current.placed() });
    pen.current = drawn.draw;
    return { update: drawn.update, stop: () => { pen.current = null; drawn.stop(); on.current.read(null); } };
  }, [kindOf(shape), id, rem, look, empty, pen]);
  return empty ? <p className="empty">{shape.empty ?? (shape.name.symbol ? `No prices here for ${shape.name.symbol}` : 'Nothing is picked')}</p> : <div className="chart" ref={host} />;
}

/** The line that covers the most days. It sets the days across, and what the crosshair follows. */
const longestOf = ({ lines }: LinesShape): number => lines.reduce((best, l, k) => (l.points.length > lines[best].points.length ? k : best), 0);
/** What a chart of lines has to be made again for. */
const linesKind = (shape: LinesShape): string => JSON.stringify([shape.style, longestOf(shape), shape.lines.map((l) => [l.label, l.colour, l.steps, l.points.length > 0])]);

function drawLines(element: HTMLElement, id: string, first: LinesShape, rem: number, read: (t: string | null) => void, main: number, hide: boolean): Drawn<LinesShape> {
  let shape = first;
  const chart = createDatedChart(element, { autoSize: true });
  const last = () => Math.max(...shape.lines.map((l) => l.points[l.points.length - 1]?.time ?? 0));
  dress(chart, 'Day', rem, last);
  const mine = hide && shape.style === 'money';
  const say = (v: number) => (mine ? DOTS : write(v, shape.style, shape.style === 'percent' ? 1 : 0));
  const several = shape.lines.length > 1;
  // Several lines have several heights, so the pointer marks only the day. The title gives every value.
  chart.applyOptions({ localization: { priceFormatter: say }, timeScale: { fixLeftEdge: true, fixRightEdge: true } });
  const dot = (p: Point) => ({ time: p.time as never, value: p.value });
  const drawn = shape.lines.map((l, k) => {
    const s = chart.addSeries(LineSeries, { color: css(`--line-${l.colour}`), lineWidth: stroke(k === main), lineType: l.steps ? LineType.WithSteps : LineType.Simple, priceLineVisible: false, lastValueVisible: false, crosshairMarkerRadius: 3 });
    s.setData(l.points.map(dot));
    return s;
  });
  const end = (l: LinesShape['lines'][number]) => l.points[l.points.length - 1].value;
  const long = longestOf(shape);
  const longest = () => shape.lines[long].points;
  const zero = shape.style === 'percent' && longest().length > 1 ? chart.addSeries(LineSeries, { color: css('--cross'), lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, autoscaleInfoProvider: () => null }) : null;
  // Zero ends where the lines do, so the ground behind a name never cuts it.
  const level = () => zero?.setData([longest()[0], longest()[longest().length - 1]].map((p) => dot({ time: p.time, value: 0 })));
  level();
  zero?.setSeriesOrder(0);
  // Hidden amounts leave the axis blank. Ten rows of dots say nothing.
  const number = () => chart.applyOptions({ localization: { tickmarksPriceFormatter: clearOf(drawn[0], shape.lines.flatMap((l) => (l.points.length ? [end(l)] : [])), mine ? () => '' : say, rem) } });
  number();
  const fit = () => chart.timeScale().fitContent();
  fit();
  const valued = () => shape.lines.map((l) => new Map(l.points.map((p) => [p.time, p.value])));
  let values = valued();
  let told: number | undefined;
  const tell = (time: number | undefined) => {
    told = time;
    const got = time === undefined ? [] : shape.lines.flatMap((l, k) => { const v = values[k].get(time); return v === undefined ? [] : [`${l.label} ${say(v)}`]; });
    read(got.length ? `${when(time!, 'Day', last())}   ${got.join('   ')}` : null);
  };
  chart.subscribeCrosshairMove((m) => tell(m.time as number | undefined));
  const days = () => longest().map((p) => p.time);
  const map = new TimeMap('1D', days());
  crosshairs.add({ id, chart, series: drawn[long], map, element, valueAt: (i) => longest()[i]?.value ?? null, marked: (i) => { marks.follow(i, i === null ? null : longest()[i]?.value ?? null); tell(i === null ? undefined : longest()[i]?.time); } });
  const pass = (e: WheelEvent) => e.stopPropagation();
  element.addEventListener('wheel', pass, { capture: true, passive: true });
  element.addEventListener('dblclick', fit);
  // Each line is named where it ends, so nobody has to match colours to a key.
  const marks = new Marks({ chart, rem, tags: () => shape.lines.flatMap((l) => (l.points.length ? [{ price: end(l), text: say(end(l)), colour: `--label-${l.colour}`, name: l.label }] : [])), date: (i) => marked(map.momentAt(i)), price: several ? undefined : say });
  drawn[long].attachPrimitive(marks);
  const unpoint = pointed(element, (on) => marks.show(on));

  const update = (next: LinesShape) => {
    if (next === shape) return;
    const was = shape;
    shape = next;
    const before = was.lines[long].points;
    const redraw = () => shape.lines.forEach((l, k) => {
      const news = change(was.lines[k].points, l.points);
      // The same days with another last value. Anything else is a whole new line, because a chart of one month never shows a day more.
      if (news && news !== 'all' && !news.gone && l.points.length === was.lines[k].points.length) drawn[k].update(dot(news.next[0]));
      else if (news) drawn[k].setData(l.points.map(dot));
    });
    if (equal(before.map((p) => p.time), days())) redraw();
    else {
      const swap = () => { map.replace(days()); redraw(); level(); };
      const seen = chart.timeScale().getVisibleLogicalRange();
      // Every day was in view, so every day still is.
      if (!seen || (seen.from < 1 && seen.to > before.length - 2)) { swap(); fit(); } else swapped(chart, map, swap);
    }
    number();
    marks.update();
    values = valued();
    if (told !== undefined) tell(told);
    crosshairs.refresh();
  };
  return { update, stop: () => { unpoint(); element.removeEventListener('wheel', pass, { capture: true }); element.removeEventListener('dblclick', fit); crosshairs.remove(id); chart.remove(); } };
}

export function Lines({ shape, id, rem, look, hide, read, picked }: DrawProps<LinesShape>) {
  const say = useRef(read);
  say.current = read;
  const main = shape.lines.findIndex((l) => picked(l.name));
  const drawable = shape.lines.some((l) => l.points.length > 1);
  const host = useChart(shape, (element) => {
    const drawn = drawLines(element, id, shape, rem, (t) => say.current(t), main, hide);
    return { update: drawn.update, stop: () => { drawn.stop(); say.current(null); } };
  }, [linesKind(shape), id, rem, look, main, hide, drawable]);
  return drawable ? <div className="chart" ref={host} /> : <p className="empty">{shape.empty ?? (shape.lines.length ? 'Nothing recorded yet' : 'Add a ticker or a ratio')}</p>;
}
