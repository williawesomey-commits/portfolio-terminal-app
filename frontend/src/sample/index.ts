import type { Headline, Source } from '../data/source';
import { account, dates, history, positions, shocks } from './book';
import { reading } from './macro';
import { news } from './news';
import { bars, CLOCK, known, listed, stale, TODAY } from './prices';

let headlines: Headline[] | undefined;
/** Everything made up reaches the app through here, and says so. */
export const sample: Source = {
  name: 'Sample data',
  today: TODAY,
  clock: CLOCK,
  pricedOn: TODAY,
  listed: () => listed,
  quote: (symbol) => {
    const s = known(symbol);
    const list = s && bars(s, 'Day');
    if (!s || !list) return null;
    return { last: list[list.length - 1].close, before: list[list.length - 2].close, stale: stale(s) };
  },
  bars,
  positions: () => positions,
  account: () => account,
  history: () => history,
  paidFrom: null,
  dates: () => dates,
  headlines: () => (headlines ??= news(sample)),
  reading,
  shocks: () => shocks,
  lists: () => ({
    Indices: ['SPY', 'QQQ', 'IWM', 'RSP', 'XIU.TO', 'VT', 'EEM', 'VIXY'],
    'My watchlist': ['NVDA', 'MSFT', 'AAPL', 'SMH', 'AMD', 'PTON', 'XLK/SPY', 'IWM/SPY'],
    'Rates and currencies': ['US2Y', 'US10Y', 'US10R', 'US10Y-US2Y', 'USDCAD', 'UUP'],
    Commodities: ['GLD', 'USO', 'CPER', 'CPER/GLD'],
    Bonds: ['IEI', 'IEF', 'TLT', 'LQD', 'HYG', 'HYG/IEI'],
    Sectors: ['XLK', 'XLF', 'XLV', 'XLY', 'XLP', 'XLE', 'XLI', 'XLB', 'XLU', 'XLC'],
  }),
};
