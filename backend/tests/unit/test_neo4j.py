import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from dishka.exceptions import ExitError
from neo4j import (
    AsyncDriver,
    AsyncSession as Neo4jAsyncSession,
    AsyncTransaction as Neo4jAsyncTransaction,
)
from pydantic import SecretStr
import pytest

from artifex.core.settings import Settings
from artifex.ioc.container import create_container
from artifex.storage.neo4j import (
    Neo4jSessionFactory,
    create_neo4j_driver,
    create_neo4j_session_factory,
)
from artifex.storage.neo4j import database as neo4j_database


def neo4j_settings() -> Settings:
    return Settings(
        _env_file=None,
        llm_base_url="https://llm.example.com/v1",
        llm_api_key=SecretStr("secret-key"),
        llm_model="example-model",
        neo4j_uri="bolt://graph.internal:7687",
        neo4j_user="user@name",
        neo4j_password=SecretStr("neo4j-secret"),
        neo4j_db="artifex_graph",
        postgres_user="artifex_user",
        postgres_password=SecretStr("postgres-secret"),
        postgres_db="artifex_db",
    )


@pytest.fixture
def isolated_settings_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    values = {
        "ARTIFEX_LLM_BASE_URL": "https://llm.example.com/v1",
        "ARTIFEX_LLM_API_KEY": "secret-key",
        "ARTIFEX_LLM_MODEL": "example-model",
        "ARTIFEX_NEO4J_URI": "bolt://graph.internal:7687",
        "ARTIFEX_NEO4J_USER": "neo4j",
        "ARTIFEX_NEO4J_PASSWORD": "neo4j-secret",
        "ARTIFEX_NEO4J_DB": "artifex_graph",
        "ARTIFEX_POSTGRES_HOST": "db.internal",
        "ARTIFEX_POSTGRES_USER": "artifex_user",
        "ARTIFEX_POSTGRES_PASSWORD": "postgres-secret",
        "ARTIFEX_POSTGRES_DB": "artifex_db",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def neo4j_mocks() -> tuple[
    MagicMock,
    MagicMock,
    MagicMock,
]:
    driver = MagicMock(spec=AsyncDriver)
    driver.close = AsyncMock()
    session = MagicMock(spec=Neo4jAsyncSession)
    session.close = AsyncMock()
    transaction = MagicMock(spec=Neo4jAsyncTransaction)
    transaction.commit = AsyncMock()
    transaction.rollback = AsyncMock()
    transaction.close = AsyncMock()
    session.begin_transaction = AsyncMock(return_value=transaction)
    driver.session.return_value = session
    return driver, session, transaction


def test_create_neo4j_driver_uses_configured_uri_and_auth() -> None:
    driver = MagicMock(spec=AsyncDriver)
    with patch.object(
        neo4j_database.AsyncGraphDatabase,
        "driver",
        return_value=driver,
    ) as create_driver:
        result = create_neo4j_driver(neo4j_settings())

    assert result is driver
    create_driver.assert_called_once_with(
        "bolt://graph.internal:7687",
        auth=("user@name", "neo4j-secret"),
    )


def test_create_neo4j_session_factory_binds_database() -> None:
    driver, session, _transaction = neo4j_mocks()
    factory = create_neo4j_session_factory(driver, neo4j_settings())

    assert factory() is session
    assert factory.database == "artifex_graph"
    driver.session.assert_called_once_with(database="artifex_graph")


def test_request_scope_commits_and_closes_neo4j_transaction_on_success(
    isolated_settings_environment: None,
) -> None:
    async def use_transaction() -> tuple[MagicMock, MagicMock, MagicMock]:
        driver, session, transaction = neo4j_mocks()
        with patch(
            "artifex.ioc.provider.create_neo4j_driver",
            return_value=driver,
        ):
            container = create_container()
            try:
                assert await container.get(AsyncDriver) is driver
                factory = await container.get(Neo4jSessionFactory)
                assert factory.driver is driver
                async with container() as request_container:
                    assert await request_container.get(Neo4jAsyncSession) is session
                    assert (
                        await request_container.get(Neo4jAsyncTransaction)
                        is transaction
                    )
            finally:
                await container.close()
        return driver, session, transaction

    driver, session, transaction = asyncio.run(use_transaction())
    transaction.commit.assert_awaited_once_with()
    transaction.rollback.assert_not_awaited()
    transaction.close.assert_awaited_once_with()
    session.close.assert_awaited_once_with()
    driver.close.assert_awaited_once_with()


def test_request_scope_rolls_back_neo4j_transaction_on_error(
    isolated_settings_environment: None,
) -> None:
    async def use_transaction() -> tuple[MagicMock, MagicMock]:
        driver, session, transaction = neo4j_mocks()
        with patch(
            "artifex.ioc.provider.create_neo4j_driver",
            return_value=driver,
        ):
            container = create_container()
            try:
                with pytest.raises(RuntimeError, match="consumer failed"):
                    async with container() as request_container:
                        await request_container.get(Neo4jAsyncTransaction)
                        raise RuntimeError("consumer failed")
            finally:
                await container.close()
        return session, transaction

    session, transaction = asyncio.run(use_transaction())
    transaction.commit.assert_not_awaited()
    transaction.rollback.assert_awaited_once_with()
    transaction.close.assert_awaited_once_with()
    session.close.assert_awaited_once_with()


def test_request_scope_closes_neo4j_resources_when_commit_fails(
    isolated_settings_environment: None,
) -> None:
    async def use_transaction() -> tuple[ExitError, MagicMock, MagicMock]:
        driver, session, transaction = neo4j_mocks()
        transaction.commit = AsyncMock(side_effect=RuntimeError("commit failed"))
        with patch(
            "artifex.ioc.provider.create_neo4j_driver",
            return_value=driver,
        ):
            container = create_container()
            try:
                with pytest.raises(ExitError) as exc_info:
                    async with container() as request_container:
                        await request_container.get(Neo4jAsyncTransaction)
            finally:
                await container.close()
        return exc_info.value, session, transaction

    error, session, transaction = asyncio.run(use_transaction())
    assert len(error.exceptions) == 1
    assert isinstance(error.exceptions[0], RuntimeError)
    assert str(error.exceptions[0]) == "commit failed"
    transaction.commit.assert_awaited_once_with()
    transaction.close.assert_awaited_once_with()
    session.close.assert_awaited_once_with()
