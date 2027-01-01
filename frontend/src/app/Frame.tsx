import { Component, memo, useCallback, useMemo, useRef, useState, type PointerEvent, type ReactNode } from 'react';
import type { Group, Place } from '../boards/board';
import type { Name } from '../data/shapes';
import { Draw } from '../draw';
import { firstChoice, widgets, type Ask, type Choice } from '../widgets';
import { Drop, Item, Mark, type DropHandle } from './parts';
import { rem as remOf } from './settings';
import { choose, get, home, link, openBoard, pick, remove, same, set, useStore } from './store';
import { attempt, Icon, useSettled, useSize, useSource } from './ui';

/** One broken widget must never take the board with it. */
class Safe extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  override render() {
    return this.state.failed ? <p className="empty">Couldn't draw <button onClick={() => this.setState({ failed: false })}>Retry</button></p> : this.props.children;
  }
}

/** One of several, in a menu of our own instead of the browser's list. */
function Pick({ label, options, value, className, face, go }: { label: string; options: readonly string[]; value: string; className: string; face: string; go: (o: string) => void }) {
  return <Drop label={label} className={className} align="left" face={<>{face}<Icon name="down" /></>}>{(close) => <ul>{options.map((o) => <Item key={o} picked={o === value} go={() => { close(); go(o); }}>{o}</Item>)}</ul>}</Drop>;
}

/** The choices sit in the title bar, side by side when there is room and in a list when there isn't. */
function Choices({ place, choices, value, room }: { place: string; choices: readonly Choice[]; value: Record<string, string>; room: number }) {
  return <>{choices.map((c) => {
    const letters = c.options.join('').length + c.options.length * 2;
    if (letters <= room) return <span key={c.key} className="choices" role="group" aria-label={c.label}>{c.options.map((o) => <button key={o} aria-pressed={o === value[c.key]} onClick={() => choose(place, c.key, o)}>{o}</button>)}</span>;
    return <Pick key={c.key} label={c.label} options={c.options} value={value[c.key]} className="select" face={value[c.key]} go={(o) => choose(place, c.key, o)} />;
  })}</>;
}

/** Letters mean nothing on a board with one group, so the menu says what the link does. */
const groups = (own: Group): { group: Group | null; text: string }[] => [{ group: own, text: 'Follows what you pick' }, { group: null, text: 'Stays as it is' }];
const NOTHING: Name = { symbol: '' };

export const Frame = memo(function Frame({ place, grab, look }: { place: Place; grab: (e: PointerEvent<HTMLElement>, id: string) => void; look: string }) {
  const source = useSource();
  const w = widgets[place.widget];
  const at = useStore((s) => (place.group ? s.picked[place.group] : place.name) ?? null);
  const rem = useStore((s) => remOf(s.settings));
  const locked = useStore((s) => s.locked);
  const full = useStore((s) => s.full === place.id);
  const hide = useStore((s) => s.settings.hide);
  const [body, size] = useSize<HTMLDivElement>();
  const [read, setRead] = useState<string | null>(null);
  const [drawing, setDrawing] = useState(false);
  const pen = useRef<(() => void) | null>(null);

  const name = w.follows ? at ?? NOTHING : NOTHING;
  const choice = useMemo(() => ({ ...firstChoice(w), ...place.choice }), [w, place.choice]);
  // Sorting changes the order on screen, not the data, so it mustn't make the widget work everything out again.
  const { sort, ...asked } = choice as Record<string, string>;
  const key = JSON.stringify(asked);
  const ask = useMemo<Ask>(() => ({ source, name, choice: JSON.parse(key) as Record<string, string> }), [source, name, key]);
  const shape = useSettled(useMemo(() => attempt(() => w.data(ask)), [w, ask]));
  const title = useMemo(() => attempt(() => w.heading?.(ask)) || w.title, [w, ask]);
  const isPicked = useCallback((n: Name | undefined) => same(n, at ?? undefined), [at]);
  const choosePick = useCallback((n: Name) => pick(place.group, n), [place.group]);
  const keep = useCallback((k: string, v: string) => choose(place.id, k, v), [place.id]);
  const placed = useCallback(() => setDrawing(false), []);
  const price = shape?.kind === 'price' ? shape : null;
  const lines = w.lines && shape?.kind === 'lines' ? shape.lines : null;
  const titled = w.choices?.find((c) => c.key === w.titled);
  const others = (w.choices ?? []).filter((c) => c !== titled);
  const draw = () => { setDrawing(true); pen.current?.(); };
  const more = useRef<DropHandle>(null);
  const links = groups(place.group ?? home(place.widget, openBoard(get())));

  return (
    <section data-widget={place.widget} className={`frame ${w.follows && place.group ? 'follows' : ''}`} aria-label={title} onContextMenu={(e) => { e.preventDefault(); more.current?.openAt(e.clientX, e.clientY); }}>
      <header onPointerDown={(e) => { if (!(e.target as HTMLElement).closest('button:not(.ticker), select, label')) grab(e, place.id); }} onDoubleClick={(e) => { if (!(e.target as HTMLElement).closest('button, select, label')) set({ full: full ? null : place.id }); }}>
        {titled ? <Pick label={titled.label} options={titled.options} value={choice[titled.key]} className="ticker select" face={title} go={(o) => choose(place.id, titled.key, o)} />
          : w.searched ? <button className="ticker" title="Change the ticker, or type a formula" onClick={() => set({ search: { place: place.id } })}>{title}<Icon name="down" /></button> : <h3>{title}</h3>}
        {shape?.basis.lacks && <Mark text={shape.basis.lacks} />}
        <p className="read">{drawing ? 'Click where the line starts, then where it ends' : read ?? (price && price.last !== 0 && <><b>{price.last.toLocaleString('en-CA', { minimumFractionDigits: price.places, maximumFractionDigits: price.places })}</b><span className={price.change ? (price.change.sign > 0 ? 'up' : price.change.sign < 0 ? 'down' : '') : 'soft'}>{price.change?.text ?? 'No price today'}</span></>)}</p>
        <div className="tools">
          {full && <button className="back" onClick={() => set({ full: null })}>Back to the board</button>}
          {lines && <Drop label="Lines" className="tool word" face="Lines">{(close) => <ul>
            {lines.map((l) => <li key={l.label}><button onClick={() => { keep('lines', lines.filter((x) => x !== l).map((x) => `${x.colour}${x.name!.symbol}`).join('|') || ' '); close(); }}><i className={`dot line-${l.colour}`} />Remove {l.label}</button></li>)}
            {lines.length < 5 && <li><button onClick={() => { close(); set({ search: { place: place.id, add: true } }); }}><Icon name="plus" />Add a ticker or ratio</button></li>}</ul>}</Drop>}
          {price && <button className="tool quiet" aria-label="Draw a trend line" title="Draw a trend line" aria-pressed={drawing} onClick={draw}><Icon name="line" /></button>}
          {others.length > 0 && <Choices place={place.id} choices={others} value={choice} room={size.w / rem / 1.75} />}
          <Drop label="More" className="tool quiet" handle={more} face={<Icon name="more" />}>{(close) => { const act = (what: () => void) => () => { close(); what(); }; return <ul>
            {links.map((g) => <Item key={g.text} icon={g.group ? 'follow' : 'stay'} picked={g.group === place.group} go={act(() => link(place.id, g.group))}>{g.text}</Item>)}
            <li className="rule" />
            <Item icon="full" go={act(() => set({ full: full ? null : place.id }))}>{full ? 'Back to the board' : 'Fill the screen'}</Item>
            {!locked && <Item icon="remove" go={act(() => remove(place.id))}>Remove</Item>}
            {shape && <li className="rule" />}
            {shape && <li className="about"><b>{shape.basis.source}</b>, {shape.basis.late ?? source.clock}. {shape.basis.window}.</li>}</ul>; }}</Drop>
          {place.group && <span className="letter" title={`Linked to ${place.group}`}>{place.group}</span>}
        </div>
      </header>
      <div className={`body is-${shape?.kind}`} ref={body}>
        {!shape && <p className="empty">No data</p>}
        {shape && size.w > 0 && size.h > 0 && <Safe key={`${key} ${name.symbol}`}><Draw shape={shape} id={place.id} size={size} rem={rem} look={look} hide={hide} today={source.today} picked={isPicked} pick={choosePick} read={setRead} kept={{ sort: sort ?? '' }} keep={keep} pen={pen} placed={placed} /></Safe>}
      </div>
    </section>
  );
});
