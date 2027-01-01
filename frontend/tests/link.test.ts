import type { IChartApi, ISeriesApi, SeriesType } from 'lightweight-charts';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { addTradingDays, newYorkTime, sessionSlots, type YMD } from '../src/charts/calendar';
import { LinkGroup, mapCrosshair, mapRange, type LinkedChart } from '../src/charts/link';
import { padBefore, TimeMap } from '../src/charts/timeMap';

const stamp = (d: YMD) => Date.parse(`${d}T00:00:00Z`) / 1000;
const daysTo = (last: YMD, count: number) =>
  Array.from({ length: count }, (_, i) => stamp(addTradingDays(last, i - count + 1)));
const day = (date: YMD) => ({ date, ts: null });

const daily = new TimeMap('1D', daysTo('2026-12-23', 500));
const year = new TimeMap('1D', daysTo('2026-12-23', 100));
const weekly = new TimeMap('1W', ['2026-12-04', '2026-12-11', '2026-12-18', '2026-12-23'].map(stamp));
const minutes = new TimeMap('1m', ['2026-12-21', '2026-12-22', '2026-12-23'].flatMap((d) => sessionSlots(d, 1)));
const at = (map: TimeMap, date: YMD) => map.indexOf(day(date))!;

describe('mapCrosshair', () => {
  it('lands on the same date', () => {
    expect(mapCrosshair(daily, year, at(daily, '2026-12-16'))).toBe(at(year, '2026-12-16'));
  });
  it('sends a Wednesday to the week that contains it', () => {
    expect(mapCrosshair(daily, weekly, at(daily, '2026-12-09'))).toBe(1);
  });
  it('sends a week to its last day, whatever day it is stamped with', () => {
    const mondays = new TimeMap('1W', ['2026-12-14', '2026-12-21'].map(stamp));
    expect(mapCrosshair(mondays, daily, 0)).toBe(at(daily, '2026-12-18'));
    expect(mapCrosshair(weekly, daily, 2)).toBe(at(daily, '2026-12-18'));
    expect(mapCrosshair(weekly, daily, 3)).toBe(at(daily, '2026-12-23')); // week in progress
  });
  // September 2026 ends on a Wednesday, so its last week is stamped in October when stamps are Fridays.
  it.each([
    ['Friday', ['2026-08-28', '2026-09-04', '2026-09-11', '2026-09-18', '2026-09-25', '2026-10-02', '2026-10-09']],
    ['Monday', ['2026-08-24', '2026-08-31', '2026-09-08', '2026-09-14', '2026-09-21', '2026-09-28', '2026-10-05']],
  ])('sends a month to the week that holds its last day when weeks are stamped %s', (_, stamps) => {
    const months = new TimeMap('1M', ['2026-08-31', '2026-09-30', '2026-10-09'].map(stamp));
    const weeks = new TimeMap('1W', stamps.map(stamp));
    expect([0, 1, 2].map((i) => mapCrosshair(months, weeks, i))).toEqual([1, 5, 6]);
  });
  it.each([
    ['its last day', '2026-12-02'],
    ['Monday', '2026-11-30'],
  ])('sends a new month to the week it began in, stamped with %s, and a month still to come nowhere', (_, stamped) => {
    const weeks = new TimeMap('1W', ['2026-11-20', '2026-11-27', stamped].map(stamp));
    // Wednesday Dec 2: the only week with December days in it started on Nov 30.
    const months = new TimeMap('1M', ['2026-11-30', '2026-12-02'].map(stamp));
    expect([0, 1, 2].map((i) => mapCrosshair(months, weeks, i))).toEqual([2, 2, null]);
    // Monday Nov 30: that same week will reach into December, but December has not traded yet.
    const before = new TimeMap('1M', ['2026-10-30', '2026-11-30'].map(stamp));
    expect(mapCrosshair(before, new TimeMap('1W', ['2026-11-27', '2026-11-30'].map(stamp)), 2)).toBeNull();
  });
  it('clears when a longer bar has no shorter bars in it', () => {
    const months = new TimeMap('1M', ['2026-08-31', '2026-09-30', '2026-10-30'].map(stamp));
    const weeks = new TimeMap('1W', ['2026-08-21', '2026-08-28', '2026-10-09'].map(stamp));
    expect([0, 1, 2].map((i) => mapCrosshair(months, weeks, i))).toEqual([1, null, 2]);
  });
  it("sends a day to that day's last minute", () => {
    expect(mapCrosshair(daily, minutes, at(daily, '2026-12-22'))).toBe(779);
  });
  it('sends a minute to its day', () => {
    expect(mapCrosshair(minutes, daily, 400)).toBe(at(daily, '2026-12-22'));
  });
  it('sends an hour to its last minute, and a minute to its hour', () => {
    const hours = new TimeMap('1h', [newYorkTime('2026-12-23', 9, 30), newYorkTime('2026-12-23', 10)]);
    expect(minutes.timeAt(mapCrosshair(hours, minutes, 0)!)).toBe(newYorkTime('2026-12-23', 9, 59));
    expect(mapCrosshair(minutes, hours, 780 + 45)).toBe(1);
  });
  it('clears when the date is missing, before the first bar or after the last', () => {
    const times = daysTo('2026-12-23', 100).filter((t) => t !== stamp('2026-12-16'));
    const gap = new TimeMap('1D', times);
    expect(mapCrosshair(daily, gap, at(daily, '2026-12-16'))).toBeNull();
    expect(mapCrosshair(daily, year, 0)).toBeNull();
    expect(mapCrosshair(daily, year, daily.length)).toBeNull();
    expect(mapCrosshair(daily, minutes, at(daily, '2026-12-18'))).toBeNull();
    expect(mapCrosshair(daily, new TimeMap('1D', []), 3)).toBeNull();
  });
});

describe('mapRange', () => {
  it('keeps the fractional part between charts of one timeframe', () => {
    const shift = daily.length - year.length;
    expect(mapRange(daily, year, { from: 420.25, to: 480.75 })).toEqual({ from: 420.25 - shift, to: 480.75 - shift });
  });
  it('runs before the first bar and past the last', () => {
    const shift = daily.length - year.length;
    expect(mapRange(daily, year, { from: 10.5, to: 520.5 })).toEqual({ from: 10.5 - shift, to: 520.5 - shift });
  });
  it('covers the same dates on a longer timeframe', () => {
    // Monday Dec 7 to Friday Dec 18 is exactly two weekly bars.
    const r = { from: at(daily, '2026-12-07'), to: at(daily, '2026-12-18') };
    expect(mapRange(daily, weekly, r)).toEqual({ from: 1, to: 2 });
    expect(mapRange(weekly, daily, { from: 1, to: 2 })).toEqual(r);
  });
  it('moves smoothly and returns to where it started', () => {
    const r = { from: at(daily, '2026-12-09') + 0.5, to: at(daily, '2026-12-22') + 0.25 };
    const there = mapRange(daily, weekly, r)!;
    expect(there.from).toBeCloseTo(1.5); // half way through Wednesday is half way through the week
    const back = mapRange(weekly, daily, there)!;
    expect(back.from).toBeCloseTo(r.from);
    expect(back.to).toBeCloseTo(r.to);
  });
  it('never turns inside out when less than one bar is in view', () => {
    const start = at(daily, '2026-12-08');
    const r = mapRange(daily, weekly, { from: start, to: start + 1 })!;
    expect(r.from).toBeLessThanOrEqual(r.to);
  });
  it('does not link minutes with days', () => {
    expect(mapRange(daily, minutes, { from: 1, to: 2 })).toBeNull();
    expect(mapRange(minutes, weekly, { from: 1, to: 2 })).toBeNull();
    expect(mapRange(minutes, new TimeMap('1h', sessionSlots('2026-12-23', 60)), { from: 780, to: 809 })).toEqual({ from: 0, to: 0 });
  });
});

/**
 * Stands in for a chart: keeps what it is told and lets a test fire its events. Like the library,
 * it applies a range on its next frame, as far as its limits allow, and reports it if it changed.
 */
class StubChart {
  range = { from: 0, to: 50 };
  /** The fewest and the most bars it can show. */
  limits = [2, 14_000];
  /** It was about to draw anyway, so a new range is applied in the same frame it is asked for. */
  drawsAnyway = false;
  crosshair: { price: number; time: number } | null = null;
  calls: string[] = [];
  private crosshairHandler?: (p: unknown) => void;
  private rangeHandler?: (r: unknown) => void;
  readonly element = new EventTarget();
  readonly api = {
    timeScale: () => ({
      getVisibleLogicalRange: () => this.range,
      setVisibleLogicalRange: (r: { from: number; to: number }) => {
        this.calls.push('range');
        const apply = () => {
          const bars = Math.min(this.limits[1], Math.max(this.limits[0], r.to - r.from + 1));
          const from = r.to - bars + 1;
          if (from !== this.range.from || r.to !== this.range.to) this.scroll(from, r.to);
        };
        if (this.drawsAnyway) apply();
        else requestAnimationFrame(apply);
      },
      subscribeVisibleLogicalRangeChange: (h: (r: unknown) => void) => (this.rangeHandler = h),
      unsubscribeVisibleLogicalRangeChange: () => (this.rangeHandler = undefined),
    }),
    subscribeCrosshairMove: (h: (p: unknown) => void) => (this.crosshairHandler = h),
    unsubscribeCrosshairMove: () => (this.crosshairHandler = undefined),
    setCrosshairPosition: (price: number, time: number) => {
      this.calls.push('crosshair');
      this.crosshair = { price, time };
    },
    clearCrosshairPosition: () => {
      this.calls.push('clear');
      this.crosshair = null;
    },
  } as unknown as IChartApi;
  hasScale = true;
  readonly linked: LinkedChart;

  constructor(id: string, map: TimeMap, firstBar = 0) {
    this.linked = {
      id,
      chart: this.api,
      series: { priceToCoordinate: () => (this.hasScale ? 100 : null) } as unknown as ISeriesApi<SeriesType>,
      map,
      element: this.element as HTMLElement,
      valueAt: (i) => (i >= firstBar && i < map.length ? 10 + i : null),
    };
  }
  pointer(type: string, buttons = 0) {
    this.element.dispatchEvent(Object.assign(new Event(type), { buttons }));
  }
  moveCrosshair(logical: number | null) {
    this.crosshairHandler?.(logical === null ? {} : { logical, point: { x: 1, y: 1 } });
  }
  scroll(from: number, to: number) {
    this.range = { from, to };
    this.rangeHandler?.(this.range);
  }
  get listening() {
    return Boolean(this.crosshairHandler || this.rangeHandler);
  }
}

describe('LinkGroup', () => {
  let frames: FrameRequestCallback[] = [];
  const frame = () => {
    const due = frames;
    frames = [];
    due.forEach((f) => f(0));
  };
  /** Run frames until nothing asks for another. */
  const settle = () => {
    for (let i = 0; i < 10 && frames.length > 0; i++) frame();
    expect(frames).toEqual([]);
  };
  beforeEach(() => {
    frames = [];
    const ids = new Map<number, FrameRequestCallback>();
    vi.stubGlobal('requestAnimationFrame', (f: FrameRequestCallback) => {
      frames.push(f);
      ids.set(ids.size + 1, f);
      return ids.size;
    });
    vi.stubGlobal('cancelAnimationFrame', (id: number) => (frames = frames.filter((f) => f !== ids.get(id))));
  });
  afterEach(() => vi.unstubAllGlobals());

  const setup = (opts?: { crosshair?: boolean; range?: boolean }) => {
    const a = new StubChart('a', daily);
    const b = new StubChart('b', year);
    const m = new StubChart('m', minutes);
    b.range = { from: 0, to: 100 };
    m.range = { from: 0, to: 2000 };
    const group = new LinkGroup(opts);
    [a, b, m].forEach((c) => group.add(c.linked));
    return { a, b, m, group };
  };

  it('sends nothing from a chart the pointer is not on', () => {
    const { a, b, m } = setup();
    a.moveCrosshair(450);
    a.scroll(400, 450);
    frame();
    frame();
    b.pointer('pointerenter');
    a.moveCrosshair(450);
    a.scroll(410, 460);
    frame();
    frame();
    expect([...b.calls, ...m.calls]).not.toContain('range');
    expect([...b.calls, ...m.calls]).not.toContain('crosshair');
  });

  it('sends the crosshair to the same date on every other chart', () => {
    const { a, b, m } = setup();
    a.pointer('pointerenter');
    a.moveCrosshair(at(daily, '2026-12-22'));
    expect(b.crosshair).toEqual({ price: 10 + 98, time: stamp('2026-12-22') });
    expect(m.crosshair?.time).toBe(newYorkTime('2026-12-22', 15, 59));
    expect(a.calls).toEqual([]);
    a.moveCrosshair(null);
    expect(b.crosshair).toBeNull();
    expect(m.crosshair).toBeNull();
  });

  it('tells each linked chart which bar is marked, and when none is', () => {
    const { a, b } = setup();
    const told: { a: (number | null)[]; b: (number | null)[] } = { a: [], b: [] };
    a.linked.marked = (i) => told.a.push(i);
    b.linked.marked = (i) => told.b.push(i);
    a.pointer('pointerenter');
    a.moveCrosshair(at(daily, '2026-12-22'));
    expect(told.b).toEqual([98]);
    a.moveCrosshair(null);
    expect(told.b).toEqual([98, null]);
    // The chart under the pointer hears about its own bar from the library.
    expect(told.a).toEqual([]);
  });

  it('clears a target with no such bar, no price there, no price scale, or the bar out of view', () => {
    const { a, b } = setup();
    a.pointer('pointerenter');
    const show = () => a.moveCrosshair(at(daily, '2026-12-22'));
    show();
    expect(b.crosshair).not.toBeNull();
    a.moveCrosshair(0);
    expect(b.crosshair).toBeNull();

    b.range = { from: 0, to: 20 }; // the library would pin the crosshair to the edge, on a wrong date
    show();
    expect(b.crosshair).toBeNull();
    b.range = { from: 0, to: 100 };
    show();
    b.hasScale = false; // setCrosshairPosition would throw
    show();
    expect(b.crosshair).toBeNull();

    const times = daysTo('2026-12-23', 100);
    const pad = padBefore('1D', times, addTradingDays('2026-12-23', -499));
    const padded = new StubChart('p', new TimeMap('1D', [...pad, ...times]), pad.length);
    padded.range = { from: 0, to: 500 };
    const group = new LinkGroup();
    const source = new StubChart('s', daily);
    group.add(source.linked);
    group.add(padded.linked);
    source.pointer('pointerenter');
    source.moveCrosshair(10);
    expect(padded.crosshair).toBeNull();
    source.moveCrosshair(450);
    expect(padded.crosshair?.time).toBe(daily.timeAt(450));
  });

  it('sends one range a frame, only inside the family, and the crosshair again after it', () => {
    const { a, b, m } = setup();
    a.pointer('wheel');
    a.moveCrosshair(at(daily, '2026-12-22'));
    b.calls = [];
    m.calls = [];
    a.scroll(440.5, 480.5);
    a.scroll(441.5, 499.5);
    expect(b.calls).toEqual([]);
    frame();
    frame();
    expect(b.range).toEqual({ from: 41.5, to: 99.5 });
    expect(m.range).toEqual({ from: 0, to: 2000 });
    expect(b.calls).toEqual(['range', 'crosshair']);
    expect(m.calls).toEqual(['crosshair']);
  });

  it('does not send back a range it was given when the pointer arrives before it lands', () => {
    const { a, b } = setup();
    a.pointer('pointerenter');
    a.scroll(440, 480);
    frame();
    b.pointer('pointerenter');
    settle();
    expect(b.range).toEqual({ from: 40, to: 80 });
    expect(a.calls).not.toContain('range');
    b.scroll(20, 60);
    settle();
    expect(a.range).toEqual({ from: 420, to: 460 });
  });

  it('finishes the last scroll when the pointer moves on before the next frame', () => {
    const { a, b } = setup();
    a.pointer('pointerenter');
    a.scroll(440, 480);
    b.pointer('pointerenter');
    settle();
    expect(b.range).toEqual({ from: 40, to: 80 });
    expect(a.calls).not.toContain('range');
  });

  it('puts a chart back when a new bar scrolls it, and marks the same date again', () => {
    const { a, b, m } = setup();
    a.pointer('pointerenter');
    a.scroll(440, 499);
    a.moveCrosshair(at(daily, '2026-12-22'));
    settle();
    expect(b.range).toEqual({ from: 40, to: 99 });
    b.calls = [];
    m.calls = [];
    b.scroll(41, 100); // the library does this when a bar arrives and the last one is in view
    settle();
    expect(b.range).toEqual({ from: 40, to: 99 });
    expect(b.calls.filter((c) => c === 'range')).toHaveLength(1);
    expect(b.calls.at(-1)).toBe('crosshair');
    expect(b.crosshair?.time).toBe(stamp('2026-12-22'));
    expect(m.calls).not.toContain('range');
  });

  it.each(['pointed chart', 'other chart'])('stays lined up when the %s gets its new bar first', (first) => {
    const { a, b } = setup();
    a.pointer('pointerenter');
    a.scroll(440, 499);
    settle();
    const arrive = [() => a.scroll(a.range.from + 1, a.range.to + 1), () => b.scroll(b.range.from + 1, b.range.to + 1)];
    for (const update of first === 'pointed chart' ? arrive : arrive.reverse()) {
      update();
      settle();
    }
    expect(a.range).toEqual({ from: 441, to: 500 });
    expect(b.range).toEqual({ from: 41, to: 100 });
  });

  it('keeps to the chart that was scrolled when the pointer only rests on one with other limits', () => {
    const { a, b } = setup();
    b.limits = [80, 14_000];
    a.pointer('pointerenter');
    a.scroll(440, 499);
    settle();
    expect(b.range).toEqual({ from: 20, to: 99 });
    b.pointer('pointerenter');
    a.calls = [];
    for (let i = 1; i <= 3; i++) {
      a.scroll(440 + i, 499 + i); // a bar arrives on the chart that was scrolled
      settle();
    }
    expect(a.calls).not.toContain('range');
    expect(b.range).toEqual({ from: 23, to: 102 });
    b.scroll(0, 102);
    settle();
    expect(a.range).toEqual({ from: 400, to: 502 });
  });

  it('does not take a new bar on the chart under the pointer for a scroll', () => {
    const a = new StubChart('a', new TimeMap('1D', daysTo('2026-12-23', 500)));
    const b = new StubChart('b', new TimeMap('1D', daysTo('2026-12-23', 100)));
    a.range = b.range = { from: 0, to: 50 };
    b.limits = [80, 14_000];
    const group = new LinkGroup();
    [a, b].forEach((c) => group.add(c.linked));
    a.pointer('pointerenter');
    a.scroll(440, 499);
    settle();
    b.pointer('pointerenter');
    a.calls = [];
    for (const d of ['2026-12-24', '2026-12-28']) {
      b.linked.map.append(stamp(d));
      b.scroll(b.range.from + 1, b.range.to + 1);
      settle();
    }
    expect(a.calls).not.toContain('range');
    expect(a.range).toEqual({ from: 440, to: 499 });
    expect(b.range).toEqual({ from: 20, to: 99 });

    // A scroll by one bar with no new bar is the user's.
    b.scroll(21, 100);
    settle();
    expect(a.range).toEqual({ from: 421, to: 500 });
  });

  it.each(['a', 'b'])('puts a chart back when a bar arrives just after its new range, with the pointer on %s', (id) => {
    const { a, b } = setup();
    b.drawsAnyway = true;
    a.pointer('pointerenter');
    a.scroll(440, 499);
    settle();
    if (id === 'b') b.pointer('pointerenter');
    a.scroll(441, 500);
    frame();
    expect(b.range).toEqual({ from: 41, to: 100 });
    b.scroll(42, 101);
    settle();
    expect(b.range).toEqual({ from: 41, to: 100 });
    expect(a.range).toEqual({ from: 441, to: 500 });
  });

  it('sends nothing to a chart that is already there, and still notices its next bar', () => {
    const { a, b } = setup();
    a.pointer('pointerenter');
    a.scroll(440, 499);
    settle();
    b.calls = [];
    a.scroll(441, 500);
    b.scroll(41, 100);
    frame();
    expect(b.calls).not.toContain('range');
    b.scroll(42, 101);
    settle();
    expect(b.range).toEqual({ from: 41, to: 100 });
  });

  it.each(['pointermove', 'wheel'])('lets the user scroll with %s even while live bars keep arriving elsewhere', (type) => {
    const { a, b } = setup();
    a.pointer('pointerenter');
    a.scroll(440, 499);
    settle();
    b.pointer('pointerenter');
    a.scroll(441, 500);
    frame(); // a range is now on its way to b
    for (let i = 1; i <= 3; i++) {
      b.pointer(type, type === 'wheel' ? 0 : 1);
      b.scroll(40 - 5 * i, 99 - 5 * i);
      b.pointer(type, type === 'wheel' ? 0 : 1);
      b.scroll(38 - 5 * i, 97 - 5 * i);
      frame();
    }
    settle();
    expect(b.range).toEqual({ from: 23, to: 82 });
    expect(a.range).toEqual({ from: 423, to: 482 });
  });

  it('keeps daily charts together while the pointer is on a minute chart', () => {
    const { a, b, m } = setup();
    a.pointer('pointerenter');
    a.scroll(440, 499);
    settle();
    m.pointer('pointerenter');
    m.scroll(100, 400);
    b.scroll(41, 100);
    settle();
    expect(b.range).toEqual({ from: 40, to: 99 });

    // And a new minute does not make the daily charts draw again.
    a.calls = [];
    b.calls = [];
    m.scroll(101, 401);
    settle();
    expect([...a.calls, ...b.calls]).not.toContain('range');
    expect(m.range).toEqual({ from: 101, to: 401 });
  });

  it('goes by the chart under the pointer once the one that was scrolled is gone', () => {
    const { a, b, group } = setup();
    const c = new StubChart('c', year);
    group.add(c.linked);
    a.pointer('pointerenter');
    a.scroll(440, 499);
    settle();
    b.pointer('pointerenter');
    group.remove('a');
    c.scroll(41, 100);
    settle();
    expect(c.range).toEqual({ from: 40, to: 99 });
  });

  it('settles when a chart cannot show the whole range', () => {
    const { a, b } = setup();
    b.limits = [2, 3000];
    a.pointer('pointerenter');
    a.scroll(-5000, 499);
    settle();
    expect(b.range).toEqual({ from: -2900, to: 99 });
    b.calls = [];
    b.scroll(-2899, 100);
    settle();
    expect(b.range).toEqual({ from: -2900, to: 99 });
    expect(b.calls.filter((c) => c === 'range')).toHaveLength(1);
  });

  it('leaves a chart alone when it moves by itself and only the crosshair is linked', () => {
    const { a, b } = setup({ range: false });
    a.pointer('pointerenter');
    a.moveCrosshair(at(daily, '2026-12-22'));
    b.calls = [];
    b.scroll(1, 101);
    frame();
    frame();
    expect(b.range).toEqual({ from: 1, to: 101 });
    expect(b.calls).toContain('crosshair');
  });

  it('keeps a drag with the chart it started on', () => {
    const { a, b } = setup();
    a.pointer('pointerdown', 1);
    b.pointer('pointerenter', 1);
    b.pointer('pointermove', 1);
    a.scroll(440, 480);
    settle();
    expect(b.range).toEqual({ from: 40, to: 80 });
    b.pointer('pointermove', 0); // released over b
    a.calls = [];
    b.scroll(10, 60);
    settle();
    expect(a.range).toEqual({ from: 410, to: 460 });
  });

  it('can link the crosshair and the range separately', () => {
    const only = setup({ range: false });
    only.a.pointer('pointerenter');
    only.a.moveCrosshair(at(daily, '2026-12-22'));
    only.a.scroll(440, 480);
    frame();
    frame();
    expect(only.b.calls).not.toContain('range');
    expect(only.b.crosshair).not.toBeNull();

    const range = setup({ crosshair: false });
    range.a.pointer('pointerenter');
    range.a.moveCrosshair(at(daily, '2026-12-22'));
    range.a.scroll(440, 480);
    frame();
    frame();
    expect(range.b.calls).toEqual(['range']);
  });

  it('marks the same date again when asked, because the price there has moved', () => {
    const { a, b, group } = setup();
    a.pointer('pointerenter');
    a.moveCrosshair(450);
    settle();
    [a, b].forEach((c) => (c.calls = []));
    group.refresh();
    group.refresh();
    settle();
    expect(b.calls).toEqual(['crosshair']);
    expect(a.calls).toEqual([]);
    a.moveCrosshair(null);
    settle();
    b.calls = [];
    group.refresh();
    settle();
    expect(b.calls, 'nothing is marked, so there is nothing to do').toEqual([]);
  });

  it('lets go of charts', () => {
    const { a, b, m, group } = setup();
    a.pointer('pointerenter');
    a.moveCrosshair(at(daily, '2026-12-22'));
    group.remove('a');
    expect(a.listening).toBe(false);
    expect(b.crosshair).toBeNull();
    group.destroy();
    expect(b.listening || m.listening).toBe(false);
    a.scroll(1, 2);
    frame();
  });

  it('takes its crosshair off a chart that leaves, and off every chart when it ends', () => {
    const { a, b, m, group } = setup();
    a.pointer('pointerenter');
    a.moveCrosshair(at(daily, '2026-12-22'));
    group.remove('b');
    expect(b.crosshair).toBeNull();
    expect(m.crosshair).not.toBeNull();
    group.destroy();
    expect(m.crosshair).toBeNull();
    expect(a.calls).toEqual([]); // the pointer is still on this one, so its crosshair is its own
  });

  it('does not touch the crosshair on the way out when it is not linked', () => {
    const { a, b, m, group } = setup({ crosshair: false });
    a.pointer('pointerenter');
    group.remove('b');
    group.destroy();
    expect([...a.calls, ...b.calls, ...m.calls]).toEqual([]);
  });
});
