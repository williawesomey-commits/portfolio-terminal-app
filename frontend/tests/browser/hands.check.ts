import { describe, expect, it } from 'vitest';
import { show } from './chrome';
import { begin, chart, dates, drawn, latest, page, point, says, slideBack, tick } from './moving';

begin();

/** A two-finger swipe, in the small movements a trackpad makes. */
const swipe = async (dx: number, dy: number, times = 10) => { for (let k = 0; k < times; k++) await page.mouse.wheel(dx, dy); await drawn(); };
const day = async (across: number) => { await point(0, across); return (await says(0)).split('   ')[0]; };
/** A date in the title, as a time to compare. */
const time = (text: string) => Date.parse(`${text.replace(/^(\w+ \d+) /, '$1 2026 ')} UTC`);
const lines = () => page.evaluate(() => JSON.parse(localStorage.getItem('terminal-lines-1') ?? '[]') as { tool: string; points: { price: number }[] }[]);

describe('two fingers on a chart', () => {
  it('zoom out when they push up and in when they pull down, and the latest candle stays by the edge', async () => {
    const x = await latest(0);
    const before = await day(0.2);
    await swipe(0, 20);
    const out = await day(0.2);
    expect(time(out), 'more days are in view').toBeLessThan(time(before));
    expect(Math.abs((await latest(0)) - x)).toBeLessThan(6);
    await point(0, 0.2);
    await swipe(0, -20, 20);
    expect(time(await day(0.2)), 'fewer days are in view').toBeGreaterThan(time(before));
  });
  it('zoom by one hundredth for every ten, as TradingView does', async () => {
    await slideBack(0);
    // Twenty-three steps of 3% halve the width of a candle, so twice as many fit.
    const span = async () => { const [a, b] = await dates(0); return [a, b].map(time); };
    const [a] = await span();
    await swipe(0, 30, 23);
    const [b] = await span();
    expect(b).toBeLessThan(a);
  });
  it('zoom around the pointer while ⌘ is held, and by the edge again after', async () => {
    // The charts glide to where they rest when a board opens.
    await page.waitForTimeout(500);
    const [here, left] = [await day(0.4), await day(0.1)];
    await point(0, 0.4);
    await page.keyboard.down('Meta');
    await swipe(0, 20);
    await page.keyboard.up('Meta');
    // Within two candles of five minutes.
    expect(Math.abs(time(await day(0.4)) - time(here)), 'the date under the pointer stays').toBeLessThanOrEqual(600_000);
    expect(time(await day(0.1))).toBeLessThan(time(left));
    const x = await latest(0);
    await point(0, 0.4);
    await swipe(0, 20);
    expect(Math.abs((await latest(0)) - x)).toBeLessThan(20);
    expect(time(await day(0.4)), 'without it, the date moves').toBeLessThan(time(here) - 600_000);
  });
  it('leave the board where it is', async () => {
    await page.setViewportSize({ width: 1363, height: 420 });
    await drawn();
    await point(0, 0.5, 0.2);
    const top = () => page.evaluate(() => document.querySelector('.chart')!.getBoundingClientRect().top);
    const was = await top();
    await swipe(0, 40);
    expect(await top()).toBeCloseTo(was, 0);
  });
  it('zoom a long way out on every interval, with no wall soon after the start', async () => {
    await show(page, 1, 4);
    await drawn();
    // The week, the day, the hour and five minutes. The first day moves in from the left as they zoom.
    for (const k of [0, 1, 2, 3]) {
      /** How far in from the left the first day stands. */
      const first = async () => { for (let across = 0.02; across < 0.95; across += 0.03) { await point(k, across); if (/^[A-Z][a-z]{2} \d/.test(await says(k))) return across; } return 1; };
      await point(k, 0.5);
      // One movement for each picture, or the browser runs them together.
      // This made-up fine screen gives half of each.
      for (let n = 0; n < 30; n++) await swipe(0, 180, 1);
      const at = await first();
      expect(at, 'the chart shows more than all there is').toBeGreaterThan(0.2);
    }
  });
  it('keep their zoom when a new candle comes', async () => {
    await point(0, 0.5);
    await swipe(0, 20);
    const x = await latest(0);
    await tick(300);
    expect(Math.abs((await latest(0)) - x)).toBeLessThan(2);
  });
});

describe('the lines on a linked chart', () => {
  it('stand where the pointer is on the other one, however it got there', async () => {
    await show(page, 1, 4);
    await drawn();
    // The charts glide to where they rest when a board opens.
    await page.waitForTimeout(500);
    // Zoomed out, the daily chart holds days that the ratio at the bottom doesn't show.
    await point(1, 0.5);
    for (let n = 0; n < 30; n++) await swipe(0, 180, 1);
    /** Where the upright line stands on the ratio: the column with the most of its grey. */
    const upright = async () => {
      const picture = (await chart(4).screenshot()).toString('base64') as string;
      return page.evaluate(async (p) => {
        const image = new Image();
        image.src = `data:image/png;base64,${p}`;
        await image.decode();
        const g = Object.assign(document.createElement('canvas'), { width: image.width, height: image.height }).getContext('2d')!;
        g.drawImage(image, 0, 0);
        const { data, width } = g.getImageData(0, 0, image.width, image.height);
        const greys = new Array<number>(width).fill(0);
        for (let k = 0; k < data.length; k += 4) {
          // Softened, because the chart starts between two dots of the screen.
          const [low, high] = [Math.min(data[k], data[k + 1], data[k + 2]), Math.max(data[k], data[k + 1], data[k + 2])];
          if (high - low < 6 && high < 215) greys[(k / 4) % width]++;
        }
        // The numbers on the axis are grey at their edges too.
        greys.length = Math.floor(width * 0.84);
        const most = Math.max(...greys);
        return most > 40 ? greys.indexOf(most) : null;
      }, picture);
    };
    expect(await upright(), 'that day is out of its sight').toBeNull();
    const seen: (number | null)[] = [];
    for (const across of [0.84, 0.86, 0.88, 0.9]) { await point(1, across); seen.push(await upright()); }
    expect(seen).not.toContain(null);
    // Each step is about 28 days, and so are the steps between the lines.
    const steps = seen.slice(1).map((x, k) => x! - seen[k]!);
    expect(Math.min(...steps), `the line stood at ${seen.join(', ')}`).toBeGreaterThan(20);
    expect(Math.max(...steps) - Math.min(...steps)).toBeLessThan(16);
  });
});

describe('the plus beside the price', () => {
  it('draws a level line at that price, which moves up and down and can be deleted', async () => {
    const b = (await chart(0).boundingBox())!;
    const pane = await page.evaluate(() => document.querySelector('.chart td:nth-child(2)')!.getBoundingClientRect().right);
    const y = b.y + b.height * 0.4;
    await page.mouse.move(pane - 5, y);
    await drawn();
    await page.mouse.click(pane - 5, y);
    const [line, ...more] = await lines();
    expect(more).toEqual([]);
    expect(line.tool).toBe('horizontal-line');
    await page.mouse.move(b.x + 100, y);
    await page.mouse.down();
    await page.mouse.move(b.x + 160, y + 40, { steps: 5 });
    await page.mouse.up();
    const [moved] = await lines();
    expect(moved.points[0].price).toBeLessThan(line.points[0].price);
    expect(moved.points[0].price).toBe(moved.points[1].price);
    await page.keyboard.press('Delete');
    expect(await lines()).toEqual([]);
  });
});
