# Portfolio terminal

A desktop-style workspace that shows what an Interactive Brokers portfolio is really exposed to, beside the markets that move it.

[![Tests](https://github.com/williawesomey-commits/portfolio-terminal-app/actions/workflows/tests.yml/badge.svg)](https://github.com/williawesomey-commits/portfolio-terminal-app/actions/workflows/tests.yml)

**[Open the live demo](https://williawesomey-commits.github.io/portfolio-terminal-app/)**. It runs in the browser on an invented portfolio, with nothing to install.

![The Risk board: what a market fall would cost, which positions lose, and how far each is from its limit](docs/pictures/risk-dark.png)

*Every holding, price and amount in these pictures is made up.*

## Why I built it

A broker's app lists positions. It doesn't say how much risk they add up to. A 2x fund, a short and a few options can carry far more exposure than their market value suggests, and the reason for buying each one usually lives in a notebook somewhere else.

This app puts those together. It answers questions such as:

- What moved my money today, and was the move unusual?
- If the Nasdaq-100 falls 10%, what do I lose, and which positions lose it?
- How far is each position from the price that would prove me wrong?
- What are growth, rates, credit and commodities pricing in?

## What it does

- **Eight boards of linked widgets.** Pick a name in one widget and the others follow. Widgets can be dragged, resized, swapped and added from a library.
- **Exposure, not just value.** Leveraged funds count at their multiple and options at their delta. Anything that can't be worked out is named and left out, never counted as zero.
- **Multi-leg trades as one row.** A bull put spread or a covered call is recognised from its legs.
- **Formula charts.** Type `XLY/XLP` or `US10Y-US2Y` and chart it like any ticker, with dividends counted in.
- **Live account and prices** from Trader Workstation (TWS), IBKR's desktop app, plus US Treasury yields.

![The Today board: what moved the account, beside linked charts](docs/pictures/today.png)

![The Macro markets board: growth, rates, credit and commodities](docs/pictures/macro-dark.png)

## How it works

```mermaid
flowchart LR
  TWS[TWS on the same Mac] --> A[Account reader]
  TWS --> M[Market reader]
  F[IBKR daily report] --> R[Record keeper]
  T[US Treasury] --> Y[Yield keeper]
  A --> S[Sums]
  S --> W[Local web server]
  M --> W
  R --> W
  Y --> W
  W --> D[One data source]
  X[Invented portfolio] --> D
  D --> G[Widgets] --> C[Tables and charts]
```

- **Backend:** Python, FastAPI, SQLite and `ib_async`. Each reader runs in its own thread, so a slow chart can't hold up the account.
- **Frontend:** TypeScript, React and TradingView's Lightweight Charts.
- **One door for data.** Widgets ask a [`Source`](frontend/src/data/source.ts) for numbers and never know where they come from. The demo and the live app are the same code with a different source.
- **A new widget is one file** in [`frontend/src/widgets`](frontend/src/widgets).

## The problems I found most interesting

**Making it unable to trade.** The broker's library can place orders, and its read-only flag doesn't stop that. So [a test](backend/tests/test_readonly.py) reads the app's source code and fails if it calls anything outside an approved list of read-only requests. TWS's own read-only setting is the second guard.

**Not trusting the first number.** TWS's first profit figure after connecting can be zero, or a gain where there is a loss. The app waits for the figures to settle, then checks that the holdings add up to the account. If they don't, it says "not reconciled" instead of hiding the gap.

**Being honest about old data.** Prices arrive 15 minutes late, connections drop and some markets are closed. The app says which of these happened, keeps the last numbers with their time, and recovers by itself.

**Counting dividends without storing two histories.** IBKR has one price series adjusted for splits and another adjusted for dividends too. They part only on ex-dividend days, so the app [stores just those steps](backend/app/markets/dividends.py). On nine tickers over five years, the result was within 0.00001% of IBKR's own series.

**Keeping it quick.** Nine linked charts of 5,000 bars each, updating and zooming together, drew 95% of frames in 17 to 25 ms, depending on the window's size.

## Try it

**The demo** needs nothing: open the link above, or download [`docs/index.html`](docs/index.html) and double-click it.

**The code,** with prices that move, needs [Node](https://nodejs.org/) 22.12 or a later 22:

```bash
cd frontend
npm ci
npm run dev
```

Then open <http://127.0.0.1:5173/moving.html>.

**Your own account** needs a Mac, TWS and [uv](https://docs.astral.sh/uv/). [The setup guide](docs/setup.md) has the steps. Everything stays on your Mac: the server answers only that computer, the report token is kept in the Keychain, and account data is stored outside this folder.

## Tests

```bash
cd backend && uv run pytest    # readers, sums, server and the read-only guard
cd frontend && npm test        # formulas, dates, layout and widgets
cd frontend && npm run check   # all eight boards in a real Chrome, compared picture by picture
```

None of them connects to IBKR. Every account in them is invented.

## What isn't finished

- On a live account, some widgets are still empty, among them economic data, the market-fall estimate, headlines and "What explains today". The demo fills all but the last with invented numbers.
- The reason for each position can be shown but not yet written in the app.
- Live use has only been tested on macOS with a Canadian IBKR account.

## How it was built

I built this with Claude Code, which wrote much of the code. I decided what the app should do and how it should look, tried and rejected several designs, and checked its figures against TWS.

This repository starts from a clean copy. The working history stays private because it describes a real account.

## Credits

Charts use [TradingView](https://www.tradingview.com/) Lightweight Charts™, © TradingView, Inc. The demo page also includes React. Their licences are in [`docs/licences`](docs/licences). This project isn't affiliated with Interactive Brokers or TradingView, and nothing in it is investment advice.
