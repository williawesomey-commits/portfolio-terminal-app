import type { IChartApi, ISeriesApi, LogicalRange, MouseEventParams, SeriesType, Time, UTCTimestamp } from 'lightweight-charts';
import { barEnd, isIntraday, TIMEFRAMES, type TimeMap } from './timeMap';

export interface LinkedChart {
  id: string;
  chart: IChartApi;
  series: ISeriesApi<SeriesType>;
  /** A new bar has to be in here before the chart gets it. */
  map: TimeMap;
  element: HTMLElement;
  /** The price to put the crosshair on, or null where there is no bar. */
  valueAt(index: number): number | null;
  /** Told which bar the group marks on this chart, because the library only reports the chart under the pointer. */
  marked?(index: number | null): void;
}

export interface Range {
  from: number;
  to: number;
}

const rank = (map: TimeMap): number => TIMEFRAMES.indexOf(map.tf);

/** The bar on `to` for a bar on `from`, or null to clear the crosshair. */
export function mapCrosshair(from: TimeMap, to: TimeMap, logical: number): number | null {
  if (from.length === 0 || to.length === 0) return null;
  const index = Math.round(logical);
  if (rank(to) >= rank(from)) {
    const hit = to.indexOf(from.momentAt(index));
    return hit !== null && hit >= 0 && hit < to.length ? hit : null;
  }
  // A longer bar holds many shorter ones. Its close is the last of them that has traded.
  const last = Math.min(to.indexOf(barEnd(from, index), 'floor')!, to.length - 1);
  if (last < 0) return null;
  // A week can run on into the next month, so its stamp may be in either one. Go by where it ends,
  // except for a month that has not begun: the week in progress will reach it, but has not yet.
  const reach = index < from.length ? barEnd(to, last) : to.momentAt(last);
  return from.indexOf(reach, 'floor')! >= index ? last : null;
}

/** The shorter bars inside one longer bar: the index of the first, and how many. */
function inside(long: TimeMap, index: number, short: TimeMap): { first: number; count: number } {
  const first = short.indexOf(barEnd(long, index - 1), 'floor')! + 1;
  return { first, count: Math.max(1, short.indexOf(barEnd(long, index), 'floor')! + 1 - first) };
}

/** Map the left edge of a bar, plus a fraction of its width. */
function mapEdge(from: TimeMap, to: TimeMap, edge: number): number {
  const index = Math.floor(edge);
  const part = edge - index;
  if (rank(to) < rank(from)) {
    const { first, count } = inside(from, index, to);
    return first + part * count;
  }
  const long = to.indexOf(from.momentAt(index), 'floor')!;
  const { first, count } = inside(to, long, from);
  return long + (index - first + part) / count;
}

/** The same dates on another chart, or null when minutes would have to follow days. */
export function mapRange(from: TimeMap, to: TimeMap, r: Range): Range | null {
  if (isIntraday(from.tf) !== isIntraday(to.tf) || from.length === 0 || to.length === 0) return null;
  if (from.tf === to.tf) {
    const shift = (n: number) => to.indexOf(from.momentAt(Math.floor(n)), 'floor')! + (n - Math.floor(n));
    return { from: shift(r.from), to: shift(r.to) };
  }
  // A range runs from the left edge of its first bar to the right edge of its last.
  const left = mapEdge(from, to, r.from);
  const right = mapEdge(from, to, r.to + 1) - 1;
  // The library refuses a range narrower than one bar.
  const middle = (left + right) / 2;
  return left <= right ? { from: left, to: right } : { from: middle, to: middle };
}

interface Member {
  linked: LinkedChart;
  /**
   * Set for a frame after this group gives the chart a range, so that the range arriving is not
   * mistaken for the user's own scroll. The numbers would not tell: a chart shows as much of a
   * range as it can, which may be more or less than it was given.
   */
  landing: 'coming' | 'landed' | null;
  /** What the chart showed, and how many bars it had, when its range last changed. */
  view: Range | null;
  bars: number;
  detach(): void;
}

const near = (a: Range | null, b: Range): boolean =>
  a !== null && Math.abs(a.from - b.from) < 1e-6 && Math.abs(a.to - b.to) < 1e-6;

/**
 * Keeps charts on the same dates. The chart under the pointer sends its crosshair, and the chart
 * last scrolled by hand sends its range. There is one of each, so charts never echo each other.
 * Remove a chart from the group before removing it from the page.
 */
export class LinkGroup {
  private readonly members = new Map<string, Member>();
  private readonly crosshair: boolean;
  private readonly range: boolean;
  /** The chart under the pointer, or the last one that was. */
  private active: string | null = null;
  /**
   * The chart last scrolled by hand, among minutes (true) and among days (false). Not simply the
   * active one: a chart that cannot zoom in as far as the rest would then widen them all just
   * because the pointer rests on it.
   */
  private readonly leaders = new Map<boolean, string>();
  /** Bar under the pointer on the active chart. */
  private logical: number | null = null;
  private frame: number | null = null;
  /** Minutes, days or both, when their charts have to be lined up again. */
  private readonly rangesDue = new Set<boolean>();
  private crosshairDue = false;

  constructor(opts: { crosshair?: boolean; range?: boolean } = {}) {
    this.crosshair = opts.crosshair ?? true;
    this.range = opts.range ?? true;
  }

  add(c: LinkedChart): void {
    this.remove(c.id);
    // While a button is down the pointer belongs to the chart where the drag began.
    const onPointer = (e: Event) => {
      const pressed = (e as PointerEvent).buttons !== 0;
      if (e.type === 'pointerdown' || !pressed) this.activate(c.id);
      // From here on it is the user who moves this chart.
      if (c.id === this.active && (pressed || e.type === 'wheel')) member.landing = null;
    };
    const onCrosshair = (p: MouseEventParams<Time>) => {
      if (c.id !== this.active) return;
      this.logical = p.point && p.logical !== undefined ? p.logical : null;
      this.sendCrosshair();
    };
    const member: Member = {
      linked: c,
      landing: null,
      view: c.chart.timeScale().getVisibleLogicalRange(),
      bars: c.map.length,
      detach: () => {},
    };
    const family = isIntraday(c.map.tf);
    const onRange = (r: LogicalRange | null) => {
      if (!r) return;
      // The library scrolls a chart by itself when a bar arrives, by as many bars as arrived.
      const added = c.map.length - member.bars;
      const byItself = added > 0 && near(member.view, { from: r.from - added, to: r.to - added });
      member.view = { from: r.from, to: r.to };
      member.bars = c.map.length;
      // The crosshair keeps its pixel, so on a chart that has moved it now marks another date.
      if (c.id !== this.active) this.crosshairDue = true;
      if (member.landing === 'coming') {
        member.landing = 'landed';
      } else {
        if (c.id === this.active && !member.landing && !byItself) this.leaders.set(family, c.id);
        this.rangesDue.add(family);
      }
      this.schedule();
    };
    const pointerEvents = ['pointerenter', 'pointermove', 'pointerdown', 'wheel'];
    // Capture, so that this chart is active before the library handles the same event.
    const options = { capture: true, passive: true };
    pointerEvents.forEach((type) => c.element.addEventListener(type, onPointer, options));
    c.chart.subscribeCrosshairMove(onCrosshair);
    c.chart.timeScale().subscribeVisibleLogicalRangeChange(onRange);
    member.detach = () => {
      pointerEvents.forEach((type) => c.element.removeEventListener(type, onPointer, options));
      c.chart.unsubscribeCrosshairMove(onCrosshair);
      c.chart.timeScale().unsubscribeVisibleLogicalRangeChange(onRange);
    };
    this.members.set(c.id, member);
  }

  remove(id: string): void {
    const member = this.members.get(id);
    if (!member) return;
    // Nothing else would take a linked crosshair off a chart that is no longer linked.
    if (this.crosshair && id !== this.active) clear(member.linked);
    member.detach();
    this.members.delete(id);
    const family = isIntraday(member.linked.map.tf);
    if (this.leaders.get(family) === id) this.leaders.delete(family);
    if (id === this.active) this.activate(null);
  }

  /** Mark the same date again, after the prices there have changed. */
  refresh(): void {
    if (this.logical === null) return;
    this.crosshairDue = true;
    this.schedule();
  }

  destroy(): void {
    [...this.members.keys()].forEach((id) => this.remove(id));
    if (this.frame !== null) cancelAnimationFrame(this.frame);
    this.frame = null;
  }

  private activate(id: string | null): void {
    if (id === this.active) return;
    this.sendRanges();
    if (this.active !== null && this.crosshair) this.members.forEach((m) => clear(m.linked));
    this.active = id;
    this.logical = null;
  }

  private schedule(): void {
    this.frame ??= requestAnimationFrame(() => {
      this.frame = null;
      this.members.forEach((m) => (m.landing = null));
      if (this.crosshairDue) {
        this.crosshairDue = false;
        if (this.logical !== null) this.sendCrosshair();
      }
      this.sendRanges();
    });
  }

  private others(): Member[] {
    return [...this.members.values()].filter((m) => m.linked.id !== this.active);
  }

  private sendRanges(): void {
    if (this.rangesDue.size === 0) return;
    for (const family of this.rangesDue) {
      const id = this.leaders.get(family) ?? this.active;
      const source = id === null ? undefined : this.members.get(id)?.linked;
      const range = source?.chart.timeScale().getVisibleLogicalRange();
      if (!this.range || !source || !range) continue;
      for (const m of this.members.values()) {
        const target = m.linked === source ? null : mapRange(source.map, m.linked.map, range);
        if (!target) continue;
        const scale = m.linked.chart.timeScale();
        // Already there, so nothing would land. Unless an older range is still on its way.
        if (m.landing !== 'coming' && near(scale.getVisibleLogicalRange(), target)) continue;
        m.landing = 'coming';
        scale.setVisibleLogicalRange(target);
      }
    }
    this.rangesDue.clear();
    // The library applies a new range on its next frame. Asking again puts ours after it, when the
    // ranges have landed and the crosshair can follow.
    if (this.frame !== null) cancelAnimationFrame(this.frame);
    this.frame = null;
    this.crosshairDue = true;
    this.schedule();
  }

  private sendCrosshair(): void {
    const source = this.active === null ? undefined : this.members.get(this.active)?.linked;
    if (!this.crosshair || !source) return;
    for (const { linked } of this.others()) {
      const index = this.logical === null ? null : mapCrosshair(source.map, linked.map, this.logical);
      const price = index === null ? null : linked.valueAt(index);
      if (index === null || price === null || !canShow(linked, index, price)) {
        clear(linked);
      } else {
        linked.chart.setCrosshairPosition(price, linked.map.timeAt(index) as UTCTimestamp, linked.series);
        linked.marked?.(index);
      }
    }
  }
}

function clear(c: LinkedChart): void {
  c.chart.clearCrosshairPosition();
  c.marked?.(null);
}

function canShow({ chart, series }: LinkedChart, index: number, price: number): boolean {
  const view = chart.timeScale().getVisibleLogicalRange();
  // For a bar out of view the library marks the nearest visible one, which is the wrong date.
  if (!view || index < view.from - 0.5 || index > view.to + 0.5) return false;
  // Without a price scale setCrosshairPosition throws.
  return series.priceToCoordinate(price) !== null;
}
