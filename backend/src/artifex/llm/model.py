"""Configuration and factory for the LangGraph structured LLM runtime."""

from __future__ import annotations

from typing import Any, Literal
from urllib.parse import urlparse

from openai import AsyncOpenAI

from artifex.core.settings import Settings
from artifex.llm.runtime import (
    ModelRequestCapabilities,
    OpenAICompatibleRuntime,
    OutputStrategy,
)


LLMBackend = Literal[
    "alibaba",
    "deepseek",
    "fireworks",
    "moonshotai",
    "nebius",
    "ollama",
    "openai",
    "openrouter",
    "sambanova",
    "siliconflow",
    "together",
    "zai",
]

_JSON_OBJECT_BACKENDS: frozenset[LLMBackend] = frozenset(
    {
        "deepseek",
        "fireworks",
        "moonshotai",
        "nebius",
        "openrouter",
        "sambanova",
        "siliconflow",
        "together",
        "zai",
    }
)

_OPENAI_REASONING_SUPPORT: tuple[
    tuple[str, tuple[bool, bool]],
    ...,
] = (
    ("gpt-5.6", (True, True)),
    ("gpt-5.5-pro", (True, False)),
    ("gpt-5.5", (True, True)),
    ("gpt-5.4-pro", (True, False)),
    ("gpt-5.4", (False, True)),
    ("gpt-5.3-chat", (True, False)),
    ("gpt-5.3", (False, True)),
    ("gpt-5.2-pro", (True, False)),
    ("gpt-5.2-chat", (True, False)),
    ("gpt-5.2", (False, True)),
    ("gpt-5.1-codex", (True, False)),
    ("gpt-5.1-chat", (True, False)),
    ("gpt-5.1", (False, True)),
    ("gpt-5-chat", (False, False)),
    ("gpt-5", (True, False)),
    ("o", (True, False)),
)


def _endpoint_hostname(base_url: str) -> str:
    return (urlparse(base_url).hostname or "").lower().rstrip(".")


def _is_official_openai_hostname(hostname: str) -> bool:
    """Match OpenAI's global and regional API hosts on a DNS boundary."""
    normalized_hostname = hostname.lower().rstrip(".")
    return normalized_hostname == "api.openai.com" or normalized_hostname.endswith(
        ".api.openai.com"
    )


def _is_ollama_cloud_hostname(hostname: str) -> bool:
    normalized_hostname = hostname.lower().rstrip(".")
    return normalized_hostname == "ollama.com" or normalized_hostname.endswith(
        ".ollama.com"
    )


def is_alibaba_llm_endpoint(base_url: str) -> bool:
    """Return whether an OpenAI-compatible endpoint is Alibaba Model Studio."""
    hostname = _endpoint_hostname(base_url)
    return (
        hostname == "dashscope.aliyuncs.com"
        or (hostname.startswith("dashscope-") and hostname.endswith(".aliyuncs.com"))
        or hostname.endswith(".maas.aliyuncs.com")
    )


def detect_llm_backend(base_url: str) -> LLMBackend:
    """Detect a supported LLM backend from an OpenAI-compatible base URL."""
    parsed_url = urlparse(base_url)
    hostname = _endpoint_hostname(base_url)

    if hostname == "api.deepseek.com":
        return "deepseek"
    if is_alibaba_llm_endpoint(base_url):
        return "alibaba"
    if hostname == "api.moonshot.ai":
        return "moonshotai"
    if hostname == "openrouter.ai":
        return "openrouter"
    if hostname in {"api.z.ai", "open.bigmodel.cn"}:
        return "zai"
    if hostname in {"api.siliconflow.cn", "api.siliconflow.com"}:
        return "siliconflow"
    if hostname in {"api.together.ai", "api.together.xyz"}:
        return "together"
    if hostname == "api.fireworks.ai":
        return "fireworks"
    if hostname == "api.studio.nebius.com":
        return "nebius"
    if hostname == "api.sambanova.ai":
        return "sambanova"

    try:
        port = parsed_url.port
    except ValueError:
        port = None
    is_local_ollama = (
        hostname
        in {
            "localhost",
            "127.0.0.1",
            "::1",
            "host.docker.internal",
        }
        and port == 11434
    )
    if (
        hostname == "ollama"
        or is_local_ollama
        or hostname == "ollama.com"
        or hostname.endswith(".ollama.com")
    ):
        return "ollama"

    return "openai"


def is_qwen_model(model_name: str) -> bool:
    """Return whether a configured model name belongs to the Qwen family."""
    normalized_name = model_name.rsplit("/", maxsplit=1)[-1].lower()
    return normalized_name.startswith(("qwen", "qwq"))


def structured_output_strategy(
    backend: LLMBackend,
    model_name: str,
    *,
    endpoint_hostname: str | None = None,
) -> OutputStrategy:
    """Select only output modes known to work on the configured backend."""
    if backend == "ollama":
        if endpoint_hostname and _is_ollama_cloud_hostname(endpoint_hostname):
            return "prompted_json"
        return "json_object"
    if backend in _JSON_OBJECT_BACKENDS:
        return "json_object"
    if backend == "alibaba" and model_name.lower().startswith("qwen3.5"):
        return "json_object"
    return "prompted_json"


def model_request_capabilities(
    backend: LLMBackend,
    model_name: str,
    *,
    endpoint_hostname: str | None = None,
) -> ModelRequestCapabilities:
    """Resolve the explicit request contract for a provider/model pair."""
    if backend != "openai" or not _is_official_openai_hostname(
        endpoint_hostname or ""
    ):
        return ModelRequestCapabilities()
    normalized_name = model_name.rsplit("/", maxsplit=1)[-1].lower()
    reasoning_enabled_by_default, reasoning_can_be_disabled = next(
        (
            support
            for prefix, support in _OPENAI_REASONING_SUPPORT
            if normalized_name.startswith(prefix)
        ),
        (False, False),
    )
    return ModelRequestCapabilities(
        max_tokens_parameter="max_completion_tokens",
        reasoning_enabled_by_default=reasoning_enabled_by_default,
        reasoning_can_be_disabled=reasoning_can_be_disabled,
        reasoning_effort_parameter=True,
        system_prompt_role=(
            "user" if normalized_name.startswith("o1-mini") else "system"
        ),
    )


def _uses_fixed_kimi_temperature(
    backend: LLMBackend,
    model_name: str,
) -> bool:
    normalized_name = model_name.rsplit("/", maxsplit=1)[-1].lower()
    return backend == "moonshotai" and normalized_name.startswith(
        ("kimi-k2.5", "kimi-k2.6", "kimi-k2.7", "kimi-k3")
    )


def _thinking_model_settings(
    backend: LLMBackend,
    model_name: str,
    enabled: bool,
) -> dict[str, Any]:
    normalized_name = model_name.rsplit("/", maxsplit=1)[-1].lower()

    if backend == "alibaba":
        return {"extra_body": {"enable_thinking": enabled}}
    if backend == "openrouter":
        return {"thinking": enabled}
    if backend == "ollama":
        return (
            {"thinking": enabled}
            if normalized_name.startswith(("deepseek-r1", "gpt-oss", "qwen3", "qwq"))
            else {}
        )
    if backend == "zai":
        return (
            {"thinking": enabled}
            if normalized_name.startswith(("glm-5", "glm-4.7", "glm-4.6", "glm-4.5"))
            else {}
        )
    if backend == "together":
        return {"extra_body": {"reasoning": {"enabled": enabled}}}
    if backend == "siliconflow":
        normalized_model_name = model_name.lower()
        if normalized_model_name.startswith("deepseek-ai/deepseek-r1"):
            return {}
        supports_toggle = normalized_model_name.startswith(
            (
                "deepseek-ai/deepseek-v3.1",
                "deepseek-ai/deepseek-v3.2",
                "qwen/qwen3",
                "tencent/hunyuan-a13b",
                "zai-org/glm-",
            )
        )
        return {"extra_body": {"enable_thinking": enabled}} if supports_toggle else {}
    if backend == "moonshotai":
        if normalized_name.startswith("kimi-k3"):
            return {}
        if normalized_name.startswith("kimi-k2.7"):
            if not enabled:
                return {}
            return {
                "extra_body": {
                    "thinking": {
                        "type": "enabled",
                        "keep": "all",
                    }
                }
            }

    return {
        "extra_body": {
            "thinking": {
                "type": "enabled" if enabled else "disabled",
            }
        }
    }


def build_llm_model_settings(
    settings: Settings,
    *,
    temperature: float | None = None,
) -> dict[str, Any]:
    """Build request settings while honoring backend-specific constraints."""
    backend = detect_llm_backend(settings.llm_base_url)
    resolved_temperature = (
        settings.llm_temperature if temperature is None else temperature
    )
    model_settings: dict[str, Any] = {}

    if not _uses_fixed_kimi_temperature(backend, settings.llm_model) and not (
        backend == "zai" and resolved_temperature == 0
    ):
        model_settings["temperature"] = resolved_temperature

    if settings.llm_thinking_enabled is not None:
        if (
            backend == "openai"
            and _is_official_openai_hostname(
                _endpoint_hostname(settings.llm_base_url)
            )
        ):
            model_settings["thinking"] = settings.llm_thinking_enabled
        else:
            model_settings.update(
                _thinking_model_settings(
                    backend,
                    settings.llm_model,
                    settings.llm_thinking_enabled,
                )
            )

    return model_settings


def create_llm_runtime(settings: Settings) -> OpenAICompatibleRuntime:
    """Create the application-scoped LangGraph LLM runtime."""
    client = AsyncOpenAI(
        api_key=settings.llm_api_key.get_secret_value(),
        base_url=settings.llm_base_url,
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
    )
    backend = detect_llm_backend(settings.llm_base_url)
    endpoint_hostname = _endpoint_hostname(settings.llm_base_url) or "openai-compatible"
    return OpenAICompatibleRuntime(
        client,
        model_name=settings.llm_model,
        provider=backend,
        endpoint_hostname=endpoint_hostname,
        output_strategy=structured_output_strategy(
            backend,
            settings.llm_model,
            endpoint_hostname=endpoint_hostname,
        ),
        request_capabilities=model_request_capabilities(
            backend,
            settings.llm_model,
            endpoint_hostname=endpoint_hostname,
        ),
    )


__all__ = [
    "LLMBackend",
    "build_llm_model_settings",
    "create_llm_runtime",
    "detect_llm_backend",
    "is_alibaba_llm_endpoint",
    "is_qwen_model",
    "model_request_capabilities",
    "structured_output_strategy",
]
