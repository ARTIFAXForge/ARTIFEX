"""OpenCode-shaped, single-file LLM catalogue for ARTIFEX.

The catalogue deliberately keeps credentials next to the provider endpoint in a
git-ignored JSON file.  Environment variables only select a named profile (or
an explicit ``provider/model`` reference) for a business scenario; they never
carry LLM credentials or model identifiers.

The accepted provider/model portion follows OpenCode conventions closely:

* current OpenCode ``providers`` and legacy-compatible ``provider`` maps;
* ``baseUrl``/``baseURL``, ``settings.baseURL`` and OpenCode
  ``options.baseURL``;
* model maps with ``modelID`` aliases, or Pi-style ``models`` arrays;
* OpenCode ``options`` / direct variant options, plus ARTIFEX's explicit
  ``settings``, ``headers`` and ``body`` overlays.

ARTIFEX adds a small ``profiles`` map whose values choose one model reference
and request defaults.  This lets several scenarios intentionally share a
model without duplicating endpoint, key or price data.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pydantic import SecretStr

from artifex.core.reasoning import ReasoningEffort


LLM_CONFIG_SCHEMA_VERSION = "artifex-llm/1.0"
_OPENAI_COMPATIBLE_APIS = frozenset(
    {
        "openai-completions",
        "openai-chat-completions",
    }
)
_ROUTE_SETTING_KEYS = frozenset(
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
        "topP",
        "top_p",
        "frequencyPenalty",
        "frequency_penalty",
        "presencePenalty",
        "presence_penalty",
        "logitBias",
        "logit_bias",
        "logprobs",
        "topLogprobs",
        "top_logprobs",
        "n",
        "stop",
        "user",
        "parallelToolCalls",
        "parallel_tool_calls",
        "responseFormat",
        "response_format",
        "toolChoice",
        "tool_choice",
        "serviceTier",
        "service_tier",
        "routeConfigVersion",
        "route_config_version",
        "thinkingEnabled",
        "thinking_enabled",
        "reasoningEffort",
        "reasoning_effort",
    }
)
_OPENCODE_DIRECT_VARIANT_OPTION_KEYS = frozenset(
    {
        "temperature",
        "topP",
        "maxTokens",
        "maxOutputTokens",
        "stop",
        "seed",
        "frequencyPenalty",
        "presencePenalty",
        "thinkingEnabled",
        "reasoningEffort",
        "textVerbosity",
        "reasoningSummary",
        "include",
    }
)


class LLMConfigurationError(ValueError):
    """A local LLM catalogue cannot safely be used to start ARTIFEX."""


@dataclass(frozen=True, slots=True)
class LLMTokenCost:
    """RMB price per one million tokens for one configured model."""

    input_per_million: Decimal
    output_per_million: Decimal
    cache_read_per_million: Decimal = Decimal("0")
    cache_write_per_million: Decimal = Decimal("0")
    currency: str = "CNY"

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any], *, location: str) -> "LLMTokenCost":
        try:
            currency = str(raw.get("currency", "CNY")).upper()
            if currency not in {"CNY", "RMB"}:
                raise LLMConfigurationError(
                    f"{location}.currency 必须为 CNY（人民币/百万 Token）"
                )
            return cls(
                input_per_million=_decimal(raw["input"], f"{location}.input"),
                output_per_million=_decimal(raw["output"], f"{location}.output"),
                cache_read_per_million=_decimal(
                    raw.get("cacheRead", raw.get("cache_read", 0)),
                    f"{location}.cacheRead",
                ),
                cache_write_per_million=_decimal(
                    raw.get("cacheWrite", raw.get("cache_write", 0)),
                    f"{location}.cacheWrite",
                ),
                currency="CNY",
            )
        except KeyError as error:
            raise LLMConfigurationError(
                f"{location} 缺少价格字段: {error.args[0]}"
            ) from error


@dataclass(frozen=True, slots=True)
class LLMResolvedProfile:
    """A fully resolved provider/model/profile route ready for the runtime."""

    profile_id: str
    provider_id: str
    catalog_model_id: str
    model: str
    name: str
    api: str
    base_url: str
    api_key: SecretStr
    timeout_seconds: float
    max_retries: int
    temperature: float
    seed: int | None
    request_max_output_tokens: int | None
    route_config_version: str | None
    thinking_enabled: bool | None
    reasoning_effort: ReasoningEffort | None
    supported_reasoning_efforts: tuple[ReasoningEffort, ...] | None
    headers: dict[str, str]
    body: dict[str, Any]
    cost: LLMTokenCost | None
    context_window: int | None
    max_output_tokens: int | None
    variant_id: str | None = None
    request_settings: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _Variant:
    identifier: str
    settings: Mapping[str, Any] = field(default_factory=dict)
    headers: Mapping[str, str] = field(default_factory=dict)
    body: Mapping[str, Any] = field(default_factory=dict)
    disabled: bool = False


@dataclass(frozen=True, slots=True)
class _Model:
    identifier: str
    upstream_model_id: str
    name: str
    settings: Mapping[str, Any] = field(default_factory=dict)
    headers: Mapping[str, str] = field(default_factory=dict)
    body: Mapping[str, Any] = field(default_factory=dict)
    variants: Mapping[str, _Variant] = field(default_factory=dict)
    supported_reasoning_efforts: tuple[ReasoningEffort, ...] | None = None
    cost: LLMTokenCost | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None
    disabled: bool = False


@dataclass(frozen=True, slots=True)
class _Provider:
    identifier: str
    name: str
    api: str
    base_url: str
    api_key: SecretStr
    settings: Mapping[str, Any] = field(default_factory=dict)
    headers: Mapping[str, str] = field(default_factory=dict)
    body: Mapping[str, Any] = field(default_factory=dict)
    models: Mapping[str, _Model] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _Profile:
    identifier: str
    model_ref: str
    settings: Mapping[str, Any] = field(default_factory=dict)
    headers: Mapping[str, str] = field(default_factory=dict)
    body: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class LLMCatalog:
    """Validated immutable LLM configuration loaded from one JSON file."""

    source: Path
    providers: Mapping[str, _Provider]
    profiles: Mapping[str, _Profile]

    def resolve(self, profile_or_model_ref: str) -> LLMResolvedProfile:
        """Resolve a named profile, or an explicit ``provider/model[#variant]``."""
        normalized = _nonempty_text(profile_or_model_ref, "profile")
        profile = self.profiles.get(normalized)
        if profile is None:
            if "/" not in normalized:
                raise LLMConfigurationError(
                    f"LLM profile {normalized!r} 未定义于 {self.source}，"
                    "且不是 provider/model 引用"
                )
            profile = _Profile(identifier=normalized, model_ref=normalized)
        return self._resolve_profile(profile)

    def available_models_for_profile(
        self,
        profile_or_model_ref: str,
    ) -> tuple[LLMResolvedProfile, ...]:
        """Enumerate enabled model routes compatible with one profile's provider.

        The current runtime can override the upstream model name on an existing
        provider client, but it cannot switch provider credentials, endpoints,
        API dialects, or default headers.  Consequently this catalogue API
        deliberately stays inside the exact client boundary selected by
        ``profile_or_model_ref``.  The selected model is returned first,
        incompatible or disabled models are omitted, and aliases which resolve
        to the same upstream model ID are collapsed deterministically.

        Returning resolved public routes keeps callers independent from the
        catalogue's private provider/model descriptor classes and makes every
        exposed option pass the same validation as a directly selected model.
        """

        normalized = _nonempty_text(profile_or_model_ref, "profile")
        route_profile = self.profiles.get(normalized)
        if route_profile is None:
            if "/" not in normalized:
                raise LLMConfigurationError(
                    f"LLM profile {normalized!r} 未定义于 {self.source}，"
                    "且不是 provider/model 引用"
                )
            route_profile = _Profile(identifier=normalized, model_ref=normalized)
        selected = self._resolve_profile(route_profile)
        provider = self.providers[selected.provider_id]
        ordered_model_ids = (
            selected.catalog_model_id,
            *(
                model_id
                for model_id in provider.models
                if model_id != selected.catalog_model_id
            ),
        )
        available: list[LLMResolvedProfile] = []
        seen_upstream_ids: set[str] = set()
        for model_id in ordered_model_ids:
            model = provider.models[model_id]
            if model.disabled:
                continue
            if model_id == selected.catalog_model_id:
                resolved = selected
            else:
                try:
                    # Scenario-level overlays (for example a gateway endpoint,
                    # headers, temperature or output limit) belong to the
                    # existing runtime route and therefore follow every model
                    # candidate. Model/variant overlays are still resolved for
                    # the candidate before these profile overlays are applied.
                    resolved = self._resolve_profile(
                        _Profile(
                            identifier=(
                                f"{route_profile.identifier}@"
                                f"{provider.identifier}/{model_id}"
                            ),
                            model_ref=f"{provider.identifier}/{model_id}",
                            settings=route_profile.settings,
                            headers=route_profile.headers,
                            body=route_profile.body,
                        )
                    )
                except LLMConfigurationError:
                    # A scenario default such as a reasoning effort can be
                    # valid for the selected model but invalid for a sibling.
                    # Such a sibling is not a selectable route.
                    continue
            if model_id != selected.catalog_model_id and not _shares_llm_client(
                selected,
                resolved,
            ):
                continue
            if resolved.model in seen_upstream_ids:
                continue
            seen_upstream_ids.add(resolved.model)
            available.append(resolved)

        if selected.model not in seen_upstream_ids:
            # ``resolve`` already rejects a disabled selected model.  Keep this
            # explicit invariant so a future catalogue change cannot silently
            # publish capabilities without the configured default.
            raise LLMConfigurationError(
                f"LLM profile {selected.profile_id!r} 的默认模型未出现在可用模型目录"
            )
        return tuple(available)

    def price_entries(self) -> Iterable[tuple[str, str, LLMTokenCost]]:
        """Yield exactly the priced provider/upstream-model pairs in the file."""
        for provider in self.providers.values():
            for model in provider.models.values():
                if model.cost is not None:
                    yield provider.identifier, model.upstream_model_id, model.cost

    def _resolve_profile(self, profile: _Profile) -> LLMResolvedProfile:
        provider_id, model_id, variant_id = _parse_model_ref(
            profile.model_ref,
            location=f"profiles.{profile.identifier}.model",
        )
        provider = self.providers.get(provider_id)
        if provider is None:
            raise LLMConfigurationError(
                f"profile {profile.identifier!r} 引用了不存在的 provider {provider_id!r}"
            )
        model = provider.models.get(model_id)
        if model is None:
            raise LLMConfigurationError(
                f"profile {profile.identifier!r} 引用了不存在的模型 "
                f"{provider_id}/{model_id}"
            )
        if model.disabled:
            raise LLMConfigurationError(
                f"profile {profile.identifier!r} 引用了已禁用模型 "
                f"{provider_id}/{model_id}"
            )
        variant = None
        if variant_id is not None:
            variant = model.variants.get(variant_id)
            if variant is None:
                raise LLMConfigurationError(
                    f"profile {profile.identifier!r} 引用了不存在的 variant "
                    f"{provider_id}/{model_id}#{variant_id}"
                )
            if variant.disabled:
                raise LLMConfigurationError(
                    f"profile {profile.identifier!r} 引用了已禁用 variant "
                    f"{provider_id}/{model_id}#{variant_id}"
                )

        settings: dict[str, Any] = {}
        headers: dict[str, str] = {}
        body: dict[str, Any] = {}
        for item in (provider, model, variant, profile):
            if item is None:
                continue
            settings = _deep_merge(settings, item.settings)
            headers.update(item.headers)
            body = _deep_merge(body, item.body)

        reasoning_effort = _optional_reasoning_effort(
            _first_value(settings, "reasoningEffort", "reasoning_effort"),
            f"profile {profile.identifier!r} reasoningEffort",
        )
        seed = _optional_seed(
            _first_value(settings, "seed"),
            f"profile {profile.identifier!r} seed",
        )
        request_max_output_tokens = _optional_positive_int(
            _first_value(
                settings,
                "requestMaxOutputTokens",
                "request_max_output_tokens",
                "maxTokens",
                "max_tokens",
                "maxCompletionTokens",
                "max_completion_tokens",
                "maxOutputTokens",
                "max_output_tokens",
            ),
            f"profile {profile.identifier!r} requestMaxOutputTokens",
        )
        if (
            request_max_output_tokens is not None
            and model.max_output_tokens is not None
            and request_max_output_tokens > model.max_output_tokens
        ):
            raise LLMConfigurationError(
                f"profile {profile.identifier!r} requestMaxOutputTokens "
                f"不能超过模型上限 {model.max_output_tokens}"
            )
        route_config_version = _optional_bounded_text(
            _first_value(
                settings,
                "routeConfigVersion",
                "route_config_version",
            ),
            f"profile {profile.identifier!r} routeConfigVersion",
            max_length=100,
        )
        if (
            reasoning_effort is not None
            and model.supported_reasoning_efforts is not None
            and reasoning_effort not in model.supported_reasoning_efforts
        ):
            supported = ", ".join(
                item.value for item in model.supported_reasoning_efforts
            )
            raise LLMConfigurationError(
                f"profile {profile.identifier!r} 的 reasoningEffort "
                f"{reasoning_effort.value!r} 未由模型 variants 声明；支持: {supported}"
            )

        return LLMResolvedProfile(
            profile_id=profile.identifier,
            provider_id=provider.identifier,
            catalog_model_id=model.identifier,
            model=model.upstream_model_id,
            name=model.name,
            api=provider.api,
            base_url=_http_url(
                _nonempty_text(
                    _first_value(
                        settings,
                        "baseURL",
                        "baseUrl",
                        default=provider.base_url,
                    ),
                    f"profile {profile.identifier!r} base URL",
                ),
                f"profile {profile.identifier!r} base URL",
            ),
            api_key=provider.api_key,
            timeout_seconds=_positive_float(
                _first_value(settings, "timeoutSeconds", "timeout", default=60.0),
                f"profile {profile.identifier!r} timeoutSeconds",
            ),
            max_retries=_nonnegative_int(
                _first_value(settings, "maxRetries", "max_retries", default=2),
                f"profile {profile.identifier!r} maxRetries",
            ),
            temperature=_float(
                _first_value(settings, "temperature", default=0.0),
                f"profile {profile.identifier!r} temperature",
            ),
            seed=seed,
            request_max_output_tokens=request_max_output_tokens,
            route_config_version=route_config_version,
            thinking_enabled=_optional_bool(
                _first_value(settings, "thinkingEnabled", "thinking_enabled"),
                f"profile {profile.identifier!r} thinkingEnabled",
            ),
            reasoning_effort=reasoning_effort,
            supported_reasoning_efforts=model.supported_reasoning_efforts,
            headers=headers,
            body=body,
            cost=model.cost,
            context_window=model.context_window,
            max_output_tokens=model.max_output_tokens,
            variant_id=variant_id,
            request_settings=deepcopy(settings),
        )


def _shares_llm_client(
    selected: LLMResolvedProfile,
    candidate: LLMResolvedProfile,
) -> bool:
    """Return whether one application-scoped runtime can serve both routes."""

    return (
        candidate.provider_id == selected.provider_id
        and candidate.api == selected.api
        and candidate.base_url == selected.base_url
        and candidate.api_key.get_secret_value() == selected.api_key.get_secret_value()
        and candidate.headers == selected.headers
    )


def load_llm_catalog(config_file: Path | str) -> LLMCatalog:
    """Load a catalogue and reject every ambiguity before app startup.

    JSON duplicate keys are rejected before normal parsing so duplicate model
    identifiers cannot be silently overwritten by the JSON decoder.
    """
    path = Path(config_file).expanduser()
    if not path.is_absolute():
        path = (Path.cwd() / path).resolve()
    else:
        path = path.resolve()
    if not path.is_file():
        raise LLMConfigurationError(f"LLM 配置文件不存在: {path}")
    try:
        raw = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_reject_duplicate_json_keys,
        )
    except OSError as error:
        raise LLMConfigurationError(f"无法读取 LLM 配置文件 {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise LLMConfigurationError(
            f"LLM 配置文件不是合法 JSON: {path}:{error.lineno}:{error.colno}"
        ) from error
    if not isinstance(raw, Mapping):
        raise LLMConfigurationError(f"{path} 顶层必须是 JSON 对象")

    providers_raw = _root_providers(raw, path)
    providers: dict[str, _Provider] = {}
    for identifier, provider_raw in providers_raw.items():
        provider_id = _nonempty_text(identifier, "provider id")
        if provider_id in providers:
            raise LLMConfigurationError(f"重复 provider: {provider_id}")
        providers[provider_id] = _parse_provider(
            provider_id,
            _mapping(provider_raw, f"providers.{provider_id}"),
        )
    if not providers:
        raise LLMConfigurationError("LLM 配置至少需要一个 provider")

    profiles_raw = raw.get("profiles", raw.get("artifexProfiles"))
    if profiles_raw is None:
        # OpenCode's top-level ``model`` is a provider/model reference.  It
        # becomes ARTIFEX's conventional ``default`` profile when no explicit
        # route profiles were supplied.
        profiles_raw = {"default": raw["model"]} if raw.get("model") is not None else {}
    profiles_mapping = _mapping(profiles_raw, "profiles")
    profiles: dict[str, _Profile] = {}
    for identifier, profile_raw in profiles_mapping.items():
        profile_id = _nonempty_text(identifier, "profile id")
        if profile_id in profiles:
            raise LLMConfigurationError(f"重复 profile: {profile_id}")
        profiles[profile_id] = _parse_profile(
            profile_id,
            profile_raw,
        )

    catalog = LLMCatalog(source=path, providers=providers, profiles=profiles)
    # A malformed inactive named profile is still deployment configuration
    # debt.  Fail at startup rather than leaving a delayed production trap.
    for profile_id in profiles:
        catalog.resolve(profile_id)
    return catalog


def _root_providers(raw: Mapping[str, Any], path: Path) -> Mapping[str, Any]:
    has_v2 = "providers" in raw
    has_legacy = "provider" in raw
    if has_v2 and has_legacy:
        raise LLMConfigurationError(
            f"{path} 不能同时使用 providers 和 provider；请选择一种 OpenCode 格式"
        )
    if has_v2:
        return _mapping(raw["providers"], "providers")
    if has_legacy:
        return _mapping(raw["provider"], "provider")
    if any(key in raw for key in ("baseUrl", "baseURL", "settings", "models")):
        # Pi-style one-provider file such as the format supplied in the task.
        return {"default": dict(raw)}
    raise LLMConfigurationError(f"{path} 缺少 providers/provider/baseUrl")


def _parse_provider(identifier: str, raw: Mapping[str, Any]) -> _Provider:
    location = f"providers.{identifier}"
    settings, headers, body = _request_overlays(raw, location)
    options = _mapping(raw.get("options", {}), f"{location}.options")
    package_keys = tuple(key for key in ("npm", "package") if key in raw)
    if package_keys:
        raise LLMConfigurationError(
            f"{location}.{'/'.join(package_keys)} 已移除；"
            "ARTIFEX 不执行 Node/npm adapter，请使用显式 api 声明 HTTP 协议"
        )
    api = _nonempty_text(
        _first_value(raw, "api", default="openai-completions"),
        f"{location}.api",
    )
    if api not in _OPENAI_COMPATIBLE_APIS:
        raise LLMConfigurationError(
            f"{location}.api={api!r} 尚不受 ARTIFEX 支持；"
            "当前运行时仅支持 OpenAI Chat Completions 兼容接口"
        )
    base_url = _http_url(
        _nonempty_text(
            _first_value(
                raw,
                "baseUrl",
                "baseURL",
                default=_first_value(
                    settings,
                    "baseURL",
                    "baseUrl",
                    default=_first_value(options, "baseURL", "baseUrl"),
                ),
            ),
            f"{location}.baseUrl",
        ),
        f"{location}.baseUrl",
    )
    api_key = _nonempty_text(
        _first_value(
            raw,
            "apiKey",
            default=_first_value(settings, "apiKey", default=options.get("apiKey")),
        ),
        f"{location}.apiKey",
    )
    _reject_environment_reference(api_key, f"{location}.apiKey")
    models_raw = raw.get("models")
    if models_raw is None:
        raise LLMConfigurationError(f"{location} 缺少 models")
    models = _parse_models(models_raw, location)
    if not models:
        raise LLMConfigurationError(f"{location}.models 不能为空")
    return _Provider(
        identifier=identifier,
        name=str(raw.get("name") or identifier),
        api=api,
        base_url=base_url.rstrip("/"),
        api_key=SecretStr(api_key),
        settings=settings,
        headers=headers,
        body=body,
        models=models,
    )


def _parse_models(raw: Any, location: str) -> Mapping[str, _Model]:
    models: dict[str, _Model] = {}
    if isinstance(raw, Mapping):
        iterable = raw.items()
    elif isinstance(raw, list):
        iterable = []
        for index, item in enumerate(raw):
            descriptor = _mapping(item, f"{location}.models[{index}]")
            identifier = _nonempty_text(
                descriptor.get("id"), f"{location}.models[{index}].id"
            )
            iterable.append((identifier, descriptor))
    else:
        raise LLMConfigurationError(f"{location}.models 必须是对象或数组")
    for identifier_raw, descriptor_raw in iterable:
        identifier = _nonempty_text(identifier_raw, f"{location}.models id")
        if identifier in models:
            raise LLMConfigurationError(f"{location}.models 存在重复模型: {identifier}")
        models[identifier] = _parse_model(
            identifier,
            _mapping(descriptor_raw, f"{location}.models.{identifier}"),
            location,
        )
    return models


def _parse_model(
    identifier: str, raw: Mapping[str, Any], provider_location: str
) -> _Model:
    location = f"{provider_location}.models.{identifier}"
    limit = _mapping(raw.get("limit", raw.get("limits", {})), f"{location}.limit")
    variants = _parse_variants(raw.get("variants", {}), location)
    settings, headers, body = _request_overlays(raw, location)
    # ``maxOutputTokens`` on a model is the catalog capability limit.  It must
    # not become a request override merely because it is also accepted in
    # OpenCode-style settings.  An explicit value inside ``options`` remains
    # a request setting and is preserved by ``_request_overlays``.
    for key in ("maxOutputTokens", "max_output_tokens"):
        if key in raw:
            settings.pop(key, None)
    upstream_model_id = _nonempty_text(
        _first_value(
            raw, "modelID", "modelId", "upstreamModelID", "id", default=identifier
        ),
        f"{location}.modelID",
    )
    context_window = _optional_positive_int(
        _first_value(
            raw, "contextWindow", "context_window", default=limit.get("context")
        ),
        f"{location}.contextWindow",
    )
    max_output_tokens = _optional_positive_int(
        _first_value(
            raw, "maxOutputTokens", "max_output_tokens", default=limit.get("output")
        ),
        f"{location}.maxOutputTokens",
    )
    cost_raw = raw.get("cost")
    if cost_raw is not None and not isinstance(cost_raw, Mapping):
        raise LLMConfigurationError(f"{location}.cost 必须是对象")
    return _Model(
        identifier=identifier,
        upstream_model_id=upstream_model_id,
        name=str(raw.get("name") or identifier),
        settings=settings,
        headers=headers,
        body=body,
        variants=variants,
        supported_reasoning_efforts=_variant_reasoning_efforts(variants),
        cost=(
            LLMTokenCost.from_mapping(cost_raw, location=f"{location}.cost")
            if cost_raw is not None
            else None
        ),
        context_window=context_window,
        max_output_tokens=max_output_tokens,
        disabled=bool(raw.get("disabled", False)),
    )


def _variant_reasoning_efforts(
    variants: Mapping[str, _Variant],
) -> tuple[ReasoningEffort, ...] | None:
    """Derive a model's selectable efforts from its OpenCode-style variants.

    Variants are catalog metadata, not model-name heuristics.  When at least
    one enabled variant declares ``reasoningEffort``, the declared values form
    the exact allowlist; otherwise callers may use the provider compatibility
    fallback already maintained by the runtime.
    """
    declared: set[ReasoningEffort] = set()
    for variant in variants.values():
        if variant.disabled:
            continue
        value = _first_value(
            variant.settings,
            "reasoningEffort",
            "reasoning_effort",
        )
        if value is None:
            continue
        effort = _optional_reasoning_effort(
            value,
            f"variant {variant.identifier!r} reasoningEffort",
        )
        assert effort is not None
        declared.add(effort)
    if not declared:
        return None
    return tuple(effort for effort in ReasoningEffort if effort in declared)


def _parse_variants(raw: Any, model_location: str) -> Mapping[str, _Variant]:
    if raw in (None, {}):
        return {}
    variants: dict[str, _Variant] = {}
    if isinstance(raw, Mapping):
        iterable = raw.items()
    elif isinstance(raw, list):
        iterable = []
        for index, item in enumerate(raw):
            descriptor = _mapping(item, f"{model_location}.variants[{index}]")
            identifier = _nonempty_text(
                descriptor.get("id"), f"{model_location}.variants[{index}].id"
            )
            iterable.append((identifier, descriptor))
    else:
        raise LLMConfigurationError(f"{model_location}.variants 必须是对象或数组")
    for identifier_raw, descriptor_raw in iterable:
        identifier = _nonempty_text(identifier_raw, f"{model_location}.variant id")
        if identifier in variants:
            raise LLMConfigurationError(
                f"{model_location}.variants 存在重复 variant: {identifier}"
            )
        descriptor = _mapping(descriptor_raw, f"{model_location}.variants.{identifier}")
        settings, headers, body = _request_overlays(
            descriptor,
            f"{model_location}.variants.{identifier}",
            direct_option_keys=_OPENCODE_DIRECT_VARIANT_OPTION_KEYS,
        )
        variants[identifier] = _Variant(
            identifier=identifier,
            settings=settings,
            headers=headers,
            body=body,
            disabled=bool(descriptor.get("disabled", False)),
        )
    return variants


def _parse_profile(identifier: str, raw: Any) -> _Profile:
    if isinstance(raw, str):
        return _Profile(identifier=identifier, model_ref=raw)
    profile = _mapping(raw, f"profiles.{identifier}")
    settings, headers, body = _request_overlays(
        profile,
        f"profiles.{identifier}",
    )
    return _Profile(
        identifier=identifier,
        model_ref=_nonempty_text(profile.get("model"), f"profiles.{identifier}.model"),
        settings=settings,
        headers=headers,
        body=body,
    )


def _request_overlays(
    raw: Mapping[str, Any],
    location: str,
    *,
    direct_option_keys: frozenset[str] = frozenset(),
) -> tuple[Mapping[str, Any], Mapping[str, str], Mapping[str, Any]]:
    """Normalize OpenCode options into ARTIFEX route settings/body overlays.

    ``options`` is OpenCode's provider/model option field.  ARTIFEX consumes
    route controls (for example ``reasoningEffort``) and forwards every other
    JSON value as an OpenAI-compatible request body overlay.  This retains
    OpenCode's structural format while making unsupported request fields
    visible to the configured upstream rather than silently discarding them.
    """
    explicit_settings = _mapping(raw.get("settings", {}), f"{location}.settings")
    explicit_headers = _headers(raw.get("headers", {}), f"{location}.headers")
    explicit_body = _mapping(raw.get("body", {}), f"{location}.body")
    options = _mapping(raw.get("options", {}), f"{location}.options")
    direct_options = {key: raw[key] for key in direct_option_keys if key in raw}
    option_settings, option_body = _split_opencode_options(
        {**options, **direct_options},
    )
    return (
        _deep_merge(option_settings, explicit_settings),
        explicit_headers,
        _deep_merge(option_body, explicit_body),
    )


def _split_opencode_options(
    options: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    settings: dict[str, Any] = {}
    body: dict[str, Any] = {}
    for key, value in options.items():
        if key == "apiKey":
            # Credentials are resolved separately and must never be sent as
            # request body fields.
            continue
        if key in _ROUTE_SETTING_KEYS:
            settings[key] = value
        else:
            body[key] = value
    return settings, body


def _parse_model_ref(value: str, *, location: str) -> tuple[str, str, str | None]:
    reference = _nonempty_text(value, location)
    model_reference, separator, variant_id = reference.partition("#")
    if separator and not variant_id:
        raise LLMConfigurationError(f"{location} 的 variant 不能为空")
    provider_id, slash, model_id = model_reference.partition("/")
    if not slash or not provider_id or not model_id:
        raise LLMConfigurationError(
            f"{location} 必须是 provider/model 或 provider/model#variant，当前为 {reference!r}"
        )
    return provider_id, model_id, variant_id or None


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise LLMConfigurationError(f"JSON 中存在重复键: {key!r}")
        result[key] = value
    return result


def _mapping(value: Any, location: str) -> Mapping[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise LLMConfigurationError(f"{location} 必须是对象")
    return dict(value)


def _headers(value: Any, location: str) -> Mapping[str, str]:
    raw = _mapping(value, location)
    headers: dict[str, str] = {}
    for key, item in raw.items():
        header = _nonempty_text(key, f"{location} key")
        if not isinstance(item, str):
            raise LLMConfigurationError(f"{location}.{header} 必须是字符串")
        headers[header] = item
    return headers


def _first_value(
    mapping: Mapping[str, Any],
    *keys: str,
    default: Any = None,
) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value is not None:
            return value
    return default


def _nonempty_text(value: Any, location: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise LLMConfigurationError(f"{location} 必须是非空字符串")
    return value.strip()


def _http_url(value: str, location: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise LLMConfigurationError(f"{location} 必须是包含主机名的 http(s) URL")
    if parsed.query or parsed.fragment:
        raise LLMConfigurationError(f"{location} 不能包含 query 或 fragment")
    return value.rstrip("/")


def _reject_environment_reference(value: str, location: str) -> None:
    # Literal keys are a deliberate requirement for this deployment model.
    if value.startswith("$") or "{env:" in value.lower() or "${" in value:
        raise LLMConfigurationError(
            f"{location} 不允许环境变量引用；请在 git-ignored 的 llm.json 写入实际 apiKey"
        )


def _decimal(value: Any, location: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise LLMConfigurationError(f"{location} 必须是非负数") from error
    if not result.is_finite() or result < 0:
        raise LLMConfigurationError(f"{location} 必须是非负有限数")
    return result


def _positive_float(value: Any, location: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as error:
        raise LLMConfigurationError(f"{location} 必须是大于 0 的数") from error
    if result <= 0:
        raise LLMConfigurationError(f"{location} 必须大于 0")
    return result


def _float(value: Any, location: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as error:
        raise LLMConfigurationError(f"{location} 必须是数值") from error


def _nonnegative_int(value: Any, location: str) -> int:
    if isinstance(value, bool):
        raise LLMConfigurationError(f"{location} 必须是非负整数")
    try:
        result = int(value)
    except (TypeError, ValueError) as error:
        raise LLMConfigurationError(f"{location} 必须是非负整数") from error
    if result < 0 or (isinstance(value, float) and result != value):
        raise LLMConfigurationError(f"{location} 必须是非负整数")
    return result


def _optional_positive_int(value: Any, location: str) -> int | None:
    if value is None:
        return None
    result = _nonnegative_int(value, location)
    if result <= 0:
        raise LLMConfigurationError(f"{location} 必须大于 0")
    return result


def _optional_seed(value: Any, location: str) -> int | None:
    if value is None:
        return None
    result = _nonnegative_int(value, location)
    if result > 2**31 - 1:
        raise LLMConfigurationError(f"{location} 必须在 0 到 2147483647 之间")
    return result


def _optional_bounded_text(
    value: Any,
    location: str,
    *,
    max_length: int,
) -> str | None:
    if value is None:
        return None
    result = _nonempty_text(value, location)
    if len(result) > max_length:
        raise LLMConfigurationError(f"{location} 最长为 {max_length} 个字符")
    return result


def _optional_bool(value: Any, location: str) -> bool | None:
    if value is None:
        return None
    if not isinstance(value, bool):
        raise LLMConfigurationError(f"{location} 必须是布尔值")
    return value


def _optional_reasoning_effort(value: Any, location: str) -> ReasoningEffort | None:
    if value is None:
        return None
    try:
        return ReasoningEffort(value)
    except ValueError as error:
        options = ", ".join(item.value for item in ReasoningEffort)
        raise LLMConfigurationError(f"{location} 必须为 {options} 之一") from error


def _deep_merge(
    base: Mapping[str, Any],
    overlay: Mapping[str, Any],
) -> dict[str, Any]:
    result = deepcopy(dict(base))
    for key, value in overlay.items():
        previous = result.get(key)
        if isinstance(previous, Mapping) and isinstance(value, Mapping):
            result[key] = _deep_merge(previous, value)
        else:
            result[key] = deepcopy(value)
    return result


__all__ = [
    "LLM_CONFIG_SCHEMA_VERSION",
    "LLMCatalog",
    "LLMConfigurationError",
    "LLMResolvedProfile",
    "LLMTokenCost",
    "load_llm_catalog",
]
