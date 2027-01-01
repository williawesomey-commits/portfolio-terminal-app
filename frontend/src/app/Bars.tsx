import { useEffect, useState } from 'react';
import { DECIDE_ON, SAYS, toDecide } from '../boards';
import { TABS } from '../boards/board';
import { DOTS } from '../data/format';
import { accountFigures, market, pricesNote, usePick } from './figures';
import { adjust, get, isOwn, newBoard, openBoard, pick, removeBoard, rename, reset, say, set, show, showAccount, tidy, useStore } from './store';
import { attempt, useSource } from './ui';
import { Library } from './Library';
import { Dialog, Drop, Glyph, Item, Tips } from './parts';
import { Search } from './Search';
import { SIZES } from './settings';

/** The symbol in a grey pill, first in the toolbar. */
function Symbol() {
  const { name, of, figures } = usePick();
  return (
    <button className="find" aria-label={name ? `${name}. Search` : 'Search'} data-tip="Search" data-keys="Any letter" onClick={() => set({ search: { place: null } })}>
      <b className="picked">{name || 'Search'}</b>{of && <span className="of">{of}</span>}
      {figures.map((f, k) => <span key={k} className={f.tone}>{f.of}{f.text}</span>)}
    </button>
  );
}

const showKeys = () => dispatchEvent(new Event('keys'));

/** The switches, the size and the credit. */
function MainMenu({ dark }: { dark: boolean }) {
  const hide = useStore((s) => s.settings.hide);
  const size = useStore((s) => s.settings.size);
  const dividends = useStore((s) => s.settings.dividends);
  const pays = !!useSource().dividends;
  return (
    <Drop label="Main menu" className="square main-menu" align="left" face={<Glyph name="menu" />}>{(close) => { const act = (what: () => void) => () => { close(); what(); }; return <ul className="tall">
      <Item icon="search" keys="⌘ K" go={act(() => set({ search: { place: null } }))}>Search</Item>
      <Item icon="moon" on={dark} go={() => adjust({ theme: dark ? 'Light' : 'Dark' })}>Dark theme</Item>
      <Item icon="hide" on={hide} keys="⇧ H" go={() => adjust({ hide: !hide })}>Hide amounts</Item>
      {pays && <Item icon="dividends" on={dividends} go={() => adjust({ dividends: !dividends })}>Dividends in returns and ratios</Item>}
      <li className="sizes"><Glyph name="size" /><span className="says">Size</span>{SIZES.map((s) => <button key={s} aria-pressed={s === size} onClick={() => adjust({ size: s })}>{Math.round(s * 100)}</button>)}</li>
      <Item icon="keys" keys="⌘ /" go={act(showKeys)}>Keyboard shortcuts</Item>
      <li className="rule" />
      <li className="about">Charts use <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView</a> Lightweight Charts™, © TradingView, Inc.</li></ul>; }}</Drop>
  );
}

const ALL = 'All accounts';
/** Which account every figure on the page is of. Not there when there is only one. */
function AccountMenu() {
  const source = useSource();
  const { accounts } = source;
  if (!accounts) return null;
  const { names, shown } = accounts;
  return (
    <Drop label="Account" className="layout account" face={<>{shown ?? <span>All<span> accounts</span></span>}<Glyph name="down" /></>}>{(close) => <ul>{[null, ...names].map((n) => (
      <Item key={n ?? ALL} picked={n === shown} go={() => { close(); showAccount(source, n); }}>{n ?? ALL}</Item>))}</ul>}</Drop>
  );
}

export function TopBar({ dark }: { dark: boolean }) {
  const source = useSource();
  const tab = useStore((s) => s.tab);
  const hide = useStore((s) => s.settings.hide);
  const waiting = attempt(() => toDecide(source)) ?? [];
  const now = market(source);
  const note = pricesNote(source);
  return (
    <header className="top">
      <MainMenu dark={dark} />
      <Symbol />
      <i className="split" />
      <nav aria-label="Main">{TABS.map((t) => <button key={t} aria-current={t === tab ? 'page' : undefined} onClick={() => set({ tab: t, full: null })}>{t}</button>)}<button disabled>Research</button></nav>
      <i className="split wide-only" />
      <p className="clock" title={source.problem ?? undefined} data-stopped={source.problem ? 'yes' : undefined}><span>{now.day}</span><span>{now.time}</span>{now.state && <span className="hours" data-open={now.state !== 'Closed'}>{now.state}</span>}<span className="from">{source.name}</span></p>
      {note && <p className="prices">{note}</p>}
      <div className="right">
        <AccountMenu />
        <div className="figures">{accountFigures(source, hide).map((f) => (
          <Drop key={f.label} label={`${f.label}: what it means`} className="figure" face={<><span className="known">{f.label}</span><b className={f.className}>{f.value}</b>{f.more && <span>{f.more}</span>}</>}>{() => <p className="meaning">{f.about}</p>}</Drop>))}</div>
        <Drop label="Positions that need a decision" className="decide" face={`${waiting.length} to decide`}>{(close) => <ul>{waiting.map((p) => <li key={p.name.idea}><button onClick={() => { pick('A', p.name); show(get().boards.find((b) => b.id === DECIDE_ON) ?? openBoard(get())); close(); }}><span className="says">{p.label}</span><span className={`state ${p.state.level}`}>{p.state.text}</span></button></li>)}</ul>}</Drop>
      </div>
    </header>
  );
}

export function BoardBar() {
  const source = useSource();
  const s = useStore((x) => x);
  const { hide } = s.settings;
  const open = openBoard(s);
  const own = isOwn(open);
  const line = SAYS[open.id]?.(source, s.picked.A) ?? [];
  const shown = (l: (typeof line)[number]): string => (hide && l.mine ? `${/^[−+]/.exec(l.figure)?.[0] ?? ''}${DOTS}` : l.figure);
  const named = (e: HTMLInputElement) => { if (e.dataset.drop !== 'yes') rename(open.id, e.value); set({ naming: false }); };
  return (
    <div className="second">
      <div className="tabs" role="tablist" aria-label="Boards">
        {s.boards.filter((b) => b.tab === s.tab).map((b, k) => (s.naming && b.id === open.id
          ? <input key={b.id} autoFocus defaultValue={b.name} aria-label="Board name" onFocus={(e) => e.target.select()} onBlur={(e) => named(e.currentTarget)} onKeyDown={(e) => { e.stopPropagation(); if (e.key === 'Escape') e.currentTarget.dataset.drop = 'yes'; if (e.key === 'Enter' || e.key === 'Escape') e.currentTarget.blur(); }} />
          : <button key={b.id} role="tab" aria-selected={b.id === open.id} data-tip={b.name} data-keys={k < 9 ? String(k + 1) : undefined} onClick={() => show(b)}>{b.name}</button>))}
      </div>
      <p className="line" title={line.map((l) => `${l.name} ${shown(l)}`).join(', ')}>{line.map((l, k) => <span key={k} className="pair"><span>{l.name}</span><b>{shown(l)}</b></span>)}</p>
      <div className="right">
        <button className="add" disabled={s.locked} data-tip="Add a widget" data-keys="/" aria-label="Add widget" onClick={() => set({ library: true })}><Glyph name="add" /><span>Add widget</span></button>
        <button className="square" aria-pressed={s.locked} data-tip={s.locked ? 'Unlock the widgets' : 'Lock every widget where it is'} aria-label="Lock" onClick={() => set({ locked: !s.locked })}><Glyph name={s.locked ? 'lock' : 'unlock'} /></button>
        <i className="split" />
        <Drop label="Layout of this board" className="layout" face={<>Layout<Glyph name="down" /></>}>{(close) => { const act = (what: () => void) => () => { close(); what(); }; return <ul>
          <Item narrow icon="add" off={s.locked} go={act(() => set({ library: true }))}>Add a widget</Item>
          <Item narrow icon="lock" on={s.locked} go={() => set({ locked: !s.locked })}>Lock</Item>
          <Item icon="tidy" off={s.locked} go={act(tidy)}>Tidy</Item>
          {!own && <Item icon="reset" off={s.locked} go={act(reset)}>Reset</Item>}
          {own && <><Item icon="rename" go={act(() => set({ naming: true }))}>Rename</Item><Item icon="remove" go={act(() => removeBoard(open.id))}>Remove</Item></>}
          <li className="rule" />
          {/* The name comes first. An empty board has a button of its own for adding a widget. */}
          <Item icon="plus" go={act(newBoard)}>New board</Item></ul>; }}</Drop>
      </div>
    </div>
  );
}

const LIST: [what: string, keys: string][] = [
  ['Search', '⌘ K'], ['Search from anywhere', 'Any letter'], ['Add a widget', '/'], ['Boards', '1 to 9'], ['Next row, and the charts linked to it', '↑ ↓'], ['A widget\'s menu', 'Right-click'], ['Full screen', 'Double-click a title'],
  ['Zoom a chart', 'Two fingers up or down'], ['Zoom around the pointer', '⌘ and two fingers'], ['Draw a level line', '+ beside the price'], ['Reset a chart', 'Double-click it'], ['Undo a layout change', '⌘ Z'], ['Hide amounts', '⇧ H'], ['Back', 'Esc'], ['Keyboard shortcuts', '⌘ /'],
];
function Shortcuts({ close }: { close: () => void }) {
  return <Dialog title="Keyboard shortcuts" className="shortcuts" close={close}><dl>{LIST.map(([what, keys]) => <div key={what}><dt>{what}</dt><dd>{/^(Any|1 to|Double|Right)/.test(keys) ? keys : keys.split(' ').map((c) => <kbd key={c}>{c}</kbd>)}</dd></div>)}</dl></Dialog>;
}

/** The windows and the tooltips, and the two shortcuts that open a window. */
export function Over() {
  const library = useStore((s) => s.library);
  const [keys, setKeys] = useState(false);
  useEffect(() => {
    const open = () => setKeys(true);
    const key = (e: KeyboardEvent) => {
      if (e.key !== '/' || e.altKey || get().search || (e.target as HTMLElement).closest?.('input, select, textarea, dialog')) return;
      e.preventDefault();
      if (e.metaKey || e.ctrlKey) setKeys(true); else if (get().locked) say('This board is locked'); else set({ library: true });
    };
    // After the mouse, nothing is ringed until you use Tab. The focus itself stays, so the arrow keys go on working.
    const root = document.documentElement;
    const mouse = () => { root.dataset.mouse = 'yes'; };
    const tab = (e: KeyboardEvent) => { if (e.key === 'Tab') delete root.dataset.mouse; };
    addEventListener('keys', open);
    addEventListener('keydown', key);
    addEventListener('pointerdown', mouse, true);
    addEventListener('keydown', tab, true);
    return () => { removeEventListener('keys', open); removeEventListener('keydown', key); removeEventListener('pointerdown', mouse, true); removeEventListener('keydown', tab, true); delete root.dataset.mouse; };
  }, []);
  return <><Search />{library && <Library />}{keys && <Shortcuts close={() => setKeys(false)} />}<Tips /></>;
}
