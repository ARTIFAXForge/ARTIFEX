import asyncio

import pytest

from artifex.core.settings import Settings
from artifex.ioc.container import create_container


def test_container_provides_application_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ARTIFEX_LLM_BASE_URL", "https://llm.example.com/v1")
    monkeypatch.setenv("ARTIFEX_LLM_API_KEY", "secret-key")
    monkeypatch.setenv("ARTIFEX_LLM_MODEL", "example-model")
    monkeypatch.setenv("ARTIFEX_NEO4J_USER", "neo4j")
    monkeypatch.setenv("ARTIFEX_NEO4J_PASSWORD", "neo4j-secret")
    monkeypatch.setenv("ARTIFEX_NEO4J_DB", "neo4j")
    monkeypatch.setenv("ARTIFEX_POSTGRES_HOST", "localhost")
    monkeypatch.setenv("ARTIFEX_POSTGRES_PORT", "5432")
    monkeypatch.setenv("ARTIFEX_POSTGRES_USER", "artifex_user")
    monkeypatch.setenv("ARTIFEX_POSTGRES_PASSWORD", "postgres-secret")
    monkeypatch.setenv("ARTIFEX_POSTGRES_DB", "artifex_db")

    async def resolve_settings() -> Settings:
        container = create_container()
        try:
            return await container.get(Settings)
        finally:
            await container.close()

    settings = asyncio.run(resolve_settings())
    assert settings.llm_model == "example-model"
