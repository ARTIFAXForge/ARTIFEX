from __future__ import annotations

import asyncio
import json
from typing import Any
from unittest.mock import MagicMock

import httpx
from langchain_core.runnables.config import var_child_runnable_config
from langgraph.checkpoint.memory import InMemorySaver
from openai import AsyncOpenAI
from pydantic import BaseModel, ConfigDict, ValidationInfo, model_validator
import pytest

from artifex.core.reasoning import ReasoningEffort
from artifex.core.settings import LLMProfileSettings
from artifex.llm import (
    GRAPH_VERSION,
    RUNTIME_VERSION,
    LLMToolDefinition,
    LLMUsageAccumulator,
    OpenAICompatibleRuntime,
    StructuredOutputError,
    StructuredOutputRetry,
    UnsupportedReasoningEffortError,
    build_llm_model_settings,
    create_llm_runtime,
    detect_llm_backend,
    is_alibaba_llm_endpoint,
    is_qwen_model,
    model_reasoning_profile,
    model_request_capabilities,
    structured_output_strategy,
)
from artifex.llm.runtime import MODEL_OVERRIDE_SETTING


class SampleOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str


class ContextOutput(BaseModel):
    value: str

    @model_validator(mode="after")
    def validate_allowed(self, info: ValidationInfo) -> ContextOutput:
        context = info.context if isinstance(info.context, dict) else {}
        if self.value not in context.get("allowed", set()):
            raise ValueError("value 不在运行时 allowlist")
        return self


def make_settings(
    base_url: str,
    model_name: str,
    **overrides: Any,
) -> LLMProfileSettings:
    values: dict[str, Any] = {
        "base_url": base_url,
        "api_key": "secret-key",
        "model": model_name,
        "provider_id": detect_llm_backend(base_url),
        "timeout_seconds": 60,
        "max_retries": 0,
        "temperature": 0,
    }
    for key, value in overrides.items():
        normalized = key.removeprefix("llm_")
        values[normalized] = value
    return LLMProfileSettings(**values)


@pytest.mark.parametrize(
    ("base_url", "expected"),
    [
        ("https://api.deepseek.com", "deepseek"),
        ("https://dashscope.aliyuncs.com/compatible-mode/v1", "alibaba"),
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
        ("https://api.xiaomimimo.com/v1", "openai"),
        ("https://llm.example.com/v1", "openai"),
    ],
)
def test_detect_llm_backend(base_url: str, expected: str) -> None:
    assert detect_llm_backend(base_url) == expected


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


def test_mimo_uses_documented_structured_output_contract() -> None:
    endpoint = "api.xiaomimimo.com"

    assert structured_output_strategy(
        "openai",
        "mimo-v2.5",
        endpoint_hostname=endpoint,
    ) == "json_object"
    assert model_request_capabilities(
        "openai",
        "mimo-v2.5",
        endpoint_hostname=endpoint,
    ).max_tokens_parameter == "max_completion_tokens"


def test_mimo_v25_advertises_documented_reasoning_efforts() -> None:
    profile = model_reasoning_profile(
        make_settings("https://api.xiaomimimo.com/v1", "mimo-v2.5")
    )

    assert profile.supported_efforts == (
        ReasoningEffort.OFF,
        ReasoningEffort.LOW,
        ReasoningEffort.MEDIUM,
        ReasoningEffort.HIGH,
    )


@pytest.mark.parametrize(
    ("effort", "expected_thinking"),
    [
        (ReasoningEffort.OFF, False),
        (ReasoningEffort.LOW, True),
        (ReasoningEffort.MEDIUM, True),
        (ReasoningEffort.HIGH, True),
    ],
)
def test_mimo_v25_maps_reasoning_effort_to_thinking(
    effort: ReasoningEffort,
    expected_thinking: bool,
) -> None:
    settings = make_settings(
        "https://api.xiaomimimo.com/v1",
        "mimo-v2.5",
        llm_reasoning_effort=effort,
    )

    assert build_llm_model_settings(settings) == {
        "temperature": 0.0,
        "thinking": expected_thinking,
    }


def test_mimo_runtime_sends_json_mode_and_completion_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_payload: dict[str, object] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return _completion_response("mimo-v2.5", {"value": "ok"})

    async def run_scenario():
        base_url = "https://api.xiaomimimo.com/v1"
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url=base_url,
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request),
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        settings = make_settings(
            base_url,
            "mimo-v2.5",
            llm_request_max_output_tokens=32768,
        )
        runtime = create_llm_runtime(settings)
        try:
            return await runtime.run(
                output_type=SampleOutput,
                instructions="Return the requested value.",
                prompt="value=ok",
                model_settings=build_llm_model_settings(settings),
            )
        finally:
            await runtime.close()

    result = asyncio.run(run_scenario())

    assert result.output.value == "ok"
    assert request_payload["max_completion_tokens"] == 32768
    assert "max_tokens" not in request_payload
    assert request_payload["response_format"] == {"type": "json_object"}


def test_mimo_runtime_sends_thinking_object_for_reasoning_effort(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_payload: dict[str, object] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return _completion_response("mimo-v2.5", {"value": "ok"})

    async def run_scenario() -> None:
        base_url = "https://api.xiaomimimo.com/v1"
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url=base_url,
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request),
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        settings = make_settings(
            base_url,
            "mimo-v2.5",
            llm_reasoning_effort=ReasoningEffort.MEDIUM,
        )
        runtime = create_llm_runtime(settings)
        try:
            await runtime.run(
                output_type=SampleOutput,
                instructions="Return the requested value.",
                prompt="value=ok",
                model_settings=build_llm_model_settings(settings),
            )
        finally:
            await runtime.close()

    asyncio.run(run_scenario())

    assert request_payload["thinking"] == {"type": "enabled"}
    assert "reasoning_effort" not in request_payload


def test_create_llm_runtime_exposes_project_owned_boundary() -> None:
    runtime = create_llm_runtime(
        make_settings("https://openrouter.ai/api/v1", "qwen/qwen3.5-32b")
    )
    try:
        assert runtime.provider == "openrouter"
        assert runtime.endpoint_hostname == "openrouter.ai"
        assert runtime.model_name == "qwen/qwen3.5-32b"
        assert runtime.output_strategy == "json_object"
        graph = runtime._structured_graph.get_graph()
        assert {"call_model", "validate_output", "repair_output"} <= set(graph.nodes)
    finally:
        asyncio.run(runtime.close())


def test_structured_runtime_does_not_inherit_agent_checkpoint_context() -> None:
    """The transient LLM graph must not use the durable Agent saver."""

    class RejectingInheritedSaver(InMemorySaver):
        async def aget_tuple(self, *args: Any, **kwargs: Any) -> Any:
            raise AssertionError("the transient graph inherited the Agent saver")

    def handle_request(request: httpx.Request) -> httpx.Response:
        del request
        return _completion_response("review-model", {"value": "ok"})

    async def run_scenario() -> str:
        runtime = OpenAICompatibleRuntime(
            AsyncOpenAI(
                api_key="secret-key",
                base_url="https://llm.example.com/v1",
                http_client=httpx.AsyncClient(
                    transport=httpx.MockTransport(handle_request)
                ),
            ),
            model_name="review-model",
            provider="openai-compatible",
            endpoint_hostname="llm.example.com",
            output_strategy="prompted_json",
        )
        token = var_child_runnable_config.set(
            {
                "configurable": {
                    "thread_id": "agent-run",
                    "checkpoint_ns": "run:agent-run:attempt:1",
                    "__pregel_checkpointer": RejectingInheritedSaver(),
                }
            }
        )
        try:
            result = await runtime.run(
                output_type=SampleOutput,
                instructions="Return a value.",
                prompt="value=ok",
            )
            return result.output.value
        finally:
            var_child_runnable_config.reset(token)
            await runtime.close()

    assert asyncio.run(run_scenario()) == "ok"


@pytest.mark.parametrize(
    ("base_url", "expected_strategy"),
    [
        ("http://localhost:11434/v1", "json_object"),
        ("http://ollama:11434/v1", "json_object"),
        ("https://ollama.com/v1", "prompted_json"),
        ("https://api.ollama.com/v1", "prompted_json"),
    ],
)
def test_ollama_cloud_falls_back_to_prompted_json(
    base_url: str,
    expected_strategy: str,
) -> None:
    runtime = create_llm_runtime(make_settings(base_url, "qwen3.5:9b"))
    try:
        assert runtime.output_strategy == expected_strategy
    finally:
        asyncio.run(runtime.close())


def test_regional_openai_o_series_uses_official_request_capabilities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_payload: dict[str, Any] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return _completion_response("o3-mini", {"value": "ok"})

    async def run_scenario() -> None:
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://eu.api.openai.com/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        settings = make_settings(
            "https://eu.api.openai.com/v1",
            "o3-mini",
            llm_thinking_enabled=True,
        )
        runtime = create_llm_runtime(settings)
        try:
            await runtime.run(
                output_type=SampleOutput,
                instructions="Return a value.",
                prompt="value=ok",
                model_settings={
                    **build_llm_model_settings(settings),
                    "max_tokens": 16,
                },
            )
        finally:
            await runtime.close()

    asyncio.run(run_scenario())
    assert request_payload["max_completion_tokens"] == 16
    assert request_payload["reasoning_effort"] == "medium"
    assert "max_tokens" not in request_payload
    assert "temperature" not in request_payload


@pytest.mark.parametrize(
    "base_url",
    [
        "https://eu.api.openai.com.example.test/v1",
        "https://api.openai.com.example.test/v1",
    ],
)
def test_openai_capabilities_reject_lookalike_hosts(base_url: str) -> None:
    runtime = create_llm_runtime(make_settings(base_url, "o3-mini"))
    try:
        assert runtime.request_capabilities.max_tokens_parameter == "max_tokens"
        assert runtime.request_capabilities.reasoning_enabled_by_default is False
    finally:
        asyncio.run(runtime.close())


@pytest.mark.parametrize(
    ("model_name", "expected_request", "absent_request_keys"),
    [
        (
            "gpt-4.1",
            {
                "temperature": 0.0,
                "max_completion_tokens": 16,
            },
            ("max_tokens",),
        ),
        (
            "gpt-5",
            {"max_completion_tokens": 16},
            ("max_tokens", "temperature"),
        ),
        (
            "gpt-5.5",
            {"max_completion_tokens": 16},
            ("max_tokens", "temperature"),
        ),
        (
            "o3-mini",
            {"max_completion_tokens": 16},
            ("max_tokens", "temperature"),
        ),
    ],
)
def test_official_openai_request_capabilities(
    monkeypatch: pytest.MonkeyPatch,
    model_name: str,
    expected_request: dict[str, object],
    absent_request_keys: tuple[str, ...],
) -> None:
    request_payload: dict[str, Any] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return _completion_response(model_name, {"value": "ok"})

    async def run_scenario() -> None:
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://api.openai.com/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        runtime = create_llm_runtime(
            make_settings("https://api.openai.com/v1", model_name)
        )
        try:
            await runtime.run(
                output_type=SampleOutput,
                instructions="Return a value.",
                prompt="value=ok",
                model_settings={"temperature": 0.0, "max_tokens": 16},
            )
        finally:
            await runtime.close()

    asyncio.run(run_scenario())
    for key, value in expected_request.items():
        assert request_payload[key] == value
    for key in absent_request_keys:
        assert key not in request_payload


@pytest.mark.parametrize(
    (
        "model_name",
        "thinking_enabled",
        "expected_reasoning_effort",
        "expects_temperature",
    ),
    [
        ("gpt-4.1", True, None, True),
        ("gpt-5", False, None, False),
        ("gpt-5.4", True, "medium", False),
        ("gpt-5.5", False, "none", True),
    ],
)
def test_official_openai_reasoning_settings(
    monkeypatch: pytest.MonkeyPatch,
    model_name: str,
    thinking_enabled: bool,
    expected_reasoning_effort: str | None,
    expects_temperature: bool,
) -> None:
    request_payload: dict[str, Any] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return _completion_response(model_name, {"value": "ok"})

    async def run_scenario() -> None:
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://api.openai.com/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        settings = make_settings(
            "https://api.openai.com/v1",
            model_name,
            llm_thinking_enabled=thinking_enabled,
        )
        runtime = create_llm_runtime(settings)
        try:
            await runtime.run(
                output_type=SampleOutput,
                instructions="Return a value.",
                prompt="value=ok",
                model_settings=build_llm_model_settings(settings),
            )
        finally:
            await runtime.close()

    asyncio.run(run_scenario())
    assert request_payload.get("reasoning_effort") == expected_reasoning_effort
    assert ("temperature" in request_payload) is expects_temperature
    assert "thinking" not in request_payload


def test_openai_o1_mini_uses_user_prompt_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_payload: dict[str, Any] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return _completion_response("o1-mini", {"value": "ok"})

    async def run_scenario() -> None:
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://api.openai.com/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        runtime = create_llm_runtime(
            make_settings("https://api.openai.com/v1", "o1-mini")
        )
        try:
            await runtime.run(
                output_type=SampleOutput,
                instructions="Return a value.",
                prompt="value=ok",
            )
        finally:
            await runtime.close()

    asyncio.run(run_scenario())
    assert request_payload["messages"][0]["role"] == "user"


def test_model_override_rebinds_official_openai_request_protocol(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_payload: dict[str, Any] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return _completion_response("o1-mini", {"value": "ok"})

    async def run_scenario():
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://api.openai.com/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        runtime = create_llm_runtime(
            make_settings("https://api.openai.com/v1", "gpt-4o")
        )
        try:
            assert runtime.request_capabilities.system_prompt_role == "system"
            return await runtime.run(
                output_type=SampleOutput,
                instructions="Return a value.",
                prompt="value=ok",
                model_settings={
                    MODEL_OVERRIDE_SETTING: "o1-mini",
                    "max_tokens": 16,
                    "temperature": 0.0,
                },
            )
        finally:
            await runtime.close()

    result = asyncio.run(run_scenario())

    assert request_payload["model"] == "o1-mini"
    assert request_payload["messages"][0]["role"] == "user"
    assert request_payload["max_completion_tokens"] == 16
    assert "max_tokens" not in request_payload
    assert "temperature" not in request_payload
    assert result.output_strategy == "prompted_json"
    assert result.raw_response["configured_model"] == "o1-mini"
    assert result.raw_response["output_strategy"] == "prompted_json"


def test_model_override_rebinds_alibaba_structured_output_strategy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_payload: dict[str, Any] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return _completion_response("qwen-plus", {"value": "ok"})

    async def run_scenario():
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        runtime = create_llm_runtime(
            make_settings(
                "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "qwen3.5-plus",
            )
        )
        try:
            assert runtime.output_strategy == "json_object"
            return await runtime.run(
                output_type=SampleOutput,
                instructions="Return a value.",
                prompt="value=ok",
                model_settings={
                    MODEL_OVERRIDE_SETTING: "qwen-plus",
                    "temperature": 0.0,
                },
            )
        finally:
            await runtime.close()

    result = asyncio.run(run_scenario())

    assert request_payload["model"] == "qwen-plus"
    assert "response_format" not in request_payload
    assert result.output_strategy == "prompted_json"
    assert result.raw_response["configured_model"] == "qwen-plus"
    assert result.raw_response["output_strategy"] == "prompted_json"


def test_build_llm_model_settings_handles_kimi_constraints() -> None:
    settings = make_settings(
        "https://api.moonshot.ai/v1",
        "kimi-k2.6",
        llm_temperature=0.0,
        llm_thinking_enabled=False,
    )

    assert build_llm_model_settings(settings) == {
        "extra_body": {"thinking": {"type": "disabled"}},
    }


def test_build_llm_model_settings_includes_frozen_generation_controls() -> None:
    settings = make_settings(
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "qwen3.8-27b",
        llm_temperature=0.0,
        llm_seed=42,
        llm_request_max_output_tokens=16384,
        llm_route_config_version="job-extraction-qwen3.8-27b-seed42-v1",
        llm_thinking_enabled=False,
    )

    assert build_llm_model_settings(settings) == {
        "temperature": 0.0,
        "seed": 42,
        "max_tokens": 16384,
        "extra_body": {"enable_thinking": False},
    }


def test_runtime_uses_configured_request_options_and_runtime_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_payload: dict[str, Any] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return _completion_response("configured-model", "OK")

    async def run_scenario():
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://llm.example.com/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        settings = make_settings(
            "https://llm.example.com/v1",
            "configured-model",
            llm_timeout_seconds=17,
            llm_max_retries=3,
            llm_temperature=0.35,
            llm_request_max_output_tokens=4096,
            llm_request_settings={
                "topP": 0.25,
                "frequencyPenalty": 0.2,
                "responseFormat": {"type": "json_object"},
            },
        )
        runtime = create_llm_runtime(settings)
        try:
            result = await runtime.complete_text("Reply with exactly: OK")
            return result, runtime
        except Exception:
            await runtime.close()
            raise

    result, runtime = asyncio.run(run_scenario())
    try:
        assert result.content == "OK"
        assert runtime.timeout_seconds == 17
        assert runtime.max_retries == 3
        assert request_payload["temperature"] == 0.35
        assert request_payload["top_p"] == 0.25
        assert request_payload["frequency_penalty"] == 0.2
        assert request_payload["response_format"] == {"type": "json_object"}
        assert request_payload["max_tokens"] == 4096
    finally:
        asyncio.run(runtime.close())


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
        "extra_body": {"thinking": {"type": "enabled", "keep": "all"}},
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
        (
            "http://localhost:11434/v1",
            "llama3.2",
            {"temperature": 0.0},
        ),
        (
            "https://api.z.ai/api/paas/v4",
            "glm-4-air",
            {},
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


@pytest.mark.parametrize(
    ("base_url", "model_name", "effort", "expected"),
    [
        (
            "https://api.openai.com/v1",
            "gpt-5.5",
            ReasoningEffort.HIGH,
            {"temperature": 0.0, "reasoning_effort": "high"},
        ),
        (
            "https://api.deepseek.com",
            "deepseek-v4-flash",
            ReasoningEffort.HIGH,
            {
                "temperature": 0.0,
                "reasoning_effort": "high",
                "extra_body": {"thinking": {"type": "enabled"}},
            },
        ),
        (
            "https://api.deepseek.com",
            "deepseek-v4-flash",
            ReasoningEffort.OFF,
            {
                "temperature": 0.0,
                "extra_body": {"thinking": {"type": "disabled"}},
            },
        ),
        (
            "https://openrouter.ai/api/v1",
            "qwen/qwen3.5-32b",
            ReasoningEffort.XHIGH,
            {
                "temperature": 0.0,
                "extra_body": {"reasoning": {"effort": "xhigh"}},
            },
        ),
        (
            "https://openrouter.ai/api/v1",
            "stealth/ox-alpha",
            ReasoningEffort.LOW,
            {
                "temperature": 0.0,
                "extra_body": {"reasoning": {"effort": "low"}},
            },
        ),
        (
            "http://localhost:11434/v1",
            "qwen3.5:9b",
            ReasoningEffort.LOW,
            {
                "temperature": 0.0,
                "extra_body": {"reasoning_effort": "low"},
            },
        ),
        (
            "https://api.z.ai/api/paas/v4",
            "glm-5.2",
            ReasoningEffort.HIGH,
            {"thinking": True},
        ),
        (
            "https://open.bigmodel.cn/api/paas/v4",
            "glm-5.3-flash",
            ReasoningEffort.LOW,
            {"thinking": True, "reasoning_effort": "low"},
        ),
        (
            "https://api.together.ai/v1",
            "openai/gpt-oss-120b",
            ReasoningEffort.MEDIUM,
            {"temperature": 0.0, "reasoning_effort": "medium"},
        ),
        (
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "qwen3.8-max-preview",
            ReasoningEffort.XHIGH,
            {
                "temperature": 0.0,
                "extra_body": {
                    "enable_thinking": True,
                    "reasoning_effort": "xhigh",
                },
            },
        ),
        (
            "https://api.siliconflow.cn/v1",
            "Qwen/Qwen3-32B",
            ReasoningEffort.HIGH,
            {
                "temperature": 0.0,
                "extra_body": {"enable_thinking": True},
            },
        ),
    ],
)
def test_build_llm_model_settings_maps_exact_reasoning_effort(
    base_url: str,
    model_name: str,
    effort: ReasoningEffort,
    expected: dict[str, Any],
) -> None:
    settings = make_settings(
        base_url,
        model_name,
        llm_reasoning_effort=effort,
    )

    assert build_llm_model_settings(settings) == expected


def test_reasoning_effort_takes_precedence_over_legacy_thinking_switch() -> None:
    settings = make_settings(
        "https://api.deepseek.com",
        "deepseek-v4-flash",
        llm_thinking_enabled=False,
        llm_reasoning_effort=ReasoningEffort.MAX,
    )

    assert build_llm_model_settings(settings) == {
        "temperature": 0.0,
        "reasoning_effort": "max",
        "extra_body": {"thinking": {"type": "enabled"}},
    }


def test_model_reasoning_profile_rejects_unsupported_level_without_clamping() -> None:
    settings = make_settings(
        "https://api.deepseek.com",
        "deepseek-v4-flash",
        llm_reasoning_effort=ReasoningEffort.LOW,
    )

    with pytest.raises(
        UnsupportedReasoningEffortError, match="supported: off, high, max"
    ):
        model_reasoning_profile(settings)


def test_glm53_reasoning_profile_requires_an_enabled_effort() -> None:
    settings = make_settings(
        "https://open.bigmodel.cn/api/paas/v4",
        "glm-5.3-flash",
        llm_reasoning_effort=ReasoningEffort.LOW,
    )

    profile = model_reasoning_profile(settings)

    assert profile.supported_efforts == (
        ReasoningEffort.LOW,
        ReasoningEffort.HIGH,
        ReasoningEffort.MAX,
    )
    with pytest.raises(
        UnsupportedReasoningEffortError, match="supported: low, high, max"
    ):
        build_llm_model_settings(settings, reasoning_effort=ReasoningEffort.OFF)


def test_declarative_variants_define_mandatory_reasoning_without_model_hardcoding() -> (
    None
):
    settings = make_settings(
        "https://openrouter.ai/api/v1",
        "vendor/custom-reasoner",
        llm_reasoning_effort=ReasoningEffort.MAX,
        supported_reasoning_efforts=(
            ReasoningEffort.LOW,
            ReasoningEffort.HIGH,
            ReasoningEffort.MAX,
        ),
    )

    profile = model_reasoning_profile(settings)

    assert profile.supported_efforts == (
        ReasoningEffort.LOW,
        ReasoningEffort.HIGH,
        ReasoningEffort.MAX,
    )
    assert build_llm_model_settings(settings) == {
        "temperature": 0.0,
        "extra_body": {"reasoning": {"effort": "max"}},
    }
    with pytest.raises(
        UnsupportedReasoningEffortError, match="supported: low, high, max"
    ):
        build_llm_model_settings(settings, reasoning_effort=ReasoningEffort.OFF)


def test_unknown_openai_compatible_gateway_does_not_guess_reasoning_capability() -> (
    None
):
    settings = make_settings(
        "https://llm.example.com/v1",
        "deepseek-v4-flash",
    )

    profile = model_reasoning_profile(settings)

    assert profile.supported_efforts == ()
    with pytest.raises(UnsupportedReasoningEffortError):
        build_llm_model_settings(
            settings,
            reasoning_effort=ReasoningEffort.HIGH,
        )


@pytest.mark.parametrize(
    ("base_url", "model_name"),
    [
        ("https://openrouter.ai/api/v1", "meta-llama/llama-3.3-70b-instruct"),
        (
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "qwen-plus",
        ),
        ("https://api.together.ai/v1", "meta-llama/Llama-3.3-70B-Instruct"),
        ("https://api.fireworks.ai/inference/v1", "accounts/fireworks/llama-v3"),
        ("https://api.moonshot.ai/v1", "moonshot-v1-128k"),
    ],
)
def test_known_provider_does_not_imply_reasoning_for_unknown_model_family(
    base_url: str,
    model_name: str,
) -> None:
    profile = model_reasoning_profile(make_settings(base_url, model_name))

    assert profile.supported_efforts == ()
    with pytest.raises(UnsupportedReasoningEffortError):
        build_llm_model_settings(
            make_settings(base_url, model_name),
            reasoning_effort=ReasoningEffort.HIGH,
        )


@pytest.mark.parametrize(
    (
        "base_url",
        "model_name",
        "expected_request_values",
        "absent_request_keys",
    ),
    [
        (
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "qwen3.5-plus",
            {
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
                "enable_thinking": False,
            },
            (),
        ),
        (
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "qwen-plus",
            {"temperature": 0.0, "enable_thinking": False},
            ("response_format",),
        ),
        (
            "https://api.moonshot.ai/v1",
            "kimi-k2.6",
            {
                "response_format": {"type": "json_object"},
                "thinking": {"type": "disabled"},
            },
            ("temperature",),
        ),
        (
            "https://open.bigmodel.cn/api/paas/v4",
            "glm-5.2",
            {
                "response_format": {"type": "json_object"},
                "thinking": {"type": "disabled", "clear_thinking": False},
            },
            ("temperature",),
        ),
        (
            "https://openrouter.ai/api/v1",
            "qwen/qwen3.5-32b",
            {
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
                "reasoning": {"effort": "none"},
            },
            (),
        ),
        (
            "http://localhost:11434/v1",
            "qwen3.5:9b",
            {
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
                "reasoning_effort": "none",
            },
            (),
        ),
        (
            "http://localhost:11434/v1",
            "llama3.2",
            {
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
            },
            ("reasoning_effort",),
        ),
        (
            "https://ollama.com/v1",
            "qwen3.5:9b",
            {
                "temperature": 0.0,
                "reasoning_effort": "none",
            },
            ("response_format",),
        ),
        (
            "https://api.z.ai/api/paas/v4",
            "glm-4-air",
            {"response_format": {"type": "json_object"}},
            ("thinking", "reasoning_effort"),
        ),
        (
            "https://api.siliconflow.cn/v1",
            "Qwen/Qwen3-32B",
            {
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
                "enable_thinking": False,
            },
            (),
        ),
        (
            "https://api.together.ai/v1",
            "moonshotai/Kimi-K2.6",
            {
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
                "reasoning": {"enabled": False},
            },
            (),
        ),
        (
            "https://api.fireworks.ai/inference/v1",
            "accounts/fireworks/models/qwen3-235b-a22b",
            {
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
                "thinking": {"type": "disabled"},
            },
            (),
        ),
    ],
)
def test_runtime_preserves_provider_request_contract(
    monkeypatch: pytest.MonkeyPatch,
    base_url: str,
    model_name: str,
    expected_request_values: dict[str, object],
    absent_request_keys: tuple[str, ...],
) -> None:
    request_payload: dict[str, object] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return _completion_response(model_name, {"value": "ok"})

    async def run_scenario():
        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handle_request))
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url=base_url,
            http_client=http_client,
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        settings = make_settings(
            base_url,
            model_name,
            llm_thinking_enabled=False,
        )
        runtime = create_llm_runtime(settings)
        try:
            return await runtime.run(
                output_type=SampleOutput,
                instructions="Return the requested value.",
                prompt="value=ok",
                model_settings=build_llm_model_settings(settings),
            )
        finally:
            await runtime.close()

    result = asyncio.run(run_scenario())

    assert result.output.value == "ok"
    assert result.usage.input_tokens == 12
    assert result.usage.output_tokens == 4
    for key, value in expected_request_values.items():
        assert request_payload[key] == value
    for key in absent_request_keys:
        assert key not in request_payload
    assert "tools" not in request_payload
    assert "tool_choice" not in request_payload
    messages = request_payload["messages"]
    assert isinstance(messages, list)
    assert messages[0]["role"] == "system"
    assert "Always respond with a JSON object" in messages[0]["content"]
    assert "JSON Schema" in messages[0]["content"]


def test_openrouter_enabled_thinking_request_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_payload: dict[str, Any] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return _completion_response("qwen/qwen3.5-32b", {"value": "ok"})

    async def run_scenario() -> None:
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://openrouter.ai/api/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        settings = make_settings(
            "https://openrouter.ai/api/v1",
            "qwen/qwen3.5-32b",
            llm_thinking_enabled=True,
        )
        runtime = create_llm_runtime(settings)
        try:
            await runtime.run(
                output_type=SampleOutput,
                instructions="Return a value.",
                prompt="value=ok",
                model_settings=build_llm_model_settings(settings),
            )
        finally:
            await runtime.close()

    asyncio.run(run_scenario())
    assert request_payload["reasoning"] == {
        "effort": "medium",
        "enabled": True,
    }


@pytest.mark.parametrize(
    ("base_url", "model_name", "effort", "expected_values"),
    [
        (
            "https://api.openai.com/v1",
            "gpt-5.5",
            ReasoningEffort.HIGH,
            {"reasoning_effort": "high"},
        ),
        (
            "https://api.deepseek.com",
            "deepseek-v4-flash",
            ReasoningEffort.MAX,
            {
                "reasoning_effort": "max",
                "thinking": {"type": "enabled"},
            },
        ),
        (
            "https://openrouter.ai/api/v1",
            "qwen/qwen3.5-32b",
            ReasoningEffort.MINIMAL,
            {"reasoning": {"effort": "minimal"}},
        ),
        (
            "http://localhost:11434/v1",
            "qwen3.5:9b",
            ReasoningEffort.HIGH,
            {"reasoning_effort": "high"},
        ),
        (
            "https://api.z.ai/api/paas/v4",
            "glm-5.2",
            ReasoningEffort.HIGH,
            {"thinking": {"type": "enabled", "clear_thinking": False}},
        ),
        (
            "https://open.bigmodel.cn/api/paas/v4",
            "glm-5.3-flash",
            ReasoningEffort.LOW,
            {
                "reasoning_effort": "low",
                "thinking": {"type": "enabled", "clear_thinking": False},
            },
        ),
        (
            "https://api.together.ai/v1",
            "openai/gpt-oss-120b",
            ReasoningEffort.MEDIUM,
            {"reasoning_effort": "medium"},
        ),
        (
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "qwen3.8-max-preview",
            ReasoningEffort.XHIGH,
            {"enable_thinking": True, "reasoning_effort": "xhigh"},
        ),
        (
            "https://api.siliconflow.cn/v1",
            "Qwen/Qwen3-32B",
            ReasoningEffort.HIGH,
            {"enable_thinking": True},
        ),
    ],
)
def test_runtime_sends_exact_reasoning_effort_for_provider(
    monkeypatch: pytest.MonkeyPatch,
    base_url: str,
    model_name: str,
    effort: ReasoningEffort,
    expected_values: dict[str, object],
) -> None:
    request_payload: dict[str, Any] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return _completion_response(model_name, {"value": "ok"})

    async def run_scenario() -> None:
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url=base_url,
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        settings = make_settings(
            base_url,
            model_name,
            llm_reasoning_effort=effort,
        )
        runtime = create_llm_runtime(settings)
        try:
            await runtime.run(
                output_type=SampleOutput,
                instructions="Return a value.",
                prompt="value=ok",
                model_settings=build_llm_model_settings(settings),
            )
        finally:
            await runtime.close()

    asyncio.run(run_scenario())
    for key, value in expected_values.items():
        assert request_payload[key] == value
    if base_url == "https://api.openai.com/v1":
        assert "temperature" not in request_payload


def test_ollama_enabled_thinking_request_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_payload: dict[str, Any] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return _completion_response("qwen3.5:9b", {"value": "ok"})

    async def run_scenario() -> None:
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="http://localhost:11434/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        settings = make_settings(
            "http://localhost:11434/v1",
            "qwen3.5:9b",
            llm_thinking_enabled=True,
        )
        runtime = create_llm_runtime(settings)
        try:
            await runtime.run(
                output_type=SampleOutput,
                instructions="Return a value.",
                prompt="value=ok",
                model_settings=build_llm_model_settings(settings),
            )
        finally:
            await runtime.close()

    asyncio.run(run_scenario())
    assert request_payload["reasoning_effort"] == "medium"


def test_structured_runtime_sends_and_adapts_provider_native_tool_calls() -> None:
    payloads: list[dict[str, Any]] = []

    def handle_request(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        return _native_tool_response(
            model_name="example-model",
            function_name="analysis__read__v1",
            arguments='{"key":"job-1"}',
        )

    async def run_scenario() -> SampleOutput:
        runtime = OpenAICompatibleRuntime(
            AsyncOpenAI(
                api_key="secret-key",
                base_url="https://llm.example.com/v1",
                http_client=httpx.AsyncClient(
                    transport=httpx.MockTransport(handle_request)
                ),
            ),
            model_name="example-model",
            provider="openai-compatible",
            endpoint_hostname="llm.example.com",
            output_strategy="json_object",
        )
        try:
            result = await runtime.run(
                output_type=SampleOutput,
                instructions="Read the requested value.",
                prompt="find job-1",
                tools=(
                    LLMToolDefinition(
                        name="analysis__read__v1",
                        description="Read one bounded analysis projection",
                        input_schema={
                            "type": "object",
                            "properties": {"key": {"type": "string"}},
                            "required": ["key"],
                            "additionalProperties": False,
                        },
                    ),
                ),
                tool_choice="auto",
                tool_call_adapter=lambda calls: {"value": calls[0].arguments["key"]},
            )
            assert result.usage.requests == 1
            return result.output
        finally:
            await runtime.close()

    assert asyncio.run(run_scenario()).value == "job-1"
    assert payloads[0]["tool_choice"] == "auto"
    assert payloads[0]["tools"][0]["function"]["name"] == "analysis__read__v1"
    assert "response_format" not in payloads[0]


def test_structured_runtime_repairs_invalid_native_tool_arguments() -> None:
    payloads: list[dict[str, Any]] = []

    def handle_request(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        if len(payloads) == 1:
            return _native_tool_response(
                model_name="example-model",
                function_name="analysis__read__v1",
                arguments="{invalid-json",
            )
        return _completion_response("example-model", {"value": "repaired"})

    async def run_scenario() -> SampleOutput:
        runtime = OpenAICompatibleRuntime(
            AsyncOpenAI(
                api_key="secret-key",
                base_url="https://llm.example.com/v1",
                http_client=httpx.AsyncClient(
                    transport=httpx.MockTransport(handle_request)
                ),
            ),
            model_name="example-model",
            provider="openai-compatible",
            endpoint_hostname="llm.example.com",
            output_strategy="prompted_json",
        )
        try:
            result = await runtime.run(
                output_type=SampleOutput,
                instructions="Read the requested value.",
                prompt="find job-1",
                retries=1,
                tools=(
                    LLMToolDefinition(
                        name="analysis__read__v1",
                        description="Read one bounded analysis projection",
                        input_schema={"type": "object"},
                    ),
                ),
                tool_call_adapter=lambda calls: {"value": calls[0].arguments["key"]},
            )
            assert result.usage.requests == 2
            return result.output
        finally:
            await runtime.close()

    assert asyncio.run(run_scenario()).value == "repaired"
    assert "JSONDecodeError" in payloads[1]["messages"][-1]["content"]
    assert payloads[1]["messages"][-2]["content"]


def test_structured_runtime_requires_adapter_for_native_tools() -> None:
    async def run_scenario() -> None:
        runtime = OpenAICompatibleRuntime(
            AsyncOpenAI(api_key="secret-key", base_url="https://llm.example.com/v1"),
            model_name="example-model",
            provider="openai-compatible",
            endpoint_hostname="llm.example.com",
            output_strategy="prompted_json",
        )
        try:
            with pytest.raises(ValueError, match="适配器"):
                await runtime.run(
                    output_type=SampleOutput,
                    instructions="Read the requested value.",
                    prompt="find job-1",
                    tools=(
                        LLMToolDefinition(
                            name="analysis__read__v1",
                            description="Read one bounded analysis projection",
                            input_schema={"type": "object"},
                        ),
                    ),
                )
        finally:
            await runtime.close()

    asyncio.run(run_scenario())


def test_langgraph_repairs_context_and_business_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payloads: list[dict[str, Any]] = []
    outputs = iter(({"value": "forbidden"}, {"value": "allowed"}))

    def handle_request(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        return _completion_response("example-model", next(outputs))

    async def run_scenario():
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://llm.example.com/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        runtime = create_llm_runtime(
            make_settings("https://llm.example.com/v1", "example-model")
        )
        try:
            return await runtime.run(
                output_type=ContextOutput,
                instructions="Return one allowed value.",
                prompt="Choose a value.",
                validation_context={"allowed": {"allowed"}},
                output_validator=_reject_unless_allowed,
                retries=1,
            )
        finally:
            await runtime.close()

    result = asyncio.run(run_scenario())

    assert result.output.value == "allowed"
    assert result.usage.requests == 2
    assert result.usage.input_tokens == 24
    assert result.raw_response["attempt"] == 2
    assert result.raw_response["runtime_version"] == RUNTIME_VERSION
    assert result.raw_response["graph_version"] == GRAPH_VERSION
    second_messages = payloads[1]["messages"]
    assert second_messages[-2]["role"] == "assistant"
    assert "failed validation" in second_messages[-1]["content"]
    assert "allowlist" in second_messages[-1]["content"]


@pytest.mark.parametrize(
    ("invalid_content", "finish_reason", "expected_reason"),
    [
        (
            '{"value":"' + ("unfinished output " * 80),
            "length",
            "长度上限",
        ),
        (
            (" ".join(f"loop_token_{index}" for index in range(50)) + " ") * 3,
            "stop",
            "循环输出",
        ),
    ],
)
def test_langgraph_fresh_regenerates_length_or_loop_output(
    invalid_content: str,
    finish_reason: str,
    expected_reason: str,
) -> None:
    payloads: list[dict[str, Any]] = []

    def handle_request(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        if len(payloads) == 1:
            response = _completion_response("example-model", invalid_content)
            body = json.loads(response.content)
            body["choices"][0]["finish_reason"] = finish_reason
            return httpx.Response(200, json=body)
        return _completion_response("example-model", {"value": "regenerated"})

    async def run_scenario():
        runtime = OpenAICompatibleRuntime(
            AsyncOpenAI(
                api_key="secret-key",
                base_url="https://llm.example.com/v1",
                http_client=httpx.AsyncClient(
                    transport=httpx.MockTransport(handle_request)
                ),
            ),
            model_name="example-model",
            provider="openai-compatible",
            endpoint_hostname="llm.example.com",
            output_strategy="prompted_json",
        )
        try:
            return await runtime.run(
                output_type=SampleOutput,
                instructions="Return one value.",
                prompt="value=regenerated",
                regeneration_instructions=(
                    "Rebuild the value from the original input without repeated blocks."
                ),
                retries=1,
                model_settings={"temperature": 0.0, "seed": 42},
            )
        finally:
            await runtime.close()

    result = asyncio.run(run_scenario())

    assert result.output.value == "regenerated"
    assert result.usage.requests == 2
    assert payloads[0]["temperature"] == 0.0
    assert payloads[0]["seed"] == 42
    assert payloads[1]["temperature"] == 0.0
    assert payloads[1]["seed"] == 42
    second_messages = payloads[1]["messages"]
    assert [message["role"] for message in second_messages] == [
        "system",
        "user",
        "user",
    ]
    assert all(message["content"] != invalid_content for message in second_messages)
    assert "Discard the previous response completely" in second_messages[-1]["content"]
    assert "without repeated blocks" in second_messages[-1]["content"]
    assert expected_reason in second_messages[-1]["content"]
    assert result.raw_response["retry"]["mode"] == "regenerate"
    assert result.raw_response["retry"]["strategy"] == (
        "fresh_context_same_decoding_settings"
    )
    assert expected_reason in result.raw_response["retry"]["reason"]
    assert result.raw_response["request_settings"]["temperature"] == 0.0
    assert result.raw_response["request_settings"]["seed"] == 42


def test_langgraph_preserves_decoding_settings_for_each_fresh_regeneration() -> None:
    payloads: list[dict[str, Any]] = []
    loop_content = (" ".join(f"loop_token_{index}" for index in range(50)) + " ") * 3

    def handle_request(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        if len(payloads) < 3:
            return _completion_response("example-model", loop_content)
        return _completion_response("example-model", {"value": "regenerated"})

    async def run_scenario():
        runtime = OpenAICompatibleRuntime(
            AsyncOpenAI(
                api_key="secret-key",
                base_url="https://llm.example.com/v1",
                http_client=httpx.AsyncClient(
                    transport=httpx.MockTransport(handle_request)
                ),
            ),
            model_name="example-model",
            provider="openai-compatible",
            endpoint_hostname="llm.example.com",
            output_strategy="prompted_json",
        )
        try:
            return await runtime.run(
                output_type=SampleOutput,
                instructions="Return one value.",
                prompt="value=regenerated",
                retries=2,
                model_settings={"temperature": 0.0, "seed": 42},
            )
        finally:
            await runtime.close()

    result = asyncio.run(run_scenario())

    assert result.output.value == "regenerated"
    assert result.usage.requests == 3
    assert [payload["temperature"] for payload in payloads] == [0.0, 0.0, 0.0]
    assert [payload["seed"] for payload in payloads] == [42, 42, 42]
    assert all(
        [message["role"] for message in payload["messages"]]
        == ["system", "user", "user"]
        for payload in payloads[1:]
    )


def test_langgraph_preserves_provider_reasoning_on_repair(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payloads: list[dict[str, Any]] = []

    def handle_request(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        value = "forbidden" if len(payloads) == 1 else "allowed"
        response = _completion_response("example-model", {"value": value})
        if len(payloads) == 1:
            body = json.loads(response.content)
            body["choices"][0]["message"]["reasoning_content"] = "reasoning"
            return httpx.Response(200, json=body)
        return response

    async def run_scenario() -> None:
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://llm.example.com/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        runtime = create_llm_runtime(
            make_settings("https://llm.example.com/v1", "example-model")
        )
        try:
            await runtime.run(
                output_type=ContextOutput,
                instructions="Return one allowed value.",
                prompt="Choose a value.",
                validation_context={"allowed": {"allowed"}},
                retries=1,
            )
        finally:
            await runtime.close()

    asyncio.run(run_scenario())
    assert payloads[1]["messages"][-2]["reasoning_content"] == "reasoning"


def test_langgraph_reports_exhausted_repair_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handle_request(request: httpx.Request) -> httpx.Response:
        del request
        return _completion_response("example-model", {"unexpected": True})

    async def run_scenario() -> None:
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://llm.example.com/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        runtime = create_llm_runtime(
            make_settings("https://llm.example.com/v1", "example-model")
        )
        external_usage = LLMUsageAccumulator()
        try:
            with pytest.raises(StructuredOutputError) as raised:
                await runtime.run(
                    output_type=SampleOutput,
                    instructions="Return a value.",
                    prompt="value=ok",
                    retries=1,
                    usage=external_usage,
                )
            assert raised.value.usage.requests == 2
            assert raised.value.raw_response is not None
            assert raised.value.raw_response["attempt"] == 2
            assert external_usage.snapshot().requests == 2
        finally:
            await runtime.close()

    asyncio.run(run_scenario())


def test_langgraph_does_not_repair_unexpected_validator_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_count = 0

    def handle_request(request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        del request
        request_count += 1
        return _completion_response("example-model", {"value": "ok"})

    async def run_scenario() -> None:
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://llm.example.com/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        runtime = create_llm_runtime(
            make_settings("https://llm.example.com/v1", "example-model")
        )
        try:
            with pytest.raises(RuntimeError, match="validator bug"):
                await runtime.run(
                    output_type=SampleOutput,
                    instructions="Return a value.",
                    prompt="value=ok",
                    output_validator=_raise_unexpected_validator_error,
                    retries=2,
                )
        finally:
            await runtime.close()

    asyncio.run(run_scenario())
    assert request_count == 1


def test_runtime_normalizes_cache_usage_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handle_request(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-cache",
                "object": "chat.completion",
                "created": 1,
                "model": "example-model",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": '{"value":"ok"}',
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 5,
                    "total_tokens": 25,
                    "prompt_tokens_details": {
                        "cached_tokens": 12,
                        "cache_write_tokens": 7,
                    },
                    "completion_tokens_details": {"reasoning_tokens": 3},
                },
            },
        )

    async def run_scenario():
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://llm.example.com/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        runtime = create_llm_runtime(
            make_settings("https://llm.example.com/v1", "example-model")
        )
        try:
            return await runtime.run(
                output_type=SampleOutput,
                instructions="Return a value.",
                prompt="value=ok",
            )
        finally:
            await runtime.close()

    result = asyncio.run(run_scenario())

    assert result.usage.cache_read_tokens == 12
    assert result.usage.cache_write_tokens == 7
    assert result.usage.details["prompt_tokens_details.cached_tokens"] == 12
    assert result.usage.details["reasoning_tokens"] == 3


def test_runtime_text_completion_supports_health_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_payload: dict[str, Any] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return _completion_response("actual-model", "OK")

    async def run_scenario():
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://llm.example.com/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        runtime = create_llm_runtime(
            make_settings("https://llm.example.com/v1", "configured-model")
        )
        try:
            return await runtime.complete_text(
                "Reply with exactly: OK",
                model_settings={"max_tokens": 16, "timeout": 10.0},
            )
        finally:
            await runtime.close()

    result = asyncio.run(run_scenario())

    assert result.content == "OK"
    assert result.model_name == "actual-model"
    assert request_payload["max_tokens"] == 16
    assert "response_format" not in request_payload


def test_runtime_model_override_is_routed_but_never_forwarded_as_provider_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_payload: dict[str, Any] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return _completion_response("deepseek-reasoner", "OK")

    async def run_scenario():
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://llm.example.com/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        runtime = create_llm_runtime(
            make_settings("https://llm.example.com/v1", "deepseek-chat")
        )
        try:
            return await runtime.complete_text(
                "Reply with exactly: OK",
                model_settings={MODEL_OVERRIDE_SETTING: "deepseek-reasoner"},
            )
        finally:
            await runtime.close()

    result = asyncio.run(run_scenario())

    assert request_payload["model"] == "deepseek-reasoner"
    assert MODEL_OVERRIDE_SETTING not in json.dumps(request_payload)
    assert result.raw_response["configured_model"] == "deepseek-reasoner"


def test_runtime_sends_and_audits_frozen_generation_controls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_payload: dict[str, Any] = {}

    def handle_request(request: httpx.Request) -> httpx.Response:
        request_payload.update(json.loads(request.content))
        return _completion_response("actual-qwen3.8-27b", {"value": "ok"})

    async def run_scenario():
        client = AsyncOpenAI(
            api_key="secret-key",
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle_request)
            ),
        )
        monkeypatch.setattr(
            "artifex.llm.model.AsyncOpenAI",
            MagicMock(return_value=client),
        )
        settings = make_settings(
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "configured-qwen3.8-27b",
            llm_seed=42,
            llm_request_max_output_tokens=16384,
            llm_route_config_version="job-extraction-qwen3.8-27b-seed42-v1",
            llm_thinking_enabled=False,
        )
        runtime = create_llm_runtime(settings)
        try:
            return await runtime.run(
                output_type=SampleOutput,
                instructions="Return a value.",
                prompt="value=ok",
                model_settings=build_llm_model_settings(settings),
            )
        finally:
            await runtime.close()

    result = asyncio.run(run_scenario())

    assert request_payload["model"] == "configured-qwen3.8-27b"
    assert request_payload["temperature"] == 0.0
    assert request_payload["seed"] == 42
    assert request_payload["max_tokens"] == 16384
    assert request_payload["enable_thinking"] is False
    assert "top_p" not in request_payload
    assert result.raw_response["configured_model"] == "configured-qwen3.8-27b"
    assert result.raw_response["actual_model"] == "actual-qwen3.8-27b"
    assert result.raw_response["request_id"] == "chatcmpl-test"
    assert result.raw_response["route_config_version"] == (
        "job-extraction-qwen3.8-27b-seed42-v1"
    )
    assert result.raw_response["request_settings"] == {
        "temperature": 0.0,
        "seed": 42,
        "max_tokens": 16384,
        "provider_overrides": {"enable_thinking": False},
    }
    assert "secret-key" not in json.dumps(result.raw_response)


def _reject_unless_allowed(output: ContextOutput) -> ContextOutput:
    if output.value != "allowed":
        raise StructuredOutputRetry("value 必须是 allowed")
    return output


def _raise_unexpected_validator_error(output: SampleOutput) -> SampleOutput:
    del output
    raise RuntimeError("validator bug")


def _completion_response(model_name: str, output: object) -> httpx.Response:
    content = output if isinstance(output, str) else json.dumps(output)
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 1,
            "model": model_name,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 12,
                "completion_tokens": 4,
                "total_tokens": 16,
            },
        },
    )


def _native_tool_response(
    *,
    model_name: str,
    function_name: str,
    arguments: str,
) -> httpx.Response:
    response = _completion_response(model_name, "")
    body = json.loads(response.content)
    choice = body["choices"][0]
    choice["message"]["content"] = None
    choice["message"]["tool_calls"] = [
        {
            "id": "call_provider_1",
            "type": "function",
            "function": {"name": function_name, "arguments": arguments},
        }
    ]
    choice["finish_reason"] = "tool_calls"
    return httpx.Response(200, json=body)
