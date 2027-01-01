import type { Source } from './source';

/** Formulas worth having to hand. Search offers them, and any of them can be charted or compared. */
export const RATIOS: { text: string; name: string; /** It tests one reason, so it is only offered with a position that has it. */ tests?: true }[] = [
  { text: 'AMD/SMH', name: 'AMD against chip makers', tests: true },
  { text: 'QQQ/SPY', name: 'Nasdaq against the S&P 500' },
  { text: 'RSP/SPY', name: 'Equal weight against the S&P 500' },
  { text: 'IWM/SPY', name: 'Small against large companies' },
  { text: 'XLY/XLP', name: 'Discretionary against staples' },
  { text: 'HYG/IEI', name: 'High yield against Treasuries' },
  { text: 'CPER/GLD', name: 'Copper against gold' },
  { text: 'PTON/XLY', name: 'Peloton against consumer shares', tests: true },
  { text: 'US10Y-US2Y', name: 'The yield curve, 10 less 2 years' },
];
export const ratiosFor = (source: Source): typeof RATIOS => RATIOS.filter((r) => !r.tests || source.positions().some((p) => p.test === r.text));
