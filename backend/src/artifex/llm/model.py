from collections.abc import Callable
from typing import Any, Literal
from urllib.parse import urlparse

from openai import AsyncOpenAI
from pydantic_ai.models import Model
from pydantic_ai.models.ollama import OllamaModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.openrouter import OpenRouterModel
from pydantic_ai.models.zai import ZaiModel
from pydantic_ai.profiles import DEFAULT_PROFILE, ModelProfile, merge_profile
from pydantic_ai.profiles.deepseek import deepseek_model_profile
from pydantic_ai.profiles.google import google_model_profile
from pydantic_ai.profiles.meta import meta_model_profile
from pydantic_ai.profiles.mistral import mistral_model_profile
from pydantic_ai.profiles.moonshotai import moonshotai_model_profile
from pydantic_ai.profiles.openai import (
    OpenAIJsonSchemaTransformer,
    OpenAIModelProfile,
)
from pydantic_ai.profiles.qwen import qwen_model_profile
from pydantic_ai.profiles.zai import zai_model_profile
from pydantic_ai.providers import Provider
from pydantic_ai.providers.alibaba import AlibabaProvider
from pydantic_ai.providers.deepseek import DeepSeekProvider
from pydantic_ai.providers.fireworks import FireworksProvider
from pydantic_ai.providers.moonshotai import MoonshotAIProvider
from pydantic_ai.providers.nebius import NebiusProvider
from pydantic_ai.providers.ollama import OllamaProvider
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.providers.openrouter import OpenRouterProvider
from pydantic_ai.providers.sambanova import SambaNovaProvider
from pydantic_ai.providers.together import TogetherProvider
from pydantic_ai.providers.zai import ZaiProvider

from artifex.core.settings import Settings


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

_PROMPTED_OUTPUT_BACKENDS: frozenset[LLMBackend] = frozenset(
    {
        "fireworks",
        "moonshotai",
        "nebius",
        "ollama",
        "openrouter",
        "sambanova",
        "siliconflow",
        "together",
        "zai",
    }
)


def _endpoint_hostname(base_url: str) -> str:
    return (urlparse(base_url).hostname or "").lower().rstrip(".")


def is_alibaba_llm_endpoint(base_url: str) -> bool:
    """Return whether an OpenAI-compatible endpoint belongs to Alibaba Model Studio."""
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
    """Return whether a configured model name belongs to the Qwen model family."""
    normalized_name = model_name.rsplit("/", maxsplit=1)[-1].lower()
    return normalized_name.startswith(("qwen", "qwq"))


class _SiliconFlowProvider(Provider[AsyncOpenAI]):
    """Provider profile for SiliconFlow's OpenAI-compatible API."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    @property
    def name(self) -> str:
        return "siliconflow"

    @property
    def base_url(self) -> str:
        return str(self._client.base_url)

    @property
    def client(self) -> AsyncOpenAI:
        return self._client

    @staticmethod
    def model_profile(model_name: str) -> ModelProfile | None:
        normalized_name = model_name.lower()
        namespace, separator, family_model_name = normalized_name.partition("/")
        profile_factories: dict[
            str,
            Callable[[str], ModelProfile | None],
        ] = {
            "deepseek-ai": deepseek_model_profile,
            "google": google_model_profile,
            "meta-llama": meta_model_profile,
            "mistralai": mistral_model_profile,
            "moonshotai": moonshotai_model_profile,
            "qwen": qwen_model_profile,
            "zai-org": zai_model_profile,
        }
        family_profile = (
            profile_factories[namespace](family_model_name)
            if separator and namespace in profile_factories
            else None
        )
        return merge_profile(
            OpenAIModelProfile(
                default_structured_output_mode="prompted",
                json_schema_transformer=OpenAIJsonSchemaTransformer,
                openai_chat_send_back_thinking_parts="field",
                openai_chat_thinking_field="reasoning_content",
                openai_chat_supports_multiple_system_messages=False,
                openai_supports_strict_tool_definition=False,
                openai_supports_tool_choice_required=False,
                supports_json_object_output=True,
            ),
            family_profile,
        )


class _ConfiguredTogetherProvider(TogetherProvider):
    """Together profile with the configured current or legacy endpoint."""

    @property
    def base_url(self) -> str:
        return str(self.client.base_url)


class _ConfiguredZaiProvider(ZaiProvider):
    """Z.AI profile with the configured international or China endpoint."""

    @property
    def base_url(self) -> str:
        return str(self.client.base_url)


def _qwen_compatibility_profile(
    model_name: str,
    *,
    preserve_provider_profile: bool,
) -> Callable[[ModelProfile], ModelProfile]:
    """
    Build the Qwen profile used by both DashScope and generic compatible gateways.

    DashScope Chat Completions does not accept OpenAI's ``tool_choice="required"``
    or strict tool definitions. Prompted JSON output avoids that incompatibility
    while keeping Pydantic validation and retry handling in the extraction agent.
    """
    overrides = merge_profile(
        qwen_model_profile(model_name),
        OpenAIModelProfile(
            default_structured_output_mode="prompted",
            openai_chat_thinking_field="reasoning_content",
            openai_supports_strict_tool_definition=False,
            openai_supports_tool_choice_required=False,
        ),
    )

    def apply_profile(provider_profile: ModelProfile) -> ModelProfile:
        base_profile = (
            provider_profile if preserve_provider_profile else DEFAULT_PROFILE
        )
        return merge_profile(base_profile, overrides)

    return apply_profile


def _prompted_compatibility_profile(
    backend: LLMBackend,
    model_name: str,
) -> Callable[[ModelProfile], ModelProfile]:
    """Keep provider capabilities while avoiding model-specific tool-call contracts."""
    overrides = ModelProfile(default_structured_output_mode="prompted")
    if backend in {"fireworks", "sambanova", "together"}:
        overrides = merge_profile(
            overrides,
            ModelProfile(supports_json_object_output=True),
        )
    if backend == "together":
        overrides = merge_profile(
            overrides,
            OpenAIModelProfile(
                openai_chat_send_back_thinking_parts="field",
                openai_chat_thinking_field="reasoning",
            ),
        )
    elif backend == "ollama" and model_name.lower().startswith(
        ("deepseek-r1", "gpt-oss", "qwen3", "qwq")
    ):
        overrides = merge_profile(
            overrides,
            ModelProfile(supports_thinking=True),
        )
    elif backend == "moonshotai" and model_name.lower().startswith("kimi-k3"):
        overrides = merge_profile(
            overrides,
            ModelProfile(
                supports_thinking=True,
                thinking_always_enabled=True,
            ),
        )

    def apply_profile(provider_profile: ModelProfile) -> ModelProfile:
        return merge_profile(provider_profile, overrides)

    return apply_profile


def _create_provider(
    backend: LLMBackend,
    client: AsyncOpenAI,
) -> Provider[AsyncOpenAI]:
    if backend == "deepseek":
        return DeepSeekProvider(openai_client=client)
    if backend == "alibaba":
        return AlibabaProvider(openai_client=client)
    if backend == "moonshotai":
        return MoonshotAIProvider(openai_client=client)
    if backend == "openrouter":
        return OpenRouterProvider(openai_client=client)
    if backend == "zai":
        return _ConfiguredZaiProvider(openai_client=client)
    if backend == "siliconflow":
        return _SiliconFlowProvider(client)
    if backend == "together":
        return _ConfiguredTogetherProvider(openai_client=client)
    if backend == "fireworks":
        return FireworksProvider(openai_client=client)
    if backend == "nebius":
        return NebiusProvider(openai_client=client)
    if backend == "sambanova":
        return SambaNovaProvider(openai_client=client)
    if backend == "ollama":
        return OllamaProvider(openai_client=client)
    return OpenAIProvider(openai_client=client)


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
    if backend == "openrouter" or backend == "ollama" or backend == "zai":
        return {"thinking": enabled}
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
    """Build request settings while honoring backend-specific API constraints."""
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
        model_settings.update(
            _thinking_model_settings(
                backend,
                settings.llm_model,
                settings.llm_thinking_enabled,
            )
        )

    return model_settings


def create_llm_model(
    settings: Settings,
) -> tuple[Model, AsyncOpenAI]:
    """
    创建项目使用的大模型及其底层 OpenAI 客户端。

    返回底层客户端是为了在应用关闭时正确释放连接。
    """
    client = AsyncOpenAI(
        api_key=settings.llm_api_key.get_secret_value(),
        base_url=settings.llm_base_url,
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
    )

    backend = detect_llm_backend(settings.llm_base_url)
    provider = _create_provider(backend, client)

    if is_qwen_model(settings.llm_model) and backend in {"alibaba", "openai"}:
        profile = _qwen_compatibility_profile(
            settings.llm_model,
            preserve_provider_profile=backend == "alibaba",
        )
    elif backend in _PROMPTED_OUTPUT_BACKENDS:
        profile = _prompted_compatibility_profile(
            backend,
            settings.llm_model,
        )
    else:
        profile = None

    if backend == "openrouter":
        model = OpenRouterModel(
            settings.llm_model,
            provider=provider,
            profile=profile,
        )
    elif backend == "ollama":
        model = OllamaModel(
            settings.llm_model,
            provider=provider,
            profile=profile,
        )
    elif backend == "zai":
        model = ZaiModel(
            settings.llm_model,
            provider=provider,
            profile=profile,
        )
    else:
        model = OpenAIChatModel(
            settings.llm_model,
            provider=provider,
            profile=profile,
        )

    return model, client


__all__ = [
    "LLMBackend",
    "build_llm_model_settings",
    "create_llm_model",
    "detect_llm_backend",
    "is_alibaba_llm_endpoint",
    "is_qwen_model",
]
