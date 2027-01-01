/** Arithmetic on tickers, such as XLY/XLP or QQQ-2*IWM, worked out bar by bar. */

export interface Point {
  time: number;
  value: number;
}

type Sign = '+' | '-' | '*' | '/' | '^';
type Node =
  | { kind: 'number'; value: number }
  | { kind: 'symbol'; symbol: string }
  | { kind: 'minus'; of: Node }
  | { kind: 'both'; sign: Sign; left: Node; right: Node };

export interface Formula {
  /** Tidied: upper case, no spaces, and plain keyboard signs. */
  text: string;
  /** The ticker, when the formula is nothing else. */
  single: string | null;
  tree: Node;
}

interface Token {
  kind: 'number' | 'symbol' | 'sign' | 'open' | 'close';
  text: string;
}

const SHOWN: Record<string, string> = { '*': '×', '/': '/', '-': '−', '+': '+', '^': '^' };
const TYPED: Record<string, string> = { '÷': '/', '×': '*', '−': '-', '–': '-' };
class Problem extends Error {}

function split(text: string): Token[] {
  const out: Token[] = [];
  let rest = [...text].map((c) => TYPED[c] ?? c).join('').trim();
  while (rest) {
    // A ticker starts with a letter, so 2 is a number and BRK.B is one ticker.
    const found = /^(?:(\d+\.?\d*|\.\d+)|([A-Za-z][A-Za-z0-9]*(?:\.[A-Za-z0-9]+)*)|([-+*/^])|(\()|(\)))\s*/.exec(rest);
    if (!found) throw new Problem(`${[...rest][0]} can't be used in a formula`);
    const [all, number, symbol, sign, open] = found;
    out.push(number ? { kind: 'number', text: number } : symbol ? { kind: 'symbol', text: symbol.toUpperCase() } : sign ? { kind: 'sign', text: sign } : { kind: open ? 'open' : 'close', text: open ?? ')' });
    rest = rest.slice(all.length);
  }
  return out;
}

class Reader {
  private at = 0;
  constructor(private readonly tokens: Token[]) {}

  private get next(): Token | undefined { return this.tokens[this.at]; }
  private get before(): Token | undefined { return this.tokens[this.at - 1]; }
  private takes(...signs: string[]): Sign | null {
    const t = this.next;
    if (t?.kind !== 'sign' || !signs.includes(t.text)) return null;
    this.at++;
    return t.text as Sign;
  }

  whole(): Node {
    const tree = this.sum();
    const t = this.next;
    if (t?.kind === 'close') throw new Problem('There is a closing bracket with no opening one');
    if (t) throw new Problem(`Put + − × ÷ or ^ between ${this.before!.text} and ${t.text}`);
    return tree;
  }

  private sum(): Node {
    let left = this.product();
    for (let sign = this.takes('+', '-'); sign; sign = this.takes('+', '-')) left = { kind: 'both', sign, left, right: this.product() };
    return left;
  }

  private product(): Node {
    let left = this.signed();
    for (let sign = this.takes('*', '/'); sign; sign = this.takes('*', '/')) left = { kind: 'both', sign, left, right: this.signed() };
    return left;
  }

  private signed(): Node {
    if (this.takes('-')) return { kind: 'minus', of: this.signed() };
    const base = this.value();
    // Right to left, as in ordinary maths: 2^3^2 is 2^9.
    return this.takes('^') ? { kind: 'both', sign: '^', left: base, right: this.signed() } : base;
  }

  private value(): Node {
    const t = this.next;
    if (!t) throw new Problem(`Something is missing after ${SHOWN[this.before!.text] ?? this.before!.text}`);
    this.at++;
    if (t.kind === 'number') return { kind: 'number', value: Number(t.text) };
    if (t.kind === 'symbol') return { kind: 'symbol', symbol: t.text };
    if (t.kind === 'sign') throw new Problem(`${SHOWN[t.text]} needs something before it`);
    if (t.kind === 'close') throw new Problem(this.tokens[this.at - 2]?.kind === 'open' ? 'The brackets are empty' : 'There is a closing bracket with no opening one');
    if (this.next === undefined) throw new Problem('Close the bracket');
    const inside = this.sum();
    if (this.next?.kind === 'close') {
      this.at++;
      return inside;
    }
    if (this.next) throw new Problem(`Put + − × ÷ or ^ between ${this.before!.text} and ${this.next.text}`);
    throw new Problem('Close the bracket');
  }
}

function symbolsOf(n: Node): string[] {
  if (n.kind === 'symbol') return [n.symbol];
  if (n.kind === 'minus') return symbolsOf(n.of);
  return n.kind === 'both' ? [...symbolsOf(n.left), ...symbolsOf(n.right)] : [];
}

/** Each ticker once, in the order they appear. */
export const symbolsIn = (f: Formula): string[] => [...new Set(symbolsOf(f.tree))];

/** Reads a formula, or says in plain words what is wrong with it. */
export function parseFormula(text: string): Formula | { problem: string } {
  try {
    const tokens = split(text);
    if (tokens.length === 0) return { problem: 'Type a ticker or a formula' };
    const tree = new Reader(tokens).whole();
    if (symbolsOf(tree).length === 0) return { problem: 'Add at least one ticker' };
    return { text: tokens.map((t) => t.text).join(''), single: tree.kind === 'symbol' ? tree.symbol : null, tree };
  } catch (error) {
    if (error instanceof Problem) return { problem: error.message };
    throw error;
  }
}

const APPLY: Record<Sign, (a: number, b: number) => number> = { '+': (a, b) => a + b, '-': (a, b) => a - b, '*': (a, b) => a * b, '/': (a, b) => a / b, '^': (a, b) => a ** b };

function valueOf(n: Node, at: (symbol: string) => number): number {
  switch (n.kind) {
    case 'number': return n.value;
    case 'symbol': return at(n.symbol);
    case 'minus': return -valueOf(n.of, at);
    case 'both': return APPLY[n.sign](valueOf(n.left, at), valueOf(n.right, at));
  }
}

export interface Worked {
  points: Point[];
  /** Times left out because the sum has no answer there, such as a division by zero. */
  left: number;
  missing: string[];
}

/** Works the formula out at every time that all of its tickers have. */
export function evaluate(f: Formula, load: (symbol: string) => readonly Point[] | null): Worked {
  const symbols = symbolsIn(f);
  const loaded = symbols.map((s) => load(s));
  const missing = symbols.filter((_, i) => !loaded[i]?.length);
  if (missing.length) return { points: [], left: 0, missing };
  const [first, ...others] = loaded as (readonly Point[])[];
  const lookups = others.map((points) => new Map(points.map((p) => [p.time, p.value])));
  const points: Point[] = [];
  let left = 0;
  for (const p of first) {
    const rest = lookups.map((m) => m.get(p.time));
    if (rest.some((v) => v === undefined)) continue;
    const value = valueOf(f.tree, (s) => { const i = symbols.indexOf(s); return i === 0 ? p.value : rest[i - 1]!; });
    if (Number.isFinite(value)) points.push({ time: p.time, value });
    else left++;
  }
  return { points, left, missing: [] };
}
