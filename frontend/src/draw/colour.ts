/** Mixing colours and choosing text that can be read on them. */

type Three = [number, number, number];
const linear = (v: number): number => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
const curved = (v: number): number => (v <= 0.0031308 ? v * 12.92 : 1.055 * v ** (1 / 2.4) - 0.055);
/** Packing the page shortens #ffffff to #fff, so both have to be read. */
const parse = (hex: string): Three => { const long = hex.length === 4 ? `#${[...hex.slice(1)].map((c) => c + c).join('')}` : hex; return [1, 3, 5].map((i) => linear(parseInt(long.slice(i, i + 2), 16) / 255)) as Three; };
const write = (c: Three): string => `#${c.map((v) => Math.round(Math.max(0, Math.min(1, curved(v))) * 255).toString(16).padStart(2, '0')).join('')}`;

function toLab([r, g, b]: Three): Three {
  const [l, m, s] = [0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b, 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b, 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b].map(Math.cbrt);
  return [0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s, 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s, 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s];
}
function fromLab([L, a, b]: Three): Three {
  const [l, m, s] = [L + 0.3963377774 * a + 0.2158037573 * b, L - 0.1055613458 * a - 0.0638541728 * b, L - 0.0894841775 * a - 1.291485548 * b].map((v) => v ** 3);
  return [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s];
}

/** `share` of the first colour over the second, from 0 to 1, in even steps to the eye. */
export function mix(over: string, under: string, share: number): string {
  const [a, b] = [toLab(parse(over)), toLab(parse(under))];
  return write(fromLab(a.map((v, i) => v * share + b[i] * (1 - share)) as Three));
}

const light = (hex: string): number => { const [r, g, b] = parse(hex); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
export function contrast(a: string, b: string): number {
  const [x, y] = [light(a), light(b)];
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}
/** Whichever text colour reads better on this background. */
export const textOn = (background: string, choices: readonly string[]): string => choices.reduce((a, b) => (contrast(b, background) > contrast(a, background) ? b : a));

/** How much of the full colour a tile gets: a little for the smallest move, and most of it at the strongest. At full strength one map drew more of the eye than the rest of the board together. */
export const tileShare = (value: number, most: number): number => 0.14 + 0.64 * Math.min(1, Math.abs(value) / most);
