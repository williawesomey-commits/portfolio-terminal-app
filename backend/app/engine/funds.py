"""Funds that move by a multiple of something else, and the short names holdings go by."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Fund:
    follows: str
    times: float


# A fund that moves by a multiple, and nobody has said which. Or it may be one: TWS gave no name.
UNKNOWN = Fund("", 0)

# Checked December 27, 2026: ProShares, GraniteShares and Direxion (SPXL, TSLL) on the issuers' own
# sites; SOXL in its February 2026 prospectus and SOXS in a 2023 supplement, both at the SEC.
# TNA rests on an older SEC filing: 300% of the Russell 2000.
FUNDS = {
    "TQQQ": Fund("QQQ", 3),
    "SQQQ": Fund("QQQ", -3),
    "QLD": Fund("QQQ", 2),
    "PSQ": Fund("QQQ", -1),
    "UPRO": Fund("SPY", 3),
    "SPXL": Fund("SPY", 3),
    "SSO": Fund("SPY", 2),
    "SH": Fund("SPY", -1),
    "SDS": Fund("SPY", -2),
    "SPXU": Fund("SPY", -3),
    "NVDL": Fund("NVDA", 2),
    "AMDL": Fund("AMD", 2),
    "TSLL": Fund("TSLA", 2),
    "UWM": Fund("IWM", 2),
    "TNA": Fund("IWM", 3),
    "SOXL": Fund("SOXX", 3),
    "SOXS": Fund("SOXX", -3),
}

NAMES = {
    "QQQ": "Nasdaq-100",
    "SPY": "S&P 500",
    "IWM": "US small caps",
    "SOXX": "Chip makers",
    "NVDA": "Nvidia",
    "AMD": "AMD",
    "TSLA": "Tesla",
    **dict.fromkeys(("ES.F", "MES.F"), "S&P 500 future"),
    **dict.fromkeys(("NQ.F", "MNQ.F"), "Nasdaq-100 future"),
    **dict.fromkeys(("RTY.F", "M2K.F"), "US small caps future"),
    **dict.fromkeys(("YM.F", "MYM.F"), "Dow Jones future"),
    "ZN.F": "US 10-year note",
    "ZB.F": "US Treasury bond",
    **dict.fromkeys(("GC.F", "MGC.F"), "Gold"),
    **dict.fromkeys(("SI.F", "SIL.F"), "Silver"),
    **dict.fromkeys(("CL.F", "MCL.F"), "Crude oil"),
    "NG.F": "Natural gas",
}

# Exchange-traded notes can be leveraged too. TWS gives an option no type.
_MAY_BE_LEVERAGED = {"ETF", "ETN", ""}
# Any multiple counts, such as 2X, 1.75X or -1X. A plain 1X is no leverage.
_LEVERAGE = re.compile(
    r"(?<![A-Z0-9.])"
    r"(ULTRA|ULTRAPRO|ULTRASHORT|LEVERAGED|INVERSE|BULL|BEAR|SHORT"
    r"|(?<=-)1X|(?!1X)\d*\.?\d+X)"
    r"(?![A-Z0-9])"
)
# How bond funds say that their bonds end soon. Only these words are excused, not the whole name:
# "ULTRA VIX SHORT-TERM FUTURES" is still leveraged.
_BONDS_END_SOON = re.compile(r"\b(ULTRA[- ])?SHORT[- ]TERM\b|\bULTRA-SHORT\b")

_ENDINGS = re.compile(r"(\s+(INC|CORP|LTD|PLC|CO)|-CL A)$")


def fund(symbol: str, long_name: str, stock_type: str) -> Fund | None:
    """What a fund follows and by how much. None for an ordinary holding, which counts once."""
    if symbol in FUNDS:
        return FUNDS[symbol]
    if not long_name.strip():
        return UNKNOWN
    name = _BONDS_END_SOON.sub(" ", long_name.upper())
    return UNKNOWN if stock_type in _MAY_BE_LEVERAGED and _LEVERAGE.search(name) else None


def ticker(symbol: str) -> str:
    """The symbol as the screen writes it: XIU.TO is XIU, and MCL.F is MCL."""
    return symbol.removesuffix(".TO").removesuffix(".F")


def short_name(symbol: str, long_name: str, kind: str, stock_type: str) -> str:
    if kind in ("OPT", "FOP") or stock_type == "ETF":
        return ticker(symbol)
    if symbol in NAMES:
        return NAMES[symbol]
    name = long_name.strip().upper()
    while (shorter := _ENDINGS.sub("", name)) != name:
        name = shorter
    return re.sub(r"[A-Z]+('[A-Z]+)?", lambda word: word[0].capitalize(), name) or ticker(symbol)
