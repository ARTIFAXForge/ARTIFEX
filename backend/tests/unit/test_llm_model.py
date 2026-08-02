from __future__ import annotations

import asyncio
from typing import Any

from pydantic_ai.models.ollama import OllamaModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.openrouter import OpenRouterModel
from pydantic_ai.models.zai import ZaiModel
from pydantic_ai.profiles import InlineDefsJsonSchemaTransformer
import pytest

from artifex.core.settings import Settings
from artifex.llm import (
    build_llm_model_settings,
    create_llm_model,
    detect_llm_backend,
    is_alibaba_llm_endpoint,
    is_qwen_model,
)


def make_settings(
    base_url: str,
    model_name: str,
    **overrides: Any,
) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "llm_base_url": base_url,
        "llm_api_key": "secret-key",
        "llm_model": model_name,
        "neo4j_user": "neo4j",
        "neo4j_password": "neo4j-secret",
        "neo4j_db": "neo4j",
        "postgres_user": "artifex",
        "postgres_password": "postgres-secret",
        "postgres_db": "artifex",
    }
    values.update(overrides)
    return Settings(
        **values,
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


@pytest.mark.parametrize(
    ("base_url", "expected"),
    [
        ("https://api.deepseek.com", "deepseek"),
        (
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "alibaba",
        ),
        ("https://api.moonshot.ai/v1", "moonshotai"),
        ("https://openrouter.ai/api/v1", "openrouter"),
        ("https://api.z.ai/api/paas/v4", "zai"),
        ("https://open.bigmodel.cn/api/paas/v4", "zai"),
        ("https://api.siliconflow.cn/v1", "siliconflow"),
        ("https://api.siliconflow.com/v1", "siliconflow"),
        ("https://api.together.ai/v1", "together"),
        ("https://api.together.xyz/v1", "together"),
        ("https://api.fireworks.ai/inference/v1", "fireworks"),
        ("https://api.studio.nebius.com/v1", "nebius"),
        ("https://api.sambanova.ai/v1", "sambanova"),
        ("http://localhost:11434/v1", "ollama"),
        ("http://[::1]:11434/v1", "ollama"),
        ("http://ollama:11434/v1", "ollama"),
        ("https://ollama.com/v1", "ollama"),
        ("https://llm.example.com/v1", "openai"),
    ],
)
def test_detect_llm_backend(base_url: str, expected: str) -> None:
    assert detect_llm_backend(base_url) == expected


@pytest.mark.parametrize(
    ("base_url", "model_name", "expected_type", "expected_system"),
    [
        (
            "https://api.moonshot.ai/v1",
            "kimi-k2.6",
            OpenAIChatModel,
            "moonshotai",
        ),
        (
            "https://openrouter.ai/api/v1",
            "qwen/qwen3.5-32b",
            OpenRouterModel,
            "openrouter",
        ),
        (
            "https://api.z.ai/api/paas/v4",
            "glm-5.2",
            ZaiModel,
            "zai",
        ),
        (
            "https://open.bigmodel.cn/api/paas/v4",
            "glm-5.2",
            ZaiModel,
            "zai",
        ),
        (
            "https://api.siliconflow.cn/v1",
            "Qwen/Qwen3.5-32B",
            OpenAIChatModel,
            "siliconflow",
        ),
        (
            "https://api.together.ai/v1",
            "Qwen/Qwen3.5-32B",
            OpenAIChatModel,
            "together",
        ),
        (
            "https://api.fireworks.ai/inference/v1",
            "accounts/fireworks/models/qwen3-235b-a22b",
            OpenAIChatModel,
            "fireworks",
        ),
        (
            "https://api.studio.nebius.com/v1",
            "Qwen/Qwen3-235B-A22B",
            OpenAIChatModel,
            "nebius",
        ),
        (
            "https://api.sambanova.ai/v1",
            "Qwen3-235B",
            OpenAIChatModel,
            "sambanova",
        ),
        (
            "http://localhost:11434/v1",
            "qwen3.5:9b",
            OllamaModel,
            "ollama",
        ),
    ],
)
def test_create_llm_model_selects_supported_backend(
    base_url: str,
    model_name: str,
    expected_type: type[OpenAIChatModel],
    expected_system: str,
) -> None:
    model, client = create_llm_model(make_settings(base_url, model_name))
    try:
        assert type(model) is expected_type
        assert model.system == expected_system
        assert model.profile["default_structured_output_mode"] == "prompted"
    finally:
        asyncio.run(client.close())


def test_create_llm_model_keeps_together_reasoning_field() -> None:
    model, client = create_llm_model(
        make_settings(
            "https://api.together.ai/v1",
            "moonshotai/Kimi-K2.6",
        )
    )
    try:
        assert model.profile["openai_chat_thinking_field"] == "reasoning"
        assert model.profile["openai_chat_send_back_thinking_parts"] == "field"
    finally:
        asyncio.run(client.close())


def test_create_llm_model_applies_siliconflow_family_profile() -> None:
    model, client = create_llm_model(
        make_settings(
            "https://api.siliconflow.cn/v1",
            "deepseek-ai/DeepSeek-R1",
        )
    )
    try:
        assert model.system == "siliconflow"
        assert model.profile["supports_thinking"] is True
        assert model.profile["thinking_always_enabled"] is True
        assert model.profile["openai_chat_thinking_field"] == "reasoning_content"
        assert model.profile["openai_chat_supports_multiple_system_messages"] is False
        assert model.profile["supports_json_object_output"] is True
    finally:
        asyncio.run(client.close())


@pytest.mark.parametrize(
    "base_url",
    [
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        "https://dashscope-us.aliyuncs.com/compatible-mode/v1",
        ("https://workspace-id.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"),
    ],
)
def test_create_llm_model_uses_alibaba_qwen_compatibility_profile(
    base_url: str,
) -> None:
    model, client = create_llm_model(make_settings(base_url, "qwen3.5-plus"))
    try:
        assert isinstance(model, OpenAIChatModel)
        assert model.system == "alibaba"
        assert model.profile["default_structured_output_mode"] == "prompted"
        assert (
            model.profile["json_schema_transformer"] is InlineDefsJsonSchemaTransformer
        )
        assert model.profile["openai_chat_thinking_field"] == "reasoning_content"
        assert model.profile["openai_supports_strict_tool_definition"] is False
        assert model.profile["openai_supports_tool_choice_required"] is False
    finally:
        asyncio.run(client.close())


def test_create_llm_model_applies_qwen_profile_to_generic_gateway() -> None:
    model, client = create_llm_model(
        make_settings(
            "https://llm.example.com/v1",
            "Qwen/Qwen3-32B",
        )
    )
    try:
        assert isinstance(model, OpenAIChatModel)
        assert model.system == "openai"
        assert model.profile["default_structured_output_mode"] == "prompted"
        assert (
            model.profile["json_schema_transformer"] is InlineDefsJsonSchemaTransformer
        )
        assert model.profile["supports_json_schema_output"] is False
        assert model.profile["supports_json_object_output"] is False
    finally:
        asyncio.run(client.close())


@pytest.mark.parametrize(
    ("model_name", "expected"),
    [
        ("qwen-plus", True),
        ("Qwen/Qwen3-32B", True),
        ("qwq-plus", True),
        ("deepseek-v4-flash", False),
    ],
)
def test_is_qwen_model(model_name: str, expected: bool) -> None:
    assert is_qwen_model(model_name) is expected


def test_alibaba_endpoint_detection_rejects_unrelated_hosts() -> None:
    assert is_alibaba_llm_endpoint(
        "https://workspace-id.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1"
    )
    assert not is_alibaba_llm_endpoint(
        "https://dashscope.aliyuncs.com.example.test/compatible-mode/v1"
    )


@pytest.mark.parametrize(
    "base_url",
    [
        "https://api.moonshot.ai.example.test/v1",
        "https://openrouter.ai.example.test/api/v1",
        "https://open.bigmodel.cn.example.test/api/paas/v4",
        "https://api.siliconflow.cn.example.test/v1",
        "http://localhost:8000/v1",
    ],
)
def test_backend_detection_rejects_lookalike_hosts(base_url: str) -> None:
    assert detect_llm_backend(base_url) == "openai"


def test_build_llm_model_settings_handles_kimi_constraints() -> None:
    kimi_settings = make_settings(
        "https://api.moonshot.ai/v1",
        "kimi-k2.6",
        llm_temperature=0.0,
        llm_thinking_enabled=False,
    )

    assert build_llm_model_settings(kimi_settings) == {
        "extra_body": {"thinking": {"type": "disabled"}},
    }


def test_build_llm_model_settings_handles_always_thinking_kimi() -> None:
    k27_settings = make_settings(
        "https://api.moonshot.ai/v1",
        "kimi-k2.7-code",
        llm_thinking_enabled=True,
    )
    k3_settings = make_settings(
        "https://api.moonshot.ai/v1",
        "kimi-k3",
        llm_thinking_enabled=False,
    )

    assert build_llm_model_settings(k27_settings) == {
        "extra_body": {
            "thinking": {
                "type": "enabled",
                "keep": "all",
            }
        },
    }
    assert build_llm_model_settings(k3_settings) == {}


@pytest.mark.parametrize(
    ("base_url", "model_name", "expected"),
    [
        (
            "https://openrouter.ai/api/v1",
            "qwen/qwen3.5-32b",
            {"temperature": 0.0, "thinking": False},
        ),
        (
            "http://localhost:11434/v1",
            "qwen3.5:9b",
            {"temperature": 0.0, "thinking": False},
        ),
        (
            "https://api.z.ai/api/paas/v4",
            "glm-5.2",
            {"thinking": False},
        ),
        (
            "https://api.together.ai/v1",
            "Qwen/Qwen3.5-32B",
            {
                "temperature": 0.0,
                "extra_body": {"reasoning": {"enabled": False}},
            },
        ),
        (
            "https://api.siliconflow.cn/v1",
            "Qwen/Qwen3-32B",
            {
                "temperature": 0.0,
                "extra_body": {"enable_thinking": False},
            },
        ),
        (
            "https://api.siliconflow.cn/v1",
            "deepseek-ai/DeepSeek-R1",
            {"temperature": 0.0},
        ),
    ],
)
def test_build_llm_model_settings_maps_thinking_parameters(
    base_url: str,
    model_name: str,
    expected: dict[str, Any],
) -> None:
    settings = make_settings(
        base_url,
        model_name,
        llm_thinking_enabled=False,
    )

    assert build_llm_model_settings(settings) == expected
