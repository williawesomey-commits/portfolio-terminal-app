export interface Served {
  url: string;
  /** What a check can change, before it says so with tell(). */
  state: {
    problem: string | null;
    /** Why the account is paused, and the picture with it. */
    paused: string | null;
    noAccounts: boolean;
    prices: { problem: string | null; pricedOn: string; clock: string; delayed: boolean; running: boolean };
    /** Candles still on their way: "SPY 5m", or "SPY" for all of them. */
    missing: Set<string>;
    /** Tickers whose dividends IBKR hasn't given. */
    unsure: Set<string>;
    refused: Set<string>;
    today: string;
    watching: { symbols: string[]; bars: [symbol: string, frame: string][] } | null;
    asked: string[];
    strays: string[];
  };
  move(by?: number): void;
  next(frame: string, step?: number): void;
  bring(): void;
  find(symbol: string): void;
  tell(): void;
  stop(): Promise<void>;
}
export const FOLLOWED: string[];
export function serve(): Promise<Served>;
