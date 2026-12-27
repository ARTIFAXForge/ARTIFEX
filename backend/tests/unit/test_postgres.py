import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from dishka.exceptions import ExitError
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from artifex.core.settings import Settings
from artifex.dashboard.cache import DASHBOARD_CACHE_SESSION_KEY, DashboardCache
from artifex.ioc.container import create_container
from artifex.storage.postgres import (
    AsyncSessionFactory,
    create_postgres_conninfo,
    create_postgres_engine,
    create_postgres_session_factory,
    create_postgres_url,
)
from artifex.storage.postgres import database as postgres_database
from artifex.storage.postgres.workspace_scope import WORKSPACE_SESSION_KEY


def postgres_settings() -> Settings:
    return Settings(
        _env_file=None,
        db_dialect="postgresql",
        neo4j_user="neo4j",
        neo4j_password=SecretStr("neo4j-secret"),
        neo4j_db="neo4j",
        postgres_host="db.internal",
        postgres_port=5433,
        postgres_user="user@name",
        postgres_password=SecretStr("p@ss:/word"),
        postgres_db="artifex_db",
    )


@pytest.fixture
def isolated_settings_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    values = {
        "ARTIFEX_NEO4J_USER": "neo4j",
        "ARTIFEX_NEO4J_PASSWORD": "neo4j-secret",
        "ARTIFEX_NEO4J_DB": "neo4j",
        "ARTIFEX_POSTGRES_HOST": "db.internal",
        "ARTIFEX_POSTGRES_PORT": "5433",
        "ARTIFEX_POSTGRES_USER": "user@name",
        "ARTIFEX_POSTGRES_PASSWORD": "p@ss:/word",
        "ARTIFEX_POSTGRES_DB": "artifex_db",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)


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


def test_create_postgres_conninfo_is_safe_for_direct_psycopg_clients() -> None:
    conninfo = create_postgres_conninfo(postgres_settings())

    assert conninfo.startswith("postgresql://")
    assert "user%40name" in conninfo
    assert "p%40ss%3A%2Fword" in conninfo
    assert "+psycopg" not in conninfo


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
            pool_size=30,
            max_overflow=10,
            pool_timeout=30.0,
            pool_pre_ping=True,
            pool_recycle=1800,
            hide_parameters=True,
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


def test_postgres_session_factory_shares_dashboard_cache_without_scope_leak() -> None:
    engine = create_postgres_engine(postgres_settings())
    cache = DashboardCache()

    async def exercise() -> None:
        factory = create_postgres_session_factory(
            engine,
            workspace_id="ws_team",
            session_info={DASHBOARD_CACHE_SESSION_KEY: cache},
        )
        async with factory() as first, factory() as second:
            assert first.info[DASHBOARD_CACHE_SESSION_KEY] is cache
            assert second.info[DASHBOARD_CACHE_SESSION_KEY] is cache
            assert first.info[WORKSPACE_SESSION_KEY] == "ws_team"
            assert second.info[WORKSPACE_SESSION_KEY] == "ws_team"
            first.info["request_only"] = True
            assert "request_only" not in second.info

    try:
        asyncio.run(exercise())
    finally:
        asyncio.run(engine.dispose())


def test_container_provides_postgres_dependencies_at_their_scopes(
    isolated_settings_environment: None,
) -> None:
    async def resolve_dependencies() -> None:
        container = create_container()
        try:
            engine = await container.get(AsyncEngine)
            session_factory = await container.get(AsyncSessionFactory)

            assert session_factory.kw["bind"] is engine
            async with container() as request_container:
                session = await request_container.get(AsyncSession)
                assert isinstance(session, AsyncSession)
                assert session.bind is engine
        finally:
            await container.close()

    asyncio.run(resolve_dependencies())


def test_request_scope_commits_and_closes_session_on_success(
    isolated_settings_environment: None,
) -> None:
    async def use_session() -> tuple[AsyncMock, AsyncMock, AsyncMock]:
        container = create_container()
        try:
            async with container() as request_container:
                session = await request_container.get(AsyncSession)
                session.commit = AsyncMock()
                session.rollback = AsyncMock()
                session.close = AsyncMock()
            return session.commit, session.rollback, session.close
        finally:
            await container.close()

    commit, rollback, close = asyncio.run(use_session())
    commit.assert_awaited_once_with()
    rollback.assert_not_awaited()
    close.assert_awaited_once_with()


def test_request_scope_rolls_back_and_closes_session_on_consumer_error(
    isolated_settings_environment: None,
) -> None:
    async def use_session() -> tuple[AsyncMock, AsyncMock, AsyncMock]:
        container = create_container()
        try:
            with pytest.raises(RuntimeError, match="consumer failed"):
                async with container() as request_container:
                    session = await request_container.get(AsyncSession)
                    session.commit = AsyncMock()
                    session.rollback = AsyncMock()
                    session.close = AsyncMock()
                    raise RuntimeError("consumer failed")
            return session.commit, session.rollback, session.close
        finally:
            await container.close()

    commit, rollback, close = asyncio.run(use_session())
    commit.assert_not_awaited()
    rollback.assert_awaited_once_with()
    close.assert_awaited_once_with()


def test_request_scope_closes_session_when_commit_fails(
    isolated_settings_environment: None,
) -> None:
    async def use_session() -> tuple[ExitError, AsyncMock, AsyncMock]:
        container = create_container()
        try:
            with pytest.raises(ExitError) as exc_info:
                async with container() as request_container:
                    session = await request_container.get(AsyncSession)
                    session.commit = AsyncMock(
                        side_effect=RuntimeError("commit failed"),
                    )
                    session.close = AsyncMock()
            return exc_info.value, session.commit, session.close
        finally:
            await container.close()

    error, commit, close = asyncio.run(use_session())
    assert len(error.exceptions) == 1
    assert isinstance(error.exceptions[0], RuntimeError)
    assert str(error.exceptions[0]) == "commit failed"
    commit.assert_awaited_once_with()
    close.assert_awaited_once_with()


def test_container_disposes_postgres_engine_on_close(
    isolated_settings_environment: None,
) -> None:
    async def resolve_engine() -> tuple[AsyncEngine, AsyncMock]:
        fake_engine = AsyncMock(spec=AsyncEngine)
        with patch(
            "artifex.ioc.provider.create_postgres_engine",
            return_value=fake_engine,
        ):
            container = create_container()
            engine = await container.get(AsyncEngine)
            await container.close()
        return engine, fake_engine.dispose

    engine, dispose = asyncio.run(resolve_engine())
    assert isinstance(engine, AsyncEngine)
    dispose.assert_awaited_once_with()
