"""Runtime configuration, resolved from the environment with safe defaults.

Everything Vault writes lives under a single directory (``VAULT_HOME``) so the
whole collection can be backed up by copying one folder, per the design
philosophy. Defaults to the current working directory.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

try:  # Load a local .env if present; harmless if python-dotenv is missing.
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover - dotenv is a declared dep, but be defensive
    pass


DEFAULT_PORT = 8420


@dataclass(frozen=True)
class Settings:
    home: Path
    port: int

    @property
    def db_path(self) -> Path:
        return self.home / "vault.db"

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.db_path}"

    @property
    def photos_dir(self) -> Path:
        return self.home / "photos"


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
    return Settings(home=home, port=port)


def ensure_dirs() -> None:
    """Create the data directories if they don't exist yet."""
    settings = get_settings()
    settings.home.mkdir(parents=True, exist_ok=True)
    settings.photos_dir.mkdir(parents=True, exist_ok=True)
