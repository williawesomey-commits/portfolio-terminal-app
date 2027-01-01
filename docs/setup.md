# Connect it to your own IBKR account

You need a Mac, Trader Workstation (TWS), [uv](https://docs.astral.sh/uv/) and [Node](https://nodejs.org/) 22.12 or a later 22. The app only reads. It can't place, change or cancel an order.

IBKR lets you use its price data only for your own accounts, and [doesn't allow showing it to anyone else](https://www.interactivebrokers.com/docs/market-data/faq).

## A. TWS settings

In **Global Configuration > API > Settings**:

| Setting | Set it to |
|---|---|
| **Enable ActiveX and Socket Clients** | Ticked |
| **Read-Only API** | Ticked |
| **Prepare DailyPnL when downloading positions** | Ticked |
| **Socket port** | 7496 |
| **Master API client ID** | 17 |
| **Allow connections from localhost only** | Ticked |

Then, in **Global Configuration > Lock and Exit**, choose **Auto restart**. In the trade list, set **Show trades for** to the last 7 days.

## B. The daily report

This part is optional. Without it, value over time and realized profit this year stay empty.

1. In Client Portal, open **Performance & Reports > Flex Queries** and create an **Activity Flex Query** for all your accounts.
2. Add these sections: Account Information, Net Asset Value in Base, Change in NAV, Cash Transactions (**Detail**), Transfers and Trades (**Executions** only). In Account Information, tick only Account ID, Currency and Date Opened, which keeps your name and address out of the report.
3. Choose **XML**, **Last 365 Calendar Days**, dates as `yyyyMMdd`, times as `HHmmss`, a semicolon between them, and **Yes** for both **Breakout by Day** and **Include Currency Rates**.
4. Create a **Trade Confirmation Flex Query** with **Execution** only and the same formats.
5. Turn on **Flex Web Service** on the same page and generate a token.
6. Save the token and both query IDs in the Mac's Keychain:

```bash
cd backend && uv run python -m app.secrets
```

## C. Check the connection, then start

With TWS open, this says what your account and subscriptions deliver. Its report masks account numbers.

```bash
cd backend && uv run python -m app.probe
```

Build the screens and start the server:

```bash
cd frontend && npm ci && npm run build
cd ../backend && uv run python -m app.server
```

Open <http://127.0.0.1:8620>. Press Control-C in the terminal to stop it. The connection test and the app can't run at the same time.
