"""LangGraph orchestration for validated OpenAI-compatible model calls."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
import json
from typing import Any, Generic, Literal, Protocol, TypeVar, TypedDict, cast

from langgraph.graph import END, START, StateGraph
from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError


RUNTIME_VERSION = "structured-llm-langgraph/1.0.0"
GRAPH_VERSION = "structured-output-graph/1.0.0"
RAW_RESPONSE_SCHEMA_VERSION = "artifex-llm-response/1.0.0"

OutputStrategy = Literal["json_object", "prompted_json"]
TModel = TypeVar("TModel", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class LLMUsage:
    """Framework-independent usage counters for one logical model run."""

    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    details: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class LLMUsageAccumulator:
    """Accumulate usage across semantic repair attempts."""

    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    details: dict[str, int] = field(default_factory=dict)

    def record_request(self) -> None:
        self.requests += 1

    def record_response(self, raw_usage: Mapping[str, Any] | None) -> None:
        if raw_usage is None:
            return
        input_tokens = _numeric_token(
            raw_usage,
            "prompt_tokens",
            "input_tokens",
        )
        output_tokens = _numeric_token(
            raw_usage,
            "completion_tokens",
            "output_tokens",
        )
        prompt_details = raw_usage.get("prompt_tokens_details")
        prompt_details = prompt_details if isinstance(prompt_details, Mapping) else {}
        cache_read_tokens = _first_numeric(
            raw_usage.get("cache_read_tokens"),
            raw_usage.get("prompt_cache_hit_tokens"),
            prompt_details.get("cached_tokens"),
        )
        cache_write_tokens = _first_numeric(
            raw_usage.get("cache_write_tokens"),
            raw_usage.get("cache_creation_input_tokens"),
            prompt_details.get("cache_write_tokens"),
        )
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.cache_read_tokens += cache_read_tokens
        self.cache_write_tokens += cache_write_tokens

        details = _usage_details(raw_usage)
        for key, value in details.items():
            self.details[key] = self.details.get(key, 0) + value

    def snapshot(self) -> LLMUsage:
        return LLMUsage(
            requests=self.requests,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            cache_read_tokens=self.cache_read_tokens,
            cache_write_tokens=self.cache_write_tokens,
            details=dict(self.details),
        )


@dataclass(frozen=True, slots=True)
class StructuredLLMResult(Generic[TModel]):
    output: TModel
    raw_response: dict[str, Any]
    usage: LLMUsage
    model_name: str
    output_strategy: OutputStrategy


@dataclass(frozen=True, slots=True)
class TextLLMResult:
    content: str
    raw_response: dict[str, Any]
    usage: LLMUsage
    model_name: str


class StructuredOutputRetry(ValueError):
    """Ask the model to repair an otherwise valid Pydantic output."""


class StructuredOutputError(RuntimeError):
    """Raised when the semantic repair budget cannot produce valid output."""

    def __init__(
        self,
        message: str,
        *,
        usage: LLMUsage,
        raw_response: dict[str, Any] | None,
    ) -> None:
        super().__init__(message)
        self.usage = usage
        self.raw_response = raw_response


class StructuredLLMRuntime(Protocol):
    """Business-facing model boundary; no provider SDK types escape it."""

    model_name: str
    provider: str
    endpoint_hostname: str
    base_url: str
    timeout_seconds: float
    output_strategy: OutputStrategy

    async def run(
        self,
        *,
        output_type: type[TModel],
        instructions: str,
        prompt: str,
        validation_context: dict[str, Any] | None = None,
        output_validator: Callable[[TModel], TModel] | None = None,
        retries: int = 0,
        model_settings: Mapping[str, Any] | None = None,
        usage: LLMUsageAccumulator | None = None,
    ) -> StructuredLLMResult[TModel]: ...

    async def complete_text(
        self,
        prompt: str,
        *,
        model_settings: Mapping[str, Any] | None = None,
        usage: LLMUsageAccumulator | None = None,
    ) -> TextLLMResult: ...

    async def close(self) -> None: ...


@dataclass(frozen=True, slots=True)
class _StructuredRequest(Generic[TModel]):
    output_type: type[TModel]
    instructions: str
    prompt: str
    validation_context: dict[str, Any] | None
    output_validator: Callable[[TModel], TModel] | None
    retries: int
    model_settings: Mapping[str, Any]
    usage: LLMUsageAccumulator


@dataclass(frozen=True, slots=True)
class ModelRequestCapabilities:
    """Provider/model request differences formerly supplied by model profiles."""

    max_tokens_parameter: Literal["max_tokens", "max_completion_tokens"] = "max_tokens"
    reasoning_enabled_by_default: bool = False
    reasoning_can_be_disabled: bool = False
    reasoning_effort_parameter: bool = False
    system_prompt_role: Literal["system", "user"] = "system"


class _GraphState(TypedDict, total=False):
    request: _StructuredRequest[Any]
    messages: list[dict[str, Any]]
    attempt: int
    content: str
    assistant_message: dict[str, Any]
    raw_response: dict[str, Any]
    output: BaseModel
    validation_error: str | None
    actual_model_name: str


class OpenAICompatibleRuntime:
    """Run bounded structured-output graphs over an OpenAI-compatible API."""

    def __init__(
        self,
        client: AsyncOpenAI,
        *,
        model_name: str,
        provider: str,
        request_provider: str | None = None,
        endpoint_hostname: str,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
        output_strategy: OutputStrategy,
        request_capabilities: ModelRequestCapabilities | None = None,
    ) -> None:
        self._client = client
        self.model_name = model_name
        # ``provider`` is the configured catalogue identifier used in
        # persisted usage/cost records.  Request-shape compatibility is a
        # separate concern: a catalogue may deliberately name an
        # OpenAI-compatible gateway differently from its upstream backend.
        self.provider = provider
        self._request_provider = request_provider or provider
        self.endpoint_hostname = endpoint_hostname
        self.base_url = base_url or f"https://{endpoint_hostname}"
        self.timeout_seconds = timeout_seconds or 0.0
        self.output_strategy = output_strategy
        self.request_capabilities = request_capabilities or ModelRequestCapabilities()
        self._structured_graph = self._build_structured_graph()

    def _build_structured_graph(self):
        builder = StateGraph(_GraphState)
        builder.add_node("call_model", self._call_model_node)
        builder.add_node("validate_output", self._validate_output_node)
        builder.add_node("repair_output", self._repair_output_node)
        builder.add_edge(START, "call_model")
        builder.add_edge("call_model", "validate_output")
        builder.add_conditional_edges(
            "validate_output",
            self._route_after_validation,
            {
                "done": END,
                "repair": "repair_output",
            },
        )
        builder.add_edge("repair_output", "call_model")
        return builder.compile(name="artifex_structured_output")

    async def run(
        self,
        *,
        output_type: type[TModel],
        instructions: str,
        prompt: str,
        validation_context: dict[str, Any] | None = None,
        output_validator: Callable[[TModel], TModel] | None = None,
        retries: int = 0,
        model_settings: Mapping[str, Any] | None = None,
        usage: LLMUsageAccumulator | None = None,
    ) -> StructuredLLMResult[TModel]:
        if retries < 0:
            raise ValueError("retries 不能小于 0")
        accumulator = usage or LLMUsageAccumulator()
        request = _StructuredRequest(
            output_type=output_type,
            instructions=instructions,
            prompt=prompt,
            validation_context=validation_context,
            output_validator=output_validator,
            retries=retries,
            model_settings=dict(model_settings or {}),
            usage=accumulator,
        )
        schema_text = _render_schema(output_type)
        system_prompt = (
            f"{instructions.strip()}\n\n"
            "Always respond with a JSON object that matches the supplied JSON "
            "Schema. Do not wrap it in Markdown or add explanatory text.\n"
            f"JSON Schema:\n{schema_text}"
        ).strip()
        initial_state: _GraphState = {
            "request": request,
            "messages": [
                {
                    "role": self.request_capabilities.system_prompt_role,
                    "content": system_prompt,
                },
                {"role": "user", "content": prompt},
            ],
            "attempt": 0,
            "validation_error": None,
        }
        state = await self._structured_graph.ainvoke(
            initial_state,
            # This graph is a transient implementation detail of one model
            # request.  When it runs from an Agent LangGraph node, LangGraph
            # propagates the parent runnable config (including its fenced
            # checkpointer and Run thread_id) through the context.  LangGraph
            # only drops that ambient configurable mapping when the child
            # supplies an explicit checkpoint coordinate, so use a synthetic
            # thread id for this graph and leave it otherwise unconfigured.
            # The graph has no checkpointer and therefore cannot persist this
            # transient coordinate or touch the outer Run's namespace.
            config={
                "recursion_limit": max(10, (retries + 1) * 4),
                "configurable": {
                    "thread_id": "artifex-structured-output",
                },
            },
        )
        output = cast(TModel, state["output"])
        return StructuredLLMResult(
            output=output,
            raw_response=state["raw_response"],
            usage=accumulator.snapshot(),
            model_name=state["actual_model_name"],
            output_strategy=self.output_strategy,
        )

    async def complete_text(
        self,
        prompt: str,
        *,
        model_settings: Mapping[str, Any] | None = None,
        usage: LLMUsageAccumulator | None = None,
    ) -> TextLLMResult:
        accumulator = usage or LLMUsageAccumulator()
        accumulator.record_request()
        completion = await self._client.chat.completions.create(
            model=self.model_name,
            messages=[{"role": "user", "content": prompt}],
            **self._request_options(model_settings or {}, structured=False),
        )
        raw_completion = completion.model_dump(mode="json")
        accumulator.record_response(_raw_usage(raw_completion))
        content = _message_content(completion.choices[0].message.content)
        if not content.strip():
            raise RuntimeError("模型健康检查未返回文本内容")
        raw_response = self._response_envelope(
            raw_completion,
            attempt=1,
            output_strategy=None,
        )
        return TextLLMResult(
            content=content,
            raw_response=raw_response,
            usage=accumulator.snapshot(),
            model_name=str(completion.model),
        )

    async def close(self) -> None:
        await self._client.close()

    async def _call_model_node(self, state: _GraphState) -> _GraphState:
        request = state["request"]
        attempt = state.get("attempt", 0) + 1
        request.usage.record_request()
        completion = await self._client.chat.completions.create(
            model=self.model_name,
            messages=cast(Any, state["messages"]),
            **self._request_options(request.model_settings, structured=True),
        )
        raw_completion = completion.model_dump(mode="json")
        request.usage.record_response(_raw_usage(raw_completion))
        content = _message_content(completion.choices[0].message.content)
        assistant_message = _assistant_message(
            completion.choices[0].message.model_dump(
                mode="json",
                exclude_none=True,
            ),
            content,
        )
        return {
            "attempt": attempt,
            "content": content,
            "assistant_message": assistant_message,
            "raw_response": self._response_envelope(
                raw_completion,
                attempt=attempt,
                output_strategy=self.output_strategy,
            ),
            "actual_model_name": str(completion.model),
            "validation_error": None,
        }

    def _validate_output_node(self, state: _GraphState) -> _GraphState:
        request = state["request"]
        try:
            output = request.output_type.model_validate_json(
                _json_content(state["content"]),
                context=request.validation_context,
            )
            if request.output_validator is not None:
                output = request.output_validator(output)
        except (StructuredOutputRetry, ValidationError) as error:
            if state["attempt"] <= request.retries:
                return {
                    "validation_error": (f"{type(error).__name__}: {error}")[:8000],
                }
            raise StructuredOutputError(
                "结构化模型输出在修复预算内仍未通过校验："
                f"{type(error).__name__}: {error}",
                usage=request.usage.snapshot(),
                raw_response=state.get("raw_response"),
            ) from error
        return {"output": output, "validation_error": None}

    @staticmethod
    def _route_after_validation(state: _GraphState) -> Literal["done", "repair"]:
        return "repair" if state.get("validation_error") else "done"

    @staticmethod
    def _repair_output_node(state: _GraphState) -> _GraphState:
        request = state["request"]
        repair_prompt = (
            "The previous JSON response failed validation. Return a corrected "
            "JSON object only. Preserve valid values and fix every reported "
            "error.\n"
            f"Validation error:\n{state['validation_error']}\n"
            f"JSON Schema:\n{_render_schema(request.output_type)}"
        )
        return {
            "messages": [
                *state["messages"],
                state["assistant_message"],
                {"role": "user", "content": repair_prompt},
            ]
        }

    def _request_options(
        self,
        model_settings: Mapping[str, Any],
        *,
        structured: bool,
    ) -> dict[str, Any]:
        settings = deepcopy(dict(model_settings))
        self._apply_request_capabilities(settings)
        options: dict[str, Any] = {}
        for key in (
            "frequency_penalty",
            "max_completion_tokens",
            "max_tokens",
            "presence_penalty",
            "reasoning_effort",
            "seed",
            "stop",
            "temperature",
            "timeout",
            "top_p",
        ):
            if key in settings:
                options[key] = settings.pop(key)

        extra_body = settings.pop("extra_body", {})
        if not isinstance(extra_body, dict):
            raise TypeError("model_settings.extra_body 必须是对象")
        extra_body = deepcopy(extra_body)
        thinking = settings.pop("thinking", None)
        if thinking is not None:
            _apply_thinking_setting(
                extra_body,
                provider=self._request_provider,
                enabled=bool(thinking),
            )
        if settings:
            extra_body.update(settings)
        if extra_body:
            options["extra_body"] = extra_body
        if structured and self.output_strategy == "json_object":
            options["response_format"] = {"type": "json_object"}
        return options

    def _apply_request_capabilities(self, settings: dict[str, Any]) -> None:
        if (
            self.request_capabilities.max_tokens_parameter == "max_completion_tokens"
            and "max_tokens" in settings
            and "max_completion_tokens" not in settings
        ):
            settings["max_completion_tokens"] = settings.pop("max_tokens")

        if not self.request_capabilities.reasoning_effort_parameter:
            return
        thinking = settings.pop("thinking", None)
        reasoning_supported = (
            self.request_capabilities.reasoning_enabled_by_default
            or self.request_capabilities.reasoning_can_be_disabled
        )
        if "reasoning_effort" not in settings and reasoning_supported:
            if thinking is True:
                settings["reasoning_effort"] = "medium"
            elif (
                thinking is False
                and self.request_capabilities.reasoning_can_be_disabled
            ):
                settings["reasoning_effort"] = "none"

        reasoning_effort = settings.get("reasoning_effort")
        reasoning_active = (
            reasoning_effort != "none"
            if reasoning_effort is not None
            else self.request_capabilities.reasoning_enabled_by_default
        )
        if not reasoning_active:
            return
        for key in (
            "frequency_penalty",
            "presence_penalty",
            "seed",
            "temperature",
            "top_p",
        ):
            settings.pop(key, None)

    def _response_envelope(
        self,
        raw_completion: dict[str, Any],
        *,
        attempt: int,
        output_strategy: OutputStrategy | None,
    ) -> dict[str, Any]:
        return {
            "kind": "response",
            "schema_version": RAW_RESPONSE_SCHEMA_VERSION,
            "runtime_version": RUNTIME_VERSION,
            "graph_version": GRAPH_VERSION,
            "provider": self.provider,
            "endpoint_hostname": self.endpoint_hostname,
            "configured_model": self.model_name,
            "actual_model": raw_completion.get("model", self.model_name),
            "request_id": raw_completion.get("id"),
            "output_strategy": output_strategy,
            "attempt": attempt,
            "response": raw_completion,
        }


def _render_schema(output_type: type[BaseModel]) -> str:
    return json.dumps(
        output_type.model_json_schema(),
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _json_content(content: str) -> str:
    stripped = content.strip()
    if stripped.startswith("```") and stripped.endswith("```"):
        first_newline = stripped.find("\n")
        if first_newline != -1:
            stripped = stripped[first_newline + 1 : -3].strip()
    return stripped


def _message_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, Mapping) and isinstance(part.get("text"), str):
                parts.append(cast(str, part["text"]))
        if parts:
            return "".join(parts)
    return ""


def _assistant_message(
    raw_message: Mapping[str, Any],
    content: str,
) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    for key in ("reasoning", "reasoning_content", "reasoning_details"):
        value = raw_message.get(key)
        if value not in (None, "", []):
            message[key] = value
    return message


def _raw_usage(raw_completion: Mapping[str, Any]) -> Mapping[str, Any] | None:
    value = raw_completion.get("usage")
    return value if isinstance(value, Mapping) else None


def _numeric_token(raw: Mapping[str, Any], *keys: str) -> int:
    return _first_numeric(*(raw.get(key) for key in keys))


def _first_numeric(*values: Any) -> int:
    for value in values:
        if isinstance(value, int | float) and not isinstance(value, bool):
            return int(value)
    return 0


def _usage_details(raw_usage: Mapping[str, Any]) -> dict[str, int]:
    ignored = {
        "completion_tokens",
        "input_tokens",
        "output_tokens",
        "prompt_tokens",
        "total_tokens",
    }
    details: dict[str, int] = {}
    for key, value in raw_usage.items():
        if key in ignored:
            continue
        if isinstance(value, int | float) and not isinstance(value, bool):
            details[key] = int(value)
            continue
        if not isinstance(value, Mapping):
            continue
        for nested_key, nested_value in value.items():
            if isinstance(nested_value, int | float) and not isinstance(
                nested_value, bool
            ):
                detail_key = (
                    str(nested_key)
                    if key == "completion_tokens_details"
                    else f"{key}.{nested_key}"
                )
                details[detail_key] = int(nested_value)
    return details


def _apply_thinking_setting(
    extra_body: dict[str, Any],
    *,
    provider: str,
    enabled: bool,
) -> None:
    if provider == "openrouter":
        extra_body["reasoning"] = (
            {"effort": "medium", "enabled": True} if enabled else {"effort": "none"}
        )
    elif provider == "ollama":
        extra_body["reasoning_effort"] = "medium" if enabled else "none"
    elif provider == "zai":
        extra_body["thinking"] = {
            "type": "enabled" if enabled else "disabled",
            "clear_thinking": False,
        }
    else:
        extra_body["thinking"] = {"type": "enabled" if enabled else "disabled"}


__all__ = [
    "GRAPH_VERSION",
    "LLMUsage",
    "LLMUsageAccumulator",
    "ModelRequestCapabilities",
    "OpenAICompatibleRuntime",
    "OutputStrategy",
    "RAW_RESPONSE_SCHEMA_VERSION",
    "RUNTIME_VERSION",
    "StructuredLLMResult",
    "StructuredLLMRuntime",
    "StructuredOutputError",
    "StructuredOutputRetry",
    "TextLLMResult",
]
