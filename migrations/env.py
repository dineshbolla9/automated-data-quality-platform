"""Alembic environment. The database URL comes from APP_DATABASE_URL, never from alembic.ini."""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

import dqp.service.models  # noqa: F401  (registers product tables)
import saas_core.models  # noqa: F401  (registers core tables)
from saas_core.db import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def url() -> str:
    value = config.attributes.get("database_url") or os.environ.get("APP_DATABASE_URL")
    if not value:
        raise RuntimeError("Set APP_DATABASE_URL (postgresql+psycopg://...) to run migrations")
    return value


def run_migrations_offline() -> None:
    context.configure(url=url(), target_metadata=target_metadata, literal_binds=True, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
