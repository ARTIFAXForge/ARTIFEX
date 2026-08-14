from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from artifex.agent.control import AgentRunNotFoundError
from artifex.api.routers.agent import _run_event_stream, router
from artifex.models.agent import AgentRunStatus

NOW = datetime(2026, 8, 13, 8, 0, tzinfo=UTC)


class _FakeRequest:
    async def is_disconnected(self) -> bool:
        return False


class _FakeService:
    def __init__(self, *, events: list[dict[str, Any]], terminal: AgentRunStatus) -> None:
        self._events = list(events)
        self._terminal = terminal
        self._terminal_reason = "completed" if terminal is AgentRunStatus.COMPLETED else None

    async def get_run(self, **kwargs):
        return SimpleNamespace(
            status=self._terminal,
            terminal_reason=self._terminal_reason,
        )

    async def list_events(self, *, after_sequence: int, **kwargs) -> SimpleNamespace:
        items = [
            SimpleNamespace(
                event_id=event["event_id"],
                sequence=event["sequence"],
                event_type=event["event_type"],
                payload=event["payload"],
                created_at=NOW,
            )
            for event in self._events
            if event["sequence"] > after_sequence
        ]
        return SimpleNamespace(
            items=tuple(items),
            next_after_sequence=items[-1].sequence if items else after_sequence,
            has_more=False,
        )


async def _collect(service, *, after_sequence: int = 0, timeout_seconds: int = 2) -> list[str]:
    chunks: list[str] = []
    async for chunk in _run_event_stream(
        service,
        workspace_id="ws_default",
        actor_type="session",
        actor_id="user_001",
        run_id="run_1",
        after_sequence=after_sequence,
        timeout_seconds=timeout_seconds,
        poll_interval_seconds=0.05,
        request=_FakeRequest(),
    ):
        chunks.append(chunk)
    return chunks


def test_stream_path_registered() -> None:
    paths = {route.path for route in router.routes}
    assert "/agent/runs/{run_id}/events/stream" in paths


def test_stream_emits_events_and_done() -> None:
    service = _FakeService(
        events=[
            {"event_id": "e1", "sequence": 1, "event_type": "agent.run.started", "payload": {}},
            {"event_id": "e2", "sequence": 2, "event_type": "agent.tool.call", "payload": {}},
        ],
        terminal=AgentRunStatus.COMPLETED,
    )
    chunks = asyncio.run(_collect(service))
    body = "".join(chunks)
    assert "event: run_event" in body
    assert '"sequence": 2' in body
    assert "event: done" in body
    assert '"status": "completed"' in body


def test_stream_replays_after_sequence() -> None:
    service = _FakeService(
        events=[
            {"event_id": "e1", "sequence": 1, "event_type": "a", "payload": {}},
            {"event_id": "e2", "sequence": 2, "event_type": "b", "payload": {}},
        ],
        terminal=AgentRunStatus.COMPLETED,
    )
    chunks = asyncio.run(_collect(service, after_sequence=1))
    body = "".join(chunks)
    assert '"event_id": "e2"' in body
    assert '"event_id": "e1"' not in body


def test_stream_not_found_emits_error() -> None:
    class _MissingService:
        async def get_run(self, **kwargs):
            raise AgentRunNotFoundError("missing")

        async def list_events(self, **kwargs):
            raise AssertionError("not called")

    chunks = asyncio.run(_collect(_MissingService()))
    body = "".join(chunks)
    assert "event: error" in body
    assert "AGENT_RUN_NOT_FOUND" in body


def test_stream_timeout_when_not_terminal() -> None:
    service = _FakeService(events=[], terminal=AgentRunStatus.RUNNING)
    chunks = asyncio.run(_collect(service, timeout_seconds=1))
    body = "".join(chunks)
    assert "event: timeout" in body
