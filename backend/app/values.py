"""Cleaning up what IBKR sends: missing values become None, account numbers are masked."""

import math
import re
from collections.abc import Iterable

# IBKR sends the largest possible number, 1.7976931348623157e308, to mean "no value".
_NO_VALUE = 1.797e308


def number(x: object) -> float | None:
    """The value as a number, or None if IBKR sent no value."""
    if x is None:
        return None
    try:
        value = float(x)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) and abs(value) < _NO_VALUE else None


def price(x: object) -> float | None:
    """As number(), but IBKR also sends -1 and 0 for "no price"."""
    value = number(x)
    return None if value in (0, -1) else value


def mask_account(a: str) -> str:
    """U1234567 becomes U***4567. Anything that isn't a normal account number is hidden whole."""
    match = re.fullmatch(r"([A-Z]{1,3})(\d+)", a)
    if match is None:
        return "***"
    letters, digits = match.groups()
    return f"{letters}***{digits[-4:] if len(digits) > 4 else ''}"


# Two letters at most, so a futures symbol with its date isn't taken for an account.
_ACCOUNT = re.compile(r"(?<![A-Za-z0-9])[A-Z]{1,2}\d{5,9}(?![A-Za-z0-9])")


def mask_text(text: str, accounts: Iterable[str] = ()) -> str:
    """Mask the given accounts, and anything else that looks like one."""
    for account in accounts:
        if account:
            text = text.replace(account, mask_account(account))
    return _ACCOUNT.sub(lambda m: mask_account(m.group()), text)
