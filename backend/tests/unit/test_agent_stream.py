from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

from artifex.agent.stream import (
    AgentStreamRun,
    AgentWorkspaceEvent,
    AgentWorkspaceEventPage,
    AgentWorkspaceEventQueryService,
    AgentWorkspaceEventReader,
    cursor_requires_resync,
)
from artifex.api.routers.agent import _serve_agent_event_downlink
from artifex.models.agent import (
    AgentMessage,
    AgentMessageRole,
    AgentMessageType,
    AgentRunEvent,
    AgentRunEventType,
    AgentRunStatus,
)
from artifex.storage.postgres.agent import (
    AgentControlRepository,
    AgentWorkspaceEventStreamBounds,
)


NOW = datetime(2026, 8, 14, 10, 1, tzinfo=UTC)


def _event() -> AgentRunEvent:
    return AgentRunEvent(
        event_id="agevt_013",
        workspace_id="ws_001",
        run_id="agrun_001",
        session_id="agsess_001",
        supervision_session_id="agsup_001",
        sequence=13,
        stream_sequence=1042,
        schema_version="artifex-agent-event/1.0",
        event_type=AgentRunEventType.RUN_INPUT_REQUESTED.value,
        actor_type="system",
        actor_id="agent-runtime",
        node="wait_input",
        payload={
            "status": AgentRunStatus.WAITING_INPUT.value,
            "revision": 5,
            "message_id": "agmsg_013",
            "pending_input_id": "agin_001",
        },
        previous_event_hash="a" * 64,
        event_hash="b" * 64,
        occurred_at=NOW,
    )


def _message() -> AgentMessage:
    return AgentMessage(
        message_id="agmsg_013",
        workspace_id="ws_001",
        session_id="agsess_001",
        run_id="agrun_001",
        sequence=4,
        role=AgentMessageRole.ASSISTANT.value,
        message_type=AgentMessageType.INPUT_REQUEST.value,
        content_schema_version="artifex-agent-message/1.0",
        content={"pending_input_id": "agin_001", "questions": []},
        content_hash="c" * 64,
        pending_input_id="agin_001",
        idempotency_key="run:agrun_001:input:agin_001:request",
        created_at=NOW,
    )


def test_workspace_event_query_uses_global_cursor_and_durable_projections() -> None:
    repository = MagicMock(spec=AgentControlRepository)
    repository.list_workspace_events = AsyncMock(return_value=(_event(),))
    repository.list_messages_by_ids = AsyncMock(return_value=(_message(),))
    repository.get_workspace_event_stream_bounds = AsyncMock(
        return_value=AgentWorkspaceEventStreamBounds(
            head_sequence=1042,
            available_from_sequence=1,
        )
    )

    page = asyncio.run(
        AgentWorkspaceEventQueryService(repository).list_events(
            workspace_id="ws_001",
            after_sequence=1041,
            limit=100,
        )
    )

    assert page.next_after_sequence == 1042
    assert page.head_sequence == 1042
    assert page.has_more is False
    assert page.items[0].run == AgentStreamRun(
        run_id="agrun_001",
        session_id="agsess_001",
        status=AgentRunStatus.WAITING_INPUT,
        revision=5,
        last_event_sequence=13,
    )
    assert page.items[0].message is not None
    assert page.items[0].message.message_id == "agmsg_013"
    repository.list_workspace_events.assert_awaited_once_with(
        workspace_id="ws_001",
        after_sequence=1041,
        limit=101,
    )
    repository.list_messages_by_ids.assert_awaited_once_with(
        workspace_id="ws_001",
        message_ids=("agmsg_013",),
    )


def test_cursor_gap_detection_rejects_pruned_and_future_cursors() -> None:
    bounds = AgentWorkspaceEventStreamBounds(
        head_sequence=20,
        available_from_sequence=10,
    )

    assert cursor_requires_resync(after_sequence=8, bounds=bounds)
    assert not cursor_requires_resync(after_sequence=9, bounds=bounds)
    assert not cursor_requires_resync(after_sequence=20, bounds=bounds)
    assert cursor_requires_resync(after_sequence=21, bounds=bounds)


def test_websocket_downlink_replays_events_and_rejects_client_messages() -> None:
    reader = MagicMock(spec=AgentWorkspaceEventReader)
    reader.bounds = AsyncMock(
        return_value=AgentWorkspaceEventStreamBounds(
            head_sequence=1042,
            available_from_sequence=1,
        )
    )
    event = AgentWorkspaceEvent(
        event_id="agevt_013",
        stream_sequence=1042,
        session_id="agsess_001",
        run_id="agrun_001",
        run_sequence=13,
        event_type=AgentRunEventType.RUN_INPUT_REQUESTED,
        run=AgentStreamRun(
            run_id="agrun_001",
            session_id="agsess_001",
            status=AgentRunStatus.WAITING_INPUT,
            revision=5,
            last_event_sequence=13,
        ),
        message=None,
        payload={"status": "waiting_input", "revision": 5},
        occurred_at=NOW,
    )
    reader.list_events = AsyncMock(
        return_value=AgentWorkspaceEventPage(
            items=(event,),
            next_after_sequence=1042,
            has_more=False,
            head_sequence=1042,
        )
    )
    websocket = _FakeWebSocket(
        receive_messages=[{"type": "websocket.receive", "text": "not allowed"}]
    )

    asyncio.run(
        _serve_agent_event_downlink(
            websocket,  # type: ignore[arg-type]
            reader=reader,
            workspace_id="ws_001",
            after_sequence=1041,
        )
    )

    assert websocket.accepted is True
    assert [frame["type"] for frame in websocket.sent] == [
        "connection.ready",
        "agent.event",
    ]
    assert websocket.sent[1]["event"]["stream_sequence"] == 1042
    assert websocket.closed == (1008, "downlink only")


def test_websocket_downlink_emits_resync_frame_for_cursor_gap() -> None:
    reader = MagicMock(spec=AgentWorkspaceEventReader)
    reader.bounds = AsyncMock(
        return_value=AgentWorkspaceEventStreamBounds(
            head_sequence=1042,
            available_from_sequence=1020,
        )
    )
    websocket = _FakeWebSocket(receive_messages=[])

    asyncio.run(
        _serve_agent_event_downlink(
            websocket,  # type: ignore[arg-type]
            reader=reader,
            workspace_id="ws_001",
            after_sequence=1000,
        )
    )

    assert websocket.sent == [
        {
            "type": "connection.resync_required",
            "schema_version": "artifex-agent-stream/1.0",
            "reason": "cursor_gap",
            "requested_after_sequence": 1000,
            "available_from_sequence": 1020,
            "head_sequence": 1042,
        }
    ]
    assert websocket.closed == (1008, "cursor resync required")
    reader.list_events.assert_not_awaited()


class _FakeWebSocket:
    def __init__(self, *, receive_messages: list[dict[str, object]]) -> None:
        self._receive_messages = receive_messages
        self.accepted = False
        self.sent: list[dict[str, object]] = []
        self.closed: tuple[int, str] | None = None

    async def accept(self) -> None:
        self.accepted = True

    async def send_json(self, data: dict[str, object]) -> None:
        self.sent.append(data)

    async def receive(self) -> dict[str, object]:
        return self._receive_messages.pop(0)

    async def close(self, *, code: int, reason: str) -> None:
        self.closed = (code, reason)
