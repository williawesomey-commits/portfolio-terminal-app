"""The Flex token and query IDs, kept in the Mac's Keychain.

Run `python -m app.secrets` to save them.
"""

import sys
from collections.abc import Callable
from getpass import getpass

import keyring
import keyring.errors

from app.settings import KEYCHAIN_SERVICE

FLEX_TOKEN = "flex-token"
ACTIVITY_QUERY = "flex-activity-query"
CONFIRMS_QUERY = "flex-confirms-query"


class KeychainError(Exception):
    """The Keychain can't be used. The message is one plain sentence."""


def read(name: str) -> str:
    """The saved value, or an empty string if there is none."""
    try:
        return keyring.get_password(KEYCHAIN_SERVICE, name) or ""
    except keyring.errors.KeyringError:
        pass
    raise KeychainError("The Mac's Keychain is locked or refused access, so allow it and try again.")


def save(name: str, value: str) -> None:
    try:
        keyring.set_password(KEYCHAIN_SERVICE, name, value)
        return
    except keyring.errors.KeyringError:
        pass
    raise KeychainError("The Mac's Keychain did not save this, so unlock it and try again.")


def main(
    ask: Callable[[str], str] = input, ask_hidden: Callable[[str], str] = getpass
) -> int:
    print("These are saved in your Mac's Keychain. Press Return to leave one as it is.")
    token = ask_hidden("Flex token (nothing shows as you paste): ").strip()
    if token:
        save(FLEX_TOKEN, token)
        print("Token saved.")
    for name, label in (
        (ACTIVITY_QUERY, "Query ID of the daily activity report: "),
        (CONFIRMS_QUERY, "Query ID of the trade confirmations report: "),
    ):
        while (answer := ask(label).strip()) and not answer.isdigit():
            print("A query ID is only digits. Look for it under the query's info button.")
        if answer:
            save(name, answer)
            print("Query ID saved.")
    return 0


if __name__ == "__main__":
    # Without a real terminal the token would show on screen as it is typed.
    if not sys.stdin.isatty():
        sys.exit("Run this in a Terminal window, so the token can stay hidden.")
    try:
        sys.exit(main())
    except KeychainError as error:
        sys.exit(str(error))
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nStopped. Anything already marked as saved is kept.")
