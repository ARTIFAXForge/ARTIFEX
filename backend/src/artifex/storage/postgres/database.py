from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC

from pymysql.constants import FIELD_TYPE
from pymysql.converters import conversions, convert_datetime
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from artifex.core.settings import Settings
from artifex.storage.postgres import workspace_scope as _workspace_scope  # noqa: F401
from artifex.storage.postgres.workspace_scope import WORKSPACE_SESSION_KEY


def _utc_datetime(value: str):
    parsed = convert_datetime(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


AsyncSessionFactory = async_sessionmaker[AsyncSession]


def create_mysql_url(settings: Settings) -> URL:
    """Build SQLAlchemy async URL for MySQL 8.4 (aiomysql + utf8mb4)."""
    return URL.create(
        drivername="mysql+aiomysql",
        username=settings.mysql_user,
        password=settings.mysql_password.get_secret_value(),
        host=settings.mysql_host,
        port=settings.mysql_port,
        database=settings.mysql_db,
        query={"charset": "utf8mb4"},
    )


def create_postgres_url(settings: Settings) -> URL:
    if getattr(settings, "db_dialect", "mysql") == "mysql":
        return create_mysql_url(settings)
    return URL.create(
        drivername="postgresql+psycopg",
        username=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=settings.postgres_db,
    )


def create_postgres_conninfo(settings: Settings) -> str:
    """Render a connection URI for non-SQLAlchemy clients."""
    if getattr(settings, "db_dialect", "mysql") == "mysql":
        return create_mysql_url(settings).set(
            drivername="mysql"
        ).render_as_string(hide_password=False)
    return create_postgres_url(settings).set(
        drivername="postgresql"
    ).render_as_string(hide_password=False)


def create_mysql_engine(settings: Settings) -> AsyncEngine:
    return create_async_engine(
        create_mysql_url(settings),
        connect_args={
            "init_command": "SET time_zone = '+00:00'",
            "conv": {
                **conversions,
                FIELD_TYPE.DATETIME: _utc_datetime,
                FIELD_TYPE.TIMESTAMP: _utc_datetime,
            },
        },
        pool_size=settings.mysql_pool_size,
        max_overflow=settings.mysql_max_overflow,
        pool_timeout=settings.mysql_pool_timeout_seconds,
        pool_pre_ping=True,
        pool_recycle=settings.mysql_pool_recycle_seconds,
        hide_parameters=True,
    )


def create_postgres_engine(settings: Settings) -> AsyncEngine:
    """Create the primary relational AsyncEngine (MySQL 8.4 by default)."""
    if getattr(settings, "db_dialect", "mysql") == "mysql":
        return create_mysql_engine(settings)
    return create_async_engine(
        create_postgres_url(settings),
        pool_size=settings.postgres_pool_size,
        max_overflow=settings.postgres_max_overflow,
        pool_timeout=settings.postgres_pool_timeout_seconds,
        pool_pre_ping=True,
        pool_recycle=settings.postgres_pool_recycle_seconds,
        hide_parameters=True,
    )


def create_postgres_session_factory(
    engine: AsyncEngine,
    *,
    workspace_id: str | None = None,
    session_info: Mapping[str, object] | None = None,
) -> AsyncSessionFactory:
    info = dict(session_info or {})
    if workspace_id:
        info[WORKSPACE_SESSION_KEY] = workspace_id
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        info=info or None,
    )
