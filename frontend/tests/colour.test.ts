import { describe, expect, it } from 'vitest';
import { contrast, mix, textOn, tileShare } from '../src/draw/colour';
import sheet from '../src/app/app.css?raw';

/** The value of a colour in one theme, read from the real style sheet. */
function colour(name: string, theme: 'light' | 'dark'): string {
  const blocks = [...sheet.matchAll(/(:root[^{]*)\{([^}]*)\}/g)].map((m) => ({ on: m[1].trim(), text: m[2] }));
  let found = '';
  for (const on of theme === 'dark' ? [':root', ":root[data-theme='dark']"] : [':root']) for (const b of blocks.filter((x) => x.on === on)) found = new RegExp(`--${name}: (#[0-9a-f]{6}|[\\d.]+);`).exec(b.text)?.[1] ?? found;
  if (!found) throw new Error(`The style sheet has no --${name}`);
  return found;
}

describe('colours', () => {
  it('reads a colour the packed page has shortened', () => {
    // Packing turns #ffffff into #fff. Read as six digits, white came out nearly black, and red tiles got dark writing.
    expect(contrast('#fff', '#c93a3a')).toBeCloseTo(contrast('#ffffff', '#c93a3a'), 10);
    expect(textOn('#c93a3a', ['#0d1527', '#fff'])).toBe('#fff');
  });
  it('mixes the way the browser does', () => {
    expect(mix('#16804b', '#16804b', 0.4)).toBe('#16804b');
    expect(mix('#000000', '#ffffff', 0)).toBe('#ffffff');
    expect(contrast('#000000', '#ffffff')).toBeCloseTo(21, 5);
  });
  for (const theme of ['light', 'dark'] as const) {
    const of = (name: string) => colour(name, theme);
    const best = (back: string) => contrast(textOn(back, [of('deep'), of('paper')]), back);
    it(`keeps heat map labels readable at every strength, in ${theme}`, () => {
      for (const way of ['up-tag', 'down-tag']) for (let v = 0; v <= 2; v += 0.05) expect(best(mix(of(way), of('tile'), tileShare(v, 2))), `${way} at ${v.toFixed(2)}%`).toBeGreaterThan(4.2);
      expect(best(of('tile'))).toBeGreaterThan(4.5);
    });
    it(`keeps every other text readable, in ${theme}`, () => {
      const pairs: [ground: string, texts: string[]][] = [
        ['panel', ['ink', 'second', 'soft', 'faint', 'up', 'down', 'limit-ink', 'blue', 'gone']],
        // The bar of a widget that follows your pick, and the row under the pointer.
        ['raised', ['ink', 'soft-on', 'up-on', 'down-on', 'limit-ink']], ['pill', ['ink', 'up-on', 'down-on']], ['solid', ['on-solid']],
      ];
      for (const [ground, texts] of pairs) for (const text of texts) expect(contrast(of(text), of(ground)), `${text} on ${ground}`).toBeGreaterThan(4.5);
      for (const way of ['up-fill', 'down-fill']) expect(contrast(of('ink'), mix(of(way), of('panel'), Number(of('tint')))), `${way} cell`).toBeGreaterThan(4.5);
      for (const tag of ['up-tag', 'down-tag', 'limit-tag', 'label-0', 'label-1', 'label-2', 'label-3', 'label-4', 'tag']) expect(best(of(tag)), tag).toBeGreaterThan(4.5);
    });
  }
});
