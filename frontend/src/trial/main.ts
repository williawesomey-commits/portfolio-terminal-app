import { addTradingDays, tradingDaysBetween, type YMD } from '../charts/calendar';
import { parseDrawing, type Drawing, type DrawingStore } from '../charts/drawing';
import { DrawingController } from '../charts/drawingController';
import { LinkGroup, mapRange } from '../charts/link';
import { AVERAGE_COLORS, PriceChart, type PriceChartOptions } from '../charts/priceChart';
import {
  checkFutureLine,
  checkLinks,
  frames,
  leave,
  MISSING_DAY,
  mouseReady,
  MUST_BE_VISIBLE,
  pointAt,
  type CheckResult,
  type FutureLine,
  type LinkCharts,
} from './checks';
import { dailyBar, dailyBars, dateOf, minuteBars, NEXT_DAYS, nextTick, random, stamp, weeklyBars } from './sampleData';
import { frameStats, LIMIT_MS, measureFrames, viewAt, type FrameStats } from './speed';

interface SpeedResult extends FrameStats {
  charts: number;
  barsPerChart: number;
  detail: string;
}

declare global {
  interface Window {
    trial: {
      speed(seconds?: number): Promise<SpeedResult>;
      links(): Promise<CheckResult[]>;
      futureLine(): Promise<CheckResult[]>;
    };
  }
}

type ViewName = 'speed' | 'links' | 'future';
interface View {
  destroy(): void;
}

const find = <T extends HTMLElement = HTMLElement>(id: string): T => document.getElementById(id) as T;
const stage = find('stage');
const results = find('results');
const note = find('note');
const actions = find('actions');

const SPEED_CHARTS = 9;
const SPEED_BARS = 5000;
const AVERAGES = [20, 50, 200];
const LAST_DAY: YMD = '2026-12-23';

function make(tag: string, className: string, text = ''): HTMLElement {
  const element = document.createElement(tag);
  element.className = className;
  element.textContent = text;
  return element;
}

function addChart(title: string, o: PriceChartOptions): PriceChart {
  const cell = make('section', 'cell');
  const element = make('div', 'chart');
  cell.append(make('h2', '', title), element);
  stage.append(cell);
  return new PriceChart(element, o);
}

function addButton(label: string, onClick: () => void): void {
  const button = make('button', '', label);
  button.addEventListener('click', onClick);
  actions.append(button);
}

// --- Speed ---

function buildSpeed(): View & { charts: PriceChart[]; updates: readonly number[] } {
  stage.className = 'nine';
  note.textContent = 'Nine daily charts, 5,000 bars each, one live update a second. Light candles closed up, dark ones down.';
  AVERAGES.forEach((length, i) => {
    const key = make('span', 'key', `${length}-day average`);
    key.style.setProperty('--key', AVERAGE_COLORS[i]);
    note.append(key);
  });
  addButton('Run speed test (10 seconds)', () => void window.trial.speed());

  const group = new LinkGroup();
  const timers: number[] = [];
  const updates = Array.from({ length: SPEED_CHARTS }, () => 0);
  const charts = Array.from({ length: SPEED_CHARTS }, (_, i) => {
    const bars = dailyBars(LAST_DAY, SPEED_BARS, i + 1);
    const c = addChart(`Sample ${i + 1}`, { timeframe: '1D', bars, volume: true, averages: AVERAGES });
    c.chart.timeScale().setVisibleLogicalRange(viewAt(0, SPEED_BARS));
    group.add(c.linked(`speed-${i}`));
    const next = random(100 + i);
    const update = () => {
      c.update(nextTick(c.lastBar, next));
      updates[i]++;
    };
    // Spread over the second, as real prices would be.
    timers.push(
      window.setTimeout(() => {
        update();
        timers.push(window.setInterval(update, 1000));
      }, (i * 1000) / SPEED_CHARTS),
    );
    return c;
  });
  return {
    charts,
    updates,
    destroy() {
      // Timeouts and intervals share one list of ids, so this clears both.
      timers.forEach((id) => window.clearInterval(id));
      group.destroy();
      charts.forEach((c) => c.destroy());
    },
  };
}

async function measureSpeed(seconds: number): Promise<SpeedResult> {
  const size = { charts: SPEED_CHARTS, barsPerChart: SPEED_BARS };
  const failed = (detail: string): SpeedResult => ({ ...frameStats([]), ...size, detail });
  if (document.hidden) return failed(MUST_BE_VISIBLE);
  try {
    const { charts, updates } = show('speed');
    const [first] = charts;
    await frames(5);
    // With the crosshair on, all nine charts also redraw it, as they would for a real user.
    pointAt(first, SPEED_BARS - 60);
    const updatesBefore = [...updates];
    const { intervals, complete } = await measureFrames(seconds, (elapsed) =>
      first.chart.timeScale().setVisibleLogicalRange(viewAt(elapsed, SPEED_BARS)),
    );
    if (!complete) return failed(MUST_BE_VISIBLE);
    // A fast result means nothing if the other charts stood still or no prices arrived.
    if (updates.some((n, i) => n - updatesBefore[i] < Math.max(1, Math.floor(seconds / 2)))) {
      return failed('Some charts did not get their live updates during the test, so the speed does not count.');
    }
    await frames(6);
    const lead = first.chart.timeScale().getVisibleLogicalRange()!;
    const follows = (c: PriceChart) => {
      const view = c.chart.timeScale().getVisibleLogicalRange();
      return view !== null && Math.abs(view.from - lead.from) < 0.5 && Math.abs(view.to - lead.to) < 0.5;
    };
    if (!charts.every(follows)) {
      return failed('Some charts did not scroll with the first one, so the speed does not count.');
    }
    leave(first);
    const stats = frameStats(intervals);
    const slowest = Math.max(...intervals).toFixed(1);
    const detail = `95% of frames took ${stats.p95.toFixed(2)} ms or less. The limit is ${LIMIT_MS} ms. The slowest took ${slowest} ms.`;
    return { ...stats, ...size, detail };
  } catch (error) {
    return failed(error instanceof Error ? error.message : String(error));
  }
}

// --- Links ---

function buildLinks(): View & { charts: LinkCharts } {
  stage.className = 'four';
  note.textContent =
    'Point at one chart and the others mark the same date. The three longer charts also scroll and zoom together.';
  addButton('Check the links', () => void window.trial.links());

  const daily = dailyBars(LAST_DAY, 2520, 21);
  const missing = stamp(MISSING_DAY);
  const charts: LinkCharts = {
    ten: addChart('Ten years, daily', { timeframe: '1D', bars: daily }),
    year: addChart('One year, daily, with Sep 16 left out on purpose', {
      timeframe: '1D',
      bars: daily.slice(-252).filter((b) => b.time !== missing),
      padFrom: dateOf(daily[0].time),
    }),
    week: addChart('Ten years, weekly', { timeframe: '1W', bars: weeklyBars(daily) }),
    minute: addChart('Thirteen days, 1-minute, New York time', { timeframe: '1m', bars: minuteBars(daily.slice(-13), 22) }),
  };
  const group = new LinkGroup();
  const { ten, minute } = charts;
  const start = { from: ten.map.length - 126, to: ten.map.length + 4 };
  for (const [id, c] of Object.entries(charts)) {
    group.add(c.linked(id));
    const range = mapRange(ten.map, c.map, start);
    if (range) c.chart.timeScale().setVisibleLogicalRange(range);
  }
  minute.chart.timeScale().setVisibleLogicalRange({ from: minute.map.length - 3 * 390, to: minute.map.length - 1 });
  return {
    charts,
    destroy() {
      group.destroy();
      Object.values(charts).forEach((c) => c.destroy());
    },
  };
}

// --- Future line ---

/** Keeps drawings as text until the page is closed, so each one is read back the way a saved one would be. */
function memoryStore(first: Drawing): DrawingStore {
  const saved = new Map([[first.id, JSON.stringify(first)]]);
  return {
    load: (symbol) => [...saved.values()].map((text) => JSON.parse(text)).filter((d) => d.symbol === symbol),
    save: (d) => void saved.set(d.id, JSON.stringify(d)),
    remove: (id) => void saved.delete(id),
  };
}

function buildFuture(): View & { future: FutureLine } {
  stage.className = 'one';
  const bars = dailyBars('2026-12-21', 750, 33);
  const c = addChart('One line, drawn 20 trading days ahead', { timeframe: '1D', bars });
  const from = bars[bars.length - 40];
  const drawing = parseDrawing({
    version: 1,
    id: 'trial-line',
    symbol: 'SAMPLE',
    tool: 'trend-line',
    timeframe: '1D',
    points: [
      { date: dateOf(from.time), ts: null, price: from.low },
      { date: '2027-01-21', ts: null, price: c.lastBar.close },
    ],
    style: { color: '#e0a458', width: 2 },
  });
  if ('unreadable' in drawing) throw new Error(drawing.reason);

  const controller = new DrawingController({
    chart: c.chart,
    series: c.series,
    element: c.element,
    map: () => c.map,
    symbol: 'SAMPLE',
    timeframe: '1D',
    store: memoryStore(drawing),
    onUnreadable: (reason) => showResults([{ name: 'Saved drawing', pass: false, detail: reason }]),
  });
  c.chart.timeScale().setVisibleLogicalRange({ from: bars.length - 80, to: bars.length + 25 });

  const next = random(34);
  let added = 0;
  const describe = () => {
    const last = dateOf(c.lastBar.time);
    const left = tradingDaysBetween(last, '2027-01-21');
    const ahead = left > 0 ? `${left} trading days after` : left === 0 ? 'the same day as' : `${-left} trading days before`;
    note.textContent = `The line ends on 2027-01-21, ${ahead} the last bar, ${last}. Drag an end or the whole line. Delete removes it.`;
  };
  const addBar = () => {
    const day = NEXT_DAYS[added] ?? addTradingDays(dateOf(c.lastBar.time), 1);
    added++;
    c.update(dailyBar(stamp(day), c.lastBar.close, next));
    describe();
  };
  describe();
  addButton('Add ten daily bars', () => {
    for (let i = 0; i < 10; i++) addBar();
  });
  addButton('Draw a line', () => controller.startTrendLine());
  addButton('Check the line', () => void window.trial.futureLine());
  return {
    future: { chart: c, line: controller.lines[0], addBar },
    destroy() {
      controller.destroy();
      c.destroy();
    },
  };
}

// --- Page ---

const views = { speed: buildSpeed, links: buildLinks, future: buildFuture };
let current: View | null = null;

function show<N extends ViewName>(name: N): ReturnType<(typeof views)[N]> {
  current?.destroy();
  current = null;
  for (const area of [stage, results, note, actions]) area.replaceChildren();
  document.querySelectorAll<HTMLButtonElement>('nav button').forEach((b) => {
    b.setAttribute('aria-pressed', String(b.dataset.view === name));
  });
  const view = views[name]() as ReturnType<(typeof views)[N]>;
  current = view;
  return view;
}

function showResults(list: CheckResult[]): void {
  results.replaceChildren(
    ...list.map(({ name, pass, detail }) => {
      const row = make('li', pass ? 'pass' : 'fail');
      row.append(make('strong', '', pass ? 'Pass' : 'Fail'), make('span', '', name), make('span', 'detail', detail));
      return row;
    }),
  );
}

let running = false;

/** Runs one test at a time, with the real mouse kept off the page so that it cannot change the result. */
async function exclusively<T>(run: () => Promise<T>): Promise<T> {
  if (running) throw new Error('Another test is still running.');
  const setRunning = (on: boolean) => {
    running = on;
    document.body.classList.toggle('running', on);
    for (const area of [find('header'), stage]) area.inert = on;
  };
  setRunning(true);
  try {
    await mouseReady();
    return await run();
  } finally {
    setRunning(false);
  }
}

async function runChecks(run: () => Promise<CheckResult[]>): Promise<CheckResult[]> {
  const list = await exclusively(async () => {
    if (document.hidden) return [{ name: 'The page is visible', pass: false, detail: MUST_BE_VISIBLE }];
    return run();
  });
  showResults(list);
  return list;
}

window.trial = {
  async speed(seconds = 10) {
    const result = await exclusively(() => measureSpeed(seconds));
    showResults([{ name: `Nine charts, ${result.frames} frames`, pass: result.pass, detail: result.detail }]);
    return result;
  },
  links: () => runChecks(() => checkLinks(show('links').charts)),
  futureLine: () => runChecks(() => checkFutureLine(show('future').future)),
};

document.querySelectorAll<HTMLButtonElement>('nav button').forEach((button) => {
  button.addEventListener('click', () => show(button.dataset.view as ViewName));
});
show('speed');
