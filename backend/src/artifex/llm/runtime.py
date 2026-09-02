"""LangGraph orchestration for validated OpenAI-compatible model calls."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
import json
import re
from typing import Any, Generic, Literal, Protocol, TypeVar, TypedDict, cast

from langgraph.graph import END, START, StateGraph
from loguru import logger
from openai import AsyncOpenAI, BadRequestError
from pydantic import BaseModel, ValidationError


RUNTIME_VERSION = "structured-llm-langgraph/1.2.0"
GRAPH_VERSION = "structured-output-graph/1.1.0"
RAW_RESPONSE_SCHEMA_VERSION = "artifex-llm-response/1.2.0"
# Internal, server-owned routing key. It is removed before request settings are
# forwarded to an OpenAI-compatible endpoint.
MODEL_OVERRIDE_SETTING = "__artifex_model_name"

_REPETITION_TOKEN = re.compile(
    r"[\u3400-\u4dbf\u4e00-\u9fff]|[A-Za-z0-9_]+|[^\w\s]",
    flags=re.UNICODE,
)
_REPETITION_MIN_PERIOD_TOKENS = 4
_REPETITION_MAX_PERIOD_TOKENS = 256
_REPETITION_MIN_SPAN_TOKENS = 96
_REPETITION_SCAN_TOKENS = 4096

OutputStrategy = Literal["json_object", "prompted_json"]
TModel = TypeVar("TModel", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class ContentDelta:
    """One incremental content chunk from a streaming model response."""

    text: str
    reset: bool = False
    """True when every previously delivered delta must be discarded.

    The runtime emits a reset before each fresh model attempt so consumers
    never mix text from a failed attempt into the current one.
    """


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


@dataclass(frozen=True, slots=True)
class LLMToolDefinition:
    """One provider-neutral function exposed for a single model request."""

    name: str
    description: str
    input_schema: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class LLMToolCall:
    """Validated transport projection of a provider-native function call."""

    call_id: str
    name: str
    arguments: dict[str, Any]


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
    max_retries: int
    route_config_version: str | None
    output_strategy: OutputStrategy

    async def run(
        self,
        *,
        output_type: type[TModel],
        instructions: str,
        prompt: str,
        validation_context: dict[str, Any] | None = None,
        output_validator: Callable[[TModel], TModel] | None = None,
        regeneration_instructions: str | None = None,
        retries: int | None = None,
        model_settings: Mapping[str, Any] | None = None,
        usage: LLMUsageAccumulator | None = None,
        tools: Sequence[LLMToolDefinition] = (),
        tool_choice: Literal["auto", "required"] | None = None,
        tool_call_adapter: (
            Callable[[tuple[LLMToolCall, ...]], Mapping[str, Any]] | None
        ) = None,
        on_content_delta: Callable[[ContentDelta], Awaitable[None]] | None = None,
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
    regeneration_instructions: str | None
    retries: int
    model_settings: Mapping[str, Any]
    requested_model: str
    output_strategy: OutputStrategy
    request_capabilities: ModelRequestCapabilities
    usage: LLMUsageAccumulator
    tools: tuple[LLMToolDefinition, ...]
    tool_choice: Literal["auto", "required"] | None
    tool_call_adapter: Callable[[tuple[LLMToolCall, ...]], Mapping[str, Any]] | None
    on_content_delta: Callable[[ContentDelta], Awaitable[None]] | None


@dataclass(frozen=True, slots=True)
class _ModelCallResult:
    """Provider-neutral projection of one completed model call.

    Both the streaming and the non-streaming path funnel through this shape so
    validation, tool adaptation, and the response envelope stay identical.
    """

    content: str
    tool_calls: tuple[dict[str, Any], ...]
    finish_reason: str | None
    raw_message: dict[str, Any]
    raw_completion: dict[str, Any]
    model_name: str

    @classmethod
    def from_completion(cls, completion: Any) -> _ModelCallResult:
        raw_completion = completion.model_dump(mode="json")
        choice = completion.choices[0]
        message = choice.message
        return cls(
            content=_message_content(message.content),
            tool_calls=tuple(
                call.model_dump(mode="json")
                for call in (message.tool_calls or ())
            ),
            finish_reason=str(choice.finish_reason or "") or None,
            raw_message=message.model_dump(mode="json", exclude_none=True),
            raw_completion=raw_completion,
            model_name=str(completion.model),
        )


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
    base_messages: list[dict[str, Any]]
    messages: list[dict[str, Any]]
    attempt: int
    content: str
    assistant_message: dict[str, Any]
    raw_response: dict[str, Any]
    output: BaseModel
    validation_error: str | None
    retry_mode: Literal["repair", "regenerate"] | None
    native_tool_error: str | None
    finish_reason: str | None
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
        default_retries: int = 0,
        default_model_settings: Mapping[str, Any] | None = None,
        route_config_version: str | None = None,
        output_strategy: OutputStrategy,
        request_capabilities: ModelRequestCapabilities | None = None,
        output_strategy_resolver: Callable[[str], OutputStrategy] | None = None,
        request_capabilities_resolver: (
            Callable[[str], ModelRequestCapabilities] | None
        ) = None,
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
        self.timeout_seconds = timeout_seconds if timeout_seconds is not None else 0.0
        if default_retries < 0:
            raise ValueError("default_retries 不能小于 0")
        self.max_retries = default_retries
        self._default_model_settings = deepcopy(dict(default_model_settings or {}))
        self.route_config_version = route_config_version
        self.output_strategy = output_strategy
        self.request_capabilities = request_capabilities or ModelRequestCapabilities()
        self._output_strategy_resolver = output_strategy_resolver
        self._request_capabilities_resolver = request_capabilities_resolver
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
        regeneration_instructions: str | None = None,
        retries: int | None = None,
        model_settings: Mapping[str, Any] | None = None,
        usage: LLMUsageAccumulator | None = None,
        tools: Sequence[LLMToolDefinition] = (),
        tool_choice: Literal["auto", "required"] | None = None,
        tool_call_adapter: (
            Callable[[tuple[LLMToolCall, ...]], Mapping[str, Any]] | None
        ) = None,
        on_content_delta: Callable[[ContentDelta], Awaitable[None]] | None = None,
    ) -> StructuredLLMResult[TModel]:
        effective_retries = self.max_retries if retries is None else retries
        if effective_retries < 0:
            raise ValueError("retries 不能小于 0")
        configured_tools = tuple(tools)
        if bool(configured_tools) != (tool_call_adapter is not None):
            raise ValueError("原生 Tool 调用需要同时提供 Tool 目录和结果适配器")
        if tool_choice is not None and not configured_tools:
            raise ValueError("tool_choice 需要非空 Tool 目录")
        accumulator = usage or LLMUsageAccumulator()
        resolved_model_settings = _merge_model_settings(
            self._default_model_settings,
            model_settings or {},
        )
        requested_model = self._request_model_name(resolved_model_settings)
        output_strategy = self._output_strategy_for(requested_model)
        request_capabilities = self._request_capabilities_for(requested_model)
        request = _StructuredRequest(
            output_type=output_type,
            instructions=instructions,
            prompt=prompt,
            validation_context=validation_context,
            output_validator=output_validator,
            regeneration_instructions=(
                regeneration_instructions.strip()
                if regeneration_instructions and regeneration_instructions.strip()
                else None
            ),
            retries=effective_retries,
            model_settings=resolved_model_settings,
            requested_model=requested_model,
            output_strategy=output_strategy,
            request_capabilities=request_capabilities,
            usage=accumulator,
            tools=configured_tools,
            tool_choice=tool_choice,
            tool_call_adapter=tool_call_adapter,
            on_content_delta=on_content_delta,
        )
        schema_text = _render_schema(output_type)
        system_prompt = (
            f"{instructions.strip()}\n\n"
            "Always respond with a JSON object that matches the supplied JSON "
            "Schema. Do not wrap it in Markdown or add explanatory text.\n"
            f"JSON Schema:\n{schema_text}"
        ).strip()
        base_messages = [
            {
                "role": request_capabilities.system_prompt_role,
                "content": system_prompt,
            },
            {"role": "user", "content": prompt},
        ]
        initial_state: _GraphState = {
            "request": request,
            "base_messages": base_messages,
            "messages": base_messages,
            "attempt": 0,
            "validation_error": None,
            "retry_mode": None,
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
                "recursion_limit": max(10, (effective_retries + 1) * 4),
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
            output_strategy=output_strategy,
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
        resolved_model_settings = _merge_model_settings(
            self._default_model_settings,
            model_settings or {},
        )
        requested_model = self._request_model_name(resolved_model_settings)
        request_capabilities = self._request_capabilities_for(requested_model)
        request_options = self._request_options(
            resolved_model_settings,
            structured=False,
            request_capabilities=request_capabilities,
        )
        completion = await self._client.chat.completions.create(
            model=requested_model,
            messages=[{"role": "user", "content": prompt}],
            **request_options,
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
            request_options=request_options,
            configured_model=requested_model,
            finish_reason=str(completion.choices[0].finish_reason or "") or None,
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
        retry_mode = state.get("retry_mode")
        retry_reason = state.get("validation_error") if retry_mode else None
        request.usage.record_request()
        request_options = self._request_options(
            request.model_settings,
            structured=True,
            native_tools=bool(request.tools),
            output_strategy=request.output_strategy,
            request_capabilities=request.request_capabilities,
        )
        if request.tools:
            request_options["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": deepcopy(dict(tool.input_schema)),
                    },
                }
                for tool in request.tools
            ]
            request_options["tool_choice"] = request.tool_choice or "auto"
        if request.on_content_delta is not None:
            # Every attempt restarts the delta sequence: a consumer that already
            # rendered partial text from a failed attempt must discard it.
            await request.on_content_delta(ContentDelta(text="", reset=True))
            call = await self._streaming_model_call(
                request,
                state["messages"],
                request_options,
            )
        else:
            completion = await self._client.chat.completions.create(
                model=request.requested_model,
                messages=cast(Any, state["messages"]),
                **request_options,
            )
            call = _ModelCallResult.from_completion(completion)
        raw_completion = call.raw_completion
        request.usage.record_response(_raw_usage(raw_completion))
        content = call.content
        finish_reason = call.finish_reason
        native_tool_error: str | None = None
        if call.tool_calls:
            if request.tool_call_adapter is None:
                native_tool_error = "Provider 返回了本次请求未声明的原生 Tool 调用"
            else:
                try:
                    native_calls = tuple(
                        _native_tool_call(raw_call) for raw_call in call.tool_calls
                    )
                    adapted = request.tool_call_adapter(native_calls)
                    if not isinstance(adapted, Mapping):
                        raise TypeError("原生 Tool 适配器必须返回 JSON 对象")
                    content = json.dumps(
                        adapted,
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                except (StructuredOutputRetry, TypeError, ValueError) as error:
                    native_tool_error = f"{type(error).__name__}: {error}"
            if native_tool_error and not content:
                content = json.dumps(
                    {"invalid_tool_call": native_tool_error},
                    ensure_ascii=False,
                )
        assistant_message = _assistant_message(
            call.raw_message,
            content,
        )
        return {
            "attempt": attempt,
            "content": content,
            "assistant_message": assistant_message,
            "raw_response": self._response_envelope(
                raw_completion,
                attempt=attempt,
                output_strategy=request.output_strategy,
                request_options=request_options,
                configured_model=request.requested_model,
                finish_reason=finish_reason,
                retry_mode=retry_mode,
                retry_reason=retry_reason,
            ),
            "actual_model_name": call.model_name,
            "validation_error": None,
            "finish_reason": finish_reason,
            "native_tool_error": native_tool_error,
        }

    async def _streaming_model_call(
        self,
        request: _StructuredRequest[Any],
        messages: list[dict[str, Any]],
        request_options: dict[str, Any],
    ) -> _ModelCallResult:
        """Stream one completion, falling back to non-streaming on rejection.

        ``stream_options`` is attempted first because it restores the usage
        accounting the budget relies on; a gateway that rejects it is retried
        without the parameter, and a gateway that rejects streaming entirely
        falls back to one non-streaming call. Any already-delivered deltas are
        re-published through the reset marker so partial text is replaced.
        """

        listener = request.on_content_delta
        assert listener is not None
        emitted = [False]
        last_stream_error: BadRequestError | None = None
        for extra_options in (
            {"stream_options": {"include_usage": True}},
            {},
        ):
            emitted[0] = False
            try:
                return await self._stream_model_call_once(
                    request,
                    messages,
                    request_options,
                    listener,
                    emitted,
                    extra_options,
                )
            except BadRequestError as error:
                last_stream_error = error
                if emitted[0]:
                    break
        logger.warning(
            "Structured model streaming rejected; falling back to one buffered "
            "call, the client will not see incremental output: provider={} "
            "model={} error_type={} summary={}",
            self.provider,
            request.requested_model,
            type(last_stream_error).__name__ if last_stream_error else "<none>",
            str(last_stream_error)[:300] if last_stream_error else "<none>",
        )
        completion = await self._client.chat.completions.create(
            model=request.requested_model,
            messages=cast(Any, messages),
            **request_options,
        )
        result = _ModelCallResult.from_completion(completion)
        if emitted[0]:
            await listener(ContentDelta(text=result.content, reset=True))
        return result

    async def _stream_model_call_once(
        self,
        request: _StructuredRequest[Any],
        messages: list[dict[str, Any]],
        request_options: dict[str, Any],
        listener: Callable[[ContentDelta], Awaitable[None]],
        emitted: list[bool],
        extra_options: dict[str, Any],
    ) -> _ModelCallResult:
        options: dict[str, Any] = {
            **request_options,
            "stream": True,
            **extra_options,
        }
        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        tool_calls: dict[int, dict[str, Any]] = {}
        finish_reason: str | None = None
        completion_id: str | None = None
        actual_model: str | None = None
        usage: Mapping[str, Any] | None = None
        stream = await self._client.chat.completions.create(
            model=request.requested_model,
            messages=cast(Any, messages),
            **options,
        )
        try:
            async for chunk in stream:
                chunk_usage = getattr(chunk, "usage", None)
                if chunk_usage is not None:
                    usage = chunk_usage.model_dump(mode="json")
                choices = getattr(chunk, "choices", None) or ()
                if not choices:
                    continue
                choice = choices[0]
                if completion_id is None and getattr(chunk, "id", None):
                    completion_id = str(chunk.id)
                if getattr(chunk, "model", None):
                    actual_model = str(chunk.model)
                delta = choice.delta
                piece = _message_content(getattr(delta, "content", None))
                if piece:
                    content_parts.append(piece)
                    emitted[0] = True
                    await listener(ContentDelta(text=piece))
                for reasoning_key in ("reasoning_content", "reasoning"):
                    reasoning_piece = getattr(delta, reasoning_key, None)
                    if isinstance(reasoning_piece, str) and reasoning_piece:
                        reasoning_parts.append(reasoning_piece)
                for raw_call in getattr(delta, "tool_calls", None) or ():
                    index = (
                        raw_call.index
                        if isinstance(raw_call.index, int)
                        else len(tool_calls)
                    )
                    merged = tool_calls.setdefault(
                        index,
                        {
                            "id": "",
                            "type": "function",
                            "function": {"name": "", "arguments": ""},
                        },
                    )
                    if isinstance(raw_call.id, str) and raw_call.id:
                        merged["id"] = raw_call.id
                    function = getattr(raw_call, "function", None)
                    if function is not None:
                        if isinstance(function.name, str) and function.name:
                            merged["function"]["name"] = (
                                merged["function"]["name"] or function.name
                            )
                        if isinstance(function.arguments, str):
                            merged["function"]["arguments"] += function.arguments
                if choice.finish_reason:
                    finish_reason = str(choice.finish_reason)
        finally:
            close = getattr(stream, "close", None)
            if close is not None:
                await close()
        content = "".join(content_parts)
        raw_message: dict[str, Any] = {"role": "assistant", "content": content}
        reasoning = "".join(reasoning_parts)
        if reasoning:
            raw_message["reasoning_content"] = reasoning
        ordered_calls = [tool_calls[key] for key in sorted(tool_calls)]
        raw_completion = {
            "id": completion_id,
            "model": actual_model or request.requested_model,
            "object": "chat.completion",
            "usage": usage,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": finish_reason,
                    "message": raw_message,
                    "tool_calls": ordered_calls or None,
                }
            ],
        }
        return _ModelCallResult(
            content=content,
            tool_calls=tuple(ordered_calls),
            finish_reason=finish_reason,
            raw_message=raw_message,
            raw_completion=raw_completion,
            model_name=actual_model or request.requested_model,
        )

    def _validate_output_node(self, state: _GraphState) -> _GraphState:
        request = state["request"]
        regeneration_reason = _content_regeneration_reason(
            state["content"],
            finish_reason=state.get("finish_reason"),
        )
        try:
            if state.get("native_tool_error"):
                raise StructuredOutputRetry(state["native_tool_error"])
            if regeneration_reason:
                raise StructuredOutputRetry(regeneration_reason)
            output = request.output_type.model_validate_json(
                _json_content(state["content"]),
                context=request.validation_context,
            )
            if request.output_validator is not None:
                output = request.output_validator(output)
        except (StructuredOutputRetry, ValidationError) as error:
            if state["attempt"] <= request.retries:
                retry_mode: Literal["repair", "regenerate"] = (
                    "regenerate"
                    if regeneration_reason
                    or _validation_requires_fresh_regeneration(error)
                    else "repair"
                )
                return {
                    "validation_error": (
                        _concise_regeneration_error(error)
                        if retry_mode == "regenerate"
                        else (f"{type(error).__name__}: {error}")[:8000]
                    ),
                    "retry_mode": retry_mode,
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
        if state.get("retry_mode") == "regenerate":
            domain_instructions = request.regeneration_instructions or (
                "Rebuild the result from the original user input. Deduplicate "
                "all semantic items and all identifier arrays before emitting JSON."
            )
            regeneration_prompt = (
                "Discard the previous response completely. Generate a new JSON "
                "object from the original user input and JSON Schema; do not "
                "continue, quote, patch, or copy the failed response. Keep the "
                "new result concise and finish the JSON object.\n"
                f"Regeneration attempt: {state['attempt']}.\n"
                f"Regeneration rules:\n{domain_instructions}\n"
                f"Reason the previous response was discarded:\n"
                f"{state['validation_error']}"
            )
            return {
                "messages": [
                    *state["base_messages"],
                    {"role": "user", "content": regeneration_prompt},
                ]
            }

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
        native_tools: bool = False,
        output_strategy: OutputStrategy | None = None,
        request_capabilities: ModelRequestCapabilities | None = None,
    ) -> dict[str, Any]:
        settings = deepcopy(dict(model_settings))
        settings.pop(MODEL_OVERRIDE_SETTING, None)
        capabilities = request_capabilities or self.request_capabilities
        self._apply_request_capabilities(settings, capabilities)
        options: dict[str, Any] = {}
        for key in (
            "frequency_penalty",
            "logit_bias",
            "logprobs",
            "max_completion_tokens",
            "max_tokens",
            "n",
            "parallel_tool_calls",
            "presence_penalty",
            "reasoning_effort",
            "response_format",
            "seed",
            "service_tier",
            "stop",
            "temperature",
            "timeout",
            "tool_choice",
            "top_p",
            "top_logprobs",
            "user",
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
        strategy = output_strategy or self.output_strategy
        if structured and not native_tools and strategy == "json_object":
            options.setdefault("response_format", {"type": "json_object"})
        return options

    def _request_model_name(self, model_settings: Mapping[str, Any]) -> str:
        value = model_settings.get(MODEL_OVERRIDE_SETTING)
        if value is None:
            return self.model_name
        if not isinstance(value, str) or not value.strip():
            raise TypeError(f"model_settings.{MODEL_OVERRIDE_SETTING} 必须是非空字符串")
        return value.strip()

    def _output_strategy_for(self, model_name: str) -> OutputStrategy:
        if model_name == self.model_name or self._output_strategy_resolver is None:
            return self.output_strategy
        return self._output_strategy_resolver(model_name)

    def _request_capabilities_for(
        self,
        model_name: str,
    ) -> ModelRequestCapabilities:
        if model_name == self.model_name or self._request_capabilities_resolver is None:
            return self.request_capabilities
        return self._request_capabilities_resolver(model_name)

    @staticmethod
    def _apply_request_capabilities(
        settings: dict[str, Any],
        request_capabilities: ModelRequestCapabilities,
    ) -> None:
        if (
            request_capabilities.max_tokens_parameter == "max_completion_tokens"
            and "max_tokens" in settings
            and "max_completion_tokens" not in settings
        ):
            settings["max_completion_tokens"] = settings.pop("max_tokens")

        if not request_capabilities.reasoning_effort_parameter:
            return
        thinking = settings.pop("thinking", None)
        reasoning_supported = (
            request_capabilities.reasoning_enabled_by_default
            or request_capabilities.reasoning_can_be_disabled
        )
        if "reasoning_effort" not in settings and reasoning_supported:
            if thinking is True:
                settings["reasoning_effort"] = "medium"
            elif thinking is False and request_capabilities.reasoning_can_be_disabled:
                settings["reasoning_effort"] = "none"

        reasoning_effort = settings.get("reasoning_effort")
        reasoning_active = (
            reasoning_effort != "none"
            if reasoning_effort is not None
            else request_capabilities.reasoning_enabled_by_default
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
        request_options: Mapping[str, Any],
        configured_model: str | None = None,
        finish_reason: str | None = None,
        retry_mode: Literal["repair", "regenerate"] | None = None,
        retry_reason: str | None = None,
    ) -> dict[str, Any]:
        envelope: dict[str, Any] = {
            "kind": "response",
            "schema_version": RAW_RESPONSE_SCHEMA_VERSION,
            "runtime_version": RUNTIME_VERSION,
            "graph_version": GRAPH_VERSION,
            "provider": self.provider,
            "endpoint_hostname": self.endpoint_hostname,
            "configured_model": configured_model or self.model_name,
            "actual_model": raw_completion.get(
                "model", configured_model or self.model_name
            ),
            "request_id": raw_completion.get("id"),
            "route_config_version": self.route_config_version,
            "request_settings": _request_settings_trace(request_options),
            "output_strategy": output_strategy,
            "attempt": attempt,
            "response": raw_completion,
        }
        if finish_reason:
            envelope["finish_reason"] = finish_reason
        if retry_mode:
            envelope["retry"] = {
                "mode": retry_mode,
                "reason": retry_reason,
                "strategy": (
                    "fresh_context_same_decoding_settings"
                    if retry_mode == "regenerate"
                    else "contextual_repair"
                ),
            }
        return envelope


def _content_regeneration_reason(
    content: str,
    *,
    finish_reason: str | None,
) -> str | None:
    normalized_finish_reason = (finish_reason or "").strip().casefold()
    if normalized_finish_reason in {"length", "max_tokens", "max_output_tokens"}:
        return "模型输出达到长度上限，必须放弃当前答案并从原始输入精简重生成"
    if _contains_repetitive_output_loop(content):
        return "检测到模型循环输出重复片段，必须放弃当前答案并从原始输入重生成"
    return None


def _contains_repetitive_output_loop(content: str) -> bool:
    tokens = _REPETITION_TOKEN.findall(content)
    if len(tokens) < _REPETITION_MIN_SPAN_TOKENS:
        return False
    tokens = tokens[-_REPETITION_SCAN_TOKENS:]
    maximum_period = min(_REPETITION_MAX_PERIOD_TOKENS, len(tokens) // 3)
    for period in range(_REPETITION_MIN_PERIOD_TOKENS, maximum_period + 1):
        copies = max(3, (_REPETITION_MIN_SPAN_TOKENS + period - 1) // period)
        repeated_width = period * copies
        if repeated_width > len(tokens):
            continue
        block = tokens[-period:]
        if all(
            tokens[-(copy_index + 1) * period : -copy_index * period] == block
            for copy_index in range(1, copies)
        ):
            return True
    return False


def _validation_requires_fresh_regeneration(
    error: StructuredOutputRetry | ValidationError,
) -> bool:
    if isinstance(error, ValidationError):
        messages = [str(item.get("msg", "")) for item in error.errors()]
    else:
        messages = [str(error)]
    return any(
        marker in message.casefold()
        for message in messages
        for marker in (
            "重复",
            "duplicate",
            "同名技能 category",
            "循环输出",
            "repetitive output",
        )
    )


def _concise_regeneration_error(
    error: StructuredOutputRetry | ValidationError,
) -> str:
    if not isinstance(error, ValidationError):
        return f"{type(error).__name__}: {error}"[:8000]
    details = []
    for item in error.errors():
        location = ".".join(str(part) for part in item.get("loc", ())) or "$"
        details.append(f"{location}: {item.get('msg', 'validation failed')}")
    return ("ValidationError: " + "; ".join(details))[:8000]


def _merge_model_settings(
    base: Mapping[str, Any],
    overlay: Mapping[str, Any],
) -> dict[str, Any]:
    """Merge per-call settings over the route defaults without losing body data."""
    result = deepcopy(dict(base))
    for key, value in overlay.items():
        previous = result.get(key)
        if isinstance(previous, Mapping) and isinstance(value, Mapping):
            result[key] = _merge_model_settings(previous, value)
        else:
            result[key] = deepcopy(value)
    return result


def _request_settings_trace(request_options: Mapping[str, Any]) -> dict[str, Any]:
    """Return a secret-free snapshot of the effective generation controls."""
    trace: dict[str, Any] = {}
    for key in (
        "temperature",
        "top_p",
        "seed",
        "max_tokens",
        "max_completion_tokens",
        "reasoning_effort",
        "response_format",
    ):
        if key in request_options:
            trace[key] = deepcopy(request_options[key])

    extra_body = request_options.get("extra_body")
    if isinstance(extra_body, Mapping):
        provider_overrides = {
            key: deepcopy(extra_body[key])
            for key in (
                "enable_thinking",
                "thinking",
                "reasoning",
                "reasoning_effort",
            )
            if key in extra_body
        }
        if provider_overrides:
            trace["provider_overrides"] = provider_overrides
    return trace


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


def _native_tool_call(raw_call: Mapping[str, Any]) -> LLMToolCall:
    function = raw_call.get("function")
    if not isinstance(function, Mapping):
        raise ValueError("原生 Tool 调用缺少 function 对象")
    name = function.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("原生 Tool 调用缺少函数名称")
    raw_arguments = function.get("arguments")
    if isinstance(raw_arguments, str):
        arguments = json.loads(raw_arguments)
    elif isinstance(raw_arguments, Mapping):
        arguments = dict(raw_arguments)
    else:
        raise ValueError("原生 Tool 参数必须是 JSON 对象")
    if not isinstance(arguments, dict):
        raise ValueError("原生 Tool 参数必须是 JSON 对象")
    call_id = raw_call.get("id")
    return LLMToolCall(
        call_id=call_id.strip() if isinstance(call_id, str) else "",
        name=name.strip(),
        arguments=arguments,
    )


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
    "ContentDelta",
    "LLMUsage",
    "LLMUsageAccumulator",
    "MODEL_OVERRIDE_SETTING",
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
