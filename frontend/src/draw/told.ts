import type { Bar, Point } from '../data/shapes';

/** One bar in words, for the title bar. A candle made from a price alone has only that price: nobody knows its open, high or low. */
export const told = (p: Bar | Point, say: (n: number) => string): string => ('open' in p ? (p.closeOnly ? `C ${say(p.close)}` : `O ${say(p.open)}   H ${say(p.high)}   L ${say(p.low)}   C ${say(p.close)}`) : say(p.value));
