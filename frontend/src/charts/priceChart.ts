import {
  CandlestickSeries,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  TickMarkType,
  type IChartApi,
  type ISeriesApi,
  type Time,
  type UTCTimestamp,
} from 'lightweight-charts';
import { newYorkOffset, type YMD } from './calendar';
import { createDatedChart } from './dates';
import type { LinkedChart } from './link';
import { isIntraday, padBefore, TimeMap, type Timeframe } from './timeMap';

export interface Bar {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  /** Made from a price alone, so it has no open, high or low to read out. */
  closeOnly?: true;
}

export interface PriceChartOptions {
  timeframe: Timeframe;
  bars: readonly Bar[];
  /** Fill the time before the first bar with empty points from this date, to line up with a longer history. */
  padFrom?: YMD;
  volume?: boolean;
  /** Lengths of the moving averages to draw, in bars. */
  averages?: readonly number[];
}

const INK = { background: '#101216', text: '#9aa1ab', grid: '#1a1d23', label: '#3a3f48', up: '#d5d9e0', down: '#5f6875' };
/** Steps of the accent colour, light for the shortest average. */
export const AVERAGE_COLORS = ['#f0c896', '#c98d3f', '#8a5f28'];

const at = (time: number): UTCTimestamp => time as UTCTimestamp;
const two = (n: number): string => String(n).padStart(2, '0');

/** Intraday times are shown as New York time. The library would show UTC. */
function newYorkClock(time: number): { day: string; clock: string } {
  const d = new Date((time + newYorkOffset(time)) * 1000);
  const day = d.toLocaleDateString('en-US', { timeZone: 'UTC', month: 'short', day: 'numeric' });
  return { day, clock: `${two(d.getUTCHours())}:${two(d.getUTCMinutes())}` };
}

const intradayLabels = {
  localization: {
    timeFormatter: (time: Time) => {
      const { day, clock } = newYorkClock(time as number);
      return `${day}, ${clock}`;
    },
  },
  timeScale: {
    timeVisible: true,
    secondsVisible: false,
    tickMarkFormatter: (time: Time, type: TickMarkType) => {
      const { day, clock } = newYorkClock(time as number);
      return type >= TickMarkType.Time ? clock : type === TickMarkType.DayOfMonth ? day : null;
    },
  },
};

/**
 * One candle chart with its TimeMap. Bars go through here so that the chart and the map are
 * always given the same points and never disagree about which bar is which.
 */
export class PriceChart {
  readonly chart: IChartApi;
  readonly series: ISeriesApi<'Candlestick'>;
  readonly map: TimeMap;
  private bars: Bar[] = [];
  private padding = 0;
  private readonly volume: ISeriesApi<'Histogram'> | null = null;
  private readonly averages: { length: number; series: ISeriesApi<'Line'> }[] = [];

  constructor(
    readonly element: HTMLElement,
    private readonly o: PriceChartOptions,
  ) {
    // Read before anything is drawn, so that bars in the wrong order leave no half-made chart behind.
    this.map = new TimeMap(o.timeframe, o.bars.map((b) => b.time));

    this.chart = createDatedChart(element, {
      autoSize: true,
      layout: {
        background: { color: INK.background },
        textColor: INK.text,
        fontSize: 12,
        // The credit TradingView asks for is in the main menu instead.
        attributionLogo: false,
      },
      grid: { vertLines: { color: INK.grid }, horzLines: { color: INK.grid } },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: INK.text, labelBackgroundColor: INK.label },
        horzLine: { color: INK.text, labelBackgroundColor: INK.label },
      },
      rightPriceScale: { borderVisible: false, minimumWidth: 64 },
      timeScale: {
        borderVisible: false,
        // Small enough to fit 5,000 bars in one ninth of the window.
        minBarSpacing: 0.05,
        enableConflation: true,
        // Otherwise a wider price label would move the left edge off the linked dates.
        lockVisibleTimeRangeOnResize: true,
      },
    }, isIntraday(o.timeframe));
    if (isIntraday(o.timeframe)) this.chart.applyOptions(intradayLabels);

    if (o.volume) {
      this.volume = this.chart.addSeries(HistogramSeries, {
        priceScaleId: '',
        priceFormat: { type: 'volume' },
        color: INK.label,
        lastValueVisible: false,
        priceLineVisible: false,
      });
      this.volume.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    }
    this.series = this.chart.addSeries(CandlestickSeries, {
      upColor: INK.up,
      downColor: INK.down,
      wickUpColor: INK.up,
      wickDownColor: INK.down,
      borderVisible: false,
      priceLineVisible: false,
    });
    o.averages?.forEach((length, i) => {
      const series = this.chart.addSeries(LineSeries, {
        color: AVERAGE_COLORS[i % AVERAGE_COLORS.length],
        lineWidth: 1,
        lastValueVisible: false,
        priceLineVisible: false,
        crosshairMarkerVisible: false,
      });
      this.averages.push({ length, series });
    });
    this.replace(o.bars);
  }

  /** Replace every bar. */
  replace(bars: readonly Bar[]): void {
    const { timeframe, padFrom } = this.o;
    this.bars = bars.map((b) => ({ ...b }));
    const times = this.bars.map((b) => b.time);
    const pad = padFrom ? padBefore(timeframe, times, padFrom) : [];
    this.padding = pad.length;
    this.map.replace([...pad, ...times]);

    this.volume?.setData(this.bars.map((b) => ({ time: at(b.time), value: b.volume })));
    this.series.setData([...pad.map((time) => ({ time: at(time) })), ...this.bars.map((b) => ({ ...b, time: at(b.time) }))]);
    for (const { length, series } of this.averages) {
      let sum = 0;
      const points: { time: UTCTimestamp; value: number }[] = [];
      this.bars.forEach((b, n) => {
        sum += b.close - (n >= length ? this.bars[n - length].close : 0);
        if (n >= length - 1) points.push({ time: at(b.time), value: sum / length });
      });
      series.setData(points);
    }
  }

  get lastBar(): Bar {
    return this.bars[this.bars.length - 1];
  }

  /** Replace the last bar, or add the next one. */
  update(bar: Bar): void {
    const before = this.map.length;
    this.map.append(bar.time);
    const last = { ...bar, time: this.map.timeAt(this.map.length - 1) };
    if (this.map.length > before) this.bars.push(last);
    else this.bars[this.bars.length - 1] = last;

    const time = at(last.time);
    this.series.update({ ...last, time });
    this.volume?.update({ time, value: last.volume });
    for (const { length, series } of this.averages) {
      if (this.bars.length < length) continue;
      const sum = this.bars.slice(-length).reduce((total, b) => total + b.close, 0);
      series.update({ time, value: sum / length });
    }
  }

  linked(id: string): LinkedChart {
    const { chart, series, map, element } = this;
    return { id, chart, series, map, element, valueAt: (index) => this.bars[index - this.padding]?.close ?? null };
  }

  destroy(): void {
    this.chart.remove();
  }
}
