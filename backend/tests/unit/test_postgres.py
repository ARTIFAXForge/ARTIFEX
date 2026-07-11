import asyncio
from unittest.mock import patch

from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from artifex.core.settings import Settings
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
    create_postgres_url,
)
from artifex.storage.postgres import database as postgres_database


def postgres_settings() -> Settings:
    return Settings(
        _env_file=None,
        llm_base_url="https://llm.example.com/v1",
        llm_api_key=SecretStr("secret-key"),
        llm_model="example-model",
        llm_timeout_seconds=30.0,
        llm_max_retries=4,
        llm_temperature=0.2,
        postgres_host="db.internal",
        postgres_port=5433,
        postgres_user="user@name",
        postgres_password=SecretStr("p@ss:/word"),
        postgres_db="artifex_db",
    )


def test_create_postgres_url_uses_psycopg_and_encodes_credentials() -> None:
    url = create_postgres_url(postgres_settings())

    assert url.drivername == "postgresql+psycopg"
    assert url.host == "db.internal"
    assert url.port == 5433
    assert url.username == "user@name"
    assert url.password == "p@ss:/word"
    assert url.database == "artifex_db"

    rendered = url.render_as_string(hide_password=False)
    assert "user%40name" in rendered
    assert "p%40ss%3A%2Fword" in rendered
    assert "user@name" not in rendered
    assert "p@ss:/word" not in rendered


def test_create_postgres_engine_returns_configured_async_engine() -> None:
    settings = postgres_settings()

    with patch.object(
        postgres_database,
        "create_async_engine",
        wraps=postgres_database.create_async_engine,
    ) as create_async_engine_spy:
        engine = create_postgres_engine(settings)

    try:
        assert isinstance(engine, AsyncEngine)
        assert engine.url.drivername == "postgresql+psycopg"
        create_async_engine_spy.assert_called_once_with(
            create_postgres_url(settings),
            pool_pre_ping=True,
        )
    finally:
        asyncio.run(engine.dispose())


def test_create_postgres_session_factory_has_safe_defaults() -> None:
    engine = create_postgres_engine(postgres_settings())

    try:
        factory = create_postgres_session_factory(engine)

        assert factory.class_ is AsyncSession
        assert factory.kw["bind"] is engine
        assert factory.kw["expire_on_commit"] is False
    finally:
        asyncio.run(engine.dispose())
