import { describe, expect, it } from 'vitest';
import { accountFigures, market } from '../src/app/figures';
import { FIRST_PICK, readyMade, SAYS } from '../src/boards';
import { isoDate } from '../src/data/format';
import type { Cell, Lines, Row, Shape, Table } from '../src/data/shapes';
import type { Account, Leg, Position, Source } from '../src/data/source';
import { order } from '../src/draw/Table';
import { sample } from '../src/sample';
import { firstChoice, widgets, type Widget } from '../src/widgets';

/** A position of which nothing is known but its name, and an option without a delta. */
const nothing = { price: null, cost: null, value: null, day: null, dayPercent: null, gain: null, exposure: null };
const fund: Leg = { name: 'ZZZ', detail: '10 shares, unknown leverage', ...nothing, option: null };
const put: Leg = { name: 'ZZZ Jan 15 50 put', detail: '1 contract', ...nothing, option: { days: 30, delta: null, decay: null } };
const dark: Position = { id: 'zzz-margin', name: 'ZZZ and a put', symbol: 'ZZZ', side: 'Long', legs: [fund, put], value: null, day: null, gain: null, exposure: null, trades: [], test: null, thesis: null, state: { text: 'No thesis', level: 'ok' } };
const account: Account = {
  value: 1_000, cash: 400, accrued: 0, day: null, gain: null, realised: null, realisedTo: null, keep: null, spare: null, power: null, exposure: null,
  uncounted: ['ZZZ', 'ZZZ Jan 15 50 put'], exposures: [], cushion: null, marginRule: 'In Canadian dollars', doubts: [], normal: null,
};
const gaps: Source = {
  name: 'Gaps', today: '2026-06-15', pricedOn: '2026-06-15', clock: '2:05 pm, paused', paidFrom: null,
  listed: () => [], quote: () => null, bars: () => null, positions: () => [dark], account: () => account, history: () => [],
  dates: () => [{ date: '2026-07-15', what: '50 put expires', idea: 'zzz-margin' }], headlines: () => [], reading: () => null, shocks: () => null, lists: () => ({}),
};
/** The same, with some of it known. */
const having = (some: Partial<Account>, rest: Partial<Source> = {}): Source => ({ ...gaps, ...rest, account: () => ({ ...account, ...some }) });

const choices = (w: Widget): Record<string, string>[] => (w.choices ?? []).reduce<Record<string, string>[]>((all, c) => all.flatMap((a) => c.options.map((o) => ({ ...a, [c.key]: o }))), [firstChoice(w)]);
const drawn = <S extends Shape>(id: string, source: Source, choice: Record<string, string> = {}): S => widgets[id].data({ source, name: { symbol: 'ZZZ', idea: 'zzz-margin' }, choice: { ...firstChoice(widgets[id]), ...choice } }) as S;
const rowOf = (id: string, source: Source, row: string): Row => drawn<Table>(id, source).rows.find((r) => r.id === row)!;
/** What a row's cell says in one column: its number, null for a dash, or its words. */
function cell(id: string, source: Source, row: string, key: string): number | string | null {
  const c: Cell = rowOf(id, source, row).cells[drawn<Table>(id, source).columns.findIndex((x) => x.key === key)];
  return 'n' in c ? c.n : 'text' in c ? c.text : c.as;
}

describe('a source with every gap there can be', () => {
  // As in the first part, where nothing has a price, and with lists of tickers that have none.
  const listed = having({}, { lists: () => Object.fromEntries(Object.keys(sample.lists()).map((l) => [l, ['ZZZ', 'YYY/ZZZ']])), listed: () => [{ symbol: 'ZZZ', name: 'Zed', type: 'Fund' }] });
  for (const [id, w] of Object.entries(widgets)) it(`${id} draws, and holds nothing that isn't a number`, () => {
    for (const source of [gaps, listed]) for (const name of [{ symbol: 'ZZZ', idea: 'zzz-margin' }, { symbol: 'NOPE' }, FIRST_PICK.A]) for (const choice of choices(w)) {
      const shape = w.data({ source, name, choice });
      expect(w.heading?.({ source, name, choice }) ?? w.title).not.toMatch(/undefined|null|NaN/);
      expect(shape.basis.window).not.toMatch(/undefined|null|NaN/);
      if (shape.kind !== 'table') continue;
      for (const r of shape.rows) {
        expect(r.cells, r.id).toHaveLength(shape.columns.length);
        for (const c of r.cells) {
          if ('n' in c && c.n !== null) expect(Number.isFinite(c.n), `${r.id} ${JSON.stringify(c)}`).toBe(true);
          if ('text' in c) expect(c.text, r.id).not.toMatch(/undefined|null|NaN|Infinity/);
          if ('most' in c) expect(Number.isFinite(c.most), r.id).toBe(true);
        }
      }
    }
  });
  it('leaves a board\'s line short or empty instead of failing', () => {
    for (const b of readyMade()) for (const said of SAYS[b.id](gaps, FIRST_PICK.A)) expect(said.figure, b.name).not.toMatch(/undefined|null|NaN|^[+−]?0/);
    expect(SAYS.account(gaps, FIRST_PICK.A)).toEqual([]);
    // Ratios with no prices have no three months to speak of, which isn't a change of nothing.
    for (const id of ['macro', 'sectors', 'one', 'today']) expect(SAYS[id](listed, FIRST_PICK.A), id).toEqual([]);
  });
});

describe('a missing figure', () => {
  it('is a dash and never a zero, for a position, its holdings and the total', () => {
    const lead = (id: string, keys: string[]) => keys.map((k) => cell(id, gaps, 'zzz-margin', k));
    expect(lead('ideas', ['value', 'share', 'day', 'gain', 'exposure'])).toEqual([null, null, null, null, null]);
    expect(lead('portfolio', ['last', 'percent', 'usual', 'day', 'gain', 'value', 'exposure'])).toEqual(Array(7).fill(null));
    for (const id of ['ideas', 'holdings']) expect(['last', 'percent', 'cost', 'value', 'share', 'day', 'gain', 'exposure'].map((k) => cell(id, gaps, 'zzz-margin 0', k)), id).toEqual(Array(8).fill(null));
    for (const id of ['ideas', 'holdings', 'portfolio']) expect(['percent', 'day', 'gain', 'exposure'].map((k) => cell(id, gaps, 'total', k)), id).toEqual([null, null, null, null]);
    expect(['delta', 'decay', 'value', 'gain'].map((k) => cell('options', gaps, 'zzz-margin 1', k))).toEqual([null, null, null, null]);
    for (const row of ['day', 'gain', 'realised', 'exposure', 'keep', 'spare', 'power']) expect(cell('account', gaps, row, 'much'), row).toBeNull();
    expect(cell('today-by-position', gaps, 'zzz-margin', 'day')).toBeNull();
  });
  it('is a dash in the top row too', () => {
    for (const hide of [false, true]) {
      const [today, cushion] = accountFigures(gaps, hide);
      expect([today.value, today.className, today.more]).toEqual(['–', '', undefined]);
      expect([cushion.value, cushion.className]).toEqual(['–', '']);
    }
    expect(accountFigures(having({ normal: 10 }), false)[0].more).toBeUndefined();
  });
  it('is named under Today, in words that hold for one or several and whatever is late', () => {
    const about = (...names: string[]) => accountFigures(having({ day: 5 }, { positions: () => [{ ...dark, name: 'Known', day: 5 }, ...names.map((name) => ({ ...dark, name }))] }), false)[0].about;
    expect(about()).toBe('Daily P&L since the last close.');
    expect(about('AMD')).toBe('Daily P&L since the last close. No figure yet for AMD.');
    expect(about('AMD', 'Gold')).toBe('Daily P&L since the last close. No figure yet for AMD and Gold.');
    expect(about('AMD', 'Gold', 'Oil')).toBe('Daily P&L since the last close. No figure yet for AMD, Gold and Oil.');
  });
  it('leaves no share of an account that is worth nothing', () => {
    const none = having({ value: 0, day: 0, exposure: null, exposures: [{ symbol: 'ZZZ', name: 'Zed', idea: 'zzz-margin', exposure: 5 }] });
    for (const id of ['ideas', 'holdings', 'portfolio', 'exposure']) for (const r of drawn<Table>(id, none).rows) for (const c of r.cells) if ('n' in c && c.n !== null) expect(Number.isFinite(c.n), `${id} ${r.id}`).toBe(true);
    expect(accountFigures(none, true)[0].value).toBe('–');
  });
  it('is sorted last, whichever way', () => {
    const rows: Row[] = [[], [1, 2], [1, 1.5]].map((values, k) => ({ id: String(k), cells: [{ as: 'spark', values }] }));
    for (const [down, ids] of [[true, ['1', '2', '0']], [false, ['2', '1', '0']]] as const) expect(order(rows, 0, down, '2026-06-15').map((r) => r.id)).toEqual(ids);
  });
});

describe('one contract held in both accounts', () => {
  // The same names, with other figures. And one position with two contracts that are called the same.
  const held = (id: string, ...values: number[]): Position => ({ ...dark, id, value: 0, legs: values.map((value) => ({ ...put, value, gain: value * 2 })) });
  const both = having({}, { positions: () => [held('zzz-margin', 100, 300), held('zzz-tfsa', 200)] });
  it('keeps its own figures in every row, however the table is sorted', () => {
    for (const id of ['options', 'holdings', 'ideas']) {
      const { rows, columns } = drawn<Table>(id, both);
      expect(new Set(rows.map((r) => r.id)).size, `${id} has a row id twice`).toBe(rows.length);
      for (const key of ['name', 'value', 'gain']) for (const down of [true, false]) {
        const now = order(rows, columns.findIndex((c) => c.key === key), down, both.today);
        expect(now, id).toHaveLength(rows.length);
        const got = now.flatMap((r) => { const c = r.cells[columns.findIndex((x) => x.key === 'value')]; return r.name && !r.lead && 'n' in c ? [`${r.name.idea} ${c.n}`] : []; });
        expect(got.sort(), `${id} by ${key}`).toEqual([...(id === 'ideas' ? [] : ['zzz-tfsa 200']), 'zzz-margin 100', 'zzz-margin 300'].sort());
      }
    }
  });
});

describe('what a total leaves out', () => {
  // The fund is known and the put isn't, so the position has an exposure without the put.
  const half: Position = { ...dark, exposure: 300, legs: [{ ...fund, exposure: 300 }, put] };
  const some = having({ exposure: 0.3, uncounted: [put.name], exposures: [{ symbol: 'ZZZ', name: 'Zed', idea: 'zzz-margin', exposure: 300 }] }, { positions: () => [half] });
  it('is named beside the account\'s exposure', () => {
    expect(rowOf('account', gaps, 'exposure').mark).toBe('less ZZZ, ZZZ Jan 15 50 put');
    expect(rowOf('account', some, 'exposure').mark).toBe('less ZZZ Jan 15 50 put');
    expect(rowOf('account', sample, 'exposure').mark).toBeUndefined();
  });
  it('is named wherever else that exposure is added up', () => {
    for (const id of ['ideas', 'holdings', 'portfolio']) expect(rowOf(id, some, 'total').mark, id).toContain('exposure less ZZZ Jan 15 50 put');
    for (const id of ['ideas', 'portfolio']) expect(rowOf(id, some, 'zzz-margin').mark, id).toBe('exposure less ZZZ Jan 15 50 put');
    expect(SAYS.risk(some, FIRST_PICK.A)).toEqual([{ name: 'Exposure less ZZZ Jan 15 50 put', figure: '0.30×' }]);
  });
  it('has a row with a dash in Exposure, which draws what the account adds up', () => {
    const { rows } = drawn<Table>('exposure', some);
    expect(rows.map((r) => ['name', 'size'].map((k) => cell('exposure', some, r.id, k)))).toEqual([['Zed', 0.3], [put.name, null]]);
    expect(rows[0].name).toEqual({ symbol: 'ZZZ', idea: 'zzz-margin' });
  });
  it('is named where no tile can be drawn for it', () => {
    const { basis } = drawn<Shape>('heat-map', gaps);
    expect(basis.window).toContain('Size is exposure, less ZZZ, ZZZ Jan 15 50 put');
    // Beside the title it is the position, as every tile is one.
    expect(basis.lacks).toBe('less ZZZ and a put');
    expect(drawn<Shape>('heat-map', some).basis.lacks).toBeUndefined();
    expect(drawn<Shape>('heat-map', having({}, { positions: () => [{ ...dark, side: 'Hedge' }] })).basis.lacks).toBeUndefined();
    expect(drawn<Shape>('heat-map', gaps, { of: 'Sectors' }).basis.lacks).toBeUndefined();
  });
  it('says which position a fall was not worked out for', () => {
    const fallen = having({}, { shocks: () => ({ market: 'Nasdaq-100', rule: 'A rule', steps: [{ move: -10, changes: { other: -50 } }], gone: null }), positions: () => [dark, { ...dark, id: 'other', name: 'Other' }] });
    const split = drawn<Extract<Shape, { kind: 'losses' }>>('split', fallen);
    expect(split.ideas.map((i) => [i.id, i.changes])).toEqual([['other', [-50]]]);
    expect([split.basis.lacks, drawn<Shape>('fall', fallen).basis.lacks]).toEqual(['less ZZZ and a put', 'less ZZZ and a put']);
    expect(SAYS.risk(fallen, FIRST_PICK.A).some((l) => l.name.startsWith('If '))).toBe(false);
  });
});

describe('the account\'s own figures', () => {
  const marks = (some: Partial<Account>) => Object.fromEntries(drawn<Table>('account', having(some)).rows.flatMap((r) => (r.mark ? [[r.id, r.mark]] : [])));
  it('say what they don\'t cover, and only then', () => {
    const whole = { uncounted: [], exposure: 1 };
    expect(marks(whole)).toEqual({});
    expect(marks({ ...whole, realised: 5, realisedTo: '2026-06-12' })).toEqual({ realised: 'to Jun 12' });
    expect(marks({ ...whole, realised: 5, realisedTo: '2026-06-15' })).toEqual({});
    expect(marks({ ...whole, doubts: ['value', 'day'] })).toEqual({ value: 'Not reconciled', day: 'Not reconciled' });
    expect(marks({ ...whole, marginOnly: true })).toEqual({ keep: 'margin account', spare: 'margin account', power: 'margin account' });
  });
  it('are the broker\'s, and not worked out from each other', () => {
    const own = having({ keep: 300, spare: 650, cushion: 65, marginRule: 'A margin rule' });
    expect(cell('account', own, 'spare', 'much')).toBe(650);
    expect(drawn<Shape>('account', own).basis.window).toBe('A margin rule');
    expect(accountFigures(own, false)[1]).toMatchObject({ value: '65%', className: '' });
    expect(accountFigures(own, false)[1].about).toContain('Excess liquidity over net liquidation value, in the margin account');
  });
  it('have a row for interest and dividends on their way, so the rows add up', () => {
    for (const id of ['ideas', 'holdings']) {
      expect(rowOf(id, gaps, 'accrued'), id).toBeUndefined();
      const ids = drawn<Table>(id, having({ accrued: 25 })).rows.map((r) => r.id);
      expect(ids.slice(-3), id).toEqual(['cash', 'accrued', 'total']);
      expect([cell(id, having({ accrued: 25 }), 'accrued', 'value'), rowOf(id, having({ accrued: 25 }), 'accrued').cells.length], id).toEqual([25, drawn<Table>(id, gaps).columns.length]);
    }
  });
});

describe('a figure that doesn\'t add up with the holdings behind it', () => {
  const doubting = (...doubts: Account['doubts']) => having({ day: 5, normal: 10, doubts });
  it('says so on every total row, first, because a long mark is cut at its end', () => {
    for (const id of ['ideas', 'holdings', 'portfolio']) {
      const mark = (source: Source) => rowOf(id, source, 'total').mark;
      const usual = mark(doubting())!;
      expect(usual, id).not.toContain('reconciled');
      expect(mark(doubting('value')), id).toBe(`value not reconciled, ${usual}`);
      expect(mark(doubting('value', 'day')), id).toBe(`value not reconciled, day not reconciled, ${usual}`);
      expect(mark({ ...doubting('day'), positions: () => [], account: () => ({ ...account, uncounted: [], doubts: ['day'] }) }), id).toBe('day not reconciled');
      expect(mark(sample) ?? '', id).not.toContain('reconciled');
    }
  });
  it('says so in the top row, on every board', () => {
    const today = (source: Source, hide = false) => accountFigures(source, hide)[0];
    expect(today(doubting()).more).toBe('0.5× usual');
    for (const hide of [false, true]) expect(today(doubting('day'), hide).more).toBe('not reconciled');
    expect(today(doubting('day')).about).toContain('since the last close. Not reconciled: it doesn\'t match what your holdings add up to.');
    for (const source of [doubting(), doubting('value'), sample]) expect(`${today(source).more} ${today(source).about}`).not.toMatch(/reconciled/i);
  });
});

describe('a price in the holding\'s own currency', () => {
  it('says so in every table of holdings, beside amounts in C$', () => {
    for (const [id, keys] of [['holdings', ['last', 'cost']], ['ideas', ['last', 'cost']], ['portfolio', ['last']]] as const) {
      const { columns } = drawn<Table>(id, gaps);
      for (const key of keys) expect(columns.find((c) => c.key === key)!.about, `${id} ${key}`).toContain('in its own currency');
      expect(columns.some((c) => c.key === 'cost'), id).toBe(keys.length === 2);
    }
  });
});

describe('the account\'s value over time', () => {
  /** A point for every day, holidays too, as the broker's report has. */
  const every = (from: string, to: string) => Array.from({ length: (Date.parse(to) - Date.parse(from)) / 86_400_000 + 1 }, (_, k) => ({ time: Date.parse(from) / 1000 + k * 86_400, value: 100 + k, paid: 100 }));
  const starts = (from: string, to: string, period: string) => { const [paid, worth] = drawn<Lines>('account-value', having({}, { today: to, pricedOn: to, history: () => every(from, to) }), { period }).lines; expect(paid.points).toHaveLength(worth.points.length); return isoDate(worth.points[0].time); };
  it('starts at the last point before the period, with no prices to count days by', () => {
    expect(starts('2025-06-01', '2026-06-15', 'YTD')).toBe('2025-12-31');
    expect(starts('2025-06-01', '2026-06-15', '1M')).toBe('2026-05-14');
    expect(starts('2025-06-01', '2026-06-15', '3M')).toBe('2026-03-14');
    expect(starts('2025-06-01', '2026-06-15', '1Y')).toBe('2025-06-14');
  });
  it('starts at the first point when there is none before the period', () => {
    expect(starts('2025-06-15', '2026-06-15', '1Y')).toBe('2025-06-15');
    expect(starts('2026-06-10', '2026-06-15', 'YTD')).toBe('2026-06-10');
  });
  it('takes the end of a shorter month', () => {
    expect(starts('2025-06-01', '2026-03-31', '1M')).toBe('2026-02-27');
  });
  /** The line's days, and what the menu says it covers, on `today` with prices from `pricedOn`. */
  const shown = (today: string, pricedOn: string, period: string, history: ReturnType<typeof every>) => {
    const shape = drawn<Lines>('account-value', having({}, { today, pricedOn, history: () => history }), { period });
    const days = shape.lines[1].points.map((p) => isoDate(p.time));
    return { from: days[0], to: days.at(-1), many: days.length, window: shape.basis.window };
  };
  it('goes on showing last year until this year has had a session', () => {
    for (const today of ['2027-01-01', '2027-01-03']) {
      expect(shown(today, '2026-12-31', 'YTD', every('2025-12-27', '2026-12-31'))).toEqual({ from: '2025-12-31', to: '2026-12-31', many: 366, window: 'Since the start of 2026, in Canadian dollars at each close' });
      expect(shown(today, '2026-12-31', 'YTD', every('2026-03-02', '2026-12-31')).from).toBe('2026-03-02');
    }
    const first = every('2025-12-27', '2027-01-04').filter((p) => isoDate(p.time) <= '2026-12-31' || isoDate(p.time) === '2027-01-04');
    expect(shown('2027-01-04', '2027-01-04', 'YTD', first)).toEqual({ from: '2026-12-31', to: '2027-01-04', many: 2, window: 'Since the start of the year, in Canadian dollars at each close' });
  });
  it('counts back from the day of the last prices, which on a Sunday is Friday', () => {
    const until = every('2025-06-01', '2026-06-12');
    expect(shown('2026-06-14', '2026-06-12', '1M', until)).toMatchObject({ from: '2026-05-11', to: '2026-06-12', window: 'One month, in Canadian dollars at each close' });
    expect(shown('2026-06-14', '2026-06-12', 'YTD', until)).toMatchObject({ from: '2025-12-31', window: 'Since the start of the year, in Canadian dollars at each close' });
  });
  it('says since when the money paid in is known', () => {
    const paid = (paidFrom: string | null) => drawn<Lines>('account-value', having({}, { paidFrom, history: () => every('2025-12-27', '2026-06-15') }), { period: 'All' });
    expect(paid(null).lines[0].label).toBe('Paid in');
    expect(paid('2025-12-27').lines[0].label).toBe('Paid in from Dec 27');
    expect(paid('2025-12-27').basis.window).not.toContain('opened');
    expect(SAYS.account(having({}, { paidFrom: '2025-12-27', history: () => every('2025-12-27', '2026-06-15') }), FIRST_PICK.A)[1].name).toBe('Paid in from Dec 27');
  });
});

describe('the clock', () => {
  it('gives the day its prices are from, which on a Sunday is Friday', () => {
    const sunday = { ...gaps, today: '2026-06-14', pricedOn: '2026-06-12', clock: '4:00 pm, 15 min delayed' };
    expect(market(sunday)).toEqual({ day: 'Fri Jun 12', time: '16:00 New York, 15 min delayed', state: 'Closed' });
    // Paused in the middle of Friday, and looked at on Sunday.
    expect(market({ ...sunday, clock: '2:05 pm, paused' }).state).toBe('Closed');
    expect(market(gaps).state).toBe('Open until 16:00');
  });
});
