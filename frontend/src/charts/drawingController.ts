import type { HandleScaleOptions, HandleScrollOptions, IChartApi, ISeriesApi, SeriesType } from 'lightweight-charts';
import { parseDrawing, type Anchor, type Drawing, type DrawingStore } from './drawing';
import type { Timeframe, TimeMap } from './timeMap';
import { TrendLine, type LinePart } from './trendLine';

const STYLE = { color: '#e0a458', width: 2 };
/** A press that moves less than this is a click. */
const CLICK_REACH = 4;

interface Point {
  x: number;
  y: number;
}

interface Drag {
  line: TrendLine;
  part: LinePart;
  before: Drawing;
  from: Point;
}

interface Placing {
  line: TrendLine;
  from: Point;
}

interface Options {
  chart: IChartApi;
  series: ISeriesApi<SeriesType>;
  element: HTMLElement;
  map: () => TimeMap;
  symbol: string;
  timeframe: Timeframe;
  store: DrawingStore;
  /** For new lines. Saved lines keep their own. */
  color?: string;
  width?: number;
  /** Told when a line is placed, or when placing one is given up. */
  onPlaced?: () => void;
  /** Told about each saved drawing that cannot be read. */
  onUnreadable?: (reason: string) => void;
}

/** Places, selects, drags and removes trend lines on one chart. Destroy it before the chart. */
export class DrawingController {
  private readonly drawn: TrendLine[] = [];
  private readonly page: Window;
  private selected: TrendLine | null = null;
  private drag: Drag | null = null;
  /** `ready` means the next press sets the first end. */
  private placing: Placing | 'ready' | null = null;
  private pointer: number | null = null;
  private locked: { handleScroll: HandleScrollOptions | boolean; handleScale: HandleScaleOptions | boolean } | null =
    null;

  constructor(private readonly o: Options) {
    this.page = o.element.ownerDocument.defaultView!;
    // Keys go to the chart that was clicked last, so Delete cannot remove lines on two charts.
    if (o.element.tabIndex < 0) o.element.tabIndex = 0;
    this.read();
    o.element.addEventListener('pointerdown', this.onDown);
    o.element.addEventListener('keydown', this.onKey);
    // On the page, so a drag carries on outside the chart.
    this.page.addEventListener('pointermove', this.onMove);
    this.page.addEventListener('pointerup', this.onUp);
    this.page.addEventListener('pointercancel', this.onCancel);
  }

  get lines(): readonly TrendLine[] {
    return this.drawn;
  }

  private read(): void {
    const report = this.o.onUnreadable ?? ((reason: string) => console.warn(reason));
    for (const raw of this.o.store.load(this.o.symbol)) {
      const drawing = parseDrawing(raw);
      if ('unreadable' in drawing) report(drawing.reason);
      else this.attach(drawing);
    }
  }

  /** Show what is saved now, after another chart added, moved or removed a line. */
  refresh(): void {
    this.cancel();
    this.select(null);
    [...this.drawn].forEach((line) => this.detach(line));
    this.read();
  }

  startTrendLine(): void {
    this.cancel();
    this.select(null);
    this.placing = 'ready';
    this.o.element.focus({ preventScroll: true });
  }

  /** Draws a level line at a price, and selects it. */
  addLevel(price: number): void {
    this.cancel();
    const map = this.o.map();
    const anchor = { ...map.momentAt(map.length - 1), price };
    const line = this.attach({ version: 1, id: crypto.randomUUID(), symbol: this.o.symbol, tool: 'horizontal-line', timeframe: this.o.timeframe, points: [anchor, anchor], style: { color: this.o.color ?? STYLE.color, width: this.o.width ?? STYLE.width } });
    this.select(line);
    this.o.store.save(line.drawing);
    this.o.element.focus({ preventScroll: true });
  }

  removeSelected(): void {
    const line = this.selected;
    if (!line) return;
    this.cancel();
    this.select(null);
    this.detach(line);
    this.o.store.remove(line.drawing.id);
  }

  destroy(): void {
    this.cancel();
    this.o.element.removeEventListener('pointerdown', this.onDown);
    this.o.element.removeEventListener('keydown', this.onKey);
    this.page.removeEventListener('pointermove', this.onMove);
    this.page.removeEventListener('pointerup', this.onUp);
    this.page.removeEventListener('pointercancel', this.onCancel);
    [...this.drawn].forEach((line) => this.detach(line));
  }

  private readonly onDown = (e: PointerEvent): void => {
    const at = this.pointAt(e);
    if (e.button !== 0 || this.pointer !== null || !this.inPane(at)) return;
    if (this.placing) {
      if (this.placing === 'ready' && !this.beginLine(at)) return;
    } else {
      const hit = this.lineAt(at);
      this.select(hit?.line ?? null);
      if (!hit) return;
      this.drag = { ...hit, before: hit.line.drawing, from: at };
    }
    this.pointer = e.pointerId;
    this.lockChart();
  };

  private readonly onMove = (e: PointerEvent): void => {
    if (this.pointer !== null && e.pointerId !== this.pointer) return;
    const at = this.pointAt(e);
    if (this.drag) this.dragTo(at);
    else if (this.placing && this.placing !== 'ready' && (this.pointer !== null || this.inPane(at))) this.stretchTo(at);
  };

  private readonly onUp = (e: PointerEvent): void => {
    if (this.pointer === null || e.pointerId !== this.pointer) return;
    const at = this.pointAt(e);
    this.release();
    // On release, because the library drops the page's focus at every press.
    this.o.element.focus({ preventScroll: true });
    if (this.drag) {
      const { line, before } = this.drag;
      this.drag = null;
      if (line.drawing !== before) this.o.store.save(line.drawing);
    } else if (this.placing && this.placing !== 'ready') {
      const { line, from } = this.placing;
      // Still where the first end is, so wait for the second click.
      if (Math.hypot(at.x - from.x, at.y - from.y) < CLICK_REACH) return;
      this.stretchTo(at);
      this.placing = null;
      this.select(line);
      this.o.store.save(line.drawing);
      this.o.onPlaced?.();
    }
  };

  private readonly onCancel = (e: PointerEvent): void => {
    if (e.pointerId === this.pointer) this.cancel();
  };

  private readonly onKey = (e: KeyboardEvent): void => {
    if (e.key === 'Escape' && (this.placing || this.drag)) {
      const placing = this.placing !== null;
      this.cancel();
      if (placing) this.o.onPlaced?.();
    }
    else if ((e.key === 'Delete' || e.key === 'Backspace') && this.selected) this.removeSelected();
    else return;
    e.preventDefault();
  };

  /** Drop whatever is half done and put the line back as it was. */
  private cancel(): void {
    this.release();
    if (this.drag) this.drag.line.update(this.drag.before);
    this.drag = null;
    if (this.placing && this.placing !== 'ready') this.detach(this.placing.line);
    this.placing = null;
  }

  private beginLine(at: Point): boolean {
    const anchor = this.anchorAt(at);
    if (!anchor) return false;
    const line = this.attach({
      version: 1,
      id: crypto.randomUUID(),
      symbol: this.o.symbol,
      tool: 'trend-line',
      timeframe: this.o.timeframe,
      points: [anchor, anchor],
      style: { color: this.o.color ?? STYLE.color, width: this.o.width ?? STYLE.width },
    });
    this.placing = { line, from: at };
    return true;
  }

  private stretchTo(at: Point): void {
    const anchor = this.anchorAt(at);
    if (!anchor || !this.placing || this.placing === 'ready') return;
    const { line } = this.placing;
    line.update({ ...line.drawing, points: [line.drawing.points[0], anchor] });
  }

  private dragTo(at: Point): void {
    const { line, part, before, from } = this.drag!;
    const time = this.o.chart.timeScale();
    const start = time.coordinateToLogical(from.x);
    const now = time.coordinateToLogical(at.x);
    if (start === null || now === null) return;
    // A level line has no ends to move sideways.
    const bars = before.tool === 'horizontal-line' ? 0 : now - start;
    const pixels = at.y - from.y;
    if (bars === 0 && pixels === 0) {
      line.update(before);
      return;
    }
    const [a, b] = before.points;
    const move = (anchor: Anchor) => this.moved(anchor, bars, pixels);
    line.update({ ...before, points: [part === 1 ? a : move(a), part === 0 ? b : move(b)] });
  }

  private moved(anchor: Anchor, bars: number, pixels: number): Anchor {
    const map = this.o.map();
    const index = map.indexOf(anchor, 'floor');
    const y = this.o.series.priceToCoordinate(anchor.price);
    const price = pixels === 0 || y === null ? anchor.price : this.o.series.coordinateToPrice(y + pixels);
    // Without a sideways move the saved time stays, which a longer timeframe would round off.
    const { date, ts } = bars === 0 || index === null ? anchor : map.momentAt(index + bars);
    return { date, ts, price: price ?? anchor.price };
  }

  private anchorAt({ x, y }: Point): Anchor | null {
    const index = this.o.chart.timeScale().coordinateToLogical(x);
    const price = this.o.series.coordinateToPrice(y);
    return index === null || price === null ? null : { ...this.o.map().momentAt(index), price };
  }

  private lineAt({ x, y }: Point): { line: TrendLine; part: LinePart } | null {
    // The selected line first, then the newest, which is drawn on top.
    const order = [...this.drawn].reverse().sort((a, b) => Number(b === this.selected) - Number(a === this.selected));
    for (const line of order) {
      const part = line.partAt(x, y);
      if (part !== null) return { line, part };
    }
    return null;
  }

  private select(line: TrendLine | null): void {
    if (line === this.selected) return;
    this.selected?.setSelected(false);
    this.selected = line;
    line?.setSelected(true);
  }

  private attach(drawing: Drawing): TrendLine {
    const line = new TrendLine(drawing, this.o.map);
    this.o.series.attachPrimitive(line);
    this.drawn.push(line);
    return line;
  }

  private detach(line: TrendLine): void {
    this.o.series.detachPrimitive(line);
    this.drawn.splice(this.drawn.indexOf(line), 1);
  }

  private lockChart(): void {
    const { handleScroll, handleScale } = this.o.chart.options();
    // A copy, because the library changes its options object in place.
    this.locked ??= structuredClone({ handleScroll, handleScale });
    this.o.chart.applyOptions({ handleScroll: false, handleScale: false });
  }

  private release(): void {
    this.pointer = null;
    if (this.locked) this.o.chart.applyOptions(this.locked);
    this.locked = null;
  }

  private pointAt(e: PointerEvent): Point {
    const box = this.o.element.getBoundingClientRect();
    return { x: e.clientX - box.left - this.o.chart.priceScale('left').width(), y: e.clientY - box.top };
  }

  private inPane({ x, y }: Point): boolean {
    const { width, height } = this.o.chart.paneSize();
    return x >= 0 && y >= 0 && x < width && y < height;
  }
}
