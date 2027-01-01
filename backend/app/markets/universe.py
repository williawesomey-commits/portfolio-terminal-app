"""Which symbols the app follows."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.broker.ibkr import KnownContract
from app.engine.funds import FUNDS, NAMES, short_name, ticker
from app.engine.trades import Holding

# The same as in frontend/src/sample/index.ts.
LISTS: dict[str, list[str]] = {
    "Indices": ["SPY", "QQQ", "IWM", "RSP", "XIU.TO", "VT", "EEM", "VIXY"],
    "My watchlist": ["NVDA", "MSFT", "AAPL", "SMH", "AMD", "PTON", "XLK/SPY", "IWM/SPY"],
    "Rates and currencies": ["US2Y", "US10Y", "US10R", "US10Y-US2Y", "USDCAD", "UUP"],
    "Commodities": ["GLD", "USO", "CPER", "CPER/GLD"],
    "Bonds": ["IEI", "IEF", "TLT", "LQD", "HYG", "HYG/IEI"],
    "Sectors": ["XLK", "XLF", "XLV", "XLY", "XLP", "XLE", "XLI", "XLB", "XLU", "XLC"],
}

# As in frontend/src/sample/prices.ts. IBKR's own names are the issuers', in capitals.
LISTED_NAMES = {
    "XLK": "Technology",
    "XLF": "Financials",
    "XLV": "Health care",
    "XLY": "Consumer discretionary",
    "XLP": "Consumer staples",
    "XLE": "Energy",
    "XLI": "Industrials",
    "XLB": "Materials",
    "XLU": "Utilities",
    "SPY": "S&P 500",
    "QQQ": "Nasdaq-100",
    "IWM": "US small caps",
    "XIU.TO": "Canada",
    "VT": "World shares",
    "IEF": "US Treasuries, 7 to 10 years",
    "UUP": "US dollar index fund",
    "GLD": "Gold",
    "USO": "Crude oil fund",
    "AMD": "Advanced Micro Devices",
    "PTON": "Peloton",
    "NVDA": "Nvidia",
    "MSFT": "Microsoft",
    "AAPL": "Apple",
    "SMH": "Chip makers",
    "RSP": "S&P 500, equal weight",
    "XLC": "Communications",
    "EEM": "Emerging markets",
    "HYG": "High-yield bonds",
    "IEI": "US Treasuries, 3 to 7 years",
    "LQD": "Company bonds",
    "TLT": "US Treasuries, 20 years",
    "CPER": "Copper",
    "VIXY": "Volatility, near futures",
    "USDCAD": "US dollar in Canadian dollars",
    "US2Y": "US 2-year yield",
    "US10Y": "US 10-year yield",
    "US10R": "US 10-year yield after inflation",
}

# A ticker starts with a letter, as in frontend/src/charts/formula.ts.
_SYMBOL = re.compile(r"[A-Z][A-Z0-9]*(?:\.[A-Z0-9]+)*")
FUND_TYPES = {"ETF", "ETN", "ETC", "CLOSED-END FUND"}


@dataclass(frozen=True)
class Listed:
    symbol: str
    name: str
    type: str  # Stock, Fund, Future, Currency or Rate
    source: str  # "IBKR" or "US Treasury"


def symbols_in(text: str) -> list[str]:
    """Every ticker in a formula, once each: XLK/SPY gives both."""
    return list(dict.fromkeys(_SYMBOL.findall(text.upper())))


def followed(holdings: Sequence[Holding]) -> list[str]:
    """What is held, then what those funds follow, then the lists. An option counts as what it is
    written on. Yields are among them, and IBKR has none of those."""
    held = [h.symbol for h in holdings]
    behind = [FUNDS[symbol].follows for symbol in held if symbol in FUNDS]
    listed = [s for texts in LISTS.values() for text in texts for s in symbols_in(text)]
    return list(dict.fromkeys([*held, *behind, *listed]))


def listed(symbol: str, known: KnownContract) -> Listed:
    """How a symbol IBKR has looked up is listed."""
    is_fund = known.stock_type in FUND_TYPES
    name = known.long_name if is_fund else short_name(symbol, known.long_name, known.kind, "")
    name = LISTED_NAMES.get(symbol) or NAMES.get(symbol) or name or ticker(symbol)
    kind = {"CONTFUT": "Future", "CASH": "Currency"}.get(known.kind)
    return Listed(symbol, name, kind or ("Fund" if is_fund else "Stock"), "IBKR")
