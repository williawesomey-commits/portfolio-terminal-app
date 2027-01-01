import { describe, expect, it } from 'vitest';
import { evaluate, parseFormula, symbolsIn, type Point } from '../src/charts/formula';

const series: Record<string, Point[]> = {
  A: [{ time: 1, value: 10 }, { time: 2, value: 20 }, { time: 3, value: 30 }],
  B: [{ time: 1, value: 2 }, { time: 2, value: 4 }, { time: 3, value: 5 }],
  // No point at time 2, as when one market was shut.
  C: [{ time: 1, value: 1 }, { time: 3, value: 3 }],
  Z: [{ time: 1, value: 0 }, { time: 2, value: 1 }, { time: 3, value: 2 }],
  'XIU.TO': [{ time: 1, value: 40 }, { time: 2, value: 41 }, { time: 3, value: 42 }],
  'BRK.B': [{ time: 1, value: 400 }],
};
const run = (text: string): number[] => {
  const f = parseFormula(text);
  if ('problem' in f) throw new Error(f.problem);
  return evaluate(f, (s) => series[s] ?? null).points.map((p) => p.value);
};
const problem = (text: string): string => {
  const f = parseFormula(text);
  return 'problem' in f ? f.problem : 'none';
};

describe('formulas on tickers', () => {
  it('charts a single ticker as it is', () => expect(run('A')).toEqual([10, 20, 30]));
  it('divides one ticker by another', () => expect(run('A/B')).toEqual([5, 5, 6]));
  it('adds, subtracts and multiplies, with multiplication first', () => expect(run('A-2*B+1')).toEqual([7, 13, 21]));
  it('respects brackets', () => expect(run('(A-B)*2')).toEqual([16, 32, 50]));
  it('raises to a power before anything else, right to left', () => {
    expect(run('A/B^2')).toEqual([2.5, 1.25, 1.2]);
    expect(run('2^3^2*B/B')).toEqual([512, 512, 512]);
  });
  it('inverts with 1/', () => expect(run('1/B')).toEqual([0.5, 0.25, 0.2]));
  it('takes a minus sign in front, which binds looser than a power', () => {
    expect(run('-A')).toEqual([-10, -20, -30]);
    expect(run('-B^2')).toEqual([-4, -16, -25]);
    expect(run('A*-1')).toEqual([-10, -20, -30]);
  });
  it('accepts lower case, spaces and the signs on a calculator', () => {
    expect(run(' a ÷ b ')).toEqual([5, 5, 6]);
    expect(run('a × 2 − b')).toEqual([18, 36, 55]);
  });
  it('keeps dots inside tickers', () => {
    expect(run('XIU.TO/A')).toEqual([4, 2.05, 1.4]);
    expect(run('BRK.B/A')).toEqual([40]);
  });
  it('reads decimals', () => expect(run('A*.5+0.25')).toEqual([5.25, 10.25, 15.25]));
});

describe('days that cannot be worked out', () => {
  it('uses only the times every ticker has', () => expect(run('A/C')).toEqual([10, 10]));
  it('leaves out a day that would divide by zero, and says how many', () => {
    const f = parseFormula('A/Z');
    if ('problem' in f) throw new Error();
    const got = evaluate(f, (s) => series[s] ?? null);
    expect(got.points).toEqual([{ time: 2, value: 20 }, { time: 3, value: 15 }]);
    expect(got.left).toBe(1);
  });
  it('names a ticker it has no prices for', () => {
    const f = parseFormula('A/NOPE');
    if ('problem' in f) throw new Error();
    expect(evaluate(f, (s) => series[s] ?? null)).toEqual({ points: [], left: 0, missing: ['NOPE'] });
  });
});

describe('what it says about a formula it cannot read', () => {
  it.each([
    ['', 'Type a ticker or a formula'],
    ['A/', 'Something is missing after /'],
    ['A B', 'Put + − × ÷ or ^ between A and B'],
    ['(A+B', 'Close the bracket'],
    ['A+B)', 'There is a closing bracket with no opening one'],
    ['A $ B', '$ can\'t be used in a formula'],
    ['*A', '× needs something before it'],
    ['2+3', 'Add at least one ticker'],
    ['()', 'The brackets are empty'],
  ])('%s', (text, says) => expect(problem(text)).toBe(says));
});

describe('the parts of a formula', () => {
  it('lists each ticker once, in order', () => {
    const f = parseFormula('xly/xlp + XLY');
    expect('problem' in f ? null : symbolsIn(f)).toEqual(['XLY', 'XLP']);
  });
  it('writes itself back tidily', () => {
    const f = parseFormula(' xly÷xlp*100 ');
    expect('problem' in f ? null : f.text).toBe('XLY/XLP*100');
  });
  it('knows when it is only a ticker', () => {
    const one = parseFormula('qqq');
    const two = parseFormula('1/qqq');
    expect('problem' in one ? null : one.single).toBe('QQQ');
    expect('problem' in two ? null : two.single).toBe(null);
  });
});
