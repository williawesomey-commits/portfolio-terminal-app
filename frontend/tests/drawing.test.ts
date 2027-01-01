import type { IChartApi, ISeriesApi, SeriesAttachedParameter, SeriesType, Time } from 'lightweight-charts';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { addTradingDays, newYorkTime, sessionSlots, type YMD } from '../src/charts/calendar';
import { distanceToSegment, parseDrawing, type Drawing, type DrawingStore } from '../src/charts/drawing';
import { DrawingController } from '../src/charts/drawingController';
import { TimeMap } from '../src/charts/timeMap';
import { TrendLine } from '../src/charts/trendLine';

const stamp = (d: YMD) => Date.parse(`${d}T00:00:00Z`) / 1000;
const LAST = '2026-12-21';
const dailyMap = () => new TimeMap('1D', Array.from({ length: 50 }, (_, i) => stamp(addTradingDays(LAST, i - 49))));

const line = (): Drawing => ({
  version: 1,
  id: 'line-1',
  symbol: 'SAMPLE',
  tool: 'trend-line',
  timeframe: '1D',
  points: [
    { date: addTradingDays(LAST, -9), ts: null, price: 100 },
    { date: '2027-01-21', ts: null, price: 200 },
  ],
  style: { color: '#e0a458', width: 2 },
});

describe('parseDrawing', () => {
  it('reads back what was saved', () => {
    expect(parseDrawing(JSON.parse(JSON.stringify(line())))).toEqual(line());
    const intraday = line();
    intraday.points[0].ts = newYorkTime('2026-12-22', 10);
    expect(parseDrawing(JSON.parse(JSON.stringify(intraday)))).toEqual(intraday);
  });

  it('saves dates and prices, never bar numbers', () => {
    const saved = JSON.parse(JSON.stringify(line()));
    expect(Object.keys(saved).sort()).toEqual(['id', 'points', 'style', 'symbol', 'timeframe', 'tool', 'version']);
    for (const p of saved.points) expect(Object.keys(p).sort()).toEqual(['date', 'price', 'ts']);
  });

  const broken: [string, (d: Record<string, any>) => unknown][] = [
    ['an unknown tool', (d) => ({ ...d, tool: 'fibonacci' })],
    ['a missing version', ({ version: _, ...d }) => d],
    ['a later version', (d) => ({ ...d, version: 2 })],
    ['an unknown timeframe', (d) => ({ ...d, timeframe: '2h' })],
    ['one point', (d) => ({ ...d, points: [d.points[0]] })],
    ['a date that does not exist', (d) => ({ ...d, points: [{ ...d.points[0], date: '2026-02-30' }, d.points[1]] })],
    ['a missing price', (d) => ({ ...d, points: [{ ...d.points[0], price: null }, d.points[1]] })],
    ['a missing time field', (d) => ({ ...d, points: [{ date: '2026-12-01', price: 1 }, d.points[1]] })],
    ['no style', (d) => ({ ...d, style: undefined })],
    ['no id', (d) => ({ ...d, id: '' })],
    ['nothing', () => null],
    ['text', () => 'trend-line'],
  ];
  it.each(broken)('reports %s', (_, change) => {
    const result = parseDrawing(change(JSON.parse(JSON.stringify(line()))));
    expect(result).toMatchObject({ unreadable: true });
    expect((result as { reason: string }).reason).toMatch(/\w+ .*\.$/);
  });
});

describe('distanceToSegment', () => {
  it('measures to the line between the ends and to the end beyond it', () => {
    expect(distanceToSegment(5, 3, 0, 0, 10, 0)).toBe(3);
    expect(distanceToSegment(13, 4, 0, 0, 10, 0)).toBe(5);
    expect(distanceToSegment(-3, -4, 0, 0, 10, 0)).toBe(5);
    expect(distanceToSegment(3, 4, 0, 0, 0, 0)).toBe(5);
  });
});

/** Ten pixels a bar, one pixel a dollar, and like the library no answer for part of a bar. */
function stubChart() {
  const options = { handleScroll: { mouseWheel: true, pressedMouseMove: true }, handleScale: { pinch: true, axisPressedMouseMove: { time: true, price: false } } };
  const attached: TrendLine[] = [];
  const chart = {
    timeScale: () => ({
      logicalToCoordinate: (i: number) => (Number.isInteger(i) ? i * 10 : 0),
      coordinateToLogical: (x: number) => Math.round(x / 10),
    }),
    priceScale: () => ({ width: () => 0 }),
    paneSize: () => ({ width: 1000, height: 500 }),
    options: () => options,
    // The library changes its options object in place.
    applyOptions: (o: object) => void Object.assign(options, o),
  } as unknown as IChartApi;
  const series = {
    priceToCoordinate: (p: number) => 500 - p,
    coordinateToPrice: (y: number) => 500 - y,
    attachPrimitive: (p: TrendLine) => {
      attached.push(p);
      p.attached({ chart, series, requestUpdate: () => {} } as unknown as SeriesAttachedParameter<Time, SeriesType>);
    },
    detachPrimitive: (p: TrendLine) => void attached.splice(attached.indexOf(p), 1),
  } as unknown as ISeriesApi<SeriesType>;
  return { chart, series, options, attached };
}

describe('TrendLine', () => {
  it('asks the chart to repaint as soon as it is attached', () => {
    const { chart, series } = stubChart();
    const requestUpdate = vi.fn();
    const trend = new TrendLine(line(), () => dailyMap());
    trend.attached({ chart, series, requestUpdate } as unknown as SeriesAttachedParameter<Time, SeriesType>);
    expect(requestUpdate).toHaveBeenCalledOnce();
  });

  it('draws to a future date, one bar closer to the last bar for each bar that arrives', () => {
    const map = dailyMap();
    const { series } = stubChart();
    const trend = new TrendLine(line(), () => map);
    expect(trend.coordinates()).toBeNull();
    series.attachPrimitive(trend);
    expect(trend.coordinates()).toEqual({ x1: 400, y1: 400, x2: 690, y2: 300 });
    for (const d of ['2026-12-22', '2026-12-23', '2026-12-24', '2026-12-28']) map.append(stamp(d));
    expect(trend.coordinates()!.x2).toBe(690);
    expect(map.length - 1).toBe(53);
  });
  it('snaps to the bar before when a date has none', () => {
    const map = dailyMap();
    const { series } = stubChart();
    const drawing = line();
    drawing.points[0].date = '2026-12-20'; // Sunday
    const trend = new TrendLine(drawing, () => map);
    series.attachPrimitive(trend);
    expect(trend.coordinates()!.x1).toBe(480);
  });
  it('knows which part is under the pointer', () => {
    const map = dailyMap();
    const { series } = stubChart();
    const trend = new TrendLine(line(), () => map);
    series.attachPrimitive(trend);
    expect(trend.partAt(403, 398)).toBe(0);
    expect(trend.partAt(690, 303)).toBe(1);
    expect(trend.partAt(545, 352)).toBe('line');
    expect(trend.partAt(545, 380)).toBeNull();
    expect(trend.hitTest(545, 352)).toMatchObject({ externalId: 'line-1' });
    expect(trend.hitTest(545, 380)).toBeNull();
  });
});

describe('DrawingController', () => {
  const saved: Drawing[] = [];
  const removed: string[] = [];
  let stored: unknown[] = [];
  const store: DrawingStore = {
    load: () => stored as Drawing[],
    save: (d) => void saved.push(JSON.parse(JSON.stringify(d))),
    remove: (id) => void removed.push(id),
  };
  beforeEach(() => {
    saved.length = removed.length = 0;
    stored = [line()];
  });

  function setup(map = dailyMap(), timeframe = map.tf) {
    const stub = stubChart();
    const page = new EventTarget();
    const element = Object.assign(new EventTarget(), {
      ownerDocument: { defaultView: page },
      getBoundingClientRect: () => ({ left: 100, top: 50 }),
      focus: vi.fn(),
      tabIndex: -1,
    });
    const unreadable: string[] = [];
    const controller = new DrawingController({
      ...stub,
      element: element as unknown as HTMLElement,
      map: () => map,
      symbol: 'SAMPLE',
      timeframe,
      store,
      onUnreadable: (reason) => unreadable.push(reason),
    });
    const fire = (type: string, x: number, y: number) => {
      const event = Object.assign(new Event(type), { clientX: x + 100, clientY: y + 50, button: 0, pointerId: 1 });
      (type === 'pointerdown' ? element : page).dispatchEvent(event);
    };
    const key = (k: string) => element.dispatchEvent(Object.assign(new Event('keydown', { cancelable: true }), { key: k }));
    const start = structuredClone(stub.options);
    return { ...stub, controller, fire, key, unreadable, element, start };
  }

  it('drags one end, holds the chart still meanwhile, and saves once on release', () => {
    const { fire, options, start, attached } = setup();
    fire('pointerdown', 690, 300);
    expect(options).toMatchObject({ handleScroll: false, handleScale: false });
    fire('pointermove', 680, 290);
    fire('pointermove', 670, 280);
    expect(saved).toEqual([]);
    expect(attached[0].drawing.points[1]).toEqual({ date: '2027-01-19', ts: null, price: 220 });
    fire('pointerup', 670, 280);
    expect(options).toEqual(start);
    expect(saved).toHaveLength(1);
    expect(saved[0].points).toEqual([line().points[0], { date: '2027-01-19', ts: null, price: 220 }]);
    fire('pointermove', 300, 100);
    expect(saved).toHaveLength(1);
    expect(attached[0].drawing.points[1].price).toBe(220);
  });

  it('drags the whole line', () => {
    const { fire } = setup();
    fire('pointerdown', 545, 350);
    fire('pointermove', 555, 340);
    fire('pointerup', 555, 340);
    expect(saved[0].points).toEqual([
      { date: addTradingDays(LAST, -8), ts: null, price: 110 },
      { date: '2027-01-22', ts: null, price: 210 },
    ]);
  });

  it('saves nothing for a click, and nothing for a drag that is cancelled', () => {
    const { fire, options, start, attached } = setup();
    fire('pointerdown', 545, 350);
    fire('pointerup', 545, 350);
    fire('pointerdown', 545, 350);
    fire('pointermove', 600, 350);
    fire('pointercancel', 0, 0);
    expect(saved).toEqual([]);
    expect(attached[0].drawing).toEqual(line());
    expect(options).toEqual(start);
  });

  it('keeps the exact time of a point that only moved up or down on a longer timeframe', () => {
    const intraday = line();
    intraday.points[0] = { date: '2026-12-16', ts: newYorkTime('2026-12-16', 10), price: 100 };
    stored = [intraday];
    const { fire } = setup(new TimeMap('1W', ['2026-12-11', '2026-12-18'].map(stamp)));
    fire('pointerdown', 10, 400);
    fire('pointermove', 10, 380);
    fire('pointerup', 10, 380);
    expect(saved[0].points[0]).toEqual({ ...intraday.points[0], price: 120 });
  });

  it('removes the selected line with Delete or Backspace, and nothing when none is selected', () => {
    for (const k of ['Delete', 'Backspace']) {
      removed.length = 0;
      const { fire, key, attached } = setup();
      key(k);
      expect(removed).toEqual([]);
      fire('pointerdown', 545, 350);
      fire('pointerup', 545, 350);
      fire('pointerdown', 100, 100); // a click on empty space lets go of it
      fire('pointerup', 100, 100);
      key(k);
      expect(removed).toEqual([]);
      fire('pointerdown', 545, 350);
      fire('pointerup', 545, 350);
      key(k);
      expect(removed).toEqual(['line-1']);
      expect(attached).toEqual([]);
    }
  });

  it('takes the keyboard back after the library drops focus on every press', () => {
    const { fire, element } = setup();
    fire('pointerdown', 545, 350);
    element.focus.mockClear(); // the library's own mousedown handler blurs here
    fire('pointerup', 545, 350);
    expect(element.focus).toHaveBeenCalled();
  });

  it('places a line with two clicks, into the future', () => {
    stored = [];
    const { controller, fire, attached, options, start } = setup();
    controller.startTrendLine();
    fire('pointerdown', 450, 400);
    expect(options).toMatchObject({ handleScroll: false });
    fire('pointerup', 450, 400);
    expect(options).toEqual(start);
    fire('pointermove', 600, 300);
    expect(attached).toHaveLength(1);
    expect(saved).toEqual([]);
    fire('pointerdown', 690, 300);
    fire('pointerup', 690, 300);
    expect(saved).toHaveLength(1);
    expect(saved[0]).toMatchObject({ version: 1, symbol: 'SAMPLE', tool: 'trend-line', timeframe: '1D' });
    expect(saved[0].points).toEqual([
      { date: addTradingDays(LAST, -4), ts: null, price: 100 },
      { date: '2027-01-21', ts: null, price: 200 },
    ]);
    expect(parseDrawing(saved[0])).toEqual(saved[0]);
    fire('pointerdown', 200, 200);
    fire('pointerup', 200, 200);
    expect(attached).toHaveLength(1);
  });

  it('places a line with one press and drag, with times on an intraday chart', () => {
    stored = [];
    const slots = sessionSlots('2026-12-23', 5);
    const { controller, fire } = setup(new TimeMap('5m', slots));
    controller.startTrendLine();
    fire('pointerdown', 100, 400);
    fire('pointermove', 200, 300);
    fire('pointerup', 200, 300);
    expect(saved[0].points).toEqual([
      { date: '2026-12-23', ts: slots[10], price: 100 },
      { date: '2026-12-23', ts: slots[20], price: 200 },
    ]);
  });

  it('draws a level line that only moves up and down, and is found anywhere along it', () => {
    stored = [];
    const { controller, fire, key, attached } = setup();
    controller.addLevel(200);
    expect(saved).toHaveLength(1);
    expect(saved[0]).toMatchObject({ tool: 'horizontal-line', points: [{ price: 200 }, { price: 200 }] });
    expect(parseDrawing(saved[0])).toEqual(saved[0]);
    fire('pointerdown', 20, 300);
    fire('pointermove', 120, 280);
    fire('pointerup', 120, 280);
    expect(saved[1].points.map((p) => p.price)).toEqual([220, 220]);
    expect(saved[1].points[0].date).toBe(saved[0].points[0].date);
    key('Delete');
    expect(attached).toEqual([]);
  });

  it('shows what another chart saved, and drops what it removed', () => {
    const { controller, attached } = setup();
    expect(attached).toHaveLength(1);
    stored = [];
    controller.refresh();
    expect(controller.lines).toHaveLength(0);
    stored = [line(), { ...line(), id: 'second' }];
    controller.refresh();
    expect(controller.lines).toHaveLength(2);
    expect(saved).toEqual([]);
  });

  it('cancels placing with Escape', () => {
    stored = [];
    const { controller, fire, key, attached } = setup();
    controller.startTrendLine();
    fire('pointerdown', 450, 400);
    fire('pointerup', 450, 400);
    fire('pointermove', 600, 300);
    key('Escape');
    expect(attached).toEqual([]);
    fire('pointerdown', 690, 300);
    fire('pointerup', 690, 300);
    expect(saved).toEqual([]);
  });

  it('reports a saved drawing it cannot read and still loads the others', () => {
    stored = [{ ...line(), tool: 'fibonacci' }, line()];
    const { unreadable, attached } = setup();
    expect(unreadable).toHaveLength(1);
    expect(attached).toHaveLength(1);
  });

  it('lets go of everything when destroyed in the middle of a drag', () => {
    const { controller, fire, attached, options, start } = setup();
    fire('pointerdown', 690, 300);
    fire('pointermove', 600, 300);
    controller.destroy();
    expect(attached).toEqual([]);
    expect(options).toEqual(start);
    fire('pointerup', 600, 300);
    expect(saved).toEqual([]);
  });
});
