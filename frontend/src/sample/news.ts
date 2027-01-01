import { move } from '../data/read';
import type { Headline, Source } from '../data/source';

/** Until there is a news source, each headline restates a price that is on the boards. So none can contradict the list beside it, and none is news. */
export function news(source: Source): Headline[] {
  const change = (t: string) => move(source, t)!;
  const said = (name: string, t: string): string => `${name} ${change(t).change < 0 ? 'down' : 'up'} ${Math.abs(change(t).change).toFixed(1)}%`;
  const [best] = [...source.lists().Sectors].sort((a, b) => change(b).change - change(a).change);
  const yields = change('US10Y');
  const open = (source.bars('SPY', 'Day')!.at(-1)!.open / source.quote('SPY')!.before - 1) * 100;
  return [
    { time: '11:14', symbol: 'AMD', title: `${said('AMD', 'AMD')}, ${said('chip makers', 'SMH')}` },
    { time: '10:52', symbol: 'QQQ', title: `${said('Nasdaq-100', 'QQQ')}, ${said('S&P 500', 'SPY')}` },
    { time: '10:31', symbol: 'US10Y', title: `10-year yield ${yields.change < 0 ? 'down' : 'up'} ${Math.round(Math.abs(yields.change) * 100)}bps to ${yields.last.toFixed(2)}%` },
    { time: '10:05', symbol: 'GLD', title: `${said('Gold', 'GLD')} to ${change('GLD').last.toFixed(2)}` },
    { time: '9:48', symbol: best, title: `Best sector: ${said(source.listed().find((l) => l.symbol === best)!.name, best)}` },
    { time: '9:30', symbol: 'SPY', title: `S&P 500 opens ${open < 0 ? 'down' : 'up'} ${Math.abs(open).toFixed(1)}%` },
    { time: '8:45', symbol: 'USO', title: `No crude price yet, last ${change('USO').last.toFixed(2)}` },
    { time: '8:30', symbol: 'XIU.TO', title: said('Canada', 'XIU.TO') },
  ];
}
