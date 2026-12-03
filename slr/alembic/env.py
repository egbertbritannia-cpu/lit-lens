from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.db import Base, _ensure_sqlite_parent_dir, normalize_database_url
from app.models import (  # noqa: F401
    ImportBatch,
    LibraryPdfVersion,
    LibraryRecord,
    ModuleJob,
    Paper,
    PaperSource,
    Project,
    ProjectPaperLink,
    SearchRun,
)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

db_url_override = os.getenv("DATABASE_URL")
if os.getenv("LITLENS_ENV_FILE"):
    from app.config import Settings
    db_url_override = Settings(_env_file=os.environ["LITLENS_ENV_FILE"]).database_url
if db_url_override:
    config.set_main_option("sqlalchemy.url", normalize_database_url(db_url_override).replace("%", "%%"))

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section, {})
    url = section.get("sqlalchemy.url") or config.get_main_option("sqlalchemy.url")
    if url:
        _ensure_sqlite_parent_dir(url)
    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
