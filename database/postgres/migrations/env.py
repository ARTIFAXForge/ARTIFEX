from __future__ import annotations

import asyncio
import os
from pathlib import Path
import sys
from logging.config import fileConfig

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config

from artifex.core.settings import Settings
from artifex.models import Base
from artifex.storage.postgres import create_postgres_url


config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
_LEGACY_UNMAPPED_TABLES = frozenset(
    {
        "knowledge_documents",
        "knowledge_entities",
        "knowledge_entity_evidence",
        "knowledge_extraction_cache",
        "knowledge_ingestion_jobs",
        "knowledge_relations",
        "knowledge_versions",
    }
)


def include_object(
    object_: object,
    name: str | None,
    type_: str,
    reflected: bool,
    compare_to: object | None,
) -> bool:
    """Retain the read-only legacy knowledge store outside ORM ownership."""

    del compare_to
    table = getattr(object_, "table", None)
    table_name = getattr(table, "name", None)
    return not (
        reflected
        and (
            (type_ == "table" and name in _LEGACY_UNMAPPED_TABLES)
            or table_name in _LEGACY_UNMAPPED_TABLES
        )
    )


def database_url() -> str:
    env_file = os.environ.get("ARTIFEX_ENV_FILE")
    settings = Settings(_env_file=Path(env_file)) if env_file else Settings()
    return create_postgres_url(settings).render_as_string(hide_password=False)


def run_migrations_offline() -> None:
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        include_object=include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: object) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        include_object=include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = database_url()
    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
