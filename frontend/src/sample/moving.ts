import { newYorkOffset, sessionHours, sessionSlots } from '../charts/calendar';
import type { Bar, Frame } from '../data/shapes';
import type { Source } from '../data/source';
import { random } from '../trial/sampleData';
import { known, NOW, stale, TODAY } from './prices';

// The made-up prices, moving as live ones would. For watching the charts, and for the browser check. The app itself never uses it.

const { close: CLOSES } = sessionHours(TODAY)!;
const MINUTES: Partial<Record<Frame, number>> = { '1m': 1, '5m': 5, '1h': 60 };
const slots = new Map(Object.entries(MINUTES).map(([frame, minutes]) => [frame, sessionSlots(TODAY, minutes)]));

/** A list with one more price in it: the last bar moves, or the next one starts. */
function carried(list: readonly Bar[], frame: Frame, time: number, price: number): Bar[] {
  const last = list[list.length - 1];
  const starts = slots.get(frame)?.findLast((s) => s <= time) ?? last.time;
  if (starts > last.time) return [...list, { time: starts, open: price, high: price, low: price, close: price, volume: 0 }];
  return [...list.slice(0, -1), { ...last, close: price, high: Math.max(last.high, price), low: Math.min(last.low, price) }];
}

const clock = (time: number): string => {
  const [h, m] = new Date((time + newYorkOffset(time)) * 1000).toISOString().slice(11, 16).split(':');
  return `${Number(h) % 12 || 12}:${m} ${Number(h) < 12 ? 'am' : 'pm'}`;
};

/** Market prices move. The made-up holdings stay as they are. */
export class Moving {
  /** What the app is given. A new one after every change, because a source never changes once it is handed over. */
  source: Source;
  private readonly times: number[] = [];
  private readonly walks = new Map<string, { next: () => number; swing: number; prices: number[] }>();
  /** Each list as it last was, and how many prices are in it. */
  private readonly lists = new Map<string, { list: readonly Bar[]; upTo: number }>();

  constructor(private readonly base: Source) {
    this.source = this.shown();
  }

  /** So many seconds pass, and every open market gets one new price. */
  tick(seconds: number): void {
    const time = Math.min((this.times.at(-1) ?? NOW) + seconds, CLOSES - 1);
    if (time > (this.times.at(-1) ?? NOW)) this.times.push(time);
    this.source = this.shown();
  }

  /** An older bar turns out to have been wrong. */
  correct(symbol: string, frame: Frame, ago: number, by: number): void {
    const list = this.bars(symbol, frame, this.times.length)!;
    const right = list.map((b, k) => (k === list.length - 1 - ago ? { ...b, open: b.open * by, high: b.high * by, low: b.low * by, close: b.close * by } : b));
    this.lists.set(`${frame} ${symbol}`, { list: right, upTo: this.times.length });
    this.source = this.shown();
  }

  /** News comes with nothing new in it. */
  same(): void {
    this.source = this.shown();
  }

  private price(symbol: string, n: number): number {
    const walk = this.walks.get(symbol) ?? { next: random([...symbol].reduce((t, c) => t * 37 + c.charCodeAt(0), 3)), swing: this.swing(symbol), prices: [this.base.quote(symbol)!.last] };
    this.walks.set(symbol, walk);
    const { next, swing, prices } = walk;
    for (let k = prices.length; k <= n; k++) {
      const seconds = this.times[k - 1] - (this.times[k - 2] ?? NOW);
      // Three numbers from 0 to 1 have a spread of a half.
      prices.push(prices[k - 1] * (1 + 2 * swing * Math.sqrt(seconds) * (next() + next() + next() - 1.5)));
    }
    return prices[n];
  }

  /** How far a price wanders in one second, as a share of it, from the usual height of its five-minute candles. */
  private swing(symbol: string): number {
    const heights = this.base.bars(symbol, '5m')!.slice(-200).map((b) => b.high / b.low - 1).sort((a, b) => a - b);
    // A price that wanders covers about 1.6 times its spread from top to bottom.
    return heights[Math.floor(heights.length / 2)] / (1.6 * Math.sqrt(300));
  }

  private bars(symbol: string, frame: Frame, upTo: number): readonly Bar[] | null {
    const s = known(symbol);
    if (!s || stale(s)) return this.base.bars(symbol, frame);
    const key = `${frame} ${s}`;
    let { list, upTo: from } = this.lists.get(key) ?? { list: this.base.bars(s, frame)!, upTo: 0 };
    for (; from < upTo; from++) list = carried(list, frame, this.times[from], this.price(s, from + 1));
    this.lists.set(key, { list, upTo: from });
    return list;
  }

  private shown(): Source {
    const upTo = this.times.length;
    // Read once and kept, so that this source gives the same answer after the prices have moved on.
    const kept = new Map<string, readonly Bar[] | null>();
    const bars = (symbol: string, frame: Frame) => {
      const key = `${frame} ${symbol}`;
      if (!kept.has(key)) kept.set(key, this.bars(symbol, frame, upTo));
      return kept.get(key)!;
    };
    return {
      ...this.base,
      clock: clock(this.times.at(-1) ?? NOW),
      bars,
      quote: (symbol) => {
        const [q, s] = [this.base.quote(symbol), known(symbol)];
        return q && s && !stale(s) ? { ...q, last: this.price(s, upTo) } : q;
      },
    };
  }
}
