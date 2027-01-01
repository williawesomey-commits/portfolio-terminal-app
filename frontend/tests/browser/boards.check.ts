import { describe, expect, it } from 'vitest';
import { BOARDS, compare, show } from './chrome';
import { begin, correct, drawn, kept, mark, page, tick } from './moving';

begin('exact');

/** A picture once nothing moves any more. A chart glides for a moment when its price axis gets wider. */
async function settled(): Promise<Awaited<ReturnType<typeof page.screenshot>>> {
  let before = await page.screenshot();
  for (let tries = 0; tries < 10; tries++) {
    await page.waitForTimeout(200);
    const now = await page.screenshot();
    if (now.equals(before)) return now;
    before = now;
  }
  throw new Error('The page never came to rest');
}
/** Whether the board on screen looks as it does when it is drawn from nothing. */
async function asDrawnAfresh(tab: number, key: number): Promise<string> {
  const now = await settled();
  await show(page, tab, key === 1 ? 2 : 1);
  await drawn();
  await show(page, tab, key);
  await drawn();
  expect(await kept(), 'every chart was drawn again').toBe(0);
  return compare(page, now, await settled());
}

describe('the charts on every board', () => {
  it.each(BOARDS)('take new prices in place, and look as if they had been drawn with them: %s', async (_, tab, key) => {
    await show(page, tab, key);
    await drawn();
    const all = await mark();
    expect(all).toBeGreaterThan(0);
    await page.evaluate(() => window.feed.same());
    await drawn();
    expect(await kept(), 'nothing changed').toBe(all);
    // Half an hour, so new candles come too, and then one that was wrong.
    for (let k = 0; k < 6; k++) await tick(301);
    await correct(40);
    expect(await kept(), 'prices moved').toBe(all);
    expect(await asDrawnAfresh(tab, key)).toBe('the same');
  });
  // These two always show a set stretch of time, so a new day changes every line on them.
  it.each(BOARDS.filter(([name]) => name === 'Account' || name === 'Sectors'))('take a new day in place: %s', async (_, tab, key) => {
    await page.evaluate(() => window.feed.ago(1));
    await show(page, tab, key);
    await drawn();
    const all = await mark();
    await page.evaluate(() => window.feed.ago(0));
    await drawn();
    expect(await kept()).toBe(all);
    expect(await asDrawnAfresh(tab, key)).toBe('the same');
  });
});
