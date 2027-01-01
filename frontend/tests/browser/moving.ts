import type { Browser, Page } from 'playwright-core';
import { createServer, type ViteDevServer } from 'vite';
import { afterAll, beforeAll, beforeEach, expect } from 'vitest';
import type { Page as Feed } from '../../src/trial/moving';
import { chrome, open } from './chrome';

// The app on made-up prices that move only when told to, and a hand to use it with. For the two checks of live prices.

/** The little of Node that is used here. */
declare const process: { env: Record<string, string> };
declare global { interface Window { feed: Feed } interface HTMLCanvasElement { mine?: true } }

let server: ViteDevServer;
let browser: Browser;
let url: string;
/** Opened afresh for each test. */
export let page: Page;
let errors: string[];
/** Opens the page for every test in a file: `exact` for comparing pictures, or `finished` for the app as it is packed, without the slower React that helps while building it. */
export function begin(how: 'exact' | 'finished' | 'ordinary' = 'ordinary'): void {
  beforeAll(async () => {
    const mode = how === 'finished' ? 'production' : 'development';
    process.env.NODE_ENV = mode;
    // A place of its own, away from the other checks and from a page you may have open.
    const cacheDir = `node_modules/.vite-check/${expect.getState().testPath!.split('/').at(-1)}`;
    [server, browser] = await Promise.all([createServer({ configFile: false, mode, cacheDir, root: new URL('../..', import.meta.url).pathname, logLevel: 'error', server: { host: '127.0.0.1', port: 0, hmr: false } }), chrome(how === 'exact')]);
    await server.listen();
    url = `${server.resolvedUrls!.local[0]}moving.html?still`;
  });
  afterAll(() => Promise.all([browser?.close(), server?.close()]));
  beforeEach(async () => {
    await page?.context().close();
    ({ page, errors } = await open(browser));
    await page.goto(url);
    await page.locator('.chart canvas').first().waitFor();
    return () => expect(errors, 'nothing went wrong on the page').toEqual([]);
  });
}

/** For a check that opens a page of its own, and uses it with the same hand. */
export const use = (its: Page): void => { page = its; };

/** The app takes a change in one picture, the charts draw it in the next, and the title bar reads it out. */
export const drawn = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(r)))));
/**
 * Every chart has come to rest. A chart just opened is drawn, stands still for a moment, and then glides the last pixels to a
 * clear start. That moment is 140 ms and a few pictures, so a chart is at rest once it has looked the same for longer than both.
 */
export const settled = () => page.evaluate(async () => {
  const look = () => [...document.querySelectorAll<HTMLCanvasElement>('.chart canvas')].map((c) => c.toDataURL()).join();
  let [was, since, pictures] = [look(), performance.now(), 0];
  while (pictures < 12 || performance.now() - since < 400) {
    await new Promise((r) => requestAnimationFrame(r));
    const now = look();
    if (now === was) pictures++; else [was, since, pictures] = [now, performance.now(), 0];
  }
});
export const tick = async (seconds: number) => { const ms = await page.evaluate((s) => window.feed.tick(s), seconds); await drawn(); return ms; };
export const correct = async (ago: number) => { await page.evaluate((n) => window.feed.correct('AMD', '5m', n, 1.02), ago); await drawn(); };
export const price = (symbol: string) => page.evaluate((s) => window.feed.last(s).toFixed(2), symbol);

export const chart = (k: number) => page.locator('.chart').nth(k);
/** What a chart's title bar says. */
export const says = async (k: number) => (await page.locator('.frame', { has: page.locator('.chart') }).nth(k).locator('.read').textContent())!;
export const point = async (k: number, across: number, down = 0.5) => { const b = (await chart(k).boundingBox())!; await page.mouse.move(b.x + b.width * across, b.y + b.height * down); await drawn(); };
/** Puts the pointer on the latest bar, coming from the right, and gives its place. */
export async function latest(k: number): Promise<number> {
  const b = (await chart(k).boundingBox())!;
  const on = async (x: number) => { await page.mouse.move(x, b.y + b.height / 2); return /^[A-Z][a-z]{2} \d/.test(await says(k)); };
  for (let tries = 0; tries < 20; tries++) {
    let x = b.x + b.width - 30;
    while (!(await on(x))) if ((x -= 6) < b.x) throw new Error('No bar under the pointer');
    // Back to the right edge of that bar.
    while (await on(x + 1)) x++;
    // Unless the chart has moved from under the pointer since.
    if (await on(x)) return x;
  }
  throw new Error('The chart never came to rest');
}
export async function slideBack(k: number): Promise<void> {
  const b = (await chart(k).boundingBox())!;
  const y = b.y + b.height / 2;
  await page.mouse.move(b.x + b.width * 0.2, y);
  await page.mouse.down();
  await page.mouse.move(b.x + b.width * 0.8, y, { steps: 12 });
  // Held still for a moment, or the chart glides on after it is let go.
  await page.waitForTimeout(120);
  await page.mouse.up();
  await drawn();
}
/** The dates at two places, which only stay if the chart has neither moved nor been stretched. */
export async function dates(k: number): Promise<string[]> {
  const got: string[] = [];
  for (const across of [0.2, 0.7]) { await point(k, across); got.push((await says(k)).split('   ')[0]); }
  return got;
}
export const mark = () => page.evaluate(() => { const all = [...document.querySelectorAll<HTMLCanvasElement>('.chart canvas')]; all.forEach((c) => { c.mine = true; }); return all.length; });
export const kept = () => page.evaluate(() => [...document.querySelectorAll<HTMLCanvasElement>('.chart canvas')].filter((c) => c.mine).length);
