import { newYorkOffset, type YMD } from '../charts/calendar';
import type { PriceChart } from '../charts/priceChart';
import type { TrendLine } from '../charts/trendLine';
import { dateOf, stamp } from './sampleData';

export interface CheckResult {
  name: string;
  pass: boolean;
  detail: string;
}

export const MUST_BE_VISIBLE = 'The page must be visible while a test runs. Bring this tab to the front and run it again.';

/** Wait for so many screen updates. A hidden page gets none, so give up instead of waiting for ever. */
export function frames(count: number): Promise<void> {
  return new Promise((resolve, reject) => {
    const timeout = setTimeout(() => reject(new Error(MUST_BE_VISIBLE)), 3000);
    const step = (left: number) => {
      if (left > 0) requestAnimationFrame(() => step(left - 1));
      else {
        clearTimeout(timeout);
        resolve();
      }
    };
    step(count);
  });
}

/** The library takes mouse events in a page's first half second for touches and ignores them. */
export async function mouseReady(): Promise<void> {
  const wait = 600 - performance.now();
  if (wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
}

/** Collects results. A check passes when what the chart reports reads the same as what is expected. */
class Report {
  readonly results: CheckResult[] = [];

  async check(name: string, run: () => Promise<{ got: string; expected: string }>): Promise<void> {
    try {
      const { got, expected } = await run();
      const pass = got === expected;
      this.results.push({ name, pass, detail: pass ? got : `Expected ${expected}. Got ${got}.` });
    } catch (error) {
      this.results.push({ name, pass: false, detail: error instanceof Error ? error.message : String(error) });
    }
  }
}

/** A chart time in words: a date, or a date and New York time. */
function when(time: number | null): string {
  if (time === null) return 'no crosshair';
  if (time % 86_400 === 0) return dateOf(time);
  const local = new Date((time + newYorkOffset(time)) * 1000).toISOString();
  return `${local.slice(0, 10)} ${local.slice(11, 16)} New York time`;
}

/** The layer of the chart that listens to the mouse. */
function surface(c: PriceChart): HTMLElement {
  const canvas = c.chart.chartElement().querySelector<HTMLElement>('tr td:nth-child(2) canvas:last-of-type');
  if (!canvas) throw new Error('The chart has no drawing surface');
  return canvas;
}

/** Make this the chart the pointer is on, as linking sees it. */
function enter(c: PriceChart): void {
  c.element.dispatchEvent(new PointerEvent('pointerenter'));
}

/** Move a pretend mouse to the middle of a bar, through the same events a real one sends. */
export function pointAt(c: PriceChart, index: number): void {
  const x = c.chart.timeScale().logicalToCoordinate(index as never);
  if (x === null) throw new Error('The chart has no bars');
  const canvas = surface(c);
  const box = canvas.getBoundingClientRect();
  const at = { clientX: box.left + x, clientY: box.top + box.height / 2, cancelable: true };
  enter(c);
  canvas.dispatchEvent(new MouseEvent('mouseenter', at));
  canvas.dispatchEvent(new MouseEvent('mousemove', { ...at, bubbles: true }));
}

export function leave(c: PriceChart): void {
  surface(c).dispatchEvent(new MouseEvent('mouseleave'));
}

/** The time the chart itself says its crosshair is on. Applying options makes the library report it. */
function crosshairTime(c: PriceChart): number | null {
  let time: number | null = null;
  const listen = (p: { time?: unknown }) => {
    time = typeof p.time === 'number' ? p.time : null;
  };
  c.chart.subscribeCrosshairMove(listen);
  c.series.applyOptions({});
  c.chart.unsubscribeCrosshairMove(listen);
  return time;
}

/** First and last bar in view, as the chart itself reports them. */
function inView(c: PriceChart): string {
  const range = c.chart.timeScale().getVisibleRange();
  return range ? `${when(range.from as number)} to ${when(range.to as number)}` : 'nothing';
}

const on = (date: YMD) => ({ date, ts: null });

export interface LinkCharts {
  ten: PriceChart;
  year: PriceChart;
  week: PriceChart;
  minute: PriceChart;
}

/** The day left out of the one-year chart, a Wednesday. */
export const MISSING_DAY: YMD = '2026-09-16';

/** Expected dates are written out by hand, so these do not test the date code with itself. */
export async function checkLinks({ ten, year, week, minute }: LinkCharts): Promise<CheckResult[]> {
  const report = new Report();

  const lookAt = async (from: YMD, to: YMD) => {
    enter(ten);
    ten.chart.timeScale().setVisibleLogicalRange({ from: ten.map.indexOf(on(from))!, to: ten.map.indexOf(on(to))! });
    // The first chart, then linking, then the others each need a frame.
    await frames(6);
  };
  const point = async (c: PriceChart, date: YMD) => {
    pointAt(c, c.map.indexOf(on(date))!);
    await frames(2);
    const landed = when(crosshairTime(c));
    if (landed !== date) throw new Error(`The pretend mouse landed on ${landed}, not ${date}`);
  };

  const recent = () => lookAt('2026-07-01', '2026-12-23');

  await report.check('The crosshair lands on the same date with ten years and one year loaded', async () => {
    await recent();
    await point(year, '2026-10-14');
    return { got: when(crosshairTime(ten)), expected: '2026-10-14' };
  });
  await report.check('A Wednesday marks its own week on the weekly chart', async () => {
    await point(year, '2026-10-14');
    return { got: `week ending ${when(crosshairTime(week))}`, expected: 'week ending 2026-10-16' };
  });
  await report.check('A week marks its last trading day on the daily charts', async () => {
    await point(week, '2026-11-27');
    return {
      got: `${when(crosshairTime(ten))} and ${when(crosshairTime(year))}`,
      expected: '2026-11-27 and 2026-11-27',
    };
  });
  await report.check('A day marks its last minute on the 1-minute chart', async () => {
    await point(ten, '2026-12-21');
    return { got: when(crosshairTime(minute)), expected: '2026-12-21 15:59 New York time' };
  });
  await report.check('A minute marks its day and its week', async () => {
    const eleven = Date.UTC(2026, 11, 22, 16) / 1000;
    pointAt(minute, minute.map.indexOf({ date: '2026-12-22', ts: eleven })!);
    await frames(2);
    return {
      got: `${when(crosshairTime(ten))}, week ending ${when(crosshairTime(week))}`,
      expected: '2026-12-22, week ending 2026-12-23',
    };
  });
  await report.check('A day with no bar clears the crosshair instead of marking a neighbour', async () => {
    await point(ten, MISSING_DAY);
    return {
      got: `${when(crosshairTime(year))}, week ending ${when(crosshairTime(week))}`,
      expected: 'no crosshair, week ending 2026-09-18',
    };
  });
  await report.check('The crosshair stays on the right date while the chart scrolls under it', async () => {
    await point(ten, '2026-10-14');
    const time = ten.chart.timeScale();
    const view = time.getVisibleLogicalRange()!;
    time.setVisibleLogicalRange({ from: view.from - 15, to: view.to - 15 });
    await frames(6);
    // Read the follower first. Reading the chart under the pointer makes it send its crosshair again.
    const follower = when(crosshairTime(year));
    return { got: `${follower} and ${when(crosshairTime(ten))}`, expected: '2026-09-23 and 2026-09-23' };
  });

  await report.check('Scrolling the ten-year chart shows the same dates on the one-year chart', async () => {
    await lookAt('2026-03-02', '2026-06-26');
    return { got: inView(year), expected: '2026-03-02 to 2026-06-26' };
  });
  await report.check('The weekly chart shows the same weeks', async () => ({
    got: inView(week),
    expected: '2026-03-06 to 2026-06-26',
  }));
  await report.check('The 1-minute chart does not follow the daily chart', async () => ({
    got: inView(minute),
    // Where the page opens it. Reading it here instead would miss a chart that has already been moved.
    expected: '2026-12-21 09:30 New York time to 2026-12-23 15:59 New York time',
  }));
  await report.check('The one-year chart follows to dates before its own history', async () => {
    await lookAt('2019-03-04', '2019-08-30');
    return { got: inView(year), expected: '2019-03-04 to 2019-08-30' };
  });
  await report.check('Where a chart has no prices yet, it shows no crosshair', async () => {
    await point(ten, '2019-06-05');
    return {
      got: `${when(crosshairTime(year))}, week ending ${when(crosshairTime(week))}`,
      expected: 'no crosshair, week ending 2019-06-07',
    };
  });

  leave(ten);
  await recent().catch(() => {});
  return report.results;
}

export interface FutureLine {
  chart: PriceChart;
  line: TrendLine;
  /** Adds the next daily bar. */
  addBar: () => void;
}

/** Adds bars until the line's last date arrives, reading its place from the chart after each one. */
export async function checkFutureLine({ chart: c, line, addBar }: FutureLine): Promise<CheckResult[]> {
  const report = new Report();
  const time = c.chart.timeScale();
  const [start, end] = line.drawing.points;
  const place = () => {
    const at = line.coordinates();
    const last = time.timeToCoordinate(c.lastBar.time as never);
    if (!at || last === null) throw new Error('The line is not on the chart');
    return { ...at, barsAhead: Math.round(((at.x2 - last) / time.options().barSpacing) * 1000) / 1000 };
  };
  const pixel = (x: number | null) => (x === null ? 'not on the chart' : `${Math.round(x * 100) / 100} px`);

  await report.check('The line ends 20 trading days after the last bar', async () => {
    await frames(3);
    return { got: `${place().barsAhead} bars ahead`, expected: '20 bars ahead' };
  });
  await report.check('Each new bar brings the end exactly one bar closer, over Christmas, New Year and a long weekend', async () => {
    const got: number[] = [];
    for (let i = 0; i < 20; i++) {
      addBar();
      await frames(2);
      got.push(place().barsAhead);
    }
    return { got: got.join(' '), expected: Array.from({ length: 20 }, (_, i) => 19 - i).join(' ') };
  });
  await report.check('When Jan 21, 2027 arrives, its bar is where the line ends', async () => ({
    got: `${when(c.lastBar.time)} at ${pixel(place().x2)}`,
    expected: `2027-01-21 at ${pixel(time.timeToCoordinate(stamp('2027-01-21') as never))}`,
  }));
  await report.check('The start of the line is still on its own bar', async () => ({
    got: pixel(place().x1),
    expected: pixel(time.timeToCoordinate(stamp(start.date) as never)),
  }));
  await report.check('Both ends are still at their prices', async () => {
    const { y1, y2 } = place();
    const price = (y: number) => c.series.coordinateToPrice(y)?.toFixed(2) ?? 'no price';
    return { got: `${price(y1)} and ${price(y2)}`, expected: `${start.price.toFixed(2)} and ${end.price.toFixed(2)}` };
  });
  return report.results;
}
