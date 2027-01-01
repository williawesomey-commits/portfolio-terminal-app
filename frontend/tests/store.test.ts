import { beforeEach, describe, expect, it } from 'vitest';
import { readyMade, SAYS } from '../src/boards';
import { COLS, overlaps, ROWS } from '../src/app/layout';
import { add, arrange, boxes, choose, get, home, link, mend, openBoard, pick, remove, rename, reset, restore, same, set, tidy, undoLast } from '../src/app/store';
import { FIRST } from '../src/app/settings';
import { sample } from '../src/sample';
import { widgets } from '../src/widgets';

const now = () => openBoard(get());
const undo = () => get().toast!.undo!();

beforeEach(() => { while (undoLast()); set(restore(null)); });

describe('the ready-made boards', () => {
  for (const b of readyMade()) it(`${b.name} (${b.tab}) fills the window, with no gap and nothing too small`, () => {
    expect(b.places.reduce((t, p) => t + p.w * p.h, 0)).toBeCloseTo(COLS * ROWS, 6);
    for (const [i, p] of b.places.entries()) {
      expect(widgets[p.widget], p.widget).toBeTruthy();
      expect(p.w, p.widget).toBeGreaterThanOrEqual(widgets[p.widget].least.w);
      expect(p.h, p.widget).toBeGreaterThanOrEqual(widgets[p.widget].least.h);
      for (const o of b.places.slice(i + 1)) expect(overlaps(p, o), `${p.widget} and ${o.widget}`).toBe(false);
      for (const [key, value] of Object.entries(p.choice)) if (key !== 'lines' && key !== 'as') expect(widgets[p.widget].choices!.find((c) => c.key === key)!.options, `${p.widget} ${key}`).toContain(value);
    }
    expect(b.places.some((p) => widgets[p.widget].leads), 'your positions are on it').toBe(true);
    const line = SAYS[b.id](sample, get().picked.A).map((l) => `${l.name} ${l.figure}`).join('  ');
    expect(line, 'one line of names and figures').toMatch(/^[^\n]{8,110}$/);
  });
});

describe('moving and undoing', () => {
  it('saves a layout only when something moved, and undo brings it back', () => {
    const before = now();
    arrange(boxes(before), 'Moved');
    expect(now()).toBe(before);
    expect(get().toast).toBeNull();
    const next = boxes(before).map((b) => (b.id === 'today-1' ? { ...b, w: 5 } : b));
    arrange(next, 'Resized');
    expect(now().places.find((p) => p.id === 'today-1')!.w).toBe(5);
    undo();
    expect(now()).toEqual(before);
  });
  it('fills the space when a widget goes, and gives it back on undo', () => {
    const before = now();
    remove('today-1');
    expect(now().places).toHaveLength(before.places.length - 1);
    expect(now().places.reduce((t, p) => t + p.w * p.h, 0)).toBe(COLS * ROWS);
    undo();
    expect(now()).toEqual(before);
  });
  it('adds a widget without moving any other', () => {
    const before = now();
    const id = add('movers');
    expect(now().places.slice(0, -1)).toEqual(before.places);
    expect(now().places.at(-1)).toMatchObject({ id, widget: 'movers', group: 'A' });
  });
  it('undoes one change after another, back to where you started', () => {
    const start = now();
    remove('today-1');
    add('movers');
    arrange(boxes(now()).map((b) => (b.id === 'today-2' ? { ...b, w: 5 } : b)), 'Resized');
    for (let k = 0; k < 3; k++) expect(undoLast()).toBe(true);
    expect(now()).toEqual(start);
    expect(undoLast()).toBe(false);
  });
  it('undoes only the layout, and keeps what you chose since', () => {
    const start = now();
    arrange(boxes(start).map((b) => (b.id === 'today-1' ? { ...b, w: 5 } : b)), 'Resized');
    choose('today-1', 'frame', 'Week');
    link('today-2', 'B');
    rename(start.id, 'Mine');
    undoLast();
    expect(now().places.find((p) => p.id === 'today-1')).toMatchObject({ w: start.places[1].w, choice: { frame: 'Week' } });
    expect(now().places.find((p) => p.id === 'today-2')!.group).toBe('B');
    expect(now().name).toBe('Mine');
  });
  it('brings a removed widget back as it was, and takes an added one away', () => {
    choose('today-1', 'frame', 'Week');
    remove('today-1');
    choose('today-2', 'frame', '1h');
    undoLast();
    expect(now().places.find((p) => p.id === 'today-1')!.choice.frame).toBe('Week');
    expect(now().places.find((p) => p.id === 'today-2')!.choice.frame).toBe('1h');
    const id = add('movers');
    undoLast();
    expect(now().places.some((p) => p.id === id)).toBe(false);
  });
  it('gives everything back after a reset, choices included', () => {
    choose('today-1', 'frame', 'Week');
    reset();
    expect(now()).toEqual(readyMade()[0]);
    undoLast();
    expect(now().places[1].choice.frame).toBe('Week');
  });
  it('adds nothing to a locked board', () => {
    set({ locked: true });
    add('movers');
    expect(now().places).toHaveLength(8);
  });
  it('tidies without losing a widget', () => {
    remove('today-0');
    tidy();
    expect(now().places).toHaveLength(7);
  });
  it('puts a changed board back to how it came', () => {
    remove('today-0');
    reset();
    expect(now()).toEqual(readyMade()[0]);
  });
});

describe('linking', () => {
  it('switches a group, and leaves the other one alone', () => {
    pick('A', { symbol: 'QQQ', idea: 'nasdaq' });
    expect(get().picked).toMatchObject({ A: { symbol: 'QQQ', idea: 'nasdaq' }, B: { symbol: 'XLK' } });
  });
  it('never lets a ticker into the group that follows numbers about the economy', () => {
    set({ tab: 'Markets' });
    pick('C', { symbol: 'policy' });
    pick('C', { symbol: 'AMD' });
    expect(get().picked.C).toEqual({ symbol: 'policy' });
    expect(get().toast!.text).toContain('Pick a number from the table');
  });
  it('gives an added widget the pick that the charts beside it follow', () => {
    const on = (id: string) => readyMade().find((b) => b.id === id)!;
    expect(home('movers', on('sectors'))).toBe('B');
    expect(home('movers', on('macro'))).toBe('D');
    expect(home('chart', on('data'))).toBe('A');
    expect(home('economy', on('today'))).toBe('C');
  });
  it('keeps the name on screen when a widget leaves its group', () => {
    pick('A', { symbol: 'GLD', idea: 'gold' });
    link('today-1', null);
    expect(now().places[1]).toMatchObject({ group: null, name: { symbol: 'GLD', idea: 'gold' } });
    link('today-1', 'B');
    expect(now().places[1].group).toBe('B');
    expect(now().places[1].name).toBeUndefined();
  });
  it('knows one ticker from another, and two positions on one ticker apart', () => {
    expect(same({ symbol: 'IWM', idea: 'small' }, { symbol: 'IWM', idea: 'hedge' })).toBe(false);
    expect(same({ symbol: 'IWM', idea: 'small' }, { symbol: 'IWM' })).toBe(true);
    expect(same(undefined, { symbol: 'IWM' })).toBe(false);
  });
});

describe('coming back later', () => {
  it('remembers boards, choices, links and settings', () => {
    choose('today-1', 'frame', 'Week');
    set({ settings: { size: 1.2, theme: 'Dark', hide: true, dividends: false }, locked: true, saved: ['AMD/SMH'] });
    const { tab, open, boards, picked, settings, locked, saved } = get();
    const back = restore(JSON.stringify({ tab, open, boards, picked, settings, locked, saved }));
    expect(back).toMatchObject({ tab, open, boards, picked, settings, locked, saved });
  });
  it('starts afresh from anything it can\'t read', () => {
    for (const bad of [null, '', 'nonsense', '{}', '{"boards":[]}', '{"boards":7}']) expect(restore(bad).boards).toEqual(readyMade());
  });
  it('drops a widget that no longer exists, and rescues one saved in an impossible place', () => {
    const b = readyMade()[0];
    const odd = { ...b, places: [{ ...b.places[0], widget: 'gone' }, { ...b.places[1], x: 40 }, b.places[2], { ...b.places[3], x: b.places[2].x, y: b.places[2].y }] };
    const fixed = mend(odd);
    expect(fixed.places.map((p) => p.widget)).toEqual(['held-why', 'headlines', 'chart']);
    fixed.places.forEach((a, i) => fixed.places.slice(i + 1).forEach((o) => expect(overlaps(a, o)).toBe(false)));
  });
  it('ignores a setting this version doesn\'t have', () => {
    const { boards } = get();
    expect(restore(JSON.stringify({ boards, settings: { size: 9, edges: 'Wavy', theme: 'Dark' } })).settings).toEqual({ ...FIRST, theme: 'Dark' });
  });
});
