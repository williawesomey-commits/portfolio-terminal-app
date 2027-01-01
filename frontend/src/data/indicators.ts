/** The numbers about the economy, in the order they are listed. A source gives the readings, by id. */
export interface Indicator {
  id: string;
  /** Written once, beside the first of its kind. */
  topic: string;
  name: string;
  places: number;
  target?: { value: number; label: string };
  /** What the two countries measure differently. */
  note?: string;
}

/** Each bank's 2% is on its own measure: PCE prices for the Fed, CPI for the Bank of Canada. So this row uses one of each. */
const TARGET = { value: 2, label: 'Target' };

export const INDICATORS: readonly Indicator[] = [
  { id: 'gdp', topic: 'Growth', name: 'Real GDP, % over a year', places: 1 },
  { id: 'unemployment', topic: 'Jobs', name: 'Unemployment, %', places: 1 },
  { id: 'jobs', topic: '', name: 'Jobs, % over a year', places: 1 },
  { id: 'openings', topic: '', name: 'Job openings, % of jobs', places: 1 },
  { id: 'inflation', topic: 'Prices', name: 'Inflation (PCE, CPI), % over a year', places: 1, target: TARGET, note: 'PCE prices for the US and CPI for Canada, because each bank\'s 2% target is on its own measure' },
  { id: 'core', topic: '', name: 'Core inflation, % over a year', places: 1 },
  { id: 'pay', topic: '', name: 'Hourly pay, % over a year', places: 1 },
  { id: 'retail', topic: 'Spending', name: 'Real retail sales, % over a year', places: 1 },
  { id: 'saving', topic: '', name: 'Saving, % of income', places: 1 },
  { id: 'debt', topic: '', name: 'Debt payments, % of income', places: 1 },
  { id: 'starts', topic: 'Housing', name: 'Housing starts per 1,000 people', places: 1 },
  { id: 'homes', topic: '', name: 'House prices, % over a year', places: 1 },
  { id: 'policy', topic: 'Rates', name: 'Policy rate, %', places: 2 },
];
export const indicator = (id: string): Indicator | undefined => INDICATORS.find((i) => i.id === id);
