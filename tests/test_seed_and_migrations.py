"""End-to-end checks: the Alembic migration builds the schema, and the seed
script populates it."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select, inspect

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_alembic_upgrade_creates_all_tables(vault_home, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from vault.db import get_engine

    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    command.upgrade(cfg, "head")

    tables = set(inspect(get_engine()).get_table_names())
    expected = {
        "items", "card_details", "lego_details", "train_details",
        "photos", "valuations", "tags", "item_tags", "alembic_version",
    }
    assert expected.issubset(tables)


def test_seed_populates_thirty_items(session):
    # `session` fixture already created tables via metadata.
    from vault.models import Category, Item
    from vault.seed import seed

    added = seed()
    assert added == 30

    counts = dict(
        session.execute(
            select(Item.category, func.count(Item.id)).group_by(Item.category)
        ).all()
    )
    assert counts[Category.sports_card] == 10
    assert counts[Category.lego] == 10
    assert counts[Category.train] == 10


def test_seed_refuses_nonempty_db_without_force(session):
    from vault.seed import seed

    seed()
    with pytest.raises(SystemExit):
        seed()
    # --force allows re-seeding.
    assert seed(force=True) == 30
