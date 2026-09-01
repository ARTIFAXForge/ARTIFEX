"""Streaming final-response pipeline: extractor, forwarder, planner, runtime.

The Agent streams the final answer through ``run.message_delta`` events. These
tests pin the pieces that make that safe: the extractor only emits text it is
certain belongs to the ``final_response`` string, the forwarder batches and
restarts cleanly across provider attempts, and the LLM runtime keeps its
structured contract when streaming.
"""

from __future__ import annotations

import asyncio
import json

import httpx
from openai import AsyncOpenAI

from artifex.agent.planner import (
    _FinalResponseStreamExtractor,
    _ResponseDeltaForwarder,
    StructuredAgentTurnPlanner,
)
from artifex.llm import (
    ContentDelta,
    LLMCapacityLimiter,
    OpenAICompatibleRuntime,
)
from tests.fakes import FakeStructuredLLMRuntime


def _feed_in_chunks(extractor: _FinalResponseStreamExtractor, text: str) -> str:
    """Feed one character at a time: the hardest split pattern."""

    return "".join(extractor.feed(char) for char in text)


def test_extractor_streams_final_response_across_character_chunks() -> None:
    extractor = _FinalResponseStreamExtractor()
    payload = json.dumps(
        {"kind": "final", "final_response": "你好，ARTIFEX。"},
        ensure_ascii=False,
    )

    streamed = _feed_in_chunks(extractor, payload)

    assert streamed == "你好，ARTIFEX。"
    assert extractor.finish() == ""


def test_extractor_decodes_escapes_and_splits_unicode_escapes() -> None:
    extractor = _FinalResponseStreamExtractor()
    raw = '{"kind":"final","final_response":"a\\"b\\\\c\\nd\\u4f60\\ud83d\\ude00"}'

    streamed = extractor.feed(raw)

    assert streamed == 'a"b\\c\nd你😀'
    assert extractor.finish() == ""


def test_extractor_requires_the_final_kind_before_streaming() -> None:
    extractor = _FinalResponseStreamExtractor()
    payload = '{"kind":"tool_calls","final_response":"不应该被流式输出"}'

    assert extractor.feed(payload) == ""
    assert extractor.finish() == ""


def test_extractor_ignores_nested_final_response_keys() -> None:
    extractor = _FinalResponseStreamExtractor()
    payload = (
        '{"kind":"tool_calls","tool_calls":[{"call_id":"call-1",'
        '"arguments":{"text":"echo \\"final_response\\": leak"}}]}'
    )

    assert extractor.feed(payload) == ""


def test_extractor_stops_after_the_response_string_closes() -> None:
    extractor = _FinalResponseStreamExtractor()
    assert extractor.feed('{"kind":"final","final_response":"第一段"}') == "第一段"
    assert extractor.feed(',"trailing":"第二段"}') == ""


def test_extractor_tolerates_markdown_fences_and_whitespace() -> None:
    extractor = _FinalResponseStreamExtractor()
    assert extractor.feed('```json\n{"kind": "final",') == ""
    assert extractor.feed(' "final_response" : "流式文本"}\n```') == "流式文本"


def test_forwarder_batches_slices_and_restarts_on_reset() -> None:
    calls: list[tuple[str, int]] = []

    async def listener(text: str, delta_index: int) -> None:
        calls.append((text, delta_index))

    forwarder = _ResponseDeltaForwarder(listener)

    async def scenario() -> None:
        await forwarder(ContentDelta(text="", reset=True))
        await forwarder(
            ContentDelta(text='{"kind":"final","final_response":"你好，')
        )
        await forwarder(ContentDelta(text="这是流式回答。"))  # 8 chars, below cap
        await forwarder(ContentDelta(text="补足四十八个字符的批量刷新阈值——需要一段足够长的中文文本来触发。"))
        await forwarder.flush()

    asyncio.run(scenario())

    assert calls, "flush must publish the buffered text"
    assert calls[0][1] == 0, "the first slice after a reset carries index zero"
    assert "".join(text for text, _ in calls) == (
        "你好，这是流式回答。"
        "补足四十八个字符的批量刷新阈值——需要一段足够长的中文文本来触发。"
    )
    assert all(len(text) <= 1000 for text, _ in calls)


def test_forwarder_reset_discards_pending_text_without_emitting() -> None:
    calls: list[tuple[str, int]] = []

    async def listener(text: str, delta_index: int) -> None:
        calls.append((text, delta_index))

    forwarder = _ResponseDeltaForwarder(listener)

    async def scenario() -> None:
        await forwarder(ContentDelta(text='{"kind":"final","final_response":"作废'))
        await forwarder(ContentDelta(text="", reset=True))
        await forwarder(
            ContentDelta(text='{"kind":"final","final_response":"有效回答"}')
        )
        await forwarder.flush()

    asyncio.run(scenario())

    assert calls == [("有效回答", 0)]


def test_message_delta_payload_rejects_unbounded_text() -> None:
    from artifex.agent.progress import AgentMessageDeltaPayload
    from pydantic import ValidationError

    payload = AgentMessageDeltaPayload.model_validate(
        {"text": "一段回复", "delta_index": 3}
    )
    assert payload.text == "一段回复"

    try:
        AgentMessageDeltaPayload.model_validate(
            {"text": "x" * 2001, "delta_index": 0}
        )
    except ValidationError:
        pass
    else:
        raise AssertionError("2001 个字符必须被拒绝")


class _StreamingFakeRuntime:
    """Streams the raw JSON before delegating to the fake runtime."""

    provider = "test"
    endpoint_hostname = "test.local"
    output_strategy = "json_object"
    route_config_version = "test-route/1.0"
    model_name = "test-model"
    timeout_seconds = 5.0
    max_retries = 0

    def __init__(self, raw: object) -> None:
        self._raw = raw
        self._inner = FakeStructuredLLMRuntime(raw)

    async def run(self, **kwargs: object) -> object:
        on_content_delta = kwargs.pop("on_content_delta", None)
        if on_content_delta is not None:
            raw = json.dumps(self._raw, ensure_ascii=False)
            await on_content_delta(ContentDelta(text="", reset=True))
            for index in range(0, len(raw), 7):
                await on_content_delta(ContentDelta(text=raw[index:index + 7]))
        return await self._inner.run(**kwargs)

    async def complete_text(self, *args: object, **kwargs: object) -> object:
        return await self._inner.complete_text(*args, **kwargs)  # type: ignore[arg-type]

    async def close(self) -> None:
        await self._inner.close()


def test_planner_forwards_final_response_deltas_to_the_listener() -> None:
    final_text = "这是最终答复，应该被增量转发。"
    planner = StructuredAgentTurnPlanner(
        _StreamingFakeRuntime({"kind": "final", "final_response": final_text}),
        LLMCapacityLimiter(1),
    )
    deltas: list[tuple[str, int]] = []

    async def listener(text: str, delta_index: int) -> None:
        deltas.append((text, delta_index))

    async def scenario() -> object:
        return await planner.plan(
            _planner_request("stream"),  # type: ignore[arg-type]
            on_response_delta=listener,
        )

    result = asyncio.run(scenario())

    assert result.turn.final_response == final_text
    assert deltas, "the listener must receive at least one slice"
    assert deltas[0][1] == 0
    assert "".join(text for text, _ in deltas) == final_text


def test_planner_does_not_stream_without_a_listener() -> None:
    planner = StructuredAgentTurnPlanner(
        _StreamingFakeRuntime(
            {"kind": "final", "final_response": "安静的答复"}
        ),
        LLMCapacityLimiter(1),
    )

    async def scenario() -> object:
        return await planner.plan(_planner_request("stream"))  # type: ignore[arg-type]

    result = asyncio.run(scenario())
    assert result.turn.final_response == "安静的答复"


def _planner_request(prompt: str) -> object:
    from tests.unit.test_agent_planner import _request

    return _request(prompt)


def _sse_response(chunks: list[dict[str, object]]) -> httpx.Response:
    lines = [f"data: {json.dumps(chunk)}" for chunk in chunks]
    lines.append("data: [DONE]")
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        content=("\n\n".join(lines) + "\n\n").encode("utf-8"),
    )


def test_runtime_streaming_keeps_the_structured_contract() -> None:
    """Streaming must return the same validated output as the buffered path."""

    content = json.dumps({"value": "ok"}, ensure_ascii=False)
    chunks = [
        {
            "id": "chatcmpl-stream-1",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": "stream-model",
            "choices": [
                {
                    "index": 0,
                    "delta": {"role": "assistant", "content": content[:5]},
                    "finish_reason": None,
                }
            ],
        },
        {
            "id": "chatcmpl-stream-1",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": "stream-model",
            "choices": [
                {
                    "index": 0,
                    "delta": {"content": content[5:]},
                    "finish_reason": None,
                }
            ],
        },
        {
            "id": "chatcmpl-stream-1",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": "stream-model",
            "choices": [
                {"index": 0, "delta": {}, "finish_reason": "stop"}
            ],
        },
        {
            "id": "chatcmpl-stream-1",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": "stream-model",
            "choices": [],
            "usage": {
                "prompt_tokens": 9,
                "completion_tokens": 3,
                "total_tokens": 12,
            },
        },
    ]

    def handle_request(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body["stream"] is True
        assert body["stream_options"] == {"include_usage": True}
        return _sse_response(chunks)

    deltas: list[ContentDelta] = []

    async def listener(delta: ContentDelta) -> None:
        deltas.append(delta)

    class SampleOutput(dict):  # type: ignore[type-arg]
        pass

    from pydantic import BaseModel

    class Sample(BaseModel):
        value: str

    async def run_scenario() -> tuple[str, object]:
        runtime = OpenAICompatibleRuntime(
            AsyncOpenAI(
                api_key="secret-key",
                base_url="https://llm.example.com/v1",
                http_client=httpx.AsyncClient(
                    transport=httpx.MockTransport(handle_request)
                ),
            ),
            model_name="stream-model",
            provider="openai-compatible",
            endpoint_hostname="llm.example.com",
            output_strategy="prompted_json",
        )
        try:
            result = await runtime.run(
                output_type=Sample,
                instructions="Return a value.",
                prompt="value=ok",
                on_content_delta=listener,
            )
            return result.output.value, result.usage
        finally:
            await runtime.close()

    value, usage = asyncio.run(run_scenario())

    assert value == "ok"
    # reset marker + one delta per content chunk
    assert [delta.reset for delta in deltas] == [True, False, False]
    assert "".join(delta.text for delta in deltas if not delta.reset) == content
    assert usage.output_tokens == 3
