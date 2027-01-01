import { describe, expect, it } from 'vitest';
import { show } from './chrome';
import { begin, chart, correct, dates, drawn, kept, latest, mark, page, point, price, says, slideBack, tick } from './moving';

begin();
const [open5, high, low, close] = [1, 2, 3, 4];
const parts = (text: string) => text.split('   ').map((t) => t.replace(/^[OHLC] /, ''));

describe('the latest candle', () => {
  it('moves with the price, and so does the title', async () => {
    const x = await latest(0);
    const before = parts(await says(0));
    await tick(20);
    const now = parts(await says(0));
    expect(now[close]).toBe(await price('AMD'));
    expect(now[close]).not.toBe(before[close]);
    expect([now[0], now[open5]]).toEqual([before[0], before[open5]]);
    expect(Number(now[high])).toBe(Math.max(Number(before[high]), Number(now[close])));
    expect(Number(now[low])).toBe(Math.min(Number(before[low]), Number(now[close])));
    await page.mouse.move(x, 5);
    await expect.poll(() => says(0)).toContain(await price('AMD'));
  });
  it('gives way to a new one on time, and the chart moves along', async () => {
    const x = await latest(0);
    expect(await says(0)).toMatch(/^Dec 24 11:20 /);
    await tick(299);
    expect(await says(0)).toMatch(/^Dec 24 11:20 /);
    await tick(1);
    expect(await says(0), 'the pointer has not moved, and the chart has').toMatch(/^Dec 24 11:25 /);
    expect(Math.abs((await latest(0)) - x), 'the latest candle stands where the last one stood').toBeLessThan(2);
    for (let k = 0; k < 12; k++) await tick(300);
    expect(Math.abs((await latest(0)) - x)).toBeLessThan(2);
    expect(await says(0)).toMatch(/^Dec 24 12:25 /);
  });
  it('is a new one every minute on a one-minute chart', async () => {
    await page.locator('.frame', { has: page.locator('.chart') }).first().getByRole('button', { name: '1m', exact: true }).click();
    await drawn();
    const x = await latest(0);
    expect(await says(0)).toMatch(/^Dec 24 11:20 /);
    await tick(59);
    expect(await says(0)).toMatch(/^Dec 24 11:20 /);
    for (let k = 1; k <= 9; k++) {
      await tick(k === 1 ? 1 : 60);
      expect(await says(0)).toMatch(new RegExp(`^Dec 24 11:2${k} `));
      expect(parts(await says(0))[close]).toBe(await price('AMD'));
    }
    expect(Math.abs((await latest(0)) - x)).toBeLessThan(2);
  });
  it('moves on every interval, and on a ratio', async () => {
    await show(page, 1, 4);
    await drawn();
    // The week, the day, the hour and five minutes, then the ratio.
    const was: string[] = [];
    for (const k of [0, 1, 2, 3, 4]) { await latest(k); was.push(await says(k)); }
    await tick(20);
    for (const k of [0, 1, 2, 3, 4]) {
      await latest(k);
      const now = await says(k);
      expect(now.split('   ')[0]).toBe(was[k].split('   ')[0]);
      expect(now).not.toBe(was[k]);
      if (k < 4) expect(parts(now)[close]).toBe(await price('AMD'));
    }
  });
  it('is read out on the charts linked to the one under the pointer', async () => {
    await latest(0);
    const before = await says(1);
    await tick(1);
    expect((await says(1)).split('   ')[0]).toBe(before.split('   ')[0]);
    expect(await says(1)).not.toBe(before);
  });
  it('moves the end of a line in a comparison', async () => {
    await show(page, 1, 3);
    await drawn();
    await latest(0);
    const before = await says(0);
    await tick(20);
    expect((await says(0)).split('   ')[0]).toBe(before.split('   ')[0]);
    expect(await says(0)).not.toBe(before);
  });
});

describe('a chart you moved', () => {
  it('stays on its dates, whatever comes in', async () => {
    await slideBack(0);
    await page.keyboard.down('Control');
    await page.mouse.wheel(0, -120);
    await page.keyboard.up('Control');
    const before = await dates(0);
    expect(before[0], 'the latest candle is out of sight').toMatch(/^Dec 17 /);
    await tick(1);
    expect(await dates(0), 'a price moved').toEqual(before);
    await tick(300);
    expect(await dates(0), 'a new candle').toEqual(before);
    await point(0, 0.2);
    const read = await says(0);
    await correct(20);
    expect(await dates(0), 'an older candle was corrected, out of sight').toEqual(before);
    await point(0, 0.2);
    expect(await says(0)).toBe(read);
  });
  it('stays there when the source lets go of its oldest candles', async () => {
    const all = await mark();
    await slideBack(0);
    const before = await dates(0);
    for (const n of [1, 2, 40]) { await page.evaluate((k) => window.feed.shed(k), n); await drawn(); }
    expect(await dates(0)).toEqual(before);
    await page.evaluate(() => { window.feed.tick(300); window.feed.shed(41); });
    await drawn();
    expect(await dates(0), 'and a new candle came').toEqual(before);
    expect(await kept()).toBe(all);
  });
  it('shows an older candle that was corrected', async () => {
    const [x, box] = [await latest(0), (await chart(0).boundingBox())!];
    await page.mouse.move(x - 25, box.y + box.height / 2);
    const [when, ...before] = parts(await says(0));
    const [h, m] = when.split(' ')[2].split(':').map(Number);
    const ago = (11 * 60 + 20 - h * 60 - m) / 5;
    expect(when).toMatch(/^Dec 24/);
    await correct(ago);
    const [same, ...now] = parts(await says(0));
    expect(same).toBe(when);
    now.forEach((n, k) => expect(Number(n) / Number(before[k])).toBeCloseTo(1.02, 3));
  });
});

describe('a trend line', () => {
  it('can be finished when a price comes in between its two clicks', async () => {
    await page.locator('.frame', { has: page.locator('.chart') }).first().getByLabel('Draw a trend line').click();
    await point(0, 0.3, 0.3);
    await page.mouse.click(...(await spot(0.3, 0.3)));
    await tick(1);
    await tick(300);
    await point(0, 0.6, 0.6);
    await page.mouse.click(...(await spot(0.6, 0.6)));
    expect(await page.evaluate(() => JSON.parse(localStorage.getItem('terminal-lines-1') ?? '[]').length)).toBe(1);
    expect(await says(0)).not.toContain('Click where');
  });
  const spot = async (across: number, down: number): Promise<[number, number]> => { const b = (await chart(0).boundingBox())!; return [b.x + b.width * across, b.y + b.height * down]; };
});
