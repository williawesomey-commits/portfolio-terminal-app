import type { DeepPartial, IChartApi, ISeriesApi, LineWidth, SeriesType, TimeChartOptions } from 'lightweight-charts';
import { textOn } from './colour';

/** What every chart shares: its colours, its writing, a crosshair, and labels that never cover half a number. */

export const css = (name: string): string => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
/** The size of the writing on an axis, for a size of body text. */
export const small = (rem: number): number => 0.857 * rem;
/** The weight of a line. The one you picked is a little heavier. */
export const stroke = (picked = false): LineWidth => (picked ? 2 : 1.5) as LineWidth;
/** A label on the price axis, with whichever writing reads best on it. */
export const tagged = (name: string): { axisLabelColor: string; axisLabelTextColor: string } => ({ axisLabelColor: css(name), axisLabelTextColor: textOn(css(name), [css('--deep'), css('--paper')]) });

export function dress(chart: IChartApi, rem: number): void {
  // The lines under the pointer and their labels are drawn in ./marks.
  const cross = { visible: false, labelVisible: false };
  chart.applyOptions({
    layout: { background: { color: css('--panel') }, textColor: css('--ink'), fontFamily: css('--face'), fontSize: small(rem), attributionLogo: false },
    // Dotted guide lines across, and none upright.
    grid: { vertLines: { visible: false }, horzLines: { color: css('--grid'), style: 4 } },
    crosshair: { vertLine: cross, horzLine: cross },
    rightPriceScale: { borderVisible: true, borderColor: css('--rule'), entireTextOnly: true, minimumWidth: Math.round(4.1 * rem), scaleMargins: { top: 0.06, bottom: 0.05 } },
    timeScale: { borderVisible: true, borderColor: css('--rule'), minBarSpacing: 0.05 },
  } as DeepPartial<TimeChartOptions>);
}

/** Tells whether the pointer is on a chart. On every chart linked to it the title bar already gives the reading, so there the line is enough. */
export function pointed(element: HTMLElement, tell: (on: boolean) => void): () => void {
  let on = false;
  const show = (now: boolean) => { if (on !== now) tell((on = now)); };
  const [here, gone] = [() => show(true), () => show(false)];
  element.addEventListener('pointermove', here, { capture: true });
  element.addEventListener('pointerleave', gone);
  return () => { element.removeEventListener('pointermove', here, { capture: true }); element.removeEventListener('pointerleave', gone); };
}

/** Where a tag stands: at its price, but whole at the ends of the axis, as the library keeps its own. Null once its price is out of sight. */
const stand = (y: number | null, high: number, height: number): number | null => (y === null || y <= -high / 2 || y >= height + high / 2 ? null : Math.max(high / 2, Math.min(height - high / 2 - 1, y)));
/**
 * A number on the price axis makes way for a tag that would cover half of it. The library pushes two close tags apart,
 * so a pair needs more room. A shorter number is filled out in front, so the points line up.
 */
export const clearOf = (series: ISeriesApi<SeriesType>, tags: readonly number[], say: (n: number) => string, rem: number) => (prices: number[]): string[] => {
  const [high, height] = [Math.round(1.42 * small(rem)), series.getPane().getHeight()];
  const taken = tags.map((t) => stand(series.priceToCoordinate(t), high, height)).filter((y) => y !== null);
  const reach = taken.map((t, k) => (taken.some((o, j) => j !== k && Math.abs(o - t) < 1.5 * rem) ? 2.4 : 1.25) * rem);
  const texts = prices.map(say);
  const wide = Math.max(...texts.map((t) => t.length));
  return prices.map((n, i) => { const y = series.priceToCoordinate(n); return y !== null && taken.some((t, k) => Math.abs(t - y) < reach[k]) ? '' : texts[i].padStart(wide, '\u2007'); });
};
