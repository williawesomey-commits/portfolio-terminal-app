import { chromium, type Browser, type Page } from 'playwright-core';

/** The Chrome already on this Mac, out of sight and with nothing of yours in it. `exact` draws without the graphics chip, which smooths the same edge a little differently from one picture to the next. */
export const chrome = (exact = false): Promise<Browser> => chromium.launch({ channel: 'chrome', args: ['--force-color-profile=srgb', ...(exact ? ['--disable-gpu'] : [])] });

/** A page the size of a laptop's window, that remembers whatever goes wrong on it. */
export async function open(browser: Browser): Promise<{ page: Page; errors: string[] }> {
  const page = await (await browser.newContext({ viewport: { width: 1363, height: 977 }, deviceScaleFactor: 2 })).newPage();
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  return { page, errors };
}

/** The eight boards: the tab each is in, and the number key that opens it. */
export const BOARDS = [['Today', 0, 1], ['Risk', 0, 2], ['Reasons', 0, 3], ['Account', 0, 4], ['Macro data', 1, 1], ['Macro markets', 1, 2], ['Sectors', 1, 3], ['One name', 1, 4]] as const;
export async function show(page: Page, tab: number, key: number): Promise<void> {
  await page.locator('.top nav button').nth(tab).click();
  // Out of the way, or the button under it is shaded.
  await page.mouse.move(0, 0);
  await page.keyboard.press(String(key));
}

type Picture = Awaited<ReturnType<Page['screenshot']>>;
/** Two pictures of the page: the same, or how many dots differ and where the first one is. */
export const compare = async (page: Page, a: Picture, b: Picture): Promise<string> => (a.equals(b) ? 'the same' : page.evaluate(async (pictures) => {
  const [m, n] = await Promise.all(pictures.map(async (p) => {
    const image = new Image();
    image.src = `data:image/png;base64,${p}`;
    await image.decode();
    const g = Object.assign(document.createElement('canvas'), { width: image.width, height: image.height }).getContext('2d')!;
    g.drawImage(image, 0, 0);
    return g.getImageData(0, 0, image.width, image.height);
  }));
  let dots = 0;
  let first = '';
  for (let k = 0; k < m.data.length; k += 4) if ([0, 1, 2].some((c) => m.data[k + c] !== n.data[k + c])) { dots++; first ||= `${((k / 4) % m.width) / 2}, ${Math.floor(k / 4 / m.width) / 2}`; }
  return dots ? `${dots} dots differ, the first at ${first}` : 'the same';
}, [a.toString('base64') as string, b.toString('base64') as string]));
