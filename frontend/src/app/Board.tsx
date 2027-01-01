import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as Press } from 'react';
import { flushSync } from 'react-dom';
import { widgets } from '../widgets';
import { Frame } from './Frame';
import { bottom, COLS, drop, pull, reflow, ROWS, seams, settle, type Box, type Drop, type Seam, type Spot } from './layout';
import { GAP as gap, rem as remOf } from './settings';
import { arrange, boxes, get, least, openBoard, set, useStore } from './store';
import { useSize } from './ui';

/** The narrowest window that shows a board as you arranged it, in body text. */
const WIDE = 100;
const HALF = 54;
/** A board fills the window while its rows are at least this tall. Below that it scrolls, with widgets at a comfortable height. */
const SHORTEST = 3.2;
const COMFORTABLE = 4.05;
/** A line let go this close to another, in pixels, joins it. */
const NEARLY = 3;

interface Grid { cols: number; stepX: number; stepY: number; gap: number }
/** Edges land on the screen's own pixels, so every gap is the same width and none is blurred. */
function pixels(s: Spot, g: Grid): { left: number; top: number; width: number; height: number } {
  const sharp = (n: number): number => Math.round(n * devicePixelRatio) / devicePixelRatio;
  const [left, top] = [sharp(g.gap + s.x * g.stepX), sharp(g.gap + s.y * g.stepY)];
  return { left, top, width: sharp(g.gap + (s.x + s.w) * g.stepX) - g.gap - left, height: sharp(g.gap + (s.y + s.h) * g.stepY) - g.gap - top };
}
/** The same line keeps the same name while it moves. */
const called = (s: Seam): string => `${s.axis} ${s.before.join()} | ${s.after.join()}`;

/** A widget you let go of glides from your hand to its place, instead of starting again from where it was. */
function glide(slot: HTMLElement, change: () => void): void {
  const from = slot.getBoundingClientRect();
  slot.style.transition = 'none';
  flushSync(change);
  const to = slot.getBoundingClientRect();
  const back = () => { slot.style.transition = ''; };
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return back();
  slot.animate([
    { transform: `translate(${from.x - to.x}px, ${from.y - to.y}px)`, width: `${from.width}px`, height: `${from.height}px`, zIndex: 20 },
    { transform: 'none', width: `${to.width}px`, height: `${to.height}px`, zIndex: 20 },
  ], { duration: 170, easing: 'cubic-bezier(0.2, 0, 0, 1)' }).finished.then(back, back);
}

export function Board({ look }: { look: string }) {
  const board = useStore(openBoard);
  const full = useStore((s) => s.full);
  const locked = useStore((s) => s.locked);
  const settings = useStore((s) => s.settings);
  const [measure, { w: width, h: height }] = useSize<HTMLElement>();
  const area = useRef<HTMLElement | null>(null);
  const ref = useCallback((el: HTMLElement | null) => { area.current = el; measure(el); }, [measure]);
  const [moving, setMoving] = useState<{ id: string; dx: number; dy: number; drop: Drop | null } | null>(null);
  /** The board as it looks while a line between widgets is being dragged, and which line that is. */
  const [draft, setDraft] = useState<{ boxes: Box[]; line: string } | null>(null);

  const rem = remOf(settings);
  const cols = width >= WIDE * rem ? COLS : width >= HALF * rem ? COLS / 2 : COLS / 4;
  const arranged = cols === COLS;
  const saved = useMemo(() => boxes(board), [board]);
  // A narrow window shows the same widgets in fewer columns. That is worked out here each time and never saved.
  const narrow = useMemo(() => {
    if (arranged) return saved;
    // There, a place that waits for its sums is only its title, not a hole.
    const held = (id: string) => widgets[board.places.find((p) => p.id === id)!.widget].held;
    return reflow(saved.map((b) => (held(b.id) ? { ...b, h: 1 } : b)), cols, board.places.find((p) => widgets[p.widget].leads)?.id);
  }, [board, saved, arranged, cols]);
  const shown = draft?.boxes ?? narrow;
  const fits = (height - gap) / ROWS;
  const grid: Grid = { cols, gap, stepX: (width - gap) / cols, stepY: arranged && fits >= SHORTEST * rem ? fits : COMFORTABLE * rem };
  const still = locked || !arranged || full !== null;
  const latest = useRef({ grid, saved, still });
  latest.current = { grid, saved, still };
  const smallest = useCallback((id: string) => least(openBoard(get()).places.find((p) => p.id === id)!), []);

  const grab = useCallback((e: Press<HTMLElement>, id: string) => {
    if (e.button !== 0 || latest.current.still) return;
    const from = { x: e.clientX, y: e.clientY };
    const handle = e.currentTarget;
    let now: Drop | null = null;
    let going = false;
    const move = (m: PointerEvent) => {
      const [dx, dy] = [m.clientX - from.x, m.clientY - from.y];
      if (!going && Math.hypot(dx, dy) < 4) return;
      if (!going) handle.setPointerCapture(e.pointerId);
      going = true;
      const box = area.current!.getBoundingClientRect();
      const g = latest.current.grid;
      now = drop(latest.current.saved, id, { x: (m.clientX - box.left - g.gap / 2) / g.stepX, y: (m.clientY - box.top + area.current!.scrollTop - g.gap / 2) / g.stepY }, smallest);
      setMoving({ id, dx, dy, drop: now });
    };
    const end = (commit: boolean) => {
      removeEventListener('pointermove', move);
      removeEventListener('pointerup', up);
      removeEventListener('pointercancel', cancel);
      removeEventListener('keydown', key, true);
      if (!going) return;
      glide(handle.closest<HTMLElement>('.slot')!, () => {
        setMoving(null);
        if (commit && now) arrange(now.boxes, now.kind === 'swap' ? 'Swapped' : 'Moved');
      });
    };
    const up = () => end(true);
    const cancel = () => end(false);
    const key = (k: KeyboardEvent) => { if (k.key === 'Escape') { k.stopPropagation(); end(false); } };
    addEventListener('pointermove', move);
    addEventListener('pointerup', up);
    addEventListener('pointercancel', cancel);
    addEventListener('keydown', key, true);
  }, [smallest]);

  const stretch = (e: Press<HTMLElement>, seam: Seam) => {
    if (e.button !== 0) return;
    e.preventDefault();
    // Or a chart under the pointer would take the pull for a drag of its own, and stop fitting its widget. The board holds on
    // to it, because an edge can change its place in the page during a pull, and would lose the pointer there.
    area.current!.setPointerCapture(e.pointerId);
    const before = saved;
    const [from, step] = seam.axis === 'x' ? [e.clientX, grid.stepX] : [e.clientY, grid.stepY];
    let next = before;
    const move = (m: PointerEvent) => {
      next = pull(before, seam, ((seam.axis === 'x' ? m.clientX : m.clientY) - from) / step, smallest);
      setDraft({ boxes: next, line: called(seam) });
    };
    const end = (commit: boolean) => {
      removeEventListener('pointermove', move);
      removeEventListener('pointerup', up);
      removeEventListener('pointercancel', cancel);
      removeEventListener('keydown', key, true);
      document.documentElement.classList.remove(`pulling-${seam.axis}`);
      setDraft(null);
      if (commit && next !== before) arrange(settle(next, seam, NEARLY / step, smallest), 'Resized');
    };
    const up = () => end(true);
    const cancel = () => end(false);
    const key = (k: KeyboardEvent) => { if (k.key === 'Escape') { k.stopPropagation(); end(false); } };
    document.documentElement.classList.add(`pulling-${seam.axis}`);
    addEventListener('pointermove', move);
    addEventListener('pointerup', up);
    addEventListener('pointercancel', cancel);
    addEventListener('keydown', key, true);
  };

  // A widget you just added may be below the window.
  const count = useRef(board.places.length);
  const open = useRef(board.id);
  useEffect(() => {
    if (open.current === board.id && board.places.length > count.current) [...area.current!.querySelectorAll('.slot')].at(-1)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    count.current = board.places.length;
    open.current = board.id;
  }, [board]);

  const filled = board.places.some((p) => p.id === full);
  return (
    <main className={`board ${draft || moving ? 'busy' : ''} ${still ? 'still' : ''}`} ref={ref} aria-label={board.name}>
      {width > 0 && !board.places.length && <div className="blank"><p>This board is empty.</p><button className="main" onClick={() => set({ library: true })}>Add a widget</button></div>}
      {width > 0 && board.places.map((p) => {
        const mine = moving?.id === p.id;
        const box = shown.find((b) => b.id === p.id);
        if (!box) return null;
        const at = filled ? { left: gap, top: gap, width: width - 2 * gap, height: height - 2 * gap } : pixels(box, grid);
        return <div key={p.id} className={`slot ${mine ? 'held' : ''}`} hidden={filled && p.id !== full} style={{ ...at, transform: mine ? `translate(${moving.dx}px, ${moving.dy}px)` : undefined }}><Frame place={p} grab={grab} look={look} /></div>;
      })}
      {width > 0 && !filled && <div className="end" style={{ top: Math.floor(gap + bottom(shown) * grid.stepY) - 1 }} />}
      {moving?.drop && <div className="landing" style={pixels(moving.drop.at, grid)} />}
      {width > 0 && !still && !moving && seams(shown).map((s) => {
        const along = pixels(s.axis === 'x' ? { x: s.at, y: s.from, w: 1, h: s.to - s.from } : { x: s.from, y: s.at, w: s.to - s.from, h: 1 }, grid);
        const reach = Math.max(7, gap + 4);
        const top = along.top - gap / 2 - reach / 2;
        // The line under the last row must not make the board any longer.
        const end = Math.max(height, gap + bottom(shown) * grid.stepY);
        return <div key={called(s)} className={`seam ${s.axis} ${draft?.line === called(s) ? 'on' : ''}`} onPointerDown={(e) => stretch(e, s)}
          style={s.axis === 'x' ? { left: along.left - gap / 2 - reach / 2, top: along.top, width: reach, height: along.height } : { left: along.left, top, width: along.width, height: Math.min(reach, end - top) }} />;
      })}
    </main>
  );
}
