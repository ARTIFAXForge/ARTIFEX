"""Configuration and factory for the LangGraph structured LLM runtime."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlparse

from openai import AsyncOpenAI, DefaultAsyncHttpxClient

from artifex.core.settings import (
    LLMProfileSettings,
    LLMScenarioName,
    Settings,
)
from artifex.core.reasoning import ReasoningEffort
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

LLM_JOB_EXTRACTION_COMPONENT = "llm.job_extraction"
LLM_JOB_QUALITY_COMPONENT = "llm.job_quality"
LLM_RESUME_EXTRACTION_COMPONENT = "llm.resume_extraction"
LLM_SKILL_PAIR_REVIEW_COMPONENT = "llm.skill_pair_review"
LLM_AGENT_PLANNER_COMPONENT = "llm.agent_planner"
LLM_SOURCE_PROFILE_COMPONENT = "llm.source_profile"
LLM_JOB_STATUS_COMPONENT = "llm.job_status"
LLM_EVOLUTION_CONTEXT_COMPONENT = "llm.evolution_context"

_CONFIG_REQUEST_OPTION_ALIASES: dict[str, str] = {
    "topP": "top_p",
    "top_p": "top_p",
    "frequencyPenalty": "frequency_penalty",
    "frequency_penalty": "frequency_penalty",
    "presencePenalty": "presence_penalty",
    "presence_penalty": "presence_penalty",
    "logitBias": "logit_bias",
    "logit_bias": "logit_bias",
    "logprobs": "logprobs",
    "topLogprobs": "top_logprobs",
    "top_logprobs": "top_logprobs",
    "n": "n",
    "stop": "stop",
    "user": "user",
    "parallelToolCalls": "parallel_tool_calls",
    "parallel_tool_calls": "parallel_tool_calls",
    "responseFormat": "response_format",
    "response_format": "response_format",
    "toolChoice": "tool_choice",
    "tool_choice": "tool_choice",
    "serviceTier": "service_tier",
    "service_tier": "service_tier",
}
_CONFIG_CONTROL_KEYS = frozenset(
    {
        "baseURL",
        "baseUrl",
        "timeoutSeconds",
        "timeout",
        "maxRetries",
        "max_retries",
        "temperature",
        "seed",
        "requestMaxOutputTokens",
        "request_max_output_tokens",
        "maxTokens",
        "max_tokens",
        "maxCompletionTokens",
        "max_completion_tokens",
        "maxOutputTokens",
        "max_output_tokens",
        "routeConfigVersion",
        "route_config_version",
        "thinkingEnabled",
        "thinking_enabled",
        "reasoningEffort",
        "reasoning_effort",
    }
)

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

_FULL_REASONING_EFFORTS = tuple(ReasoningEffort)
_STANDARD_REASONING_EFFORTS = (
    ReasoningEffort.OFF,
    ReasoningEffort.LOW,
    ReasoningEffort.MEDIUM,
    ReasoningEffort.HIGH,
)
_TOGGLE_REASONING_EFFORTS = (
    ReasoningEffort.OFF,
    ReasoningEffort.HIGH,
)
_ZAI_GLM5_REASONING_EFFORTS = (
    ReasoningEffort.OFF,
    ReasoningEffort.HIGH,
    ReasoningEffort.MAX,
)
_DEEPSEEK_REASONING_EFFORTS = (
    ReasoningEffort.OFF,
    ReasoningEffort.HIGH,
    ReasoningEffort.MAX,
)
_MIMO_REASONING_EFFORTS = (
    ReasoningEffort.OFF,
    ReasoningEffort.LOW,
    ReasoningEffort.MEDIUM,
    ReasoningEffort.HIGH,
)
_ZAI_GLM53_REASONING_EFFORTS = (
    ReasoningEffort.LOW,
    ReasoningEffort.HIGH,
    ReasoningEffort.MAX,
)
_REASONING_OVERRIDE_UNSET = object()


class UnsupportedReasoningEffortError(ValueError):
    """The exact Provider/model does not advertise the requested level."""

    def __init__(
        self,
        *,
        backend: LLMBackend,
        model_name: str,
        effort: ReasoningEffort,
        supported_efforts: tuple[ReasoningEffort, ...],
    ) -> None:
        supported = ", ".join(item.value for item in supported_efforts) or "none"
        super().__init__(
            f"{backend} model {model_name!r} does not support reasoning effort "
            f"{effort.value!r}; supported: {supported}"
        )
        self.backend = backend
        self.model_name = model_name
        self.effort = effort
        self.supported_efforts = supported_efforts


@dataclass(frozen=True, slots=True)
class ModelReasoningProfile:
    """Exact reasoning capability snapshot for one configured model route."""

    backend: LLMBackend
    model_name: str
    supported_efforts: tuple[ReasoningEffort, ...]
    default_effort: ReasoningEffort | None

    def resolve(
        self,
        requested_effort: ReasoningEffort | None,
    ) -> ReasoningEffort | None:
        effective = (
            requested_effort if requested_effort is not None else self.default_effort
        )
        if effective is not None and effective not in self.supported_efforts:
            raise UnsupportedReasoningEffortError(
                backend=self.backend,
                model_name=self.model_name,
                effort=effective,
                supported_efforts=self.supported_efforts,
            )
        return effective


def _endpoint_hostname(base_url: str) -> str:
    return (urlparse(base_url).hostname or "").lower().rstrip(".")


def _is_mimo_hostname(hostname: str) -> bool:
    """Match Xiaomi MiMo API hosts on a DNS boundary."""
    normalized_hostname = hostname.lower().rstrip(".")
    return normalized_hostname == "api.xiaomimimo.com" or normalized_hostname.endswith(
        ".api.xiaomimimo.com"
    )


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
    normalized_model_name = model_name.rsplit("/", maxsplit=1)[-1].lower()
    if _is_mimo_hostname(endpoint_hostname or "") and normalized_model_name.startswith(
        "mimo-v2.5"
    ):
        return "json_object"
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
    normalized_endpoint_hostname = endpoint_hostname or ""
    if backend != "openai":
        return ModelRequestCapabilities()
    if _is_mimo_hostname(normalized_endpoint_hostname):
        return ModelRequestCapabilities(max_tokens_parameter="max_completion_tokens")
    if not _is_official_openai_hostname(normalized_endpoint_hostname):
        return ModelRequestCapabilities()
    normalized_name = model_name.rsplit("/", maxsplit=1)[-1].lower()
    reasoning_enabled_by_default, reasoning_can_be_disabled = _openai_reasoning_support(
        normalized_name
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


def _openai_reasoning_support(model_name: str) -> tuple[bool, bool]:
    normalized_name = model_name.rsplit("/", maxsplit=1)[-1].lower()
    return next(
        (
            support
            for prefix, support in _OPENAI_REASONING_SUPPORT
            if normalized_name.startswith(prefix)
        ),
        (False, False),
    )


def model_reasoning_profile(
    settings: Settings | LLMProfileSettings,
    *,
    scenario: LLMScenarioName | None = None,
) -> ModelReasoningProfile:
    """Resolve exact selectable levels for the configured Provider/model.

    Like DeepSeek Harness, this advertises an explicit subset and rejects
    unsupported requests instead of silently clamping them.
    """

    config = resolve_llm_profile(settings, scenario)
    backend = detect_llm_backend(config.base_url)
    supported_efforts = _resolved_reasoning_efforts(
        config,
        backend=backend,
        endpoint_hostname=_endpoint_hostname(config.base_url),
    )
    resolved = ModelReasoningProfile(
        backend=backend,
        model_name=config.model,
        supported_efforts=supported_efforts,
        default_effort=config.reasoning_effort,
    )
    resolved.resolve(None)
    return resolved


def _supported_reasoning_efforts(
    backend: LLMBackend,
    model_name: str,
    *,
    endpoint_hostname: str,
) -> tuple[ReasoningEffort, ...]:
    normalized_name = model_name.rsplit("/", maxsplit=1)[-1].lower()
    normalized_model = model_name.lower()

    if backend == "deepseek":
        return _DEEPSEEK_REASONING_EFFORTS
    if backend == "openrouter":
        return (
            _FULL_REASONING_EFFORTS
            if _is_known_reasoning_model(normalized_model)
            else ()
        )
    if backend == "openai" and _is_official_openai_hostname(endpoint_hostname):
        enabled_by_default, can_disable = _openai_reasoning_support(normalized_name)
        if not enabled_by_default and not can_disable:
            return ()
        if "-pro" in normalized_name:
            return (ReasoningEffort.HIGH,)
        efforts = (
            ReasoningEffort.LOW,
            ReasoningEffort.MEDIUM,
            ReasoningEffort.HIGH,
        )
        return (ReasoningEffort.OFF, *efforts) if can_disable else efforts
    if (
        backend == "openai"
        and _is_mimo_hostname(endpoint_hostname)
        and normalized_name.startswith("mimo-v2.5")
    ):
        return _MIMO_REASONING_EFFORTS
    if backend == "ollama":
        return (
            _STANDARD_REASONING_EFFORTS
            if normalized_name.startswith(("deepseek-r1", "gpt-oss", "qwen3", "qwq"))
            else ()
        )
    if backend == "zai":
        if normalized_name.startswith("glm-5.3"):
            return _ZAI_GLM53_REASONING_EFFORTS
        return (
            _ZAI_GLM5_REASONING_EFFORTS
            if normalized_name.startswith("glm-5")
            else _TOGGLE_REASONING_EFFORTS
            if normalized_name.startswith(("glm-4.7", "glm-4.6", "glm-4.5"))
            else ()
        )
    if backend == "alibaba":
        if normalized_name.startswith("qwen3.8-max"):
            return (
                ReasoningEffort.OFF,
                ReasoningEffort.LOW,
                ReasoningEffort.MEDIUM,
                ReasoningEffort.XHIGH,
            )
        if normalized_name.startswith(("deepseek-v4", "glm-5", "kimi-k3")):
            return _DEEPSEEK_REASONING_EFFORTS
        return (
            _TOGGLE_REASONING_EFFORTS
            if normalized_name.startswith(("qwen3", "qwq", "deepseek", "glm-", "kimi-"))
            else ()
        )
    if backend == "together":
        if "gpt-oss" in normalized_model:
            return (
                ReasoningEffort.LOW,
                ReasoningEffort.MEDIUM,
                ReasoningEffort.HIGH,
            )
        if "deepseek-v4" in normalized_model:
            return _DEEPSEEK_REASONING_EFFORTS
        return (
            _TOGGLE_REASONING_EFFORTS
            if _is_known_reasoning_model(normalized_model)
            else ()
        )
    if backend == "siliconflow":
        if normalized_model.startswith("deepseek-ai/deepseek-r1"):
            return (ReasoningEffort.HIGH,)
        supports_toggle = normalized_model.startswith(
            (
                "deepseek-ai/deepseek-v3.1",
                "deepseek-ai/deepseek-v3.2",
                "qwen/qwen3",
                "tencent/hunyuan-a13b",
                "zai-org/glm-",
            )
        )
        return _TOGGLE_REASONING_EFFORTS if supports_toggle else ()
    if backend == "moonshotai":
        if normalized_name.startswith(("kimi-k2.7", "kimi-k3")):
            return (ReasoningEffort.HIGH,)
        return _TOGGLE_REASONING_EFFORTS if normalized_name.startswith("kimi-") else ()
    if backend in {"fireworks", "nebius", "sambanova"}:
        return (
            _TOGGLE_REASONING_EFFORTS
            if _is_known_reasoning_model(normalized_model)
            else ()
        )
    return ()


def _resolved_reasoning_efforts(
    config: LLMProfileSettings,
    *,
    backend: LLMBackend,
    endpoint_hostname: str,
) -> tuple[ReasoningEffort, ...]:
    """Prefer catalog-declared variants over provider/model heuristics."""
    if config.supported_reasoning_efforts is not None:
        return config.supported_reasoning_efforts

    inferred = _supported_reasoning_efforts(
        backend,
        config.model,
        endpoint_hostname=endpoint_hostname,
    )
    if inferred or config.reasoning_effort is None:
        return inferred

    # An explicit model setting is authoritative for an otherwise unknown
    # custom model.  Additional selectable strengths must be declared as
    # variants instead of being guessed from its name.
    return (config.reasoning_effort,)


def _is_known_reasoning_model(model_name: str) -> bool:
    """Recognize only model families with a documented reasoning surface."""
    normalized = model_name.lower()
    leaf = normalized.rsplit("/", maxsplit=1)[-1]
    return leaf.startswith(
        (
            "claude-3.7",
            "claude-4",
            "claude-opus-4",
            "claude-sonnet-4",
            "deepseek-r1",
            "deepseek-v3",
            "deepseek-v4",
            "gemini-2.5",
            "glm-4.5",
            "glm-4.6",
            "glm-4.7",
            "glm-5",
            "gpt-5",
            "gpt-oss",
            "grok-3-mini",
            "kimi-k2",
            "kimi-k3",
            "magistral",
            "o1",
            "o3",
            "o4",
            "qwen3",
            "qwq",
        )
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


def _reasoning_effort_model_settings(
    backend: LLMBackend,
    model_name: str,
    effort: ReasoningEffort,
    *,
    endpoint_hostname: str | None = None,
    supported_efforts: tuple[ReasoningEffort, ...],
) -> dict[str, Any]:
    if effort not in supported_efforts:
        raise UnsupportedReasoningEffortError(
            backend=backend,
            model_name=model_name,
            effort=effort,
            supported_efforts=supported_efforts,
        )

    enabled = effort is not ReasoningEffort.OFF
    wire_effort = "none" if not enabled else effort.value
    normalized_name = model_name.rsplit("/", maxsplit=1)[-1].lower()
    normalized_model = model_name.lower()

    if (
        backend == "openai"
        and _is_mimo_hostname(endpoint_hostname or "")
        and normalized_name.startswith("mimo-v2.5")
    ):
        # MiMo's OpenAI-compatible Chat Completions API exposes thinking as a
        # provider-specific object.  The project-level low/medium/high values
        # all mean enabled for MiMo v2.5; ``off`` is translated to disabled.
        return {"thinking": enabled}
    if backend == "openai":
        return {"reasoning_effort": wire_effort}
    if backend == "deepseek":
        settings: dict[str, Any] = {
            "extra_body": {"thinking": {"type": "enabled" if enabled else "disabled"}}
        }
        if enabled:
            settings["reasoning_effort"] = effort.value
        return settings
    if backend == "openrouter":
        return {"extra_body": {"reasoning": {"effort": wire_effort}}}
    if backend == "ollama":
        return {"extra_body": {"reasoning_effort": wire_effort}}
    if backend == "zai" and normalized_name.startswith("glm-5.3"):
        return {
            "thinking": True,
            "reasoning_effort": effort.value,
        }
    if backend == "zai":
        return {
            "extra_body": {
                "thinking": {
                    "type": "enabled" if enabled else "disabled",
                    "clear_thinking": False,
                }
            },
            "reasoning_effort": wire_effort,
        }
    if backend == "alibaba":
        body: dict[str, Any] = {"enable_thinking": enabled}
        if enabled and (
            normalized_name.startswith("qwen3.8-max")
            or normalized_name.startswith(("deepseek-v4", "glm-5", "kimi-k3"))
        ):
            body["reasoning_effort"] = effort.value
        return {"extra_body": body}
    if backend == "together":
        if "gpt-oss" in normalized_model:
            return {"reasoning_effort": effort.value}
        if "deepseek-v4" in normalized_model:
            settings = {
                "extra_body": {"reasoning": {"enabled": enabled}},
            }
            if enabled:
                settings["reasoning_effort"] = effort.value
            return settings
        return {"extra_body": {"reasoning": {"enabled": enabled}}}
    if backend == "siliconflow":
        if normalized_model.startswith("deepseek-ai/deepseek-r1"):
            return {}
        return {"extra_body": {"enable_thinking": enabled}}
    if backend == "moonshotai":
        if normalized_name.startswith("kimi-k3"):
            return {}
        if normalized_name.startswith("kimi-k2.7"):
            return {
                "extra_body": {
                    "thinking": {
                        "type": "enabled",
                        "keep": "all",
                    }
                }
            }
    return _thinking_model_settings(backend, model_name, enabled)


def build_llm_model_settings(
    settings: Settings | LLMProfileSettings,
    *,
    temperature: float | None = None,
    scenario: LLMScenarioName | None = None,
    reasoning_effort: ReasoningEffort | None | object = _REASONING_OVERRIDE_UNSET,
) -> dict[str, Any]:
    """Build request settings while honoring backend-specific constraints."""
    config = resolve_llm_profile(settings, scenario)
    backend = detect_llm_backend(config.base_url)
    endpoint_hostname = _endpoint_hostname(config.base_url)
    supported_reasoning_efforts = _resolved_reasoning_efforts(
        config,
        backend=backend,
        endpoint_hostname=endpoint_hostname,
    )
    resolved_temperature = (
        config.temperature
        if temperature is None or _has_configured_setting(config, "temperature")
        else temperature
    )
    model_settings: dict[str, Any] = (
        {"extra_body": deepcopy(config.body)} if config.body else {}
    )
    model_settings = _merge_model_settings(
        model_settings,
        _configured_request_model_settings(config),
    )

    if not _uses_fixed_kimi_temperature(backend, config.model) and not (
        backend == "zai" and resolved_temperature == 0
    ):
        model_settings["temperature"] = resolved_temperature
    if config.seed is not None:
        model_settings["seed"] = config.seed
    if config.request_max_output_tokens is not None:
        model_settings["max_tokens"] = config.request_max_output_tokens

    effective_reasoning_effort = (
        config.reasoning_effort
        if reasoning_effort is _REASONING_OVERRIDE_UNSET
        else reasoning_effort
    )
    if effective_reasoning_effort is not None:
        if not isinstance(effective_reasoning_effort, ReasoningEffort):
            raise TypeError("reasoning_effort must be a ReasoningEffort or None")
        model_settings = _merge_model_settings(
            model_settings,
            _reasoning_effort_model_settings(
                backend,
                config.model,
                effective_reasoning_effort,
                endpoint_hostname=endpoint_hostname,
                supported_efforts=supported_reasoning_efforts,
            ),
        )
    elif (
        reasoning_effort is _REASONING_OVERRIDE_UNSET
        and config.thinking_enabled is not None
    ):
        if backend == "openai" and _is_official_openai_hostname(endpoint_hostname):
            model_settings["thinking"] = config.thinking_enabled
        else:
            model_settings = _merge_model_settings(
                model_settings,
                _thinking_model_settings(
                    backend,
                    config.model,
                    config.thinking_enabled,
                ),
            )

    return model_settings


def llm_request_max_output_tokens(
    settings: Settings | LLMProfileSettings,
    default: int,
    *,
    scenario: LLMScenarioName | None = None,
) -> int:
    """Resolve a request output limit without letting a business cap hide config."""
    if default <= 0:
        raise ValueError("default max output tokens must be positive")
    config = resolve_llm_profile(settings, scenario)
    configured_request_max = getattr(config, "request_max_output_tokens", None)
    if configured_request_max is not None:
        return configured_request_max
    configured_model_max = getattr(config, "max_output_tokens", None)
    if configured_model_max is not None:
        return min(configured_model_max, default)
    return default


def create_llm_runtime(
    settings: Settings | LLMProfileSettings,
    *,
    scenario: LLMScenarioName | None = None,
) -> OpenAICompatibleRuntime:
    """Create one application-scoped runtime for a resolved LLM profile."""
    config = resolve_llm_profile(settings, scenario)
    trust_env_proxy = (
        settings.llm_trust_env_proxy if isinstance(settings, Settings) else True
    )
    client = AsyncOpenAI(
        api_key=config.api_key.get_secret_value(),
        base_url=config.base_url,
        timeout=config.timeout_seconds,
        max_retries=config.max_retries,
        default_headers=config.headers or None,
        http_client=DefaultAsyncHttpxClient(trust_env=trust_env_proxy),
    )
    backend = detect_llm_backend(config.base_url)
    endpoint_hostname = _endpoint_hostname(config.base_url) or "openai-compatible"

    def output_strategy_for(model_name: str) -> OutputStrategy:
        return structured_output_strategy(
            backend,
            model_name,
            endpoint_hostname=endpoint_hostname,
        )

    def request_capabilities_for(model_name: str) -> ModelRequestCapabilities:
        return model_request_capabilities(
            backend,
            model_name,
            endpoint_hostname=endpoint_hostname,
        )

    return OpenAICompatibleRuntime(
        client,
        model_name=config.model,
        # ``provider_id`` is the catalogue key, so persisted usage and cost
        # lookup remain stable even when an OpenAI-compatible gateway hides
        # its upstream vendor hostname.
        provider=(config.provider_id if config.provider_id != "unknown" else backend),
        request_provider=backend,
        endpoint_hostname=endpoint_hostname,
        base_url=config.base_url,
        timeout_seconds=config.timeout_seconds,
        default_retries=config.max_retries,
        default_model_settings=build_llm_model_settings(config),
        route_config_version=config.route_config_version,
        output_strategy=output_strategy_for(config.model),
        request_capabilities=request_capabilities_for(config.model),
        output_strategy_resolver=output_strategy_for,
        request_capabilities_resolver=request_capabilities_for,
    )


def resolve_llm_profile(
    settings: Settings | LLMProfileSettings,
    scenario: LLMScenarioName | None,
) -> LLMProfileSettings:
    if isinstance(settings, LLMProfileSettings):
        return settings
    if scenario is None:
        raise ValueError("Settings 创建 LLM runtime 时必须显式指定 scenario")
    return settings.llm_profile(scenario)


def _merge_model_settings(
    base: Mapping[str, Any],
    overlay: Mapping[str, Any],
) -> dict[str, Any]:
    """Merge generated reasoning settings without dropping config ``body``."""
    result = deepcopy(dict(base))
    for key, value in overlay.items():
        previous = result.get(key)
        if isinstance(previous, Mapping) and isinstance(value, Mapping):
            result[key] = _merge_model_settings(previous, value)
        else:
            result[key] = deepcopy(value)
    return result


def _has_configured_setting(
    config: LLMProfileSettings,
    *keys: str,
) -> bool:
    return any(
        key in config.request_settings and config.request_settings[key] is not None
        for key in keys
    )


def _configured_request_model_settings(
    config: LLMProfileSettings,
) -> dict[str, Any]:
    """Project standard OpenAI controls from all catalogue overlay layers."""
    result: dict[str, Any] = {}
    for key, value in config.request_settings.items():
        if key in _CONFIG_CONTROL_KEYS:
            continue
        normalized = _CONFIG_REQUEST_OPTION_ALIASES.get(key)
        if normalized is None:
            # Explicit ``settings`` values are provider-specific request
            # controls and are sent through ``extra_body`` by the runtime.
            result[key] = deepcopy(value)
        else:
            result[normalized] = deepcopy(value)
    return result


__all__ = [
    "LLMBackend",
    "LLM_AGENT_PLANNER_COMPONENT",
    "LLM_EVOLUTION_CONTEXT_COMPONENT",
    "LLM_JOB_EXTRACTION_COMPONENT",
    "LLM_JOB_QUALITY_COMPONENT",
    "LLM_JOB_STATUS_COMPONENT",
    "LLM_RESUME_EXTRACTION_COMPONENT",
    "LLM_SKILL_PAIR_REVIEW_COMPONENT",
    "LLM_SOURCE_PROFILE_COMPONENT",
    "ModelReasoningProfile",
    "UnsupportedReasoningEffortError",
    "build_llm_model_settings",
    "create_llm_runtime",
    "detect_llm_backend",
    "is_alibaba_llm_endpoint",
    "is_qwen_model",
    "llm_request_max_output_tokens",
    "model_request_capabilities",
    "model_reasoning_profile",
    "resolve_llm_profile",
    "structured_output_strategy",
]
