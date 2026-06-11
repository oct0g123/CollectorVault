"""Alembic migration environment for Vault.

The target metadata is Vault's SQLAlchemy ``Base.metadata`` and the database URL
is resolved at runtime from ``VAULT_HOME`` (the same place the app reads it),
so migrations always target the user's real ``vault.db``.
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from vault.config import ensure_dirs, get_settings
from vault.models import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Make sure VAULT_HOME exists, then inject the runtime database URL.
ensure_dirs()
config.set_main_option("sqlalchemy.url", get_settings().database_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,  # SQLite needs batch mode for ALTER
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,  # SQLite needs batch mode for ALTER
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
