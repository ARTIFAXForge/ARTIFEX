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

    async def resolve_settings() -> Settings:
        container = create_container()
        try:
            return await container.get(Settings)
        finally:
            await container.close()

    settings = asyncio.run(resolve_settings())
    assert settings.llm_model == "example-model"
