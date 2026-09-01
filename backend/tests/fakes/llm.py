from __future__ import annotations

from collections import deque
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal, TypeVar

from pydantic import BaseModel

from artifex.llm import (
    LLMUsageAccumulator,
    LLMToolCall,
    LLMToolDefinition,
    StructuredLLMResult,
    TextLLMResult,
)


TModel = TypeVar("TModel", bound=BaseModel)


class FakeStructuredLLMRuntime:
    """Deterministic project-boundary fake; it does not emulate a provider SDK."""

    provider = "test"
    endpoint_hostname = "test.local"
    output_strategy = "prompted_json"
    route_config_version = "test-route/1.0"

    def __init__(
        self,
        output: object | None = None,
        *,
        responses: Sequence[object] | None = None,
        model_name: str = "test-model",
        input_tokens: int = 10,
        output_tokens: int = 5,
    ) -> None:
        if responses is not None and output is not None:
            raise ValueError("output 和 responses 不能同时设置")
        values = list(responses) if responses is not None else [output]
        self._responses = deque(values)
        self.model_name = model_name
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.calls: list[dict[str, Any]] = []
        self.closed = False

    async def run(
        self,
        *,
        output_type: type[TModel],
        instructions: str,
        prompt: str,
        validation_context: dict[str, Any] | None = None,
        output_validator: Callable[[TModel], TModel] | None = None,
        regeneration_instructions: str | None = None,
        retries: int = 0,
        model_settings: Mapping[str, Any] | None = None,
        usage: LLMUsageAccumulator | None = None,
        tools: Sequence[LLMToolDefinition] = (),
        tool_choice: Literal["auto", "required"] | None = None,
        tool_call_adapter: (
            Callable[[tuple[LLMToolCall, ...]], Mapping[str, Any]] | None
        ) = None,
        on_content_delta: Callable[[Any], Any] | None = None,
    ) -> StructuredLLMResult[TModel]:
        self.calls.append(
            {
                "output_type": output_type,
                "instructions": instructions,
                "prompt": prompt,
                "validation_context": validation_context,
                "regeneration_instructions": regeneration_instructions,
                "retries": retries,
                "model_settings": dict(model_settings or {}),
                "tools": tuple(tools),
                "tool_choice": tool_choice,
                "tool_call_adapter": tool_call_adapter,
                "on_content_delta": on_content_delta,
            }
        )
        accumulator = usage or LLMUsageAccumulator()
        accumulator.record_request()
        if not self._responses:
            raise AssertionError("fake runtime 没有剩余响应")
        raw = self._responses.popleft()
        if isinstance(raw, BaseException):
            raise raw
        accumulator.record_response(
            {
                "prompt_tokens": self.input_tokens,
                "completion_tokens": self.output_tokens,
            }
        )
        output = (
            raw
            if isinstance(raw, output_type)
            else output_type.model_validate(raw, context=validation_context)
        )
        if output_validator is not None:
            output = output_validator(output)
        raw_response = {
            "kind": "response",
            "schema_version": "fake/1.0",
            "provider": self.provider,
            "actual_model": self.model_name,
        }
        return StructuredLLMResult(
            output=output,
            raw_response=raw_response,
            usage=accumulator.snapshot(),
            model_name=self.model_name,
            output_strategy=self.output_strategy,
        )

    async def complete_text(
        self,
        prompt: str,
        *,
        model_settings: Mapping[str, Any] | None = None,
        usage: LLMUsageAccumulator | None = None,
    ) -> TextLLMResult:
        self.calls.append(
            {
                "prompt": prompt,
                "model_settings": dict(model_settings or {}),
            }
        )
        accumulator = usage or LLMUsageAccumulator()
        accumulator.record_request()
        accumulator.record_response(
            {
                "prompt_tokens": self.input_tokens,
                "completion_tokens": self.output_tokens,
            }
        )
        return TextLLMResult(
            content="OK",
            raw_response={"kind": "response", "schema_version": "fake/1.0"},
            usage=accumulator.snapshot(),
            model_name=self.model_name,
        )

    async def close(self) -> None:
        self.closed = True


__all__ = ["FakeStructuredLLMRuntime"]
