import type {
  IPrimitivePaneRenderer,
  IPrimitivePaneView,
  ISeriesPrimitive,
  Logical,
  PrimitiveHoveredItem,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from 'lightweight-charts';
import { distanceToSegment, type Drawing } from './drawing';
import type { TimeMap } from './timeMap';

const HANDLE_RADIUS = 4;
const END_REACH = 9;
const LINE_REACH = 6;

/** Which part of a line: one of its ends, or all of it. */
export type LinePart = 0 | 1 | 'line';

export interface LineCoordinates {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

/** Draws one trend line, or a level one. Positions are worked out at every draw, so nothing can go stale. */
export class TrendLine implements ISeriesPrimitive<Time> {
  private host: SeriesAttachedParameter<Time, SeriesType> | null = null;
  private selected = false;
  private readonly renderer: IPrimitivePaneRenderer = {
    draw: (target) => target.useMediaCoordinateSpace(({ context }) => this.draw(context)),
  };
  // The library compares this array by reference, so it must stay the same one.
  private readonly views: readonly IPrimitivePaneView[] = [{ renderer: () => this.renderer }];

  constructor(
    private d: Drawing,
    private readonly map: () => TimeMap,
  ) {}

  get drawing(): Drawing {
    return this.d;
  }

  update(d: Drawing): void {
    this.d = d;
    this.host?.requestUpdate();
  }

  setSelected(selected: boolean): void {
    this.selected = selected;
    this.host?.requestUpdate();
  }

  attached(host: SeriesAttachedParameter<Time, SeriesType>): void {
    this.host = host;
    host.requestUpdate();
  }

  detached(): void {
    this.host = null;
  }

  paneViews(): readonly IPrimitivePaneView[] {
    return this.views;
  }

  /** Where the line is on screen now, or null when it cannot be placed. */
  coordinates(): LineCoordinates | null {
    if (!this.host) return null;
    const { chart, series } = this.host;
    if (this.d.tool === 'horizontal-line') {
      const y = series.priceToCoordinate(this.d.points[0].price);
      return y === null ? null : { x1: 0, y1: y, x2: chart.paneSize().width, y2: y };
    }
    const map = this.map();
    const place = (end: 0 | 1) => {
      const anchor = this.d.points[end];
      const index = map.indexOf(anchor, 'floor');
      const x = index === null ? null : chart.timeScale().logicalToCoordinate(index as Logical);
      const y = series.priceToCoordinate(anchor.price);
      return x === null || y === null ? null : { x: x as number, y: y as number };
    };
    const a = place(0);
    const b = place(1);
    return a && b && { x1: a.x, y1: a.y, x2: b.x, y2: b.y };
  }

  partAt(x: number, y: number): LinePart | null {
    const at = this.coordinates();
    if (!at) return null;
    if (this.d.tool === 'horizontal-line') return Math.abs(y - at.y1) <= LINE_REACH ? 'line' : null;
    const start = Math.hypot(x - at.x1, y - at.y1);
    const end = Math.hypot(x - at.x2, y - at.y2);
    if (Math.min(start, end) <= END_REACH) return end <= start ? 1 : 0;
    return distanceToSegment(x, y, at.x1, at.y1, at.x2, at.y2) <= LINE_REACH ? 'line' : null;
  }

  /** Lets the library show a pointer cursor over the line. */
  hitTest(x: number, y: number): PrimitiveHoveredItem | null {
    return this.partAt(x, y) === null
      ? null
      : { externalId: this.d.id, cursorStyle: 'pointer', zOrder: 'normal', itemType: 'primitive' };
  }

  private draw(context: CanvasRenderingContext2D): void {
    const at = this.coordinates();
    if (!at) return;
    const { color, width } = this.d.style;
    context.save();
    context.strokeStyle = color;
    context.fillStyle = color;
    context.lineWidth = width;
    context.lineCap = 'round';
    context.beginPath();
    context.moveTo(at.x1, at.y1);
    context.lineTo(at.x2, at.y2);
    context.stroke();
    if (this.selected) {
      for (const [x, y] of this.d.tool === 'horizontal-line' ? [[at.x2 / 2, at.y1]] : [[at.x1, at.y1], [at.x2, at.y2]]) {
        context.beginPath();
        context.arc(x, y, HANDLE_RADIUS, 0, 2 * Math.PI);
        context.fill();
      }
    }
    context.restore();
  }
}
