import type { Drawing, DrawingStore } from '../charts/drawing';

let key = 'terminal-lines-1';
/** The live app keeps its lines apart from the ones drawn on made-up prices. */
export const keepLinesUnder = (own: string): void => { key = own; };
const all = (): Drawing[] => { try { return JSON.parse(localStorage.getItem(key) ?? '[]') as Drawing[]; } catch { return []; } };
const write = (list: Drawing[]): void => { try { localStorage.setItem(key, JSON.stringify(list)); } catch { /* The page works without saving. */ } };

/** Every chart on the page, so that a line drawn on one shows at once on the others of the same ticker. */
const charts = new Map<string, { symbol: string; refresh: () => void }>();
export const listen = (chart: string, symbol: string, refresh: () => void): (() => void) => { charts.set(chart, { symbol, refresh }); return () => void charts.delete(chart); };

/** Trend lines are kept by ticker or formula, as dates and prices, so they fit any interval. Their colour is today's, so they show in light and dark. */
export function linesOf(chart: string, symbol: string, color: string): DrawingStore {
  const tell = () => charts.forEach((c, id) => { if (id !== chart && c.symbol === symbol) c.refresh(); });
  return {
    load: (of) => all().filter((d) => d.symbol === of).map((d) => ({ ...d, style: { ...d.style, color } })),
    save: (d) => { write([...all().filter((x) => x.id !== d.id), d]); tell(); },
    remove: (id) => { write(all().filter((d) => d.id !== id)); tell(); },
  };
}
