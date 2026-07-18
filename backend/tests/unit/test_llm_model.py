from __future__ import annotations

import asyncio

from pydantic_ai.models.openai import OpenAIChatModel

from artifex.core.settings import Settings
from artifex.llm import create_llm_model


def make_settings(base_url: str, model_name: str) -> Settings:
    return Settings(
        _env_file=None,
        llm_base_url=base_url,
        llm_api_key="secret-key",
        llm_model=model_name,
        neo4j_user="neo4j",
        neo4j_password="neo4j-secret",
        neo4j_db="neo4j",
        postgres_user="artifex",
        postgres_password="postgres-secret",
        postgres_db="artifex",
    )


def test_create_llm_model_uses_deepseek_compatibility_profile() -> None:
    model, client = create_llm_model(
        make_settings("https://api.deepseek.com", "deepseek-v4-flash")
    )
    try:
        assert isinstance(model, OpenAIChatModel)
        assert model.system == "deepseek"
        assert model.profile["openai_supports_tool_choice_required"] is False
        assert model.profile["openai_chat_thinking_field"] == "reasoning_content"
    finally:
        asyncio.run(client.close())


def test_create_llm_model_keeps_generic_openai_compatible_provider() -> None:
    model, client = create_llm_model(
        make_settings("https://llm.example.com/v1", "example-model")
    )
    try:
        assert isinstance(model, OpenAIChatModel)
        assert model.system == "openai"
    finally:
        asyncio.run(client.close())
