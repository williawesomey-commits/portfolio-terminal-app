// The small parts everything is made of: thin icons, menus with an icon column, switches, windows and dark tooltips. The drawings are our own.
import { useEffect, useId, useImperativeHandle, useRef, useState, type PointerEvent, type ReactNode, type Ref } from 'react';

const PATHS = {
  menu: 'M5.5 8.5h17M5.5 14.5h17M5.5 20.5h17', search: 'M12.5 19.5a7 7 0 1 0 0-14 7 7 0 0 0 0 14ZM17.5 17.5l5.5 5.5', close: 'M7.5 7.5l13 13M20.5 7.5l-13 13', down: 'M9.5 12l4.5 4.5 4.5-4.5',
  add: 'M5.5 5.5h7v7h-7zM15.5 5.5h7v7h-7zM5.5 15.5h7v7h-7zM19 15v8M15 19h8', plus: 'M14 7.5v13M7.5 14h13', lock: 'M7.5 12.5h13v10h-13zM10 12.5v-3a4 4 0 0 1 8 0v3M14 16v3', unlock: 'M7.5 12.5h13v10h-13zM10 12.5V8.6a4 4 0 0 1 7.7-1.5M14 16v3',
  dividends: 'M14 5v18M18.5 9.5C18 8 16.4 7.5 14 7.5c-2.7 0-4.5 1.1-4.5 3.1 0 4.5 9.3 2.3 9.3 6.8 0 2-1.9 3.1-4.8 3.1-2.6 0-4.5-.8-5-2.5',
  moon: 'M22 16.6A9 9 0 0 1 11.4 6 9 9 0 1 0 22 16.6Z', hide: 'M4.5 14S8 8 14 8s9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6ZM14 16.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5ZM6.5 21.5l15-15', size: 'M4.5 20.5L10 7.5l5.5 13M6.5 16h7M16.5 20.5l3.5-8 3.5 8M17.7 18h4.6',
  keys: 'M4.5 8.5h19v11h-19zM8 12h1.5M12 12h1.5M16 12h1.5M20 12h.5M9.5 16h9', tidy: 'M5.5 5.5h17v6.5h-17zM5.5 15.5h7v7h-7zM16 15.5h6.5v7H16z', reset: 'M6.5 6v5h5M7 10.8a8.5 8.5 0 1 1-1.4 4.7',
  rename: 'M6 22l1-4.6L18.3 6.1l3.6 3.6L10.6 21zM15.8 8.6l3.6 3.6', remove: 'M6.5 8.5h15M11 8.5v-3h6v3M8.5 8.5l1 14h9l1-14M12.5 12v7M15.5 12v7', full: 'M6.5 11.5v-5h5M21.5 11.5v-5h-5M6.5 16.5v5h5M21.5 16.5v5h-5',
  follow: 'M12 16.5l4-4.5M13 9.2l2.2-2.4a4 4 0 0 1 6 5.4L18.8 15M15 19.2l-2.2 2.4a4 4 0 0 1-6-5.4L9.2 13.5', stay: 'M10.5 5.5h7M11.5 5.5v7L8.5 16h11l-3-3.5v-7M14 16v7', signs: 'M7.5 5.5h13v17h-13zM10.5 8.5h7v3h-7zM10.5 15h1M13.5 15h1M16.5 15h1M10.5 19h1M13.5 19h1M16.5 19h1',
  briefcase: 'M5.5 9.5h17v12h-17zM11 9.5v-3h6v3M5.5 14.5h17', market: 'M8.5 5v4M8.5 18v5M6.5 9h4v9h-4zM19.5 5v3M19.5 16v7M17.5 8h4v8h-4z', news: 'M5.5 6.5h13v15h-13zM18.5 11.5h4v8a2 2 0 0 1-4 0M8.5 10h7M8.5 13.5h7M8.5 17h4', all: 'M5.5 5.5h6v6h-6zM16.5 5.5h6v6h-6zM5.5 16.5h6v6h-6zM16.5 16.5h6v6h-6z',
} as const;
export type GlyphName = keyof typeof PATHS;
export const Glyph = ({ name }: { name: GlyphName }) => <svg className="glyph" viewBox="0 0 28 28" aria-hidden="true"><path d={PATHS[name]} /></svg>;

/** A mark longer than this is cut to the room there is, or it would push the figures out of the widget. */
const LONG = 20;
/** A few words beside a name, such as what a total leaves out. `most` is the room there is, where that has to be said. */
export const Mark = ({ text, most }: { text: string; most?: number }) => (text.length > LONG ? <span className="mark long" title={text} style={{ maxWidth: most }}>{text}</span> : <span className="mark">{text}</span>);

export const Switch = ({ on }: { on: boolean }) => <span className="switch" data-on={on} aria-hidden="true"><i /></span>;

export interface DropHandle { openAt: (x: number, y: number) => void }
/** A menu under its button, or where you right-clicked. It closes on Escape, or on a press anywhere outside it. */
export function Drop({ label, tip, keys, face, className = '', align = 'right', handle, children }: { label: string; /** What the tooltip says, when it isn't the label. */ tip?: string; keys?: string; face: ReactNode; className?: string; align?: 'left' | 'right'; handle?: Ref<DropHandle>; children: (close: () => void) => ReactNode }) {
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const sheet = useRef<HTMLDivElement>(null);
  const at = useRef<[number, number] | null>(null);
  const [open, setOpen] = useState(false);
  const place = () => {
    const s = sheet.current!;
    const { width, height } = s.getBoundingClientRect();
    const b = button.current!.getBoundingClientRect();
    const [x, y, above] = at.current ? [at.current[0], at.current[1], at.current[1] - height] : [align === 'right' ? b.right - width : b.left, b.bottom + 2, b.top - height - 2];
    s.style.left = `${Math.max(4, Math.min(innerWidth - width - 4, x))}px`;
    s.style.top = `${y + height + 4 > innerHeight ? Math.max(4, above) : y}px`;
  };
  useImperativeHandle(handle, () => ({
    openAt(x, y) {
      const show = () => { at.current = [x, y]; if (sheet.current?.matches(':popover-open')) place(); else sheet.current?.showPopover(); };
      // Letting go of the button would count as a press outside the menu, and close it again.
      setTimeout(show, 0);
    },
  }));
  return (
    <>
      <button ref={button} className={className} aria-label={label} data-tip={tip ?? label} data-keys={keys} aria-expanded={open} popoverTarget={id} onClick={() => { at.current = null; }}>{face}</button>
      <div ref={sheet} id={id} popover="auto" className="menu" onToggle={(e) => {
        setOpen(e.newState === 'open');
        if (e.newState === 'open') return void requestAnimationFrame(place);
        at.current = null;
      }} onContextMenu={(e) => e.preventDefault()}>{open && children(() => sheet.current?.hidePopover())}</div>
    </>
  );
}

/** One line of a menu: an icon, its words, and a shortcut or a switch at the end. */
export function Item({ icon, keys, on, picked, off, narrow, go, children }: { icon?: GlyphName; keys?: string; /** It is a switch, and this is where it stands. */ on?: boolean; /** One of several, and this is the one. */ picked?: boolean; off?: boolean; /** It has a button of its own while there is room for one. */ narrow?: boolean; go: () => void; children: ReactNode }) {
  return <li className={narrow ? 'when-narrow' : undefined}><button disabled={off} role={on === undefined ? undefined : 'switch'} aria-checked={on} aria-pressed={picked} onClick={go}>{icon ? <Glyph name={icon} /> : <i />}<span className="says">{children}</span>{keys && <kbd>{keys}</kbd>}{on !== undefined && <Switch on={on} />}</button></li>;
}

/** A press on the page behind a window, not on the window itself. */
export const outside = (e: PointerEvent<HTMLElement>, box: HTMLElement): boolean => { const r = box.getBoundingClientRect(); return e.target === box && (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom); };

/** A window in the middle of the page. */
export function Dialog({ title, close, className = '', loose = false, children }: { title: string; close: () => void; className?: string; /** The page behind it stays in use, and a press there closes it. The messages and the button that opened it don't. */ loose?: boolean; children: ReactNode }) {
  const box = useRef<HTMLDialogElement>(null);
  // The window takes the focus itself, so no button in it opens with a ring round it.
  useEffect(() => {
    const window = box.current!;
    if (loose) window.show(); else window.showModal();
    window.focus();
    if (!loose) return;
    const away = (e: globalThis.PointerEvent) => { if (!(e.target as Element).closest('.window, .toast, .add')) window.close(); };
    addEventListener('pointerdown', away);
    return () => removeEventListener('pointerdown', away);
  }, []);
  return (
    <dialog ref={box} tabIndex={-1} className={`window ${className}`} aria-label={title} onClose={close} onPointerDown={(e) => { if (!loose && outside(e, box.current!)) box.current!.close(); }} onKeyDown={(e) => { if (loose && e.key === 'Escape') { e.stopPropagation(); box.current!.close(); } }}>
      <header><h2>{title}</h2><button className="shut" aria-label="Close" onClick={() => box.current?.close()}><Glyph name="close" /></button></header>
      {children}
    </dialog>
  );
}

/** The title the page gives something now. While the tooltip stands in for it, only React knows. */
const titled = (el: Element): string | undefined => { const props = Object.keys(el).find((k) => k.startsWith('__reactProps$')); return props ? (el as unknown as Record<string, { title?: string }>)[props].title : undefined; };
const WAIT = 450;
/** One dark tooltip for the whole page. It also stands in for the browser's own on anything with a title. */
export function Tips() {
  const [tip, setTip] = useState<{ text: string; keys?: string; at: DOMRect } | null>(null);
  const sheet = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let on: HTMLElement | null = null;
    /** Its browser title is put aside while the pointer is on it. */
    let lent = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const put = new MutationObserver(() => { if (on?.hasAttribute('title')) { lent = true; on.removeAttribute('title'); } });
    const leave = () => {
      clearTimeout(timer);
      put.disconnect();
      // What it said when you came may be out of date by now, or hidden.
      const now = on && lent ? titled(on) : undefined;
      if (now) on!.setAttribute('title', now);
      on = null; lent = false;
      setTip(null);
    };
    const over = (e: globalThis.PointerEvent) => {
      if (e.pointerType === 'touch' || e.buttons) return;
      const target = e.target as Element;
      const el = target.closest?.<HTMLElement>('[title], [data-tip]') ?? null;
      if (on && (el === on || (!el && on.contains(target)))) return;
      leave();
      if (!el) return;
      on = el;
      lent = el.hasAttribute('title');
      const first = el.getAttribute('title');
      if (lent) el.removeAttribute('title');
      put.observe(el, { attributes: true, attributeFilter: ['title'] });
      if (first || el.dataset.tip) timer = setTimeout(() => { const text = (lent ? titled(el) ?? (el.dataset.tip || '') : el.dataset.tip); if (text && el.isConnected && el.getAttribute('aria-expanded') !== 'true') setTip({ text, keys: el.dataset.keys, at: el.getBoundingClientRect() }); }, WAIT);
    };
    const hush = () => { clearTimeout(timer); setTip(null); };
    const events = [['pointerover', over], ['pointerdown', hush], ['keydown', hush], ['wheel', hush]] as const;
    events.forEach(([k, f]) => document.addEventListener(k, f as EventListener, { capture: true, passive: true }));
    document.documentElement.addEventListener('pointerleave', leave);
    return () => { leave(); events.forEach(([k, f]) => document.removeEventListener(k, f as EventListener, { capture: true })); document.documentElement.removeEventListener('pointerleave', leave); };
  }, []);
  useEffect(() => {
    const s = sheet.current;
    if (!s || !tip) return;
    // Above everything, an open dialog included.
    s.showPopover();
    const { width, height } = s.getBoundingClientRect();
    const middle = tip.at.left + tip.at.width / 2;
    const left = Math.max(4, Math.min(innerWidth - width - 4, middle - width / 2));
    const under = tip.at.bottom + height + 8 < innerHeight;
    s.style.left = `${left}px`;
    s.style.top = `${under ? tip.at.bottom + 4 : tip.at.top - height - 4}px`;
    s.dataset.side = under ? 'under' : 'over';
    s.style.setProperty('--ear', `${Math.max(6, Math.min(width - 6, middle - left))}px`);
  }, [tip]);
  return tip && <div key={`${tip.text} ${tip.at.x} ${tip.at.y}`} ref={sheet} popover="manual" className="tip-box" role="tooltip"><span>{tip.text}</span>{tip.keys && <kbd>{tip.keys}</kbd>}</div>;
}
