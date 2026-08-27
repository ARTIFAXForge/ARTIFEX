"""GraphRAG CLI entrypoint with ARTIFEX provider compatibility registrations."""

from __future__ import annotations

import asyncio
from typing import Any

from graphrag.cli.main import app
from graphrag_llm.completion.lite_llm_completion import LiteLLMCompletion
from graphrag_llm.completion.completion_factory import register_completion


class QwenJsonObjectCompletion(LiteLLMCompletion):
    """Use Qwen JSON mode while retaining GraphRAG's local schema validation.

    GraphRAG supplies a Pydantic response model to ``completion_async``.
    LiteLLM would normally translate that model to a JSON Schema for the
    provider. Qwen's compatible endpoint expects JSON object mode instead.
    The response model is left untouched at the public completion boundary so
    ``LiteLLMCompletion`` still parses and validates the returned JSON locally.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        completion = self._completion
        completion_async = self._completion_async
        qwen_gate = asyncio.Semaphore(2)

        def json_object_completion(**call_kwargs: Any) -> Any:
            response = completion(**_qwen_call_kwargs(call_kwargs))
            if _response_has_content(response):
                return response
            return completion(**_qwen_plain_json_kwargs(call_kwargs))

        async def json_object_completion_async(**call_kwargs: Any) -> Any:
            async with qwen_gate:
                response = await completion_async(**_qwen_call_kwargs(call_kwargs))
                if _response_has_content(response):
                    return response
                return await completion_async(**_qwen_plain_json_kwargs(call_kwargs))

        self._completion = json_object_completion
        self._completion_async = json_object_completion_async


class QwenCompatibleCompletion(LiteLLMCompletion):
    """Adapt GraphRAG chat messages for Qwen-compatible endpoints.

    Some deployed Qwen OpenAI-compatible endpoints accept only ``user`` and
    ``assistant`` roles. GraphRAG emits a ``system`` message for local search,
    so normalize provider-facing messages while keeping GraphRAG's response
    parsing unchanged.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        completion = self._completion
        completion_async = self._completion_async

        def compatible_completion(**call_kwargs: Any) -> Any:
            return completion(**_qwen_role_kwargs(call_kwargs))

        async def compatible_completion_async(**call_kwargs: Any) -> Any:
            return await completion_async(**_qwen_role_kwargs(call_kwargs))

        self._completion = compatible_completion
        self._completion_async = compatible_completion_async


def _qwen_call_kwargs(call_kwargs: dict[str, Any]) -> dict[str, Any]:
    """Replace only the provider-facing format, preserving local validation."""
    normalized = dict(call_kwargs)
    if normalized.get("response_format") is not None:
        normalized["response_format"] = {"type": "json_object"}
    return normalized


def _qwen_plain_json_kwargs(call_kwargs: dict[str, Any]) -> dict[str, Any]:
    """Fallback for endpoints that return empty content in JSON mode."""
    normalized = dict(call_kwargs)
    normalized.pop("response_format", None)
    normalized["messages"] = _with_json_instruction(normalized["messages"])
    return normalized


def _with_json_instruction(messages: Any) -> Any:
    instruction = "Return only a valid JSON object matching the requested report fields."
    if isinstance(messages, str):
        return f"{messages}\n\n{instruction}"
    if isinstance(messages, list):
        return [*messages, {"role": "user", "content": instruction}]
    return messages


def _qwen_role_kwargs(call_kwargs: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(call_kwargs)
    messages = normalized.get("messages")
    if isinstance(messages, list):
        normalized["messages"] = [
            {
                **message,
                "role": "user" if message.get("role") in {"system", "developer"} else message.get("role"),
            }
            if isinstance(message, dict)
            else message
            for message in messages
        ]
    return normalized


def _response_has_content(response: Any) -> bool:
    return bool(str(getattr(response, "content", "") or "").strip())


register_completion("qwen_json_object", QwenJsonObjectCompletion)
register_completion("qwen_compatible", QwenCompatibleCompletion)


if __name__ == "__main__":
    app(prog_name="graphrag")
