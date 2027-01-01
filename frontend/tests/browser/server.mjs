// A stand-in for backend/app/server.py, on a free port, with invented numbers and as many of them as the real one has.
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { pack } from '../../pack.mjs';

const LISTS = {
  Indices: ['SPY', 'QQQ', 'IWM', 'RSP', 'XIU.TO', 'VT', 'EEM', 'VIXY'],
  'My watchlist': ['NVDA', 'MSFT', 'AAPL', 'SMH', 'AMD', 'PTON', 'XLK/SPY', 'IWM/SPY'],
  'Rates and currencies': ['US2Y', 'US10Y', 'US10R', 'US10Y-US2Y', 'USDCAD', 'UUP'],
  Commodities: ['GLD', 'USO', 'CPER', 'CPER/GLD'],
  Bonds: ['IEI', 'IEF', 'TLT', 'LQD', 'HYG', 'HYG/IEI'],
  Sectors: ['XLK', 'XLF', 'XLV', 'XLY', 'XLP', 'XLE', 'XLI', 'XLB', 'XLU', 'XLC'],
};
const isYield = (symbol) => /^US\d+[YR]$/.test(symbol);
/** Those in the lists, a few from the invented book in backend/tests/invented.py, and two that were looked up. */
export const FOLLOWED = [...new Set([...Object.values(LISTS).flat().flatMap((t) => t.split(/[-/]/)), 'QLD', 'NVDL', 'MNQ.F', 'DIA', 'EFA'])];
const TODAY = Date.UTC(2026, 11, 28) / 1000;
const DAY = 86_400;
const CLOSED = new Set(['2026-11-26', '2026-12-25']);
const OPENS = 14.5 * 3600; // in winter, by UTC
const NOW = TODAY + OPENS + 4.5 * 3600;
const SIZE = { '1m': [60, 5], '5m': [300, 12], '1h': [3600, 45] };

/** Always the same numbers for the same name. */
function chance(name) {
  let x = [...name].reduce((h, c) => Math.imul(h ^ c.charCodeAt(0), 16_777_619), 2_166_136_261) >>> 0;
  return () => { x = (Math.imul(x, 1_664_525) + 1_013_904_223) >>> 0; return x / 2 ** 32 - 0.5; };
}
const days = (count) => { const out = []; for (let t = TODAY; out.length < count; t -= DAY) { const d = new Date(t * 1000); if (d.getUTCDay() % 6 && !CLOSED.has(d.toISOString().slice(0, 10))) out.unshift(t); } return out; };
const round = (n) => Math.round(n * 10_000) / 10_000;
/** A walk that ends where the day's price is. */
function walk(name, times, last, step) {
  const next = chance(name);
  let close = last;
  return [...times].reverse().map((time) => {
    const open = close * (1 + next() * step);
    const bar = [time, round(open), round(Math.max(open, close) * (1 + Math.abs(next()) * step * 0.4)), round(Math.min(open, close) * (1 - Math.abs(next()) * step * 0.4)), round(close), Math.round(1e6 * (0.6 + next()))];
    close = open;
    return bar;
  }).reverse();
}
const firstPrice = (symbol) => (isYield(symbol) ? 4 + chance(symbol)() * 2 : symbol === 'USDCAD' ? 1.38 : { QLD: 50, 'XIU.TO': 40, PTON: 8 }[symbol] ?? 40 + Math.abs(chance(symbol)()) * 600);

/** A dividend of 1% every quarter for a few of them, as IBKR's two series would show it. */
const PAYS = new Set(['HYG', 'IEI', 'TLT', 'LQD', 'XLP', 'XLU', 'SPY']);
const stepsOf = (symbol) => (PAYS.has(symbol) ? days(1250).filter((_, k) => k % 63 === 40).map((t) => [t, 0.99]) : []);

export async function serve() {
  const html = await pack('src/main.tsx');
  const held = JSON.parse(readFileSync(new URL('../fixtures/snapshot.json', import.meta.url), 'utf8'));
  const known = new Map(FOLLOWED.map((s) => [s, firstPrice(s)]));
  const lists = new Map();
  /** What a check can change. `unsure` has the tickers whose dividends IBKR hasn't given. `missing` has the candles that are still on their way, by "SPY Day" or "SPY". */
  const state = { problem: null, paused: null, noAccounts: false, prices: { problem: null, pricedOn: '2026-12-28', clock: '1:50 pm', delayed: true, running: true }, missing: new Set(), unsure: new Set(), refused: new Set(['ZZZZ']), today: '2026-12-28', watching: null, asked: [], strays: [] };
  const pages = new Set();

  const isHere = (symbol, frame) => known.has(symbol) && !state.missing.has(symbol) && !state.missing.has(`${symbol} ${frame}`);
  function bars(symbol, frame) {
    if (!isHere(symbol, frame) || (isYield(symbol) && frame in SIZE)) return [];
    const key = `${symbol} ${frame}`;
    if (!lists.has(key)) {
      const last = known.get(symbol);
      if (frame === 'Day') lists.set(key, walk(key, days(1250), last, isYield(symbol) ? 0.01 : 0.02));
      else if (frame === 'Week') {
        const weeks = new Map();
        for (const [t, o, h, l, c, v] of bars(symbol, 'Day')) { const monday = t - ((new Date(t * 1000).getUTCDay() + 6) % 7) * DAY; const w = weeks.get(monday); weeks.set(monday, w ? [monday, w[1], Math.max(w[2], h), Math.min(w[3], l), c, w[5] + v] : [monday, o, h, l, c, v]); }
        lists.set(key, [...weeks.values()]);
      } else {
        const [step, many] = SIZE[frame];
        const times = days(many).flatMap((d) => { const all = []; for (let t = d + OPENS; t < d + OPENS + 6.5 * 3600 && t <= NOW; t = frame === '1h' && t === d + OPENS ? t + 1800 : t + step) all.push(t); return all; });
        lists.set(key, walk(key, times, last, 0.002));
      }
    }
    return lists.get(key);
  }
  /** As paused() in backend/app/snapshot.py makes it of the last one before TWS went away. */
  const stopped = (s, problem) => ({ ...s, link: 'paused', clock: `${s.clock}, paused`, problem, prices: { ...s.prices, problem: s.prices.problem ?? problem }, quotes: Object.fromEntries(Object.entries(s.quotes).map(([k, q]) => [k, { ...q, stale: true }])) });
  const snapshot = () => ({ ...(state.paused ? stopped(whole(), state.paused) : whole()), ...(state.noAccounts && { accounts: [] }) });
  const whole = () => ({
    ...held, today: state.today, lists: LISTS, prices: state.prices,
    quotes: Object.fromEntries([...known].filter(([s]) => isHere(s, 'Day')).map(([s]) => { const list = bars(s, 'Day'); return [s, { last: list.at(-1)[4], before: list.at(-2)[4], stale: state.prices.problem !== null }]; })),
    listed: [...known].filter(([s]) => isHere(s, 'Day')).map(([symbol]) => ({ symbol, name: `${symbol} by name`, type: isYield(symbol) ? 'Rate' : symbol === 'USDCAD' ? 'Currency' : symbol.endsWith('.F') ? 'Future' : 'Fund', from: isYield(symbol) ? 'US Treasury' : 'IBKR' })),
  });
  const answer = (symbol, frame, end) => {
    const no = state.refused.has(symbol) ? `IBKR has no ${symbol}` : isYield(symbol) && frame in SIZE ? 'Yields come once a day' : null;
    return { symbol, frame, bars: end ?? bars(symbol, frame), dividends: { steps: stepsOf(symbol), sure: !state.unsure.has(symbol) }, problem: no, coming: !no && !bars(symbol, frame).length, whole: !end };
  };
  const send = (name, body) => { const text = `event: ${name}\ndata: ${JSON.stringify(body)}\n\n`; for (const page of pages) page.write(text); };
  const watched = () => state.watching?.bars ?? [];

  const server = createServer(async (request, reply) => {
    const url = new URL(request.url, 'http://127.0.0.1');
    if (url.pathname === '/favicon.ico') return reply.writeHead(204).end();
    if (url.pathname === '/') return reply.writeHead(200, { 'Content-Type': 'text/html' }).end(html);
    if (url.pathname === '/api/stream') {
      reply.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store' });
      pages.add(reply);
      reply.on('close', () => pages.delete(reply));
      return reply.write(`event: snapshot\ndata: ${JSON.stringify(snapshot())}\n\n`);
    }
    if (url.pathname === '/api/bars') {
      const [symbol, frame] = [url.searchParams.get('symbol'), url.searchParams.get('frame')];
      state.asked.push(`${symbol} ${frame}`);
      return reply.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify(answer(symbol, frame)));
    }
    if (url.pathname === '/api/watching' && request.method === 'PUT') {
      let text = '';
      for await (const part of request) text += part;
      state.watching = JSON.parse(text);
      return reply.writeHead(204).end();
    }
    state.strays.push(url.pathname);
    reply.writeHead(404).end();
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  const beat = setInterval(() => send('here', { problem: state.problem }), 5_000);

  return {
    url: `http://127.0.0.1:${server.address().port}/`,
    state,
    /** Every price by so much, as one snapshot and an event for each list that is watched. */
    move(by = 1.001) {
      for (const [symbol, price] of known) if (!isYield(symbol)) known.set(symbol, round(price * by));
      const moved = [];
      for (const [key, list] of lists) {
        const [symbol, frame] = key.split(' ');
        if (isYield(symbol)) continue;
        const [t, o, h, l, , v] = list.at(-1);
        const c = known.get(symbol);
        list[list.length - 1] = [t, o, Math.max(h, c), Math.min(l, c), c, v];
        if (watched().some(([s, f]) => s === symbol && f === frame)) moved.push(answer(symbol, frame, list.slice(-1)));
      }
      send('snapshot', snapshot());
      moved.forEach((m) => send('bars', m));
    },
    /** The next candle of these. */
    next(frame, step = SIZE[frame][0]) {
      for (const [key, list] of lists) {
        const [symbol, f] = key.split(' ');
        if (f !== frame) continue;
        const c = known.get(symbol);
        list.push([list.at(-1)[0] + step, null, c, c, c, null]);
        send('bars', answer(symbol, frame, list.slice(-1)));
      }
    },
    /** What was missing has come, as it does once IBKR has answered. */
    bring() {
      state.missing.clear();
      send('snapshot', snapshot());
      for (const [symbol, frame] of watched()) send('bars', answer(symbol, frame));
    },
    /** IBKR has found a ticker that nobody followed. */
    find(symbol) { known.set(symbol, firstPrice(symbol)); this.bring(); },
    tell() { send('snapshot', snapshot()); },
    /** As when the program ends. */
    async stop() { clearInterval(beat); pages.forEach((p) => p.destroy()); server.closeAllConnections(); await new Promise((done) => server.close(done)); },
  };
}
