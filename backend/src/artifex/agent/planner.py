"""Provider-neutral Planner adapter over the existing StructuredLLMRuntime."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from hashlib import sha256
import json
import math
import re
import time
import unicodedata
from typing import Any, Literal, Protocol

from openai import (
    APIConnectionError,
    APIError,
    APIResponseValidationError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    PermissionDeniedError,
    RateLimitError,
)
from loguru import logger
from pydantic import ValidationError
from pydantic import ConfigDict

from artifex.agent.contracts import (
    ObservationStatus,
    PlannerRequest,
    PlannerTurn,
    PlannerTurnKind,
    ProposedToolCall,
    RiskLevel,
    StrictContract,
    ToolCatalogEntry,
)
from artifex.agent.errors import ToolNotFoundError
from artifex.agent.permissions import explicit_tool_intent, requested_governed_tools
from artifex.agent.tools.registry import ToolRegistry
from artifex.core.reasoning import ReasoningEffort
from artifex.llm import (
    ContentDelta,
    LLMCapacityLimiter,
    LLMToolCall,
    LLMToolDefinition,
    LLMUsage,
    LLMUsageAccumulator,
    StructuredLLMRuntime,
    StructuredOutputError,
    StructuredOutputRetry,
    UnsupportedReasoningEffortError,
)
from artifex.llm.prompts.agent import (
    AGENT_PLANNER_INSTRUCTIONS,
    AGENT_PLANNER_PROMPT_VERSION,
    render_agent_planner_prompt,
)
from artifex.llm.runtime import MODEL_OVERRIDE_SETTING


AgentResponseDeltaListener = Callable[[str, int], Awaitable[None]]
"""Receives ``(text, delta_index)`` slices of the streaming final response.

``delta_index`` restarts at zero whenever the provider stream restarts, so a
consumer replaces its buffer on index zero instead of appending.
"""


@dataclass(frozen=True, slots=True)
class PlannedTurn:
    turn: PlannerTurn
    usage: LLMUsage
    model_name: str
    prompt_version: str = AGENT_PLANNER_PROMPT_VERSION


class AgentTurnPlanner(Protocol):
    async def plan(
        self,
        request: PlannerRequest,
        *,
        on_response_delta: AgentResponseDeltaListener | None = None,
    ) -> PlannedTurn: ...


class PlannerExecutionError(RuntimeError):
    """Expected Planner failure retaining usage already consumed."""

    def __init__(self, error_code: str, usage: LLMUsage) -> None:
        super().__init__(error_code)
        self.error_code = error_code
        self.usage = usage


def _normalize_provider_input_request(value: Any) -> Any:
    """Repair harmless provider variations before strict contract validation.

    ``AgentInputOption`` deliberately has no machine-owned ``value`` field and
    allows either no convenience choices or 2-4 choices.  JSON-oriented
    providers commonly add a form-style ``value`` beside ``label`` or return a
    single suggested answer.  Neither changes the question's meaning: discard
    the extra field and treat a lone choice as a free-text question.  Required
    question fields remain strict and are still rejected by ``PlannerTurn``.
    """

    if not isinstance(value, Mapping):
        return value
    raw_questions = value.get("questions")
    if not isinstance(raw_questions, (list, tuple)):
        return value

    questions: list[Any] = []
    for raw_question in raw_questions:
        if not isinstance(raw_question, Mapping):
            questions.append(raw_question)
            continue
        question = {
            key: raw_question[key]
            for key in ("question_id", "prompt")
            if key in raw_question
        }
        raw_options = raw_question.get("options")
        if isinstance(raw_options, (list, tuple)):
            options: list[dict[str, str]] = []
            labels: set[str] = set()
            for raw_option in raw_options:
                description: Any = None
                if isinstance(raw_option, str):
                    label: Any = raw_option
                elif isinstance(raw_option, Mapping):
                    label = raw_option.get("label")
                    description = raw_option.get("description")
                else:
                    continue
                if not isinstance(label, str) or not label.strip():
                    continue
                normalized_label = label.strip()
                if normalized_label in labels:
                    continue
                labels.add(normalized_label)
                option = {"label": normalized_label}
                if isinstance(description, str) and description.strip():
                    option["description"] = description.strip()
                options.append(option)
            if len(options) >= 2:
                question["options"] = options[:4]
        questions.append(question)
    return {"questions": questions}


def _equivalent_numeric_tool_version(left: Any, right: str) -> bool:
    """Accept only harmless numeric spellings such as ``v1`` and ``1.0``."""

    if not isinstance(left, (str, int, float)) or isinstance(left, bool):
        return False

    def normalize(value: str) -> str | None:
        candidate = value.strip().lower().removeprefix("v")
        if not re.fullmatch(r"\d+(?:\.0+)*", candidate):
            return None
        return candidate.split(".", maxsplit=1)[0]

    normalized_left = normalize(str(left))
    return normalized_left is not None and normalized_left == normalize(right)


class _ProviderPlannerTurn(StrictContract):
    """Provider-facing shape before ARTIFEX mutually-exclusive validation."""

    # Some prompted-JSON providers echo the complete planning request beside
    # the answer.  Those fields are not part of the provider turn and must be
    # discarded before the canonical strict contract is validated below.
    model_config = ConfigDict(extra="ignore", frozen=True, allow_inf_nan=False)

    schema_version: Literal["artifex-agent/1.0"] = "artifex-agent/1.0"
    kind: PlannerTurnKind
    final_response: str | None = None
    tool_calls: tuple[dict[str, Any], ...] = ()
    input_request: Any = None


# Keep the provider adapter transparent to lightweight runtime fakes that
# identify the planner output contract by its public class name.
_ProviderPlannerTurn.__name__ = "PlannerTurn"


_SIMPLE_JSON_ESCAPES = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    "b": "\b",
    "f": "\f",
    '"': '"',
    "\\": "\\",
    "/": "/",
}
_DELTA_FLUSH_CHARACTERS = 48
_DELTA_FLUSH_INTERVAL_SECONDS = 0.25
_DELTA_MAX_SLICE_CHARACTERS = 1000


def _decode_json_string(body: str) -> str:
    if "\\" not in body:
        return body
    try:
        return json.loads(f'"{body}"')
    except ValueError:
        return body


class _FinalResponseStreamExtractor:
    """Incrementally decode the ``final_response`` string of a streaming turn.

    The provider turn is one JSON object.  Text is only emitted while the
    scanner is *certain* the cursor sits inside that exact value: the top-level
    ``kind`` string must already have decoded to ``"final"``, and the cursor
    must be inside the top-level ``final_response`` string.  Everything
    ambiguous stays silent — streaming is a liveliness improvement, and the
    strict validation of the complete response re-establishes correctness.
    """

    __slots__ = (
        "_current_key",
        "_depth",
        "_done",
        "_escaped",
        "_expect_value",
        "_kind",
        "_pending_surrogate",
        "_state",
        "_string_parts",
        "_unicode_digits",
    )

    _SCAN = "scan"
    _STRING = "string"
    _AFTER_STRING = "after_string"
    _CAPTURE = "capture"

    def __init__(self) -> None:
        self._depth = 0
        self._state = self._SCAN
        self._escaped = False
        self._string_parts: list[str] = []
        self._expect_value = False
        self._current_key: str | None = None
        self._kind: str | None = None
        self._done = False
        self._unicode_digits: str | None = None
        self._pending_surrogate: str | None = None

    def feed(self, chunk: str) -> str:
        """Consume one raw content chunk, returning decoded response text."""
        if self._done or not chunk:
            return ""
        if self._state == self._CAPTURE:
            return self._feed_capture(chunk)
        emitted: list[str] = []
        index = 0
        length = len(chunk)
        while index < length:
            char = chunk[index]
            index += 1
            if self._state == self._SCAN:
                self._scan_char(char)
            elif self._state == self._STRING:
                self._string_char(char)
            elif self._state == self._AFTER_STRING:
                self._after_string_char(char, emitted)
            if self._state == self._CAPTURE:
                # The capture opened mid-chunk; hand the rest of this chunk
                # straight to the capture decoder.
                emitted.append(self._feed_capture(chunk[index:]))
                break
        return "".join(emitted)

    def finish(self) -> str:
        """Drop a trailing incomplete escape; nothing decodable is lost."""
        self._pending_surrogate = None
        return ""

    def _scan_char(self, char: str) -> None:
        if char == '"':
            if (
                self._expect_value
                and self._depth == 1
                and self._current_key == "final_response"
                and self._kind == "final"
            ):
                self._state = self._CAPTURE
                self._expect_value = False
                return
            self._state = self._STRING
            self._string_parts = []
            self._escaped = False
            return
        if char in "{[":
            self._depth += 1
        elif char in "}]":
            self._depth = max(0, self._depth - 1)

    def _string_char(self, char: str) -> None:
        if self._escaped:
            self._string_parts.append("\\" + char)
            self._escaped = False
            return
        if char == "\\":
            self._escaped = True
            self._string_parts.append(char)
            return
        if char == '"':
            self._state = self._AFTER_STRING
            return
        self._string_parts.append(char)

    def _after_string_char(self, char: str, emitted: list[str]) -> None:
        if char.isspace():
            return
        body = "".join(self._string_parts)
        self._string_parts = []
        self._state = self._SCAN
        if char == ":":
            if self._depth == 1:
                self._current_key = _decode_json_string(body)
                self._expect_value = True
            return
        if self._expect_value and self._depth == 1:
            self._expect_value = False
            if self._current_key == "kind":
                self._kind = _decode_json_string(body)

    def _feed_capture(self, chunk: str) -> str:
        emitted: list[str] = []
        index = 0
        length = len(chunk)
        while index < length:
            if self._unicode_digits is not None:
                needed = 4 - len(self._unicode_digits)
                take = chunk[index:index + needed]
                index += len(take)
                self._unicode_digits += take
                if len(self._unicode_digits) < 4:
                    break
                code_point = int(self._unicode_digits, 16)
                self._unicode_digits = None
                self._emit_code_point(code_point, emitted)
                continue
            char = chunk[index]
            index += 1
            if self._escaped:
                self._escaped = False
                if char == "u":
                    self._unicode_digits = ""
                else:
                    emitted.append(_SIMPLE_JSON_ESCAPES.get(char, char))
                continue
            if char == "\\":
                self._escaped = True
                continue
            if char == '"':
                self._state = self._SCAN
                self._done = True
                break
            emitted.append(char)
        return "".join(emitted)

    def _emit_code_point(self, code_point: int, emitted: list[str]) -> None:
        char = chr(code_point)
        if 0xD800 <= code_point <= 0xDBFF:
            # High surrogate: hold it for the following low surrogate. A lone
            # one is dropped — it cannot be encoded into the durable log.
            self._pending_surrogate = char
            return
        if self._pending_surrogate is not None:
            held = self._pending_surrogate
            self._pending_surrogate = None
            if 0xDC00 <= code_point <= 0xDFFF:
                combined = 0x10000 + ((ord(held) - 0xD800) << 10) + (
                    code_point - 0xDC00
                )
                emitted.append(chr(combined))
                return
        emitted.append(char)


class _ResponseDeltaForwarder:
    """Batch extractor output into bounded, ordered delta callbacks.

    The runtime delivers one callback per raw content chunk; this forwarder
    decodes the ``final_response`` string, buffers it, and forwards slices to
    the listener either every 250 ms or every 48 characters, whichever comes
    first.  Every slice stays far below the durable payload cap.
    """

    def __init__(self, listener: AgentResponseDeltaListener) -> None:
        self._listener = listener
        self._extractor = _FinalResponseStreamExtractor()
        self._buffer: list[str] = []
        self._buffer_length = 0
        self._index = 0
        self._last_flush = time.monotonic()

    async def __call__(self, delta: ContentDelta) -> None:
        if delta.reset:
            # Buffered text belongs to the discarded attempt; drop it so a
            # retry never paints stale content. The listener learns about the
            # restart implicitly through the next index-zero slice.
            self._extractor = _FinalResponseStreamExtractor()
            self._buffer.clear()
            self._buffer_length = 0
            self._index = 0
            return
        text = self._extractor.feed(delta.text)
        if not text:
            return
        self._buffer.append(text)
        self._buffer_length += len(text)
        if self._buffer_length >= _DELTA_FLUSH_CHARACTERS:
            await self._flush()
        elif (
            time.monotonic() - self._last_flush >= _DELTA_FLUSH_INTERVAL_SECONDS
        ):
            await self._flush()

    async def flush(self) -> None:
        await self._flush()

    async def _flush(self) -> None:
        text = "".join(self._buffer)
        self._buffer.clear()
        self._buffer_length = 0
        self._last_flush = time.monotonic()
        for start in range(0, len(text), _DELTA_MAX_SLICE_CHARACTERS):
            slice_text = text[start:start + _DELTA_MAX_SLICE_CHARACTERS]
            index = self._index
            self._index += 1
            await self._listener(slice_text, index)


class StructuredAgentTurnPlanner:
    """Run one bounded planning turn without exposing Provider SDK types."""

    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        capacity_limiter: LLMCapacityLimiter,
        *,
        timeout_seconds: float | None = None,
        retries: int | None = None,
        model_settings: Mapping[str, Any] | None = None,
        model_settings_factory: (
            Callable[
                [str | None, ReasoningEffort | None],
                Mapping[str, Any],
            ]
            | None
        ) = None,
        reasoning_settings_factory: (
            Callable[[ReasoningEffort], Mapping[str, Any]] | None
        ) = None,
        tool_registry: ToolRegistry | None = None,
    ) -> None:
        runtime_timeout = getattr(runtime, "timeout_seconds", None)
        if timeout_seconds is None:
            timeout_seconds = (
                runtime_timeout
                if isinstance(runtime_timeout, (int, float))
                and not isinstance(runtime_timeout, bool)
                else 60.0
            )
        runtime_retries = getattr(runtime, "max_retries", None)
        if retries is None:
            retries = (
                runtime_retries
                if isinstance(runtime_retries, int) and not isinstance(runtime_retries, bool)
                else 1
            )
        if timeout_seconds <= 0:
            raise ValueError("planner timeout must be positive")
        if retries < 0:
            raise ValueError("planner retries cannot be negative")
        self._runtime = runtime
        self._capacity_limiter = capacity_limiter
        self._timeout_seconds = timeout_seconds
        self._retries = retries
        self._model_settings = dict(model_settings or {})
        self._model_settings_factory = model_settings_factory
        self._reasoning_settings_factory = reasoning_settings_factory
        self._tool_registry = tool_registry

    async def plan(
        self,
        request: PlannerRequest,
        *,
        on_response_delta: AgentResponseDeltaListener | None = None,
    ) -> PlannedTurn:
        forwarder = (
            _ResponseDeltaForwarder(on_response_delta)
            if on_response_delta is not None
            else None
        )
        unavailable_writes = _unavailable_requested_writes(request)
        if unavailable_writes:
            logger.info(
                "Agent Planner denied unavailable governed writes: run_id={} tools={}",
                request.run_id,
                [f"{name}@{version}" for name, version in unavailable_writes],
            )
            return PlannedTurn(
                turn=PlannerTurn(
                    kind=PlannerTurnKind.FINAL,
                    final_response=(
                        "当前身份没有执行这项写操作的权限，无法按要求执行；"
                        "我不会发起写入，也不会绕过审批。"
                    ),
                ),
                usage=LLMUsage(),
                model_name="artifex-policy",
            )
        direct_governed_call = _direct_governed_tool_call(request)
        if direct_governed_call is not None:
            if self._tool_registry is not None:
                try:
                    arguments = self._tool_registry.normalize_input_arguments(
                        direct_governed_call.tool_name,
                        direct_governed_call.tool_version,
                        direct_governed_call.arguments,
                    )
                except (ToolNotFoundError, ValidationError) as error:
                    raise PlannerExecutionError(
                        "PLANNER_OUTPUT_INVALID",
                        LLMUsage(),
                    ) from error
                direct_governed_call = direct_governed_call.model_copy(
                    update={"arguments": arguments}
                )
            logger.info(
                "Agent Planner deterministically bound explicit governed write: "
                "run_id={} tool={}@{}",
                request.run_id,
                direct_governed_call.tool_name,
                direct_governed_call.tool_version,
            )
            return PlannedTurn(
                turn=PlannerTurn(
                    kind=PlannerTurnKind.TOOL_CALLS,
                    tool_calls=(direct_governed_call,),
                ),
                usage=LLMUsage(),
                model_name="artifex-policy",
            )
        direct_conversation = _is_direct_conversation(request.user_message)
        finalization_only = _successful_goal_observation_is_terminal(request)
        selected_tools = () if finalization_only else _select_task_tools(request)
        planning_request = request.model_copy(update={"tools": selected_tools})
        expected_tools = {(tool.name, tool.version) for tool in selected_tools}
        catalog_by_ref = {(tool.name, tool.version): tool for tool in selected_tools}
        native_tools, native_tool_catalog = (
            ((), {}) if direct_conversation else _native_tool_catalog(selected_tools)
        )
        retries = min(self._retries, request.remaining_llm_requests - 1)
        usage = LLMUsageAccumulator()
        model_settings = dict(self._model_settings)
        if self._model_settings_factory is not None:
            try:
                model_settings = dict(
                    self._model_settings_factory(
                        request.model,
                        request.reasoning_effort,
                    )
                )
            except UnsupportedReasoningEffortError as error:
                raise PlannerExecutionError(
                    "PLANNER_REASONING_EFFORT_UNSUPPORTED",
                    LLMUsage(),
                ) from error
            except KeyError as error:
                raise PlannerExecutionError(
                    "PLANNER_MODEL_UNSUPPORTED",
                    LLMUsage(),
                ) from error
        elif request.reasoning_effort is not None:
            if self._reasoning_settings_factory is None:
                raise PlannerExecutionError(
                    "PLANNER_REASONING_EFFORT_UNSUPPORTED",
                    LLMUsage(),
                )
            try:
                model_settings = dict(
                    self._reasoning_settings_factory(request.reasoning_effort)
                )
            except UnsupportedReasoningEffortError as error:
                raise PlannerExecutionError(
                    "PLANNER_REASONING_EFFORT_UNSUPPORTED",
                    LLMUsage(),
                ) from error
        if request.model is not None:
            model_settings[MODEL_OVERRIDE_SETTING] = request.model

        def validate_tools(turn: _ProviderPlannerTurn) -> PlannerTurn:
            logger.info(
                "Agent Planner provider turn normalized: run_id={} kind={} tool_count={} tool_keys={}",
                request.run_id,
                turn.kind,
                len(turn.tool_calls),
                [
                    sorted(item.keys())
                    for item in turn.tool_calls
                    if isinstance(item, dict)
                ],
            )
            if turn.kind is PlannerTurnKind.TOOL_CALLS and turn.tool_calls:

                def _is_observation_echo(raw_call: dict[str, Any]) -> bool:
                    # Observation fields only identify an echo at the Tool-call
                    # envelope. Valid Tool schemas may themselves expose inputs
                    # named ``status`` or ``output`` (for example
                    # ``imports.status@1.status``), so inspecting arguments here
                    # would reject legitimate calls before schema validation.
                    return "output" in raw_call or "status" in raw_call

                if all(
                    isinstance(raw_call, dict) and _is_observation_echo(raw_call)
                    for raw_call in turn.tool_calls
                ):
                    raise StructuredOutputRetry(
                        "Planner echoed a Tool observation instead of returning "
                        "a new planning turn"
                    )
            conflicting_branch = (
                (
                    turn.kind is PlannerTurnKind.TOOL_CALLS
                    and (
                        turn.final_response is not None
                        or turn.input_request is not None
                    )
                )
                or (
                    turn.kind is PlannerTurnKind.INPUT_REQUEST
                    and (turn.final_response is not None or bool(turn.tool_calls))
                )
                or (
                    turn.kind is PlannerTurnKind.FINAL
                    and (bool(turn.tool_calls) or turn.input_request is not None)
                )
            )
            if conflicting_branch:
                raise StructuredOutputRetry(
                    "Planner output branches are mutually exclusive"
                )
            if turn.kind is PlannerTurnKind.TOOL_CALLS:
                turn = turn.model_copy(
                    update={"final_response": None, "input_request": None}
                )
            elif turn.kind is PlannerTurnKind.INPUT_REQUEST:
                turn = turn.model_copy(
                    update={
                        "final_response": None,
                        "tool_calls": (),
                        "input_request": _normalize_provider_input_request(
                            turn.input_request
                        ),
                    }
                )
            elif turn.kind is PlannerTurnKind.FINAL:
                turn = turn.model_copy(update={"tool_calls": (), "input_request": None})
            if turn.tool_calls:
                cleaned_calls = []
                for raw_call in turn.tool_calls:
                    if "tool_name" not in raw_call:
                        tool_name = raw_call.get("tool") or raw_call.get("name")
                        if tool_name:
                            raw_call = {**raw_call, "tool_name": tool_name}
                    if "tool_version" not in raw_call and raw_call.get("version"):
                        raw_call = {**raw_call, "tool_version": raw_call["version"]}
                    if "tool_version" not in raw_call:
                        tool_name = raw_call.get("tool_name")
                        routed_versions = {
                            tool.version
                            for tool in selected_tools
                            if tool.name == tool_name
                        }
                        if len(routed_versions) == 1:
                            raw_call = {
                                **raw_call,
                                "tool_version": next(iter(routed_versions)),
                            }
                    else:
                        tool_name = raw_call.get("tool_name")
                        routed_versions = {
                            tool.version
                            for tool in selected_tools
                            if tool.name == tool_name
                        }
                        if len(routed_versions) == 1:
                            canonical_version = next(iter(routed_versions))
                            if _equivalent_numeric_tool_version(
                                raw_call["tool_version"], canonical_version
                            ):
                                raw_call = {
                                    **raw_call,
                                    "tool_version": canonical_version,
                                }
                    if "arguments" not in raw_call:
                        for alias in ("args", "parameters", "input"):
                            if isinstance(raw_call.get(alias), dict):
                                raw_call = {
                                    **raw_call,
                                    "arguments": raw_call[alias],
                                }
                                break
                    raw_call = {
                        key: value
                        for key, value in raw_call.items()
                        if key in {"call_id", "tool_name", "tool_version", "arguments"}
                    }
                    call_id = raw_call.get("call_id")
                    if not isinstance(call_id, str) or not re.fullmatch(
                        r"[A-Za-z0-9][A-Za-z0-9_.:-]*", call_id
                    ):
                        raw_call = {
                            **raw_call,
                            "call_id": _generated_call_id(
                                request,
                                index=len(cleaned_calls) + 1,
                                tool_name=str(raw_call.get("tool_name", "tool")),
                            ),
                        }
                    raw_arguments = raw_call.get("arguments", {})
                    if not isinstance(raw_arguments, dict):
                        raise StructuredOutputRetry("Tool arguments must be an object")
                    if raw_call.get("tool_name") == "jobs.search" and isinstance(
                        raw_arguments.get("job_ids"), list
                    ):
                        candidate_words = [
                            item
                            for item in raw_arguments["job_ids"]
                            if isinstance(item, str)
                            and not re.fullmatch(
                                r"job_[A-Za-z0-9][A-Za-z0-9_.:-]*", item
                            )
                        ]
                        invalid_job_ids = [
                            item
                            for item in raw_arguments["job_ids"]
                            if not (
                                isinstance(item, str)
                                and re.fullmatch(
                                    r"job_[A-Za-z0-9][A-Za-z0-9_.:-]*", item
                                )
                            )
                        ]
                        if candidate_words and (
                            not raw_arguments.get("name_query") or invalid_job_ids
                        ):
                            raw_arguments = {
                                **raw_arguments,
                                "name_query": " ".join(candidate_words),
                                "job_ids": [
                                    item
                                    for item in raw_arguments["job_ids"]
                                    if item not in invalid_job_ids
                                ],
                            }
                    if (
                        raw_call.get("tool_name") == "emerging_jobs.candidates"
                        and not raw_arguments.get("name_query")
                        and not raw_arguments.get("candidate_id")
                        and (
                            inferred_name_query := _infer_emerging_name_query(
                                request.user_message
                            )
                        )
                    ):
                        raw_arguments = {
                            **raw_arguments,
                            "name_query": inferred_name_query,
                        }
                    cleaned_arguments = {
                        key: value
                        for key, value in raw_arguments.items()
                        if value not in ("", [], None)
                        and not (
                            isinstance(value, list)
                            and value
                            and all(item in ([], None, "") for item in value)
                        )
                    }
                    raw_call = {**raw_call, "arguments": cleaned_arguments}
                    call = ProposedToolCall.model_validate(raw_call)
                    cleaned_calls.append(call)
                turn = turn.model_copy(
                    update={
                        "tool_calls": tuple(
                            call.model_dump(mode="json") for call in cleaned_calls
                        )
                    }
                )
            turn = PlannerTurn.model_validate(turn.model_dump(mode="json"))
            if turn.kind is not PlannerTurnKind.TOOL_CALLS:
                return turn
            if finalization_only:
                raise StructuredOutputRetry(
                    "成功的只读 Tool 观察已满足用户目标，必须根据观察返回最终答复"
                )
            if direct_conversation:
                raise StructuredOutputRetry("问候、致谢和能力咨询不得调用 Tool")
            unknown = [
                f"{call.tool_name}@{call.tool_version}"
                for call in turn.tool_calls
                if (call.tool_name, call.tool_version) not in expected_tools
            ]
            if unknown:
                raise StructuredOutputRetry(
                    "Tool 不在当前精确版本目录中: " + ", ".join(unknown)
                )

            used_call_ids = {
                observation.call_id for observation in request.observations
            }
            normalized_calls: list[ProposedToolCall] = []
            for index, call in enumerate(turn.tool_calls, start=1):
                catalog_entry = catalog_by_ref[(call.tool_name, call.tool_version)]
                if self._tool_registry is not None:
                    try:
                        arguments = self._tool_registry.normalize_input_arguments(
                            call.tool_name,
                            call.tool_version,
                            call.arguments,
                        )
                    except (ToolNotFoundError, ValidationError) as error:
                        raise StructuredOutputRetry(
                            f"Tool {call.tool_name}@{call.tool_version} 的参数"
                            f"不符合注册的 Pydantic 输入模型: {_validation_error(error)}"
                        ) from error
                else:
                    # Synthetic planners used by offline tests may only carry a
                    # serializable catalog. Production wiring always supplies the
                    # exact-version ToolRegistry and therefore takes the branch above.
                    arguments = _normalize_tool_arguments(
                        call.arguments,
                        catalog_entry.input_schema,
                    )
                    error = _tool_argument_error(
                        arguments,
                        catalog_entry.input_schema,
                    )
                    if error is not None:
                        raise StructuredOutputRetry(
                            f"Tool {call.tool_name}@{call.tool_version} 的"
                            f"参数不符合 input_schema: {error}"
                        )
                if arguments != call.arguments:
                    call = call.model_copy(update={"arguments": arguments})
                if call.call_id in used_call_ids:
                    call = call.model_copy(
                        update={
                            "call_id": _generated_call_id(
                                request,
                                index=index,
                                tool_name=call.tool_name,
                            )
                        }
                    )
                used_call_ids.add(call.call_id)
                normalized_calls.append(call)
            return turn.model_copy(update={"tool_calls": tuple(normalized_calls)})

        def adapt_native_calls(
            calls: tuple[LLMToolCall, ...],
        ) -> Mapping[str, Any]:
            proposed: list[dict[str, Any]] = []
            for index, call in enumerate(calls, start=1):
                tool = native_tool_catalog.get(call.name)
                if tool is None:
                    raise StructuredOutputRetry(
                        f"Provider 返回了未声明的原生 Tool: {call.name}"
                    )
                call_id = call.call_id
                if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", call_id):
                    call_id = _generated_call_id(
                        request,
                        index=index,
                        tool_name=tool.name,
                    )
                proposed.append(
                    {
                        "call_id": call_id,
                        "tool_name": tool.name,
                        "tool_version": tool.version,
                        "arguments": call.arguments,
                    }
                )
            return {"kind": "tool_calls", "tool_calls": proposed}

        try:
            async with self._capacity_limiter.semaphore:
                async with asyncio.timeout(self._timeout_seconds):
                    prompt = render_agent_planner_prompt(
                        planning_request.model_dump(
                            mode="json",
                            exclude={"reasoning_effort"},
                        )
                    )
                    try:
                        result = await self._runtime.run(
                            output_type=_ProviderPlannerTurn,
                            instructions=AGENT_PLANNER_INSTRUCTIONS,
                            prompt=prompt,
                            output_validator=validate_tools,
                            retries=retries,
                            model_settings=model_settings,
                            usage=usage,
                            tools=native_tools,
                            tool_choice="auto" if native_tools else None,
                            tool_call_adapter=(
                                adapt_native_calls if native_tools else None
                            ),
                            on_content_delta=forwarder,
                        )
                        if forwarder is not None:
                            await forwarder.flush()
                    except APIError as error:
                        if not (
                            native_tools
                            and _native_tool_protocol_rejected(error)
                            and usage.requests < request.remaining_llm_requests
                        ):
                            raise
                        logger.warning(
                            "Agent Planner native Tool protocol rejected; "
                            "retrying bounded prompted Tool selection: "
                            "run_id={} provider={} model={} status_code={} summary={}",
                            request.run_id,
                            _runtime_value(self._runtime, "provider"),
                            _runtime_value(self._runtime, "model_name"),
                            _provider_status_code(error) or "<missing>",
                            _safe_provider_error_summary(error),
                        )
                        fallback_retries = min(
                            self._retries,
                            request.remaining_llm_requests - usage.requests - 1,
                        )
                        result = await self._runtime.run(
                            output_type=_ProviderPlannerTurn,
                            instructions=AGENT_PLANNER_INSTRUCTIONS,
                            prompt=prompt,
                            output_validator=validate_tools,
                            retries=fallback_retries,
                            model_settings=model_settings,
                            usage=usage,
                            on_content_delta=forwarder,
                        )
                        if forwarder is not None:
                            await forwarder.flush()
        except asyncio.CancelledError:
            raise
        except StructuredOutputError as error:
            logger.warning(
                "Agent Planner structured output rejected: run_id={} usage={} raw_response={}",
                request.run_id,
                error.usage,
                str(error.raw_response)[:4000],
            )
            raise PlannerExecutionError(
                "PLANNER_OUTPUT_INVALID",
                error.usage,
            ) from error
        except (StructuredOutputRetry, ValidationError) as error:
            raise PlannerExecutionError(
                "PLANNER_OUTPUT_INVALID",
                usage.snapshot(),
            ) from error
        except TimeoutError as error:
            raise PlannerExecutionError(
                "PLANNER_TIMEOUT",
                usage.snapshot(),
            ) from error
        except APIError as error:
            logger.error(
                "Agent Planner provider error: run_id={} request_id={} stage={} "
                "provider={} model={} base_url={} timeout_seconds={} "
                "output_strategy={} request_capabilities={} "
                "tools_requested={} tool_choice={} response_format={} "
                "status_code={} error_type={} provider_code={} provider_type={} "
                "param={} provider_request_id={} summary={}",
                request.run_id,
                request.request_id or "<missing>",
                _provider_failure_stage(error),
                _runtime_value(self._runtime, "provider"),
                _runtime_value(self._runtime, "model_name"),
                _safe_base_url(_runtime_value(self._runtime, "base_url")),
                _runtime_value(self._runtime, "timeout_seconds") or "<unknown>",
                _runtime_value(self._runtime, "output_strategy"),
                _safe_runtime_capabilities(self._runtime),
                len(selected_tools),
                "auto" if native_tools else "none",
                _runtime_response_format(
                    self._runtime,
                    native_tools=bool(native_tools),
                ),
                _provider_status_code(error) or "<missing>",
                type(error).__name__,
                _safe_provider_field(error, "code") or "<missing>",
                _safe_provider_field(error, "type") or "<missing>",
                _safe_provider_field(error, "param") or "<missing>",
                _provider_request_id(error) or "<missing>",
                _safe_provider_error_summary(error),
            )
            raise PlannerExecutionError(
                _provider_error_code(error),
                usage.snapshot(),
            ) from error
        return PlannedTurn(
            turn=result.output,
            usage=result.usage,
            model_name=result.model_name,
        )


# Six focused schemas cover every supported multi-step route while keeping the
# repeated planning prompt materially smaller than the full 25-Tool catalogue.
_MAX_ROUTED_TOOLS = 6
_TOOL_ROUTE_GROUPS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (
        (
            "数据源",
            "data_source",
            "采集",
            "抓取",
            "探测",
            "发现任务",
            "discovery",
        ),
        (
            "data_sources.search",
            "source_discovery.runs",
            "imports.status",
            "data_sources.create",
        ),
    ),
    (
        ("导入", "import"),
        (
            "imports.status",
            "data_sources.search",
            "job_postings.import",
            "source_discovery.runs",
        ),
    ),
    (
        ("匹配", "适合", "胜任", "人岗", "matching"),
        (
            "matching.search",
            "matching.create_match",
            "jobs.search",
            "resumes.search",
            "resumes.profile",
            "recommendations.get",
            "learning_paths.get",
        ),
    ),
    (
        ("简历", "resume", "候选人"),
        (
            "resumes.search",
            "resumes.profile",
            "matching.search",
            "matching.create_match",
            "jobs.search",
        ),
    ),
    (
        ("推荐", "建议", "提升", "recommendation"),
        (
            "recommendations.get",
            "matching.search",
            "learning_paths.get",
            "skills.search",
        ),
    ),
    (
        ("学习", "路径", "成长", "每周", "learning"),
        (
            "learning_paths.get",
            "recommendations.get",
            "matching.search",
            "skills.search",
        ),
    ),
    (
        ("图谱", "graph", "知识关系"),
        (
            "graphs.get_job",
            "graphs.get_field",
            "jobs.search",
            "fields.search",
            "skills.search",
            "graphs.generate_job",
        ),
    ),
    (
        ("质量", "评分", "rubric", "quality"),
        ("jobs.quality", "jobs.search", "jobs.status", "evaluations.get"),
    ),
    (
        ("在招", "下线", "关闭", "是否有效", "招聘状态"),
        ("jobs.status", "jobs.search", "jobs.quality"),
    ),
    (
        ("演化", "变化", "变动", "市场趋势", "evolution"),
        (
            "jobs.evolution.get",
            "jobs.search",
            "ecosystem.trends",
            "emerging_jobs.candidates",
        ),
    ),
    (
        ("生态", "技术趋势", "新技术", "ecosystem"),
        (
            "ecosystem.trends",
            "skills.search",
            "jobs.evolution.get",
            "emerging_jobs.candidates",
        ),
    ),
    (
        ("新兴", "新职业", "emerging"),
        (
            "emerging_jobs.candidates",
            "emerging_jobs.analyze",
            "ecosystem.trends",
            "jobs.search",
        ),
    ),
    (
        ("评测", "测评", "benchmark", "evaluation"),
        ("evaluations.get", "jobs.quality", "jobs.search"),
    ),
    (
        ("领域", "方向", "field", "行业"),
        ("fields.search", "jobs.search", "graphs.get_field", "skills.search"),
    ),
    (
        ("技能", "能力", "技术栈", "别名", "同义词", "skill"),
        (
            "skills.search",
            "jobs.search",
            "graphs.get_job",
            "resumes.profile",
            "fields.search",
        ),
    ),
    (
        ("岗位", "职位", "招聘", "职业", "jd", "job"),
        ("jobs.search", "fields.search", "skills.search"),
    ),
    (
        ("联网", "网页", "外网", "公开", "新闻", "最新", "web"),
        ("web.search",),
    ),
)


def _successful_goal_observation_is_terminal(request: PlannerRequest) -> bool:
    """Remove Tool schemas once a direct query has enough persisted facts."""

    succeeded = tuple(
        observation
        for observation in request.observations
        if observation.status is ObservationStatus.SUCCEEDED
    )
    if not succeeded:
        return False

    catalog_by_ref = {(tool.name, tool.version): tool for tool in request.tools}
    succeeded_reads = tuple(
        observation
        for observation in succeeded
        if (
            entry := catalog_by_ref.get(
                (observation.tool_name, observation.tool_version)
            )
        )
        is not None
        and entry.risk_level <= RiskLevel.R1
    )
    if not succeeded_reads:
        return False

    succeeded_names = {observation.tool_name for observation in succeeded}
    requested_writes = {
        tool.name
        for tool in request.tools
        if tool.risk_level > RiskLevel.R1
        and _write_tool_intent(tool, request.user_message)
    }
    if requested_writes - succeeded_names:
        return False

    if (
        _requests_additional_read_step(request.user_message)
        and len(succeeded_reads) < 2
    ):
        return False
    return True


def _requests_additional_read_step(message: str) -> bool:
    normalized = unicodedata.normalize("NFKC", message).casefold()
    has_ordered_steps = "先" in normalized and any(
        marker in normalized for marker in ("再", "然后", "接着", "随后")
    )
    return has_ordered_steps or any(
        marker in normalized
        for marker in (
            "another",
            "alternative search",
            "另一个",
            "另一条",
            "替代检索",
            "分别查询",
            "连续两次",
            "重复两次",
            "twice",
        )
    )


def _select_task_tools(request: PlannerRequest) -> tuple[ToolCatalogEntry, ...]:
    """Keep the model's exact-version catalog focused on the current user goal."""

    message = request.user_message.casefold()
    if _is_exact_resume_projection_request(request.user_message):
        return tuple(
            tool
            for tool in request.tools
            if tool.name == "resumes.profile" and tool.risk_level <= RiskLevel.R1
        )
    if len(request.tools) <= _MAX_ROUTED_TOOLS:
        return tuple(
            tool
            for tool in request.tools
            if tool.risk_level <= RiskLevel.R1
            or _write_tool_intent(tool, request.user_message)
        )

    scores: dict[str, int] = {}
    for keywords, names in _TOOL_ROUTE_GROUPS:
        if not any(keyword in message for keyword in keywords):
            continue
        for position, name in enumerate(names):
            scores[name] = scores.get(name, 0) + 100 - position * 7

    for tool in request.tools:
        if tool.name.casefold() in message:
            scores[tool.name] = scores.get(tool.name, 0) + 250
        if tool.risk_level > RiskLevel.R1 and _write_tool_intent(
            tool,
            request.user_message,
        ):
            scores[tool.name] = scores.get(tool.name, 0) + 300

    for observation in request.observations[-3:]:
        scores[observation.tool_name] = scores.get(observation.tool_name, 0) + 90

    ranked = [
        tool
        for tool in request.tools
        if scores.get(tool.name, 0) > 0
        and (
            tool.risk_level <= RiskLevel.R1
            or _write_tool_intent(tool, request.user_message)
        )
    ]
    if not ranked:
        ranked = [tool for tool in request.tools if tool.risk_level <= RiskLevel.R1]
    ranked.sort(key=lambda tool: (-scores.get(tool.name, 0), tool.name, tool.version))
    return tuple(ranked[:_MAX_ROUTED_TOOLS])


def _write_tool_intent(tool: ToolCatalogEntry, user_message: str) -> bool:
    decision = explicit_tool_intent(tool.name, tool.version, user_message)
    return decision is not None and decision[0]


def _unavailable_requested_writes(
    request: PlannerRequest,
) -> tuple[tuple[str, str], ...]:
    available = {(tool.name, tool.version) for tool in request.tools}
    return tuple(
        exact_ref
        for exact_ref in requested_governed_tools(request.user_message)
        if exact_ref not in available
    )


_EXACT_RESUME_ID = re.compile(
    r"(?<![A-Za-z0-9])resume_[A-Za-z0-9][A-Za-z0-9_.:-]*",
    re.IGNORECASE,
)
_RESUME_PROJECTION_TERMS = re.compile(
    r"画像|技能|姓名|电话|手机号|邮箱|原文|正文|联系方式|"
    r"\bprofile\b|\bskill(?:s)?\b|\bname\b|\bphone\b|\bemail\b|\braw\b",
    re.IGNORECASE,
)
_EMERGING_DIRECTION_QUERY = re.compile(
    r"(?:查询|查找|搜索|列出|查看)\s*"
    r"(?P<name>[A-Za-z0-9_+#.·\-\u4e00-\u9fff ]{1,48}?)\s*"
    r"方向(?:的)?新兴(?:岗位|职位|职业|角色)",
    re.IGNORECASE,
)
_EXACT_SOURCE_ID = re.compile(
    r"(?<![A-Za-z0-9_])src_[A-Za-z0-9][A-Za-z0-9_.:-]*",
    re.IGNORECASE,
)
_JD_INPUT_LINE = re.compile(
    r"\s*(?:jd\s*原文|岗位描述|职位描述)\s*[：:]\s*(?P<raw_jd>.+?)\s*",
    re.IGNORECASE,
)


def _is_exact_resume_projection_request(message: str) -> bool:
    normalized = unicodedata.normalize("NFKC", message)
    return bool(
        _EXACT_RESUME_ID.search(normalized)
        and _RESUME_PROJECTION_TERMS.search(normalized)
    )


def _infer_emerging_name_query(message: str) -> str | None:
    normalized = " ".join(unicodedata.normalize("NFKC", message).split())
    match = _EMERGING_DIRECTION_QUERY.search(normalized)
    if match is None:
        return None
    candidate = match.group("name").strip(" ,，。.!！?？:：;；")
    return candidate or None


def _direct_governed_tool_call(
    request: PlannerRequest,
) -> ProposedToolCall | None:
    """Bind an explicit exact-source JD import without an exploratory read.

    The write still crosses the normal Tool admission, Safety, Action and
    Decision boundary. This only removes an unnecessary model choice when the
    user has already supplied both the exact source ID and the JD body.
    """

    if request.observations or request.turn_number != 1:
        return None
    exact_ref = ("job_postings.import", "1")
    if exact_ref not in {(tool.name, tool.version) for tool in request.tools}:
        return None
    intent = explicit_tool_intent(*exact_ref, request.user_message)
    if intent is None or not intent[0]:
        return None
    source_match = _EXACT_SOURCE_ID.search(request.user_message)
    if source_match is None:
        return None
    raw_jd = next(
        (
            match.group("raw_jd").strip()
            for line in request.user_message.splitlines()
            if (match := _JD_INPUT_LINE.fullmatch(line)) is not None
        ),
        None,
    )
    if raw_jd is None:
        return None
    return ProposedToolCall(
        call_id=_generated_call_id(
            request,
            index=1,
            tool_name=exact_ref[0],
        ),
        tool_name=exact_ref[0],
        tool_version=exact_ref[1],
        arguments={
            "source_id": source_match.group(0),
            "items": [{"raw_jd": raw_jd}],
        },
    )


def _validation_error(error: ToolNotFoundError | ValidationError) -> str:
    if isinstance(error, ToolNotFoundError):
        return "Tool 未在权威注册表中"
    first = error.errors(include_url=False)[0]
    location = ".".join(str(part) for part in first.get("loc", ())) or "参数"
    return f"{location}: {first.get('msg', '输入无效')}"


def _provider_error_code(error: Exception) -> str:
    if isinstance(error, (TimeoutError, APITimeoutError)):
        return "PLANNER_TIMEOUT"
    if isinstance(error, RateLimitError):
        return "PLANNER_RATE_LIMITED"
    if isinstance(error, (APIConnectionError, InternalServerError)):
        return "PLANNER_PROVIDER_UNAVAILABLE"
    if isinstance(error, APIResponseValidationError):
        return "PLANNER_PROVIDER_RESPONSE_INVALID"
    if isinstance(error, AuthenticationError):
        return "PLANNER_PROVIDER_AUTHENTICATION_FAILED"
    if isinstance(error, PermissionDeniedError):
        return "PLANNER_PROVIDER_PERMISSION_DENIED"
    if isinstance(error, BadRequestError):
        return "PLANNER_PROVIDER_REQUEST_INVALID"
    return "PLANNER_PROVIDER_ERROR"


def _is_direct_conversation(message: str) -> bool:
    """Keep native Tool choice unavailable for clearly non-actionable messages."""

    normalized = unicodedata.normalize("NFKC", message).casefold().strip()
    normalized = re.sub(r"[\s,，。.!！?？~～:：;；、]+", "", normalized)
    if not normalized:
        return False
    if re.fullmatch(
        r"(?:你好|您好|嗨|哈喽|在吗|早上好|上午好|下午好|晚上好|"
        r"谢谢|感谢|再见|拜拜|hello|hi|hey|goodmorning|goodafternoon|"
        r"goodevening|thanks|thankyou|bye)",
        normalized,
    ):
        return True
    if re.fullmatch(
        r"(?:你|您)?(?:能|会|可以|能够|可不可以|能不能)?(?:帮我)?"
        r"(?:做|干|提供|处理)(?:点)?(?:什么|啥|哪些|那些)"
        r"(?:事|事情|工作|功能|服务|任务)?",
        normalized,
    ):
        return True
    return normalized in {
        "介绍一下你的功能",
        "介绍一下你的能力",
        "你有什么功能",
        "你有哪些功能",
        "你有什么能力",
        "你有哪些能力",
        "whatcanyoudo",
        "whatareyourcapabilities",
    }


def _native_tool_protocol_rejected(error: APIError) -> bool:
    if isinstance(error, (RateLimitError, AuthenticationError, PermissionDeniedError)):
        return False
    status_code = _provider_status_code(error)
    if status_code not in {None, 400, 404, 422} and not isinstance(
        error,
        APIResponseValidationError,
    ):
        return False
    diagnostic = _safe_provider_error_summary(error).casefold()
    return any(
        marker in diagnostic
        for marker in (
            "tool",
            "function",
            "response_format",
            "function_call",
            "not support",
            "unsupported",
        )
    )


def _native_tool_catalog(
    entries: tuple[ToolCatalogEntry, ...],
) -> tuple[tuple[LLMToolDefinition, ...], dict[str, ToolCatalogEntry]]:
    definitions: list[LLMToolDefinition] = []
    catalog: dict[str, ToolCatalogEntry] = {}
    for entry in entries:
        name = entry.name.replace(".", "__")
        version = entry.version.replace(".", "_")
        provider_name = f"{name}__v{version}"
        if len(provider_name) > 64:
            digest = sha256(provider_name.encode()).hexdigest()[:12]
            provider_name = f"{provider_name[:51]}_{digest}"
        if provider_name in catalog:
            raise ValueError("不同精确版本 Tool 映射到了相同 provider 函数名称")
        catalog[provider_name] = entry
        definitions.append(
            LLMToolDefinition(
                name=provider_name,
                description=(
                    f"Exact ARTIFEX tool {entry.name}@{entry.version}. "
                    f"{entry.description}"
                ),
                input_schema=entry.input_schema,
            )
        )
    return tuple(definitions), catalog


def _generated_call_id(
    request: PlannerRequest,
    *,
    index: int,
    tool_name: str,
) -> str:
    payload = json.dumps(
        (request.run_id, request.turn_number, index, tool_name),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    digest = sha256(payload.encode()).hexdigest()[:16]
    return f"call_{request.turn_number}_{index}_{digest}"


def _tool_argument_error(
    arguments: Mapping[str, Any],
    schema: Mapping[str, Any],
) -> str | None:
    """Catch common model mistakes; typed Tool execution owns full validation."""

    properties = schema.get("properties")
    if not isinstance(properties, Mapping):
        return None
    if schema.get("additionalProperties") is False:
        unexpected = sorted(set(arguments) - set(properties))
        if unexpected:
            return "未声明字段 " + ", ".join(unexpected)
    required = schema.get("required")
    if isinstance(required, list):
        missing = [name for name in required if name not in arguments]
        if missing:
            return "缺少必填字段 " + ", ".join(str(name) for name in missing)
    alternatives = schema.get("anyOf")
    if isinstance(alternatives, list):
        required_options = [
            option.get("required")
            for option in alternatives
            if isinstance(option, Mapping) and isinstance(option.get("required"), list)
        ]
        if required_options and not any(
            all(arguments.get(name) not in (None, "", [], (), {}) for name in names)
            for names in required_options
        ):
            return "至少需要填写一个有效搜索条件"
    return _schema_value_error(arguments, schema, root_schema=schema, path="")


def _normalize_tool_arguments(
    arguments: Mapping[str, Any],
    schema: Mapping[str, Any],
) -> dict[str, Any]:
    """Repair unambiguous provider stringified scalars before Tool admission."""

    normalized = _normalize_schema_value(arguments, schema, root_schema=schema)
    return dict(normalized) if isinstance(normalized, Mapping) else dict(arguments)


def _normalize_schema_value(
    value: Any,
    schema: Mapping[str, Any],
    *,
    root_schema: Mapping[str, Any],
) -> Any:
    resolved = _resolve_schema_reference(schema, root_schema)
    alternatives = resolved.get("anyOf")
    if isinstance(alternatives, list):
        typed_alternatives = [
            _resolve_schema_reference(candidate, root_schema)
            for candidate in alternatives
            if isinstance(candidate, Mapping)
            and ("type" in candidate or "$ref" in candidate or "enum" in candidate)
        ]
        for candidate in typed_alternatives:
            if _schema_matches_json_type(value, candidate):
                return _normalize_schema_value(
                    value,
                    candidate,
                    root_schema=root_schema,
                )
        for candidate in typed_alternatives:
            normalized = _normalize_schema_value(
                value,
                candidate,
                root_schema=root_schema,
            )
            if _schema_matches_json_type(normalized, candidate):
                return normalized

    expected_type = resolved.get("type")
    if expected_type == "integer":
        if isinstance(value, str) and re.fullmatch(r"[+-]?[0-9]+", value.strip()):
            return int(value.strip())
        if isinstance(value, float) and math.isfinite(value) and value.is_integer():
            return int(value)
    elif expected_type == "number" and isinstance(value, str):
        try:
            normalized_number = float(value.strip())
        except ValueError:
            return value
        if math.isfinite(normalized_number):
            return normalized_number
    elif expected_type == "boolean" and isinstance(value, str):
        lowered = value.strip().casefold()
        if lowered in {"true", "false"}:
            return lowered == "true"
    elif expected_type == "array" and isinstance(value, list):
        item_schema = resolved.get("items")
        if isinstance(item_schema, Mapping):
            return [
                _normalize_schema_value(item, item_schema, root_schema=root_schema)
                for item in value
            ]
    elif isinstance(value, Mapping):
        properties = resolved.get("properties")
        if isinstance(properties, Mapping):
            return {
                name: (
                    _normalize_schema_value(
                        item,
                        properties[name],
                        root_schema=root_schema,
                    )
                    if isinstance(properties.get(name), Mapping)
                    else item
                )
                for name, item in value.items()
            }
    return value


def _schema_value_error(
    value: Any,
    schema: Mapping[str, Any],
    *,
    root_schema: Mapping[str, Any],
    path: str,
) -> str | None:
    resolved = _resolve_schema_reference(schema, root_schema)
    label = path or "参数"
    alternatives = resolved.get("anyOf")
    if isinstance(alternatives, list) and any(
        isinstance(candidate, Mapping)
        and ("type" in candidate or "$ref" in candidate or "enum" in candidate)
        for candidate in alternatives
    ):
        candidate_errors = [
            _schema_value_error(
                value,
                candidate,
                root_schema=root_schema,
                path=path,
            )
            for candidate in alternatives
            if isinstance(candidate, Mapping)
        ]
        if candidate_errors and all(error is not None for error in candidate_errors):
            non_null_errors = [
                error
                for candidate, error in zip(
                    alternatives, candidate_errors, strict=False
                )
                if isinstance(candidate, Mapping)
                and candidate.get("type") != "null"
                and error is not None
            ]
            return non_null_errors[0] if non_null_errors else f"{label} 类型不正确"
        return None

    expected_type = resolved.get("type")
    if isinstance(expected_type, str) and not _schema_matches_json_type(
        value, resolved
    ):
        return f"{label} 应为 {expected_type}"

    allowed_values = resolved.get("enum")
    if isinstance(allowed_values, list) and value not in allowed_values:
        return f"{label} 不在允许的枚举值中"
    if "const" in resolved and value != resolved["const"]:
        return f"{label} 不符合固定值"

    if isinstance(value, Mapping):
        properties = resolved.get("properties")
        if not isinstance(properties, Mapping):
            return None
        if resolved.get("additionalProperties") is False:
            unexpected = sorted(set(value) - set(properties))
            if unexpected:
                return f"{label} 包含未声明字段 " + ", ".join(unexpected)
        required = resolved.get("required")
        if isinstance(required, list):
            missing = [name for name in required if name not in value]
            if missing:
                return f"{label} 缺少必填字段 " + ", ".join(
                    str(name) for name in missing
                )
        for name, property_value in value.items():
            property_schema = properties.get(name)
            if not isinstance(property_schema, Mapping):
                continue
            property_path = f"{path}.{name}" if path else str(name)
            error = _schema_value_error(
                property_value,
                property_schema,
                root_schema=root_schema,
                path=property_path,
            )
            if error is not None:
                return error
    elif isinstance(value, list):
        minimum = resolved.get("minItems")
        maximum = resolved.get("maxItems")
        if isinstance(minimum, int) and len(value) < minimum:
            return f"{label} 至少需要 {minimum} 项"
        if isinstance(maximum, int) and len(value) > maximum:
            return f"{label} 最多允许 {maximum} 项"
        item_schema = resolved.get("items")
        if isinstance(item_schema, Mapping):
            for index, item in enumerate(value):
                error = _schema_value_error(
                    item,
                    item_schema,
                    root_schema=root_schema,
                    path=f"{label}[{index}]",
                )
                if error is not None:
                    return error
    elif isinstance(value, str):
        minimum = resolved.get("minLength")
        maximum = resolved.get("maxLength")
        if isinstance(minimum, int) and len(value) < minimum:
            return f"{label} 长度不能少于 {minimum}"
        if isinstance(maximum, int) and len(value) > maximum:
            return f"{label} 长度不能超过 {maximum}"
        pattern = resolved.get("pattern")
        if isinstance(pattern, str) and re.search(pattern, value) is None:
            return f"{label} 格式不正确"
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        minimum = resolved.get("minimum")
        maximum = resolved.get("maximum")
        if isinstance(minimum, (int, float)) and value < minimum:
            return f"{label} 不能小于 {minimum}"
        if isinstance(maximum, (int, float)) and value > maximum:
            return f"{label} 不能大于 {maximum}"
    return None


def _resolve_schema_reference(
    schema: Mapping[str, Any],
    root_schema: Mapping[str, Any],
) -> Mapping[str, Any]:
    reference = schema.get("$ref")
    if not isinstance(reference, str) or not reference.startswith("#/$defs/"):
        return schema
    definitions = root_schema.get("$defs")
    if not isinstance(definitions, Mapping):
        return schema
    target = definitions.get(reference.removeprefix("#/$defs/"))
    return target if isinstance(target, Mapping) else schema


def _schema_matches_json_type(value: Any, schema: Mapping[str, Any]) -> bool:
    expected_type = schema.get("type")
    if expected_type == "null":
        return value is None
    if expected_type == "object":
        return isinstance(value, Mapping)
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return True


def _provider_failure_stage(error: Exception) -> str:
    if isinstance(error, APIResponseValidationError):
        return "provider_response_validation"
    return "provider_request"


def _runtime_value(runtime: object, name: str) -> object:
    return getattr(runtime, name, "<unknown>")


def _safe_base_url(value: object) -> str:
    if not isinstance(value, str) or not value:
        return "<unknown>"
    # The configured URL is not expected to contain credentials, but keep the
    # diagnostic safe if a deployment accidentally includes userinfo/query data.
    value = re.sub(r"(?i)(https?://)([^/@]+):([^/@]+)@", r"\1<redacted>@", value)
    value = value.split("?", 1)[0].split("#", 1)[0]
    return value[:240]


def _safe_runtime_capabilities(runtime: object) -> str:
    capabilities = getattr(runtime, "request_capabilities", None)
    if capabilities is None:
        return "<unknown>"
    values = {
        name: getattr(capabilities, name)
        for name in (
            "max_tokens_parameter",
            "reasoning_enabled_by_default",
            "reasoning_can_be_disabled",
            "reasoning_effort_parameter",
            "system_prompt_role",
        )
        if hasattr(capabilities, name)
    }
    return str(values)[:500]


def _runtime_response_format(runtime: object, *, native_tools: bool = False) -> str:
    if native_tools:
        return "native_tools"
    return (
        '{"type":"json_object"}'
        if getattr(runtime, "output_strategy", None) == "json_object"
        else "prompted_json"
    )


def _provider_request_id(error: Exception) -> str | None:
    request_id = getattr(error, "request_id", None)
    if isinstance(request_id, str) and request_id.strip():
        return request_id.strip()[:160]
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    if headers is not None:
        for name in ("x-request-id", "request-id"):
            value = headers.get(name)
            if isinstance(value, str) and value.strip():
                return value.strip()[:160]
    return None


def _provider_status_code(error: Exception) -> int | None:
    value = getattr(error, "status_code", None)
    return value if isinstance(value, int) else None


def _safe_provider_field(error: Exception, name: str) -> str | None:
    value = getattr(error, name, None)
    if not isinstance(value, str) or not value.strip():
        return None
    return _redact_provider_text(value.strip())[:120]


def _safe_provider_error_summary(error: Exception) -> str:
    body = getattr(error, "body", None)
    if isinstance(body, Mapping):
        selected = {
            key: body[key]
            for key in ("message", "error", "code", "type", "param")
            if key in body
        }
        message = str(selected or body)
    elif isinstance(body, str) and body.strip():
        message = body
    else:
        message = str(error).strip()
    message = _redact_provider_text(message)
    message = re.sub(r"\s+", " ", message)
    return message[:500] or "<empty>"


def _redact_provider_text(value: str) -> str:
    value = re.sub(r"(?i)(bearer\s+)[^\s,;]+", r"\1<redacted>", value)
    value = re.sub(r"\bsk-[A-Za-z0-9_-]{12,}\b", "sk-<redacted>", value)
    return value


__all__ = [
    "AgentResponseDeltaListener",
    "AgentTurnPlanner",
    "PlannedTurn",
    "PlannerExecutionError",
    "StructuredAgentTurnPlanner",
]
