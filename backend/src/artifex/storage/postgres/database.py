from sqlalchemy import URL
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from artifex.core.settings import Settings


AsyncSessionFactory = async_sessionmaker[AsyncSession]


def create_postgres_url(settings: Settings) -> URL:
    return URL.create(
        drivername="postgresql+psycopg",
        username=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=settings.postgres_db,
    )


def create_postgres_engine(settings: Settings) -> AsyncEngine:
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
) -> AsyncSessionFactory:
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
