import { useSyncExternalStore } from 'react';
import { FIRST_PICK, firstPick, readyMade } from '../boards';
import { NUMBERS, TABS, type Board, type Group, type Place, type Tab } from '../boards/board';
import { indicator } from '../data/indicators';
import type { Name } from '../data/shapes';
import type { Source } from '../data/source';
import { keepLinesUnder } from '../draw/savedLines';
import { widgets } from '../widgets';
import { fit, keep, overlaps, take, tidy as pack, COLS, type Box } from './layout';
import { FIRST, mendSettings, type Settings } from './settings';

export interface State {
  tab: Tab;
  open: Record<Tab, string>;
  boards: Board[];
  /** What each group is looking at. */
  picked: Record<Group, Name>;
  settings: Settings;
  locked: boolean;
  /** The account whose figures show, by its name, or null for all of them together. */
  account: string | null;
  /** Formulas you saved. */
  saved: string[];
  // The rest starts afresh each time.
  library: boolean;
  full: string | null;
  naming: boolean;
  toast: { text: string; undo?: () => void } | null;
  /** The search box is open, for one widget or for the whole page. */
  search: { place: string | null; /** Add a line to that widget instead of changing its name. */ add?: true; typed?: string } | null;
}
/** What is saved in the browser. On real numbers that isn't what is picked, because it names a holding. */
const KEPT = { real: ['tab', 'open', 'boards', 'settings', 'locked', 'account', 'saved'], sample: ['tab', 'open', 'boards', 'picked', 'settings', 'locked', 'saved'] } as const;
/** Boards saved by the look before this one have the same names and other widgets, so they stay under a key of their own. */
let key = 'terminal-2';
/** Where the page for choosing between two looks kept the boards of this one. */
const CHOSEN = 'feels-f6da579a';
/** Whether the numbers are real, and what is picked at first. The made-up ones, until startWith says otherwise. */
let live = false;
let first = FIRST_PICK;

export const least = (place: Pick<Place, 'widget'>): { w: number; h: number } => widgets[place.widget].least;
export const boxes = (b: Board): Box[] => b.places.map(({ id, x, y, w, h }) => ({ id, x, y, w, h }));
const seat = (b: Board, next: readonly Box[]): Board => ({ ...b, places: b.places.map((p) => ({ ...p, ...next.find((o) => o.id === p.id)! })) });

const fresh = (): State => ({
  tab: 'Portfolio', open: { Portfolio: 'today', Markets: 'data' }, boards: readyMade(live), picked: first, settings: FIRST, locked: false, account: null, saved: [],
  library: false, full: null, naming: false, toast: null, search: null,
});

/** A saved board can name a widget that is gone, or places that can't be. It keeps what still works. */
export function mend(b: Board): Board {
  const places: Place[] = [];
  for (const p of b.places) {
    const w = widgets[p.widget];
    if (!w) continue;
    const at = { x: keep(p.x), y: keep(p.y), w: keep(p.w), h: keep(p.h) };
    const good = Object.values(at).every(Number.isFinite) && at.x >= 0 && at.y >= 0 && at.w >= 2 && at.h >= 2 && keep(at.x + at.w) <= COLS && !places.some((o) => overlaps(o, at));
    places.push({ ...p, choice: p.choice ?? {}, ...(good ? at : fit(places, w.size, w.least)) });
  }
  return { ...b, places };
}

export function restore(text: string | null): State {
  const base = fresh();
  try {
    const saved = JSON.parse(text ?? 'null') as Partial<State> | null;
    if (!saved?.boards?.length) return base;
    const boards = saved.boards.filter((b) => TABS.includes(b.tab)).map(mend);
    // A ready-made board that this version adds still turns up, in the place it was made for.
    base.boards.forEach((r, k) => { if (!boards.some((b) => b.id === r.id)) boards.splice(k ? boards.findIndex((b) => b.id === base.boards[k - 1].id) + 1 : 0, 0, r); });
    const open = Object.fromEntries(TABS.map((t) => [t, boards.some((b) => b.tab === t && b.id === saved.open?.[t]) ? saved.open![t] : base.open[t]])) as Record<Tab, string>;
    return { ...base, boards, open, tab: saved.tab && TABS.includes(saved.tab) ? saved.tab : base.tab, picked: live ? base.picked : { ...base.picked, ...saved.picked }, settings: mendSettings(saved.settings), locked: saved.locked ?? false, account: typeof saved.account === 'string' ? saved.account : null, saved: saved.saved ?? [] };
  } catch {
    // Nothing usable was saved, so start from the ready-made boards.
    return base;
  }
}

const storage = typeof localStorage === 'undefined' ? null : localStorage;
let state = restore(storage?.getItem(key) ?? storage?.getItem(CHOSEN) ?? null);
const listeners = new Set<() => void>();

/** Puts the store on a live source, with boards and trend lines saved under keys of their own. Called once, before the first draw. */
export function startWith(own: string, source: Source): void {
  [key, live] = [own, true];
  keepLinesUnder(`${own}-lines`);
  forgetPicked();
  state = restore(storage?.getItem(key) ?? null);
  // What is picked at first is held in the account that shows.
  first = firstPick(source.accounts?.of(state.account) ?? source);
  state = { ...state, picked: first };
}
/** An earlier version did save it. */
function forgetPicked(): void {
  try {
    const { picked, ...rest } = JSON.parse(storage?.getItem(key) ?? '{}');
    if (picked) storage?.setItem(key, JSON.stringify(rest));
  } catch { /* Nothing that can be read was saved. */ }
}
/** The settings saved under a key, for a page that is drawn before there is a source. */
export const savedSettings = (own: string): Settings => restore(storage?.getItem(own) ?? null).settings;

export function set(change: Partial<State> | ((s: State) => Partial<State>)): void {
  const before = state;
  state = { ...state, ...(typeof change === 'function' ? change(state) : change) };
  const kept: readonly (keyof State)[] = live ? KEPT.real : KEPT.sample;
  if (kept.some((k) => before[k] !== state[k])) {
    try { storage?.setItem(key, JSON.stringify(Object.fromEntries(kept.map((k) => [k, state[k]])))); } catch { /* The page works without saving. */ }
  }
  listeners.forEach((l) => l());
}
export const get = (): State => state;
export const useStore = <T,>(pick: (s: State) => T): T => useSyncExternalStore((l) => (listeners.add(l), () => void listeners.delete(l)), () => pick(state), () => pick(state));

export const openBoard = (s: State): Board => s.boards.find((b) => b.id === s.open[s.tab]) ?? s.boards.find((b) => b.tab === s.tab)!;
const replace = (b: Board): void => set((s) => ({ boards: s.boards.map((x) => (x.id === b.id ? b : x)) }));
const edit = (id: string, change: (b: Board) => Board): void => { const b = state.boards.find((x) => x.id === id); if (b) replace(change(b)); };

let timer: ReturnType<typeof setTimeout> | undefined;
export function say(text: string, undo?: () => void): void {
  set({ toast: { text, undo } });
  clearTimeout(timer);
  timer = setTimeout(() => set({ toast: null }), undo ? 9000 : 3500);
}
/** Every change to a layout since the page opened, the latest last. */
const done: (() => void)[] = [];
/** Takes back the latest change to a layout. False when there is none. */
export function undoLast(): boolean {
  const last = done.pop();
  last?.();
  return !!last;
}
/** Where the widgets were, with whatever you have chosen in them since. */
const back = (now: Board, before: Board): Board => ({ ...now, places: before.places.map((p) => { const kept = now.places.find((o) => o.id === p.id); return kept ? { ...kept, x: p.x, y: p.y, w: p.w, h: p.h } : p; }) });
/** Changes the layout of the open board, and offers to undo it. Only a reset touches choices too, so only its undo brings them back. */
function act(said: string, change: (b: Board) => Board, all = false): void {
  const before = openBoard(state);
  replace(change(before));
  set({ full: null });
  done.push(() => { const now = state.boards.find((b) => b.id === before.id); if (!now) return; replace(all ? before : back(now, before)); set((s) => ({ tab: before.tab, open: { ...s.open, [before.tab]: before.id }, full: null, toast: null })); });
  if (done.length > 50) done.shift();
  say(said, undoLast);
}

/** The only way a layout is ever saved: you moved or resized something. */
export function arrange(next: readonly Box[], said: string, unchanged?: string): void {
  const b = openBoard(state);
  const same = b.places.every((p) => { const n = next.find((o) => o.id === p.id)!; return n.x === p.x && n.y === p.y && n.w === p.w && n.h === p.h; });
  if (!same) act(said, (x) => seat(x, next));
  else if (unchanged) say(unchanged);
}

export function add(widget: string, extra: Partial<Place> = {}): string {
  if (state.locked) { say('This board is locked'); return ''; }
  const w = widgets[widget];
  // Compare's own five are what the made-up account holds, so on live numbers it starts on the market alone.
  const choice: Place['choice'] = live && w.lines ? { lines: '0SPY' } : {};
  const id = `${widget}-${Date.now().toString(36)}${Math.round(Math.random() * 1e4).toString(36)}`;
  act(`${w.title} added`, (b) => ({ ...b, places: [...b.places, { id, widget, group: home(widget, b), choice, ...extra, ...fit(b.places, w.size, w.least) }] }));
  return id;
}
export const remove = (id: string): void => act('Widget removed', (b) => { const rest = take(boxes(b), id); return seat({ ...b, places: b.places.filter((p) => p.id !== id) }, rest); });
export const tidy = (): void => arrange(pack(boxes(openBoard(state))), 'Tidied', 'There are no gaps to close');

const change = (id: string, to: Partial<Place>): void => set((s) => ({ boards: s.boards.map((b) => (b.places.some((p) => p.id === id) ? { ...b, places: b.places.map((p) => (p.id === id ? { ...p, ...to } : p)) } : b)) }));
export const choose = (id: string, key: string, value: string): void => { const p = state.boards.flatMap((b) => b.places).find((x) => x.id === id)!; change(id, { choice: { ...p.choice, [key]: value } }); };
/** Joins a group, or leaves it and stays on the name it was showing. */
export function link(id: string, group: Group | null): void {
  const p = openBoard(state).places.find((x) => x.id === id)!;
  change(id, { group, name: group ? undefined : p.group ? state.picked[p.group] : p.name });
}
export const pin = (id: string, name: Name): void => change(id, { name });
export function pick(group: Group | null, name: Name): void {
  if (group === NUMBERS && !indicator(name.symbol)) {
    const table = openBoard(state).places.some((p) => { const w = widgets[p.widget]; return w.economy && !w.choices; });
    return say(`No chart on this board follows a ticker${table ? '. Pick a number from the table' : ''}`);
  }
  if (group) set((s) => ({ picked: { ...s.picked, [group]: name } }));
}

/** Shows one account's figures, or everyone's for null. A position that isn't in it gives way to the same ticker there, or else to its largest one. */
export function showAccount(source: Source, name: string | null): void {
  const next = source.accounts?.of(name) ?? source;
  const held = next.positions();
  const largest = firstPick(next).A;
  const moved = (n: Name): Name => {
    if (!n.idea || held.some((p) => p.id === n.idea)) return n;
    if (!held.length) return { symbol: n.symbol };
    const same = held.find((p) => p.symbol === n.symbol);
    return same ? { symbol: same.symbol, idea: same.id } : largest;
  };
  set((s) => ({ account: name, picked: Object.fromEntries(Object.entries(s.picked).map(([g, n]) => [g, moved(n)])) as Record<Group, Name> }));
}

/** The group a search changes: the one this board's charts follow. A comparison is one of them, because it marks the line you pick. Null when no widget on it switches. */
export function led(b: Board): Group | null {
  const on = b.places.filter((p) => p.group && (widgets[p.widget].follows || widgets[p.widget].lines)).map((p) => p.group!);
  return on.includes('A') ? 'A' : on[0] ?? null;
}
/** The group a widget joins: the one the board's charts follow or, with no chart left, the one its lists do. */
export const home = (widget: string, b: Board): Group => (widgets[widget].economy ? NUMBERS : [led(b), ...b.places.map((p) => p.group)].find((g) => g && g !== NUMBERS) ?? 'A');

export const show = (b: Board): void => set((s) => ({ tab: b.tab, open: { ...s.open, [b.tab]: b.id }, full: null, naming: false }));
export const isOwn = (b: Board): boolean => !readyMade(live).some((r) => r.id === b.id);
export function newBoard(): void {
  const names = new Set(state.boards.map((b) => b.name));
  let n = 1;
  while (names.has(`Board ${n}`)) n++;
  const id = `own-${Date.now().toString(36)}`;
  set((s) => ({ boards: [...s.boards, { id, tab: s.tab, name: `Board ${n}`, places: [] }], open: { ...s.open, [s.tab]: id }, library: false, naming: true, full: null }));
}
export const rename = (id: string, name: string): void => { if (name.trim()) edit(id, (b) => ({ ...b, name: name.trim() })); };
export function removeBoard(id: string): void {
  const before = state.boards;
  const gone = before.find((b) => b.id === id)!;
  set((s) => ({ boards: s.boards.filter((b) => b.id !== id), open: { ...s.open, [gone.tab]: before.find((b) => b.tab === gone.tab && b.id !== id)!.id } }));
  say(`${gone.name} removed`, () => { set({ boards: before }); show(gone); });
}
/** Puts a ready-made board back to how it came. Your own boards are never touched. */
export function reset(): void {
  const made = readyMade(live).find((b) => b.id === openBoard(state).id);
  if (made) act(`${made.name} is back to how it came`, () => made, true);
}
export const adjust = (to: Partial<Settings>): void => set((s) => ({ settings: { ...s.settings, ...to } }));

/** Whether two names are the same thing: the same position when both say which, or else the same ticker. */
export const same = (a: Name | undefined, b: Name | undefined): boolean => !!a && !!b && (a.idea && b.idea ? a.idea === b.idea : a.symbol === b.symbol);
