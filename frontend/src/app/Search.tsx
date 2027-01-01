import { useEffect, useMemo, useRef, useState } from 'react';
import { placesOf } from '../data/quote-cells';
import { write } from '../data/format';
import { dividendsIn, label, looked, move, points, read, unsure } from '../data/read';
import { RATIOS, ratiosFor } from '../data/ratios';
import { widgets } from '../widgets';
import { add, choose, get, led, openBoard, pick, pin, say, set, show, useStore } from './store';
import { useSource } from './ui';
import { Glyph, outside } from './parts';

/** The pills, and the types each one shows. */
const KINDS: Record<string, readonly string[]> = { All: [], Positions: ['Position'], Stocks: ['Stock'], Funds: ['Fund'], Rates: ['Rate'], Currencies: ['Currency'], Futures: ['Future'], Ratios: ['Ratio', 'Saved'], Boards: ['Board'], Widgets: ['Widget'] };
/** Kinds in which no new ticker can turn up. */
const LOOKS_ELSEWHERE = ['Positions', 'Rates', 'Ratios', 'Boards', 'Widgets'];
/** What you typed stands out in each name. */
function Matched({ text, typed }: { text: string; typed: string }) {
  const at = typed ? text.toLowerCase().indexOf(typed) : -1;
  return at < 0 ? <b>{text}</b> : <b><span>{text.slice(0, at)}</span>{text.slice(at, at + typed.length)}<span>{text.slice(at + typed.length)}</span></b>;
}
const SIGNS = [['÷', '/', 'Divide'], ['−', '-', 'Subtract'], ['+', '+', 'Add'], ['×', '*', 'Multiply'], ['^', '^', 'To the power of'], ['1/', '1/', 'Turn upside down']] as const;
interface Result { key: string; title: string; about: string; type: string; right?: { text: string; sign: number }; /** What it puts into a formula. */ symbol?: string; go: () => void }

/** A wide window, with kinds to choose from in pills, two-line rows, and the signs for a formula behind a button. */
export function Search() {
  const target = useStore((s) => s.search);
  return target && <Box key={`${target.place} ${target.add}`} />;
}

function Box() {
  const source = useSource();
  const target = useStore((s) => s.search)!;
  const saved = useStore((s) => s.saved);
  const boards = useStore((s) => s.boards);
  const box = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [q, setQ] = useState(target.typed ?? '');
  const [caret, setCaret] = useState(q.length);
  const [on, setOn] = useState(0);
  const [refused, setRefused] = useState('');
  const [kind, setKind] = useState('All');
  const [signs, setSigns] = useState(false);
  const close = () => set({ search: null });
  useEffect(() => { box.current?.showModal(); input.current?.focus(); input.current?.setSelectionRange(q.length, q.length); }, []);
  useEffect(() => { box.current?.querySelector('.found .on')?.scrollIntoView({ block: 'nearest' }); }, [on]);

  const place = target.place ? openBoard(get()).places.find((p) => p.id === target.place) : undefined;
  const change = (text: string) => { const m = move(source, text); return m ? { text: m.stale ? 'No price' : write(m.change, m.style, 2), sign: m.stale ? 0 : Math.sign(m.change) } : undefined; };
  const choosing = (text: string, idea?: string) => {
    if (target.add && place) {
      const kept = (place.choice.lines ?? widgets[place.widget].lines ?? '').split('|').filter((t) => t.trim());
      if (move(source, text)?.style === 'points') return setRefused('This moves in points, so it can\'t sit beside percent changes');
      const free = [0, 1, 2, 3, 4].find((k) => !kept.some((t) => t[0] === String(k)));
      if (free !== undefined && !kept.some((t) => t.slice(1) === text)) choose(place.id, 'lines', [...kept, free + text].join('|'));
    } else if (place && !place.group) pin(place.id, { symbol: text, idea });
    else {
      const group = place?.group ?? led(openBoard(get()));
      pick(group ?? 'A', { symbol: text, idea });
      if (!group) say(`No chart on this board follows ${label(text)}`);
    }
    close();
  };

  const math = /[-+*/^()÷×−]/.test(q);
  const reading = useMemo(() => (math ? read(source, q) : null), [math, q, source]);
  const good = reading && !('problem' in reading) ? reading : null;
  /** The ticker being typed inside a formula. */
  const word = /[A-Za-z][A-Za-z0-9.]*$/.exec(q.slice(0, caret))?.[0] ?? '';
  const typed = (math ? word : q.trim()).toLowerCase();
  const complete = (symbol: string) => {
    const next = q.slice(0, caret - word.length) + symbol + q.slice(caret);
    const at = caret - word.length + symbol.length;
    setQ(next);
    requestAnimationFrame(() => { input.current?.focus(); input.current?.setSelectionRange(at, at); setCaret(at); });
  };
  const results = useMemo<Result[]>(() => {
    const has = (text: string) => text.toLowerCase().includes(typed);
    const near = (s: string) => Number(s.toLowerCase() === typed) * 4 + Number(s.toLowerCase().startsWith(typed)) * 2;
    const tickers = source.listed().filter((l) => has(`${l.symbol} ${l.name}`)).sort((a, b) => near(b.symbol) - near(a.symbol)).map((l): Result => ({ key: `t${l.symbol}`, title: label(l.symbol), about: l.name, type: l.type, right: change(l.symbol), symbol: l.symbol, go: () => choosing(l.symbol) }));
    if (math) return word ? tickers.filter((r) => r.symbol!.toLowerCase() !== typed).slice(0, 8) : [];
    const mine = source.positions().filter((p) => has(`${p.name} ${p.symbol} ${p.legs.map((l) => l.name).join(' ')}`)).map((p): Result => ({ key: `p${p.id}`, title: p.name, about: p.legs.map((l) => l.name).join(', '), type: 'Position', right: change(p.symbol), go: () => choosing(p.symbol, p.id) }));
    const kept = saved.filter(has).map((t): Result => ({ key: `s${t}`, title: label(t), about: RATIOS.find((r) => r.text === t)?.name ?? '', type: 'Saved', right: change(t), go: () => choosing(t) }));
    // Only those this source has prices for.
    const ratios = ratiosFor(source).filter((r) => !saved.includes(r.text) && has(`${r.text} ${r.name}`) && !('problem' in read(source, r.text))).map((r): Result => ({ key: `r${r.text}`, title: label(r.text), about: r.name, type: 'Ratio', right: change(r.text), go: () => choosing(r.text) }));
    const only = KINDS[kind];
    /** With a pill chosen, everything of that kind shows before you type. */
    const any = !!typed || only.length > 0;
    const places: Result[] = place ? [] : [
      ...boards.filter((b) => any && has(b.name)).map((b): Result => ({ key: `b${b.id}`, title: b.name, about: b.tab, type: 'Board', go: () => { show(b); close(); } })),
      ...Object.entries(widgets).filter(([, w]) => any && has(w.title)).map(([id, w]): Result => ({ key: `w${id}`, title: `Add ${w.title}`, about: w.category, type: 'Widget', go: () => { add(id); close(); } })),
    ];
    if (only.length) return [...tickers, ...mine, ...kept, ...ratios, ...places].filter((r) => only.includes(r.type));
    return typed ? [...tickers.slice(0, 6), ...mine, ...kept, ...ratios, ...places].slice(0, 14) : [...mine, ...kept, ...ratios];
  }, [typed, math, word, saved, boards, q, caret, source, kind]);

  /** A ticker that nobody follows yet is looked up at the broker, where there is one. Its answer brings the ticker into the list. */
  const sought = useMemo(() => (!math && !LOOKS_ELSEWHERE.includes(kind) ? looked(source, q) : null), [math, kind, q, source]);
  const last = sought && (sought.coming || !results.length) ? `${sought.problem}.` : results.length || math ? null : 'Nothing by that name here.';

  const put = (sign: string) => {
    const el = input.current!;
    if (sign === '1/') { const next = /^[A-Za-z0-9.]*$/.test(q) ? `1/${q}` : `1/(${q})`; setQ(next); requestAnimationFrame(() => { el.focus(); el.setSelectionRange(next.length, next.length); setCaret(next.length); }); return; }
    const [a, b] = [el.selectionStart ?? q.length, el.selectionEnd ?? q.length];
    setQ(q.slice(0, a) + sign + q.slice(b));
    requestAnimationFrame(() => { el.focus(); el.setSelectionRange(a + 1, a + 1); setCaret(a + 1); });
  };
  const enter = () => { if (!math) results[on]?.go(); else if (good) choosing(good.text); else if (results[on]) complete(results[on].symbol!); };
  const keep = (t: string) => set({ saved: saved.includes(t) ? saved.filter((x) => x !== t) : [...saved, t] });
  return (
    <dialog ref={box} className="window finder" onClose={close} onPointerDown={(e) => { if (outside(e, box.current!)) close(); }} aria-label={target.add ? 'Add a line' : 'Search'}>
      <div className="typing"><Glyph name="search" />
        <input ref={input} value={q} aria-label="Ticker or formula" placeholder="Ticker or formula, such as XLY/XLP" spellCheck={false} autoComplete="off" autoCapitalize="characters"
          onChange={(e) => { setRefused(''); setQ(e.target.value); setCaret(e.target.selectionStart ?? e.target.value.length); setOn(0); }} onSelect={(e) => setCaret(e.currentTarget.selectionStart ?? 0)}
          onKeyDown={(e) => {
            if (e.key === 'ArrowDown') { e.preventDefault(); setOn((n) => Math.min(results.length - 1, n + 1)); }
            if (e.key === 'ArrowUp') { e.preventDefault(); setOn((n) => Math.max(0, n - 1)); }
            if (e.key === 'Enter') { e.preventDefault(); enter(); }
            if (e.key === 'Tab' && math && results[on]) { e.preventDefault(); complete(results[on].symbol!); }
          }} />
        {signs && <span className="signs" role="group" aria-label="Add a sign">{SIGNS.map(([face, sign, name]) => <button key={name} aria-label={name} data-tip={name} onClick={() => put(sign)}>{face}</button>)}</span>}
        {q && <button className="clear" onClick={() => { setQ(''); setCaret(0); setOn(0); setRefused(''); input.current?.focus(); }}>Clear</button>}
        <i className="split" />
        <button className="calculator" aria-label="Signs for a formula" data-tip="Signs for a formula" aria-pressed={signs} onClick={() => { setSigns(!signs); input.current?.focus(); }}><Glyph name="signs" /></button></div>
      {!math && <div className="pills" role="group" aria-label="Kinds">{Object.keys(KINDS).filter((k) => !place || !['Boards', 'Widgets'].includes(k)).map((k) => <button key={k} aria-pressed={k === kind} onClick={() => { setKind(k); setOn(0); input.current?.focus(); }}>{k}</button>)}</div>}
      {refused && <p className="problem" role="alert">{refused}.</p>}
      {math && (good ? <Preview text={good.text} saved={saved.includes(good.text)} keep={() => keep(good.text)} go={() => choosing(good.text)} /> : <p className="problem">{(reading as { problem: string }).problem}.</p>)}
      <ul className="found">{results.map((r, k) => <li key={r.key}><button className={k === on ? 'on' : ''} onPointerMove={() => setOn(k)} onClick={() => (math ? complete(r.symbol!) : r.go())}><span className="who"><Matched text={r.title} typed={typed} /><small>{r.about}<em>{r.type}</em></small></span><i className={r.right ? (r.right.sign > 0 ? 'up' : r.right.sign < 0 ? 'down' : '') : ''}>{r.right?.text}</i></button></li>)}
        {last && <li><p className="problem">{last}</p></li>}</ul>
    </dialog>
  );
}

function Preview({ text, saved, keep, go }: { text: string; saved: boolean; keep: () => void; go: () => void }) {
  const source = useSource();
  const m = move(source, text)!;
  const v = points(source, text, 'Day').slice(-252).map((p) => p.value);
  const [lo, hi] = [Math.min(...v), Math.max(...v)];
  return (
    <div className="preview">
      <svg viewBox="0 0 240 64" preserveAspectRatio="none" role="img" aria-label={`${label(text)} over the last year`}><path d={v.map((x, i) => `${i ? 'L' : 'M'}${((i / (v.length - 1)) * 240).toFixed(1)} ${(62 - ((x - lo) / (hi - lo || 1)) * 60).toFixed(1)}`).join('')} /></svg>
      <p><b>{write(m.last, 'price', placesOf(source, text, m.last))}</b><span className={m.stale ? 'soft' : m.change > 0 ? 'up' : 'down'}>{m.stale ? 'No price today' : write(m.change, m.style, 2)}</span><small>{['One year', dividendsIn(source, [text]), unsure(source, [text])].filter(Boolean).join(', ')}</small></p>
      <button className="main" onClick={go}>Chart it</button><button onClick={keep}>{saved ? 'Remove from saved' : 'Save'}</button>
    </div>
  );
}
