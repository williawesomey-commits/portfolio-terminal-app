import { useEffect, useRef, useState } from 'react';
import { CATEGORIES, widgets } from '../widgets';
import { add, openBoard, set, useStore } from './store';
import { Dialog, Glyph, type GlyphName } from './parts';

const ICONS: GlyphName[] = ['briefcase', 'market', 'news'];
const ALL = 'All widgets';

/** The widget library as a window: a search box, the categories down the side, and one row for each widget. */
export function Library() {
  const used = useStore((s) => openBoard(s).places);
  const locked = useStore((s) => s.locked);
  const [q, setQ] = useState('');
  const [side, setSide] = useState<string>(ALL);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => input.current?.focus(), []);
  const typed = q.trim().toLowerCase();
  const list = Object.entries(widgets).filter(([, w]) => (side === ALL || w.category === side) && `${w.title} ${w.about}`.toLowerCase().includes(typed)).sort(([, a], [, b]) => a.title.localeCompare(b.title));
  return (
    <Dialog title="Add a widget" className="library" loose close={() => set({ library: false })}>
      <label className="box"><Glyph name="search" /><input ref={input} value={q} placeholder="Search" aria-label="Search widgets" spellCheck={false} autoComplete="off" onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && list[0]) add(list[0][0]); }} /></label>
      <div className="split-view">
        <div className="side" role="group" aria-label="Categories">{[ALL, ...CATEGORIES].map((c, k) => <button key={c} aria-pressed={c === side} onClick={() => setSide(c)}><Glyph name={k ? ICONS[k - 1] : 'all'} />{c}</button>)}</div>
        <div className="list"><h3>Widget</h3><ul>{list.map(([id, w]) => { const n = used.filter((p) => p.widget === id).length; return <li key={id}><button disabled={locked} onClick={() => add(id)}><b>{w.title}</b><span>{w.about}</span>{n > 0 && <em>{n} on this board</em>}</button></li>; })}</ul>{!list.length && <p className="problem">No widget by that name.</p>}</div>
      </div>
    </Dialog>
  );
}
