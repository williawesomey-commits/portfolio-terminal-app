import { describe, expect, it } from 'vitest';
import { show } from './chrome';
import { begin, chart, drawn, page } from './moving';

begin('finished');

/** Three seconds of the page: how long each update took, and how long each picture waited for the next. */
const pictures = (moving: boolean) => page.evaluate(async (ticking) => {
  const [took, waits]: number[][] = [[], []];
  const start = performance.now();
  let [due, before] = [start, 0];
  await new Promise<void>((done) => {
    const next = (t: number) => {
      if (before) waits.push(t - before);
      before = t;
      if (ticking && t >= due) { took.push(window.feed.tick(0.25)); due += 250; }
      if (t - start < 3000) requestAnimationFrame(next); else done();
    };
    requestAnimationFrame(next);
  });
  const slowest = (list: number[], share: number) => list.sort((x, y) => x - y)[Math.floor(list.length * share)] ?? 0;
  return { updates: took.length, took: slowest(took, 0.5), waited: slowest(waits, 0.95) };
}, moving);

describe('prices in real time', () => {
  it('keep up at four a second, with a chart being slid about', async () => {
    await show(page, 1, 4);
    await drawn();
    const still = await pictures(false);
    const b = (await chart(3).boundingBox())!;
    await page.mouse.move(b.x + b.width * 0.3, b.y + b.height / 2);
    await page.mouse.down();
    const run = pictures(true);
    for (let k = 0; k < 40; k++) { await page.mouse.move(b.x + b.width * (0.3 + 0.4 * Math.abs(((k / 10) % 2) - 1)), b.y + b.height / 2); await page.waitForTimeout(60); }
    await page.mouse.up();
    const { updates, took, waited } = await run;
    console.log(`${updates} updates, half within ${took.toFixed(1)} ms. 95% of pictures within ${waited.toFixed(1)} ms, and ${still.waited.toFixed(1)} ms on a still page`);
    expect(updates).toBeGreaterThanOrEqual(11);
    expect(took, 'one update fits between two pictures').toBeLessThan(16);
    // At most one picture late, the limit the chart trial was held to. A Mac saving power draws half as often, so the still page sets the pace.
    expect(waited).toBeLessThan(still.waited + 17);
  });
});
