"""Runtime configuration, resolved from the environment with safe defaults.

Everything Vault writes lives under a single directory (``VAULT_HOME``) so the
whole collection can be backed up by copying one folder, per the design
philosophy. Defaults to the current working directory.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

try:  # Load a local .env if present; harmless if python-dotenv is missing.
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover - dotenv is a declared dep, but be defensive
    pass


DEFAULT_PORT = 8420
DEFAULT_DISCOUNT = Decimal("0.85")


@dataclass(frozen=True)
class Settings:
    home: Path
    port: int
    # eBay Browse API (Session 4). Empty when the owner hasn't set up keys.
    ebay_app_id: str = ""
    ebay_cert_id: str = ""
    ebay_marketplace: str = "EBAY_US"
    ebay_env: str = "production"
    # Asking prices skew high; active-listing estimates are discounted by this.
    value_discount: Decimal = DEFAULT_DISCOUNT
    # BrickLink price-guide API (OAuth 1.0a). Empty when not set up.
    bricklink_consumer_key: str = ""
    bricklink_consumer_secret: str = ""
    bricklink_token: str = ""
    bricklink_token_secret: str = ""
    currency: str = "USD"

    @property
    def db_path(self) -> Path:
        return self.home / "vault.db"

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.db_path}"

    @property
    def photos_dir(self) -> Path:
        return self.home / "photos"

    @property
    def ebay_configured(self) -> bool:
        return bool(self.ebay_app_id and self.ebay_cert_id)

    @property
    def bricklink_configured(self) -> bool:
        return bool(
            self.bricklink_consumer_key and self.bricklink_consumer_secret
            and self.bricklink_token and self.bricklink_token_secret
        )

    @property
    def ebay_oauth_url(self) -> str:
        host = "api.ebay.com" if self.ebay_env == "production" else "api.sandbox.ebay.com"
        return f"https://{host}/identity/v1/oauth2/token"

    @property
    def ebay_browse_url(self) -> str:
        host = "api.ebay.com" if self.ebay_env == "production" else "api.sandbox.ebay.com"
        return f"https://{host}/buy/browse/v1/item_summary/search"


def _resolve_home() -> Path:
    raw = os.environ.get("VAULT_HOME")
    home = Path(raw).expanduser().resolve() if raw else Path.cwd().resolve()
    return home


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return process-wide settings.

    Cached so repeated calls are cheap and consistent. Tests that need a fresh
    value (e.g. after pointing VAULT_HOME at a tmp dir) should call
    ``get_settings.cache_clear()``.
    """
    home = _resolve_home()
    try:
        port = int(os.environ.get("VAULT_PORT", DEFAULT_PORT))
    except ValueError:
        port = DEFAULT_PORT
    try:
        discount = Decimal(os.environ.get("VAULT_VALUE_DISCOUNT", str(DEFAULT_DISCOUNT)))
    except Exception:
        discount = DEFAULT_DISCOUNT
    return Settings(
        home=home,
        port=port,
        ebay_app_id=os.environ.get("EBAY_APP_ID", ""),
        ebay_cert_id=os.environ.get("EBAY_CERT_ID", ""),
        ebay_marketplace=os.environ.get("EBAY_MARKETPLACE", "EBAY_US"),
        ebay_env=os.environ.get("EBAY_ENV", "production"),
        value_discount=discount,
        bricklink_consumer_key=os.environ.get("BRICKLINK_CONSUMER_KEY", ""),
        bricklink_consumer_secret=os.environ.get("BRICKLINK_CONSUMER_SECRET", ""),
        bricklink_token=os.environ.get("BRICKLINK_TOKEN", ""),
        bricklink_token_secret=os.environ.get("BRICKLINK_TOKEN_SECRET", ""),
        currency=os.environ.get("VAULT_CURRENCY", "USD"),
    )


def ensure_dirs() -> None:
    """Create the data directories if they don't exist yet."""
    settings = get_settings()
    settings.home.mkdir(parents=True, exist_ok=True)
    settings.photos_dir.mkdir(parents=True, exist_ok=True)
