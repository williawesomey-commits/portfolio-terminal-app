// Which dates a chart's axis names. Left alone, the library names whatever fits, so a chart of two years reads May, Sep, May, Aug.
// Here dates come in steps a person would choose, and a step is named only when there is room for every one of its dates.
import { createChartEx, defaultHorzScaleBehavior, type DeepPartial, type IChartApi, type LocalizationOptions, type TickMark, type TickMarkWeightValue, type Time, type TimeChartOptions, type TimeScalePoint } from 'lightweight-charts';
import { newYorkOffset } from './calendar';

const DAY = 86_400;
const MONDAY = 4 * DAY; // 1970 began on a Thursday, so its first Monday was the 5th.
const week = (t: number): number => Math.floor((t - MONDAY) / (7 * DAY));

/**
 * How coarse a step a bar begins, from its time and the one before it. A coarser step is named first. The library's own
 * weights are 70 for a year, 60 for a month, 50 for a day and 20 to 33 within a day. The ones between them are ours.
 */
export function step(time: number, before: number, intraday: boolean): number {
  // The day turns in New York for prices within a day. A daily bar already stands at its own midnight.
  const [t, b] = intraday ? [time + newYorkOffset(time), before + newYorkOffset(before)] : [time, before];
  const [now, was] = [new Date(t * 1000), new Date(b * 1000)];
  const [year, month] = [now.getUTCFullYear(), now.getUTCMonth()];
  // Each step holds every date of the coarser one, or two of them would stand side by side and crowd both out.
  if (year !== was.getUTCFullYear()) return year % 20 === 0 ? 78 : year % 4 === 0 ? 76 : year % 2 === 0 ? 74 : 70;
  if (month !== was.getUTCMonth()) return month === 6 ? 66 : month % 3 === 0 ? 64 : 60;
  if (week(t) !== week(b)) {
    // The start of a week that falls beside the start of a month gives way to it.
    const month1 = new Date((t - 4 * DAY) * 1000).getUTCMonth() !== month;
    const month2 = new Date((t + 2 * DAY) * 1000).getUTCMonth() !== month;
    return month1 || month2 ? 50 : 55;
  }
  if (Math.floor(t / DAY) !== Math.floor(b / DAY)) return 50;
  const minutes = (t % DAY) / 60;
  // 13:00 is nearest the middle of a day that runs from 9:30 to 16:00.
  if (minutes === 780) return 33;
  if (minutes === 660 || minutes === 900) return 32;
  if (minutes % 60 === 0) return 30;
  if (minutes % 30 === 0) return 22;
  return minutes % 5 === 0 ? 21 : 20;
}

/** The steps a chart can name at each interval, finest first, and about how many bars lie between two dates of each. */
const APART = {
  '1m': [[21, 5], [22, 30], [30, 60], [32, 120], [50, 390]],
  '5m': [[32, 18], [33, 36], [50, 78]], '1h': [[50, 7], [55, 28], [60, 140]],
  Day: [[50, 1], [55, 5], [60, 20], [64, 62], [66, 125], [70, 250]], Week: [[60, 4], [64, 13], [66, 26], [70, 52]],
} as const;
/** The room the library keeps for a name, from the size of its letters. It counts in names of eight, and ours have seven. */
const LETTERS = 7;
const room = (font: number): number => ((font + 4) * 5 * LETTERS) / 8;

/** The first bar to show: the one asked for, or the one just after a date whose name the left edge would cut in half. */
export function clearStart(times: readonly number[], from: number, interval: keyof typeof APART, bar: number, font: number): number {
  const least = APART[interval].find(([, bars]) => bars * bar >= room(font))?.[0] ?? Infinity;
  // Half of Dec 21, in letters a little over half as wide as they are high.
  const half = Math.ceil((1.9 * font) / bar);
  for (let k = Math.min(times.length - 1, from + half); k >= Math.max(1, from); k--) if (step(times[k], times[k - 1], interval !== 'Day' && interval !== 'Week') >= least) return k + 1;
  return from;
}

/** The library writes a date by its own weights, so ours are given back as the one below. */
const own = (w: number): number => (w >= 70 ? 70 : w >= 60 ? 60 : w >= 50 ? 50 : w);

class Steps extends defaultHorzScaleBehavior() {
  intraday = false;
  override fillWeightsForPoints(points: readonly { -readonly [K in keyof TimeScalePoint]: TimeScalePoint[K] }[], start: number): void {
    // Nothing is known about what came before the first bar, so it is never named.
    for (let k = start; k < points.length; k++) points[k].timeWeight = (k ? step(points[k].originalTime as number, points[k - 1].originalTime as number, this.intraday) : 0) as TickMarkWeightValue;
  }
  override formatTickmark(mark: TickMark, how: LocalizationOptions<Time>): string {
    return super.formatTickmark({ ...mark, weight: own(mark.weight) as TickMarkWeightValue }, how);
  }
}

/** A chart whose axis names its dates in even steps. Otherwise the library's own. */
export function createDatedChart(element: HTMLElement, options: DeepPartial<TimeChartOptions>, intraday = false): IChartApi {
  const steps = new Steps();
  steps.intraday = intraday;
  // The library would make some dates bold, going by weights that are ours now.
  return createChartEx<Time, Steps>(element, steps, { ...options, localization: { dateFormat: "dd MMM 'yy", ...options.localization }, timeScale: { uniformDistribution: true, tickMarkMaxCharacterLength: LETTERS, allowBoldLabels: false, ...options.timeScale } }) as unknown as IChartApi;
}
