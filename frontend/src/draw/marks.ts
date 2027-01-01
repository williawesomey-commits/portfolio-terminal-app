import type { IChartApi, IPrimitivePaneRenderer, IPrimitivePaneView, ISeriesPrimitive, Logical, MouseEventParams, PrimitivePaneViewZOrder, SeriesAttachedParameter, SeriesType, Time } from 'lightweight-charts';
import { css, small, tagged } from './dress';

/** A price worth a label on the axis, such as the last one or a limit. `name` stands beside it, inside the chart. */
export interface Tag { price: number; text: string; /** The style sheet's name for its colour. */ colour: string; name?: string }

/** Where labels this high can stand on an axis this long: at their price, or as near as leaves each one whole. Null once the price is out of sight. */
export function apart(wanted: readonly (number | null)[], high: number, length: number): (number | null)[] {
  const out: (number | null)[] = wanted.map(() => null);
  const order = wanted.flatMap((y, k) => (y === null || y <= -high / 2 || y >= length + high / 2 ? [] : [{ y, k }])).sort((a, b) => a.y - b.y);
  // Labels that touch stand together, around the middle of where they want to be.
  const groups: { middle: number; count: number }[] = [];
  const inside = (middle: number, count: number) => Math.max((count * high) / 2, Math.min(length - (count * high) / 2, middle));
  for (const { y } of order) {
    let group = { middle: inside(y, 1), count: 1 };
    for (let last = groups.at(-1); last && group.middle - last.middle < ((group.count + last.count) * high) / 2; last = groups.at(-1)) {
      groups.pop();
      const count = group.count + last.count;
      group = { middle: inside((group.middle * group.count + last.middle * last.count) / count, count), count };
    }
    groups.push(group);
  }
  const places = groups.flatMap(({ middle, count }) => Array.from({ length: count }, (_, k) => middle + (k - (count - 1) / 2) * high));
  order.forEach(({ k }, i) => { out[k] = places[i]; });
  return out;
}

/** The middle of the line the library would draw here, one pixel thick. */
const onLine = (at: number): number => Math.round(at) + 0.5;
type Paint = (context: CanvasRenderingContext2D, size: { width: number; height: number }) => void;
const view = (zOrder: PrimitivePaneViewZOrder, paint: Paint): IPrimitivePaneView => {
  const renderer: IPrimitivePaneRenderer = { draw: (target) => target.useMediaCoordinateSpace(({ context, mediaSize }) => { context.save(); paint(context, mediaSize); context.restore(); }) };
  return { zOrder: () => zOrder, renderer: () => renderer };
};

export interface MarksOptions {
  chart: IChartApi;
  rem: number;
  tags: () => readonly Tag[];
  /** The date of a place on the chart, also past the last bar. */
  date: (index: number) => string | null;
  /** Writes the price under the pointer. Left out where several lines have several prices. */
  price?: (n: number) => string;
  /** A plus stands beside the price under the pointer. */
  plus?: boolean;
}

/**
 * The marks on the axes, as TradingView draws them: rounded labels for the prices that matter, and dark ones for the price
 * and the date under the pointer, with the lines that lead to them. The library's own are square on one side, so all of its own are off.
 */
export class Marks implements ISeriesPrimitive<Time> {
  private host: SeriesAttachedParameter<Time, SeriesType> | null = null;
  private pointer: { x: number; y: number } | null = null;
  /** The bar and price another chart's pointer is on. The library reports only its own. */
  private other: { index: number; price: number } | null = null;
  private on = false;
  private readonly font: number;
  /** On TradingView, 18 high with corners of 4 around writing of 12. */
  private readonly high: number;
  private readonly face = css('--face');
  private readonly cross = css('--cross');
  private readonly mark = css('--mark');
  private readonly markInk = css('--mark-ink');
  private readonly views: Record<'pane' | 'price' | 'time', readonly IPrimitivePaneView[]>;

  constructor(private readonly o: MarksOptions) {
    this.font = small(o.rem);
    this.high = Math.round(1.5 * this.font);
    this.views = {
      pane: [
        view('top', (g, { width, height }) => {
          const scale = o.chart.timeScale();
          const index = this.on ? this.pointer && scale.coordinateToLogical(this.pointer.x) : this.other?.index ?? null;
          if (index === null) return;
          const x = scale.logicalToCoordinate(Math.round(index) as Logical);
          const y = this.on ? this.pointer!.y : this.host?.series.priceToCoordinate(this.other!.price) ?? null;
          // On TradingView, dashes of 5 and gaps of 6 beside writing of 12.
          g.setLineDash([(5 / 12) * this.font, this.font / 2]);
          g.strokeStyle = this.cross;
          g.lineWidth = 1;
          g.beginPath();
          if (x !== null) { g.moveTo(onLine(x), 0); g.lineTo(onLine(x), height); }
          if (o.price && y !== null) { g.moveTo(0, onLine(y)); g.lineTo(width, onLine(y)); }
          g.stroke();
        }),
        view('top', (g, { width, height }) => this.stands(height).forEach(({ tag, y }) => { if (tag.name) this.beside(g, width, y, tag.name, tagged(tag.colour)); })),
        view('top', (g, { width }) => {
          const y = this.held();
          if (y === null || !o.plus) return;
          const middle = width - 1 - this.high / 2;
          this.box(g, width - 1 - this.high, y, this.high, this.mark);
          const arm = 0.36 * this.font;
          g.strokeStyle = this.markInk;
          g.lineWidth = Math.max(1, this.font / 12);
          g.beginPath();
          g.moveTo(middle - arm, onLine(y)); g.lineTo(middle + arm, onLine(y)); g.moveTo(middle, onLine(y) - arm); g.lineTo(middle, onLine(y) + arm);
          g.stroke();
        }),
      ],
      price: [
        view('normal', (g, { height }) => this.stands(height).forEach(({ tag, y }) => { const { axisLabelColor, axisLabelTextColor } = tagged(tag.colour); this.label(g, y, tag.text, axisLabelColor, axisLabelTextColor); })),
        view('top', (g, { height }) => {
          const y = this.held();
          const price = y === null ? null : this.host!.series.coordinateToPrice(y);
          if (price !== null && price !== undefined) this.label(g, Math.max(this.high / 2, Math.min(height - this.high / 2, y!)), o.price!(price), this.mark, this.markInk);
        }),
      ],
      time: [view('top', (g, { width }) => {
        const scale = o.chart.timeScale();
        const index = this.on && this.pointer ? scale.coordinateToLogical(this.pointer.x) : null;
        const text = index === null ? null : o.date(Math.round(index));
        const at = index === null ? null : scale.logicalToCoordinate(Math.round(index) as Logical);
        if (!text || at === null) return;
        this.write(g);
        const [wide, high] = [Math.ceil(g.measureText(text).width + 1.34 * this.font), Math.round(1.83 * this.font)];
        const left = Math.round(Math.max(0, Math.min(width - wide, at - wide / 2)));
        const top = Math.round(0.25 * this.font);
        this.box(g, left, top + high / 2, wide, this.mark, high);
        this.say(g, text, left + wide / 2, top + high / 2, this.markInk, 'center');
      })],
    };
  }

  attached(host: SeriesAttachedParameter<Time, SeriesType>): void { this.host = host; this.o.chart.subscribeCrosshairMove(this.moved); host.requestUpdate(); }
  detached(): void { this.o.chart.unsubscribeCrosshairMove(this.moved); this.host = null; }
  paneViews(): readonly IPrimitivePaneView[] { return this.views.pane; }
  priceAxisPaneViews(): readonly IPrimitivePaneView[] { return this.views.price; }
  timeAxisPaneViews(): readonly IPrimitivePaneView[] { return this.views.time; }

  /** Whether the pointer is on this chart. A chart that only follows another's keeps quiet. */
  show(on: boolean): void { this.on = on; this.update(); }
  /** Marks the bar another chart's pointer is on, or none. */
  follow(index: number | null, price: number | null): void { this.other = index === null || price === null ? null : { index, price }; this.update(); }
  update(): void { this.host?.requestUpdate(); }

  /** The price beside the plus, when the plus is what is under this place. */
  plusAt(x: number, y: number): number | null {
    const wide = this.o.chart.paneSize().width;
    const at = this.held();
    if (!this.o.plus || at === null || x < wide - 1 - this.high || x >= wide || Math.abs(y - at) > this.high / 2) return null;
    return this.host!.series.coordinateToPrice(at);
  }

  private readonly moved = (m: MouseEventParams<Time>): void => { this.pointer = m.point ? { x: m.point.x, y: m.point.y } : null; };
  /** How high the price under the pointer is, while it is written. */
  private held(): number | null { return this.on && this.pointer && this.o.price && this.host ? this.pointer.y : null; }
  private stands(height: number): { tag: Tag; y: number }[] {
    const tags = this.o.tags();
    // A hair between two labels, so that they read as two.
    return apart(tags.map((t) => this.host?.series.priceToCoordinate(t.price) ?? null), this.high + 1, height).flatMap((y, k) => (y === null ? [] : [{ tag: tags[k], y }]));
  }

  private write(g: CanvasRenderingContext2D): void { g.font = `${this.font}px ${this.face}`; g.textBaseline = 'alphabetic'; }
  private say(g: CanvasRenderingContext2D, text: string, x: number, y: number, ink: string, align: CanvasTextAlign = 'left'): void {
    this.write(g);
    // By the height of a figure, or a word with a tail would stand higher than the number beside it.
    const { actualBoundingBoxAscent: up, actualBoundingBoxDescent: down } = g.measureText('0');
    g.fillStyle = ink;
    g.textAlign = align;
    g.fillText(text, x, onLine(y) + (up - down) / 2);
  }
  private box(g: CanvasRenderingContext2D, x: number, y: number, wide: number, colour: string, high = this.high): void {
    g.fillStyle = colour;
    g.beginPath();
    g.roundRect(x, Math.round((onLine(y) - high / 2) * 2) / 2, wide, high, this.font / 3);
    g.fill();
  }
  /** On the axis, with its figures under the axis's own. */
  private label(g: CanvasRenderingContext2D, y: number, text: string, colour: string, ink: string): void {
    this.write(g);
    const x = 5 + (5 / 12) * this.font;
    this.box(g, 0, y, x + g.measureText(text).width + 0.6 * this.font, colour);
    this.say(g, text, x, y, ink);
  }
  private beside(g: CanvasRenderingContext2D, edge: number, y: number, text: string, { axisLabelColor, axisLabelTextColor }: ReturnType<typeof tagged>): void {
    this.write(g);
    const wide = g.measureText(text).width + 1.2 * this.font;
    this.box(g, edge - 1 - wide, y, wide, axisLabelColor);
    this.say(g, text, edge - 1 - wide + 0.6 * this.font, y, axisLabelTextColor);
  }
}
