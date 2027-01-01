import type { Browser } from 'playwright-core';
import { afterAll, beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { BOARDS, chrome, open, show } from './chrome';
import { chart, dates, drawn, kept, latest, mark, page, point, says, settled, slideBack, use } from './moving';
import { serve, type Served } from './server.mjs';

// The app as it runs on your real account, with invented numbers from a small stand-in for the server.

/** Whether a widget shows the market's prices, and so has to say when those stop. The account's own figures come from TWS by another way. */
const SHOWS_PRICES: Record<string, boolean> = {
  chart: true, against: true, gauge: true, compare: true, watchlist: true, sectors: true, returns: true, portfolio: true, 'today-by-position': true,
  account: false, 'account-value': false, ideas: false, options: false, exposure: false, dates: false, thesis: false,
  // Nothing real for these yet. Limits has no prices without a limit to hold them against.
  limits: false, headlines: false, 'held-why': false, fall: false, split: false, numbers: false, picked: false, economy: false,
};
const EMPTY = ['held-why', 'fall', 'split', 'picked', 'economy'];
const CHARTS = ['chart', 'against', 'gauge', 'compare', 'account-value'];
const LATE = /delayed|15 min/;
/** A Mac that is busy with the other checks can take a while. */
const WITHIN = { timeout: 10_000 };

let browser: Browser;
let server: Served;
let errors: string[];
/** Whatever the page asked of anyone but its own server. None of it gets out. */
let outside: string[];

beforeAll(async () => { browser = await chrome(); });
afterAll(() => browser?.close());
beforeEach(async () => {
  server = await serve();
  const opened = await open(browser);
  use(opened.page);
  errors = opened.errors;
  outside = [];
  const isOwn = (url: URL) => url.href.startsWith(server.url);
  await page.route((url) => !isOwn(url), (route) => { outside.push(route.request().url()); return route.abort(); });
  page.on('websocket', (socket) => outside.push(socket.url()));
  await page.goto(server.url);
  await here();
  return async () => {
    await page.context().close();
    await server.stop();
    expect(outside, 'it asks nobody but its own server').toEqual([]);
    expect(server.state.strays, 'and only for what that has').toEqual([]);
    expect(errors, 'nothing went wrong on the page').toEqual([]);
  };
});

const frames = () => page.locator('.frame').evaluateAll((all) => all.map((f) => ({
  widget: (f as HTMLElement).dataset.widget!, title: f.getAttribute('aria-label')!, mark: f.querySelector('.mark')?.textContent ?? '',
  head: (f.querySelector('header') as HTMLElement).innerText, body: (f.querySelector('.body') as HTMLElement).innerText,
  rows: f.querySelectorAll('tbody tr').length, canvases: f.querySelectorAll('.chart canvas').length,
})));
/** Every chart on the board has its candles, and no list is waiting for a price. */
async function here(): Promise<void> {
  await expect.poll(async () => { const all = await frames(); return all.length > 0 && all.every((f) => !/getting/i.test(f.head + f.body) && (!CHARTS.includes(f.widget) || f.canvases > 0)); }, WITHIN).toBe(true);
}
const go = async (name: string) => { const [, tab, key] = BOARDS.find(([n]) => n === name)!; await show(page, tab, key); await here(); };
/** The place of a chart among the charts, by its title and by its candles. */
async function place(title: string, frame: string): Promise<number> {
  const all = await page.locator('.frame', { has: page.locator('.chart') }).evaluateAll((list) => list.map((f) => `${f.getAttribute('aria-label')} ${f.querySelector('.choices [aria-pressed="true"]')?.textContent}`));
  expect(all).toContain(`${title} ${frame}`);
  return all.indexOf(`${title} ${frame}`);
}
/** What a widget's menu says about its numbers. */
async function about(widget: string): Promise<string> {
  const frame = page.locator(`.frame[data-widget="${widget}"]`).first();
  await frame.locator('header').click({ button: 'right', position: { x: 4, y: 4 } });
  const text = await page.locator('.about').last().innerText();
  await page.keyboard.press('Escape');
  return text;
}
const bar = async () => ({ clock: await page.locator('.top .clock').innerText(), figures: await page.locator('.top .figures').innerText(), prices: await page.locator('.top .prices').allInnerTexts() });
const close = (text: string) => Number(/C ([\d.,]+)$/.exec(text)![1].replaceAll(',', ''));
const time = (text: string) => text.split('   ')[0];

describe('on real numbers', () => {
  it('all eight boards draw, and say once that prices are late', async () => {
    for (const [name] of BOARDS) {
      await go(name);
      const all = await frames();
      for (const f of all) {
        const what = `${name}, ${f.title}`;
        expect(`${f.head} ${f.body}`, what).not.toMatch(/Couldn't draw|NaN|undefined|Infinity/);
        if (EMPTY.includes(f.widget)) expect(`${f.head} ${f.body}`, what).toContain('No data');
        else expect(f.body, what).not.toContain('No data');
        if (!CHARTS.includes(f.widget) && !EMPTY.includes(f.widget)) expect(f.rows > 0 || /No limits set|No headlines/.test(f.body), what).toBe(true);
        if (!SHOWS_PRICES[f.widget]) expect(`${f.head} ${f.body}`, what).not.toMatch(LATE);
      }
      // A chart with nothing on it reads nothing out.
      for (let k = 0; k < all.filter((f) => CHARTS.includes(f.widget)).length; k++) {
        await point(k, 0.6);
        await expect.poll(() => says(k), { ...WITHIN, message: `${name}, chart ${k + 1}` }).toMatch(/^[A-Z][a-z]{2} \d/);
      }
      const { clock, figures, prices } = await bar();
      expect(prices, name).toEqual(['Prices 15 min delayed']);
      expect(clock + figures, name).not.toMatch(LATE);
    }
  });
  it('the menu of a chart says its prices are late, and the account\'s doesn\'t', async () => {
    await go('Risk');
    expect(await about('chart')).toMatch(LATE);
    expect(await about('account')).toContain('IBKR, 2:05 pm');
    expect(await about('account')).not.toMatch(LATE);
    server.state.prices.running = false;
    server.tell();
    await expect.poll(async () => (await bar()).prices, { ...WITHIN, message: 'the last late prices are in' }).toEqual([]);
  });
  it('dividends are counted in until they are switched off, and the page remembers', async () => {
    const turn = async () => { await page.locator('.main-menu').click(); await page.locator('.menu:popover-open button', { hasText: 'Dividends in returns and ratios' }).click(); await page.keyboard.press('Escape'); };
    const [withThem, without] = [/, dividends included/, /, dividends left out/];
    const board = (await (async () => { for (const [name] of BOARDS) { await go(name); if ((await frames()).some((f) => f.widget === 'returns')) return name; } })())!;
    const body = async () => (await frames()).find((f) => f.widget === 'returns')!;
    expect(await about('returns')).toMatch(withThem);
    const before = (await body()).body;
    await turn();
    await expect.poll(async () => (await body()).body, WITHIN).not.toBe(before);
    expect(await about('returns')).toMatch(without);
    await page.reload();
    await here();
    await go(board);
    expect(await about('returns')).toMatch(without);
    await turn();
    await expect.poll(async () => (await body()).body, WITHIN).toBe(before);
    // XLU is in that list, and its dividends are in doubt.
    server.state.unsure.add('XLU');
    await page.reload();
    await here();
    await go(board);
    await expect.poll(async () => (await body()).head, WITHIN).toContain('dividends may be missing for XLU');
  });
  it('one account at a time, chosen beside the account\'s figures', async () => {
    await go('Account');
    const menu = page.locator('.top .account');
    const choose = async (name: string) => { await menu.click(); await page.locator('.menu:popover-open button', { hasText: name }).click(); await expect.poll(() => menu.innerText()).toBe(name); await here(); };
    const body = async (widget: string) => (await frames()).find((f) => f.widget === widget)!.body;
    expect(await menu.innerText()).toBe('All accounts');
    for (const name of ['QLD', 'XIU']) expect(await body('ideas')).toContain(name);
    expect(await body('account')).toContain('20,827');
    await choose('TFSA');
    expect(await body('ideas')).toContain('XIU');
    expect(await body('ideas')).not.toContain('QLD');
    expect(await body('account')).toContain('9,707');
    expect((await bar()).figures).toMatch(/Today\s*\+C\$20\s*Cushion\s*–/);
    for (const [name] of BOARDS) { await go(name); for (const f of await frames()) expect(`${f.head} ${f.body}`, `${name}, ${f.title}`).not.toMatch(/Couldn't draw|NaN|undefined|Infinity/); }
    // New prices, and the page opened again, stay on it.
    server.move(1.01);
    await page.reload();
    await here();
    expect(await menu.innerText()).toBe('TFSA');
    await go('Account');
    await choose('Margin');
    expect(await body('account')).toContain('11,120');
    expect((await bar()).figures).toContain('20%');
    await choose('All accounts');
    expect(await body('account')).toContain('20,827');
  });
  it('a page opened before the accounts have come picks a holding of the one it shows once they do', async () => {
    await page.locator('.top .account').click();
    await page.locator('.menu:popover-open button', { hasText: 'TFSA' }).click();
    server.state.noAccounts = true;
    await page.reload();
    await here();
    const symbol = page.locator('.top .find .picked');
    expect(await symbol.innerText()).toContain('QLD');
    server.state.noAccounts = false;
    server.tell();
    await expect.poll(() => symbol.innerText(), WITHIN).toContain('XIU');
    expect(await page.locator('.top .account').innerText()).toBe('TFSA');
  });
  it('a price that moves changes the candle in place', async () => {
    await settled();
    const spy = await place('SPY', '5m');
    const all = await mark();
    await latest(spy);
    const before = await says(spy);
    server.move(1.01);
    await expect.poll(async () => close(await says(spy)), WITHIN).toBeCloseTo(close(before) * 1.01, 1);
    expect(time(await says(spy))).toBe(time(before));
    server.next('5m');
    await expect.poll(async () => { await latest(spy); return time(await says(spy)); }, WITHIN).toBe('Dec 28 14:05');
    expect(await kept(), 'no chart was drawn again').toBe(all);
  });
  it('a chart that was slid back stays where it is', async () => {
    await settled();
    const [spy, qqq] = [await place('SPY', '5m'), await place('QQQ', '5m')];
    await slideBack(spy);
    const before = await dates(spy);
    expect(before[1], 'the latest candle is out of sight').not.toMatch(/^Dec 28 1[34]/);
    server.move(1.01);
    server.next('5m');
    // The chart beside it shows that they have come.
    await expect.poll(async () => { await latest(qqq); return time(await says(qqq)); }, WITHIN).toBe('Dec 28 14:05');
    expect(await dates(spy)).toEqual(before);
    const box = (await chart(spy).boundingBox())!;
    await page.mouse.dblclick(box.x + box.width / 2, box.y + box.height / 2);
    await settled();
    await latest(spy);
    expect(time(await says(spy)), 'and it had them too').toBe('Dec 28 14:05');
  });
  it('a chart still loading says it is getting its candles', async () => {
    server.state.missing.add('QLD 1h');
    await show(page, 1, 4);
    const waiting = async () => (await frames()).filter((f) => /getting/i.test(f.body)).map((f) => f.body.trim());
    await expect.poll(async () => (await frames()).filter((f) => f.canvases > 0).length, { ...WITHIN, message: 'the others are there' }).toBe(4);
    expect(await waiting()).toEqual(['Getting 1h candles for QLD']);
    await expect.poll(() => server.state.asked, WITHIN).toContain('QLD 1h');
    server.bring();
    await here();
    expect(await waiting()).toEqual([]);
    await settled();
    await latest(await place('QLD', '1h'));
  });
  it('every widget with market prices says when those have stopped', async () => {
    Object.assign(server.state.prices, { problem: 'The connection to TWS was lost.' });
    server.tell();
    await expect.poll(async () => (await bar()).prices, WITHIN).toEqual(['Prices stopped 1:50 pm']);
    expect((await bar()).clock, 'the account goes on').not.toContain('paused');
    for (const [name] of BOARDS) {
      await go(name);
      expect((await bar()).prices, name).toEqual(['Prices stopped 1:50 pm']);
      for (const f of await frames()) {
        // A yield comes once a day from the Treasury, whatever TWS does.
        const isPriced = SHOWS_PRICES[f.widget] && !f.title.includes('US10Y');
        expect(SHOWS_PRICES, 'a new widget has to be in this list').toHaveProperty(f.widget);
        if (isPriced) expect(f.mark, `${name}, ${f.title}`).toBe('stopped 1:50 pm');
        else expect(f.head, `${name}, ${f.title}`).not.toContain('stopped');
      }
    }
  });
  it('a picture that stands still because TWS is gone says that its prices have stopped', async () => {
    const paused = async (today: string, clock: string, prices: string) => {
      Object.assign(server.state, { paused: 'The connection to TWS was lost.', today });
      server.tell();
      await expect.poll(bar, WITHIN).toMatchObject({ clock: expect.stringContaining(clock), prices: [prices] });
    };
    await paused('2026-12-28', '14:05 New York, paused', 'Prices stopped 1:50 pm');
    // The next morning, before TWS is open.
    await paused('2026-12-29', '14:05 New York, paused', 'Prices stopped Dec 28 1:50 pm');
    expect(await about('chart')).not.toContain('15 min delayed');
    Object.assign(server.state, { paused: null, today: '2026-12-28' });
    server.tell();
    await expect.poll(async () => (await bar()).prices, WITHIN).toEqual(['Prices 15 min delayed']);
  });
  it('keeps its numbers and says paused when the server stops', async () => {
    // The page gives the server twenty seconds to say something. Its clock is put forward, so nobody waits for them here.
    await page.clock.install();
    await page.reload();
    await here();
    const [before, { figures, clock }] = [await frames(), await bar()];
    expect(clock).not.toContain('paused');
    expect(errors).toEqual([]);
    await server.stop();
    await page.clock.fastForward(20_000);
    await expect.poll(async () => (await bar()).clock, WITHIN).toContain('14:05 New York, paused');
    expect(await page.locator('.top .clock').getAttribute('title')).toBe('The app\'s server isn\'t answering.');
    expect(await page.locator('.top .hours').count(), 'nobody knows whether the market is open').toBe(0);
    expect(await bar()).toMatchObject({ figures, prices: ['Prices stopped 1:50 pm'] });
    await drawn();
    const after = await frames();
    expect(after.map((f) => [f.widget, f.rows, f.canvases])).toEqual(before.map((f) => [f.widget, f.rows, f.canvases]));
    // The browser itself says that nobody answers. Anything else is a fault.
    // Closed first, or its next try could fail after the list is emptied.
    await page.context().close();
    expect(errors.filter((e) => !/net::ERR_/.test(e))).toEqual([]);
    errors.length = 0;
  });
});
