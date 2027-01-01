import '../app/app.css';
import { createElement } from 'react';
import { flushSync } from 'react-dom';
import { createRoot } from 'react-dom/client';
import { App } from '../app/App';
import { sample } from '../sample';
import type { Source } from '../data/source';
import { Moving } from '../sample/moving';
import { weeklyBars } from './sampleData';

// The app on made-up prices that move four times a second. With ?still they wait for the browser check to move them.
const feed = new Moving(sample);
const root = createRoot(document.getElementById('app')!);
/** Shows the latest prices, and says how long that took in milliseconds. */
const show = (source: Source = feed.source): number => {
  const start = performance.now();
  flushSync(() => root.render(createElement(App, { source })));
  return performance.now() - start;
};
show();

const page = {
  tick: (seconds: number) => { feed.tick(seconds); return show(); },
  correct: (...a: Parameters<Moving['correct']>) => { feed.correct(...a); return show(); },
  same: () => { feed.same(); return show(); },
  /** The same prices as they stood some days ago. Zero of them brings those days in. */
  ago: (days: number) => {
    const { source } = feed;
    const until = <T>(list: readonly T[]) => list.slice(0, list.length - days);
    return show({
      ...source, history: () => until(source.history()),
      bars: (symbol, frame) => { const day = source.bars(symbol, 'Day'); return day && frame === 'Day' ? until(day) : day && frame === 'Week' ? weeklyBars(until(day)) : source.bars(symbol, frame); },
    });
  },
  /** The latest prices, from a source that has let go of its oldest five-minute candles. */
  shed: (bars: number) => { const { source } = feed; return show({ ...source, bars: (symbol, frame) => { const list = source.bars(symbol, frame); return list && frame === '5m' ? list.slice(bars) : list; } }); },
  last: (symbol: string) => feed.source.quote(symbol)!.last,
};
export type Page = typeof page;
Object.assign(window, { feed: page });
if (!new URLSearchParams(location.search).has('still')) setInterval(() => page.tick(0.25), 250);
