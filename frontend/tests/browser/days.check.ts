import { describe, expect, it } from 'vitest';
import { show } from './chrome';
import { begin, chart, kept, latest, mark, page, point, says, settled } from './moving';

begin();

describe('a new day', () => {
  // A new day moves the week's candle to another date, and every line of a comparison to another start.
  it.each([
    ['Account', 0, 4, ['value']], ['Sectors', 1, 3, ['comparison', 'comparison', 'price', 'ratio']], ['One name', 1, 4, ['week', 'day']], ['Macro markets', 1, 2, ['ratio', 'spread']],
  ] as const)('comes in without a chart being drawn again: %s', async (_, tab, key, charts) => {
    /** The latest day on each chart, and the first one where a chart always shows a set number of days. */
    const read = async () => {
      const all: string[] = [];
      for (const [k, kind] of charts.entries()) {
        await latest(k);
        all.push(await says(k));
        if (kind === 'comparison' || kind === 'value') { await point(k, 1 / (await chart(k).boundingBox())!.width); all.push(await says(k)); }
      }
      return all;
    };
    await page.evaluate(() => window.feed.ago(2));
    await show(page, tab, key);
    await settled();
    const all = await mark();
    const before = await read();
    await page.evaluate(() => window.feed.ago(1));
    await page.evaluate(() => window.feed.ago(0));
    await settled();
    const after = await read();
    expect(await kept()).toBe(all);
    // The year starts on the same day, whatever comes after it.
    after.forEach((text, k) => { if (!text.startsWith('Dec 31, 2025')) expect(text).not.toBe(before[k]); });
    await show(page, tab, 1);
    await show(page, tab, key);
    await settled();
    expect(await kept(), 'every chart was drawn again').toBe(0);
    expect(after).toEqual(await read());
  });
});
