"""Test fixtures.

Each test gets an isolated, empty SQLite database in a tmp directory by
pointing ``VAULT_HOME`` there before the engine is created. Tables are built
from the SQLAlchemy metadata (fast); a separate test exercises the Alembic
migration path end to end.
"""

from __future__ import annotations

import importlib

import pytest


@pytest.fixture
def vault_home(tmp_path, monkeypatch):
    monkeypatch.setenv("VAULT_HOME", str(tmp_path))

    # Reset cached config + engine so they pick up the new VAULT_HOME.
    from vault import config, db

    config.get_settings.cache_clear()
    db.reset_engine()

    yield tmp_path

    db.reset_engine()
    config.get_settings.cache_clear()


@pytest.fixture
def session(vault_home):
    from vault.db import get_engine, get_sessionmaker
    from vault.models import Base

    Base.metadata.create_all(get_engine())
    sess = get_sessionmaker()()
    try:
        yield sess
    finally:
        sess.close()
