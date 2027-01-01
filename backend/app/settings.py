"""Names and places used across the app."""

from pathlib import Path

# Account data is only ever written under here.
DATA_DIR = Path.home() / "Library" / "Application Support" / "portfolio-terminal"

KEYCHAIN_SERVICE = "portfolio-terminal"
SAVE_SECRETS = "uv run python -m app.secrets"
