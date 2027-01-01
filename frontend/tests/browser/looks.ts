import type { Browser, Page } from 'playwright-core';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { KEPT, pack } from '../../pack.mjs';
import { BOARDS, chrome, compare, open, show } from './chrome';

// The look on screen against the one last agreed, in the same browser. npm run pack agrees to a new one.

async function dressed(browser: Browser, now: string, url: string, theme: string): Promise<{ page: Page; errors: string[] }> {
  const { page, errors } = await open(browser);
  await page.route('http://now.test/', (r) => r.fulfill({ body: now, contentType: 'text/html' }));
  await page.goto(url);
  // Opening another tab saves the page, so there is something to change.
  await show(page, 1, 1);
  // Written as the page loads again, because a late save by the old page would undo it.
  await page.addInitScript((t) => {
    const saved = JSON.parse(localStorage.getItem('terminal-2')!);
    localStorage.setItem('terminal-2', JSON.stringify({ ...saved, settings: { ...saved.settings, theme: t } }));
  }, theme);
  await page.reload();
  return { page, errors };
}

/** Each theme has a file of its own, so that the two run side by side. */
export const looks = (theme: 'Light' | 'Dark') => describe(`the look last agreed, ${theme.toLowerCase()}`, () => {
  let browser: Browser;
  let pages: { page: Page; errors: string[] }[];
  beforeAll(async () => {
    const [opened, now] = await Promise.all([chrome(true), pack()]);
    browser = opened;
    pages = await Promise.all([KEPT.href, 'http://now.test/'].map((url) => dressed(browser, now, url, theme)));
  });
  afterAll(() => browser?.close());
  it.each(BOARDS)('%s', async (name, tab, key) => {
    await Promise.all(pages.map(({ page }) => show(page, tab, key)));
    let said = '';
    // A chart may still be settling, so the pictures get a few tries.
    for (let tries = 0; tries < 8 && said !== 'the same'; tries++) {
      if (tries) await pages[0].page.waitForTimeout(150);
      const [a, b] = await Promise.all(pages.map(({ page }) => page.screenshot()));
      said = await compare(pages[0].page, a, b);
    }
    if (said !== 'the same') await Promise.all(pages.map(({ page }, k) => page.screenshot({ path: `check-pictures/${name} ${theme} ${k ? 'now' : 'agreed'}.png` })));
    expect(said, 'pictures of both are in frontend/check-pictures').toBe('the same');
    expect(pages.flatMap((p) => p.errors)).toEqual([]);
  });
});
