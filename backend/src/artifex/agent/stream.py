"""Workspace-scoped durable Agent event replay queries."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from artifex.models.agent import (
    AgentMessage,
    AgentMessageRole,
    AgentMessageType,
    AgentRunEvent,
    AgentRunEventType,
    AgentRunStatus,
)
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.agent import (
    AgentControlRepository,
    AgentWorkspaceEventStreamBounds,
)
from artifex.storage.postgres.workspace_scope import set_workspace_scope


@dataclass(frozen=True, slots=True)
class AgentStreamRun:
    run_id: str
    session_id: str
    status: AgentRunStatus
    revision: int
    last_event_sequence: int


@dataclass(frozen=True, slots=True)
class AgentStreamMessage:
    message_id: str
    session_id: str
    run_id: str | None
    sequence: int
    role: AgentMessageRole
    message_type: AgentMessageType
    content_schema_version: str
    content: dict[str, Any]
    pending_input_id: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class AgentWorkspaceEvent:
    event_id: str
    stream_sequence: int
    session_id: str
    run_id: str
    run_sequence: int
    event_type: AgentRunEventType
    run: AgentStreamRun | None
    message: AgentStreamMessage | None
    payload: dict[str, Any]
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class AgentWorkspaceEventPage:
    items: tuple[AgentWorkspaceEvent, ...]
    next_after_sequence: int
    has_more: bool
    head_sequence: int


class AgentWorkspaceEventQueryService:
    """Project the durable event log without reading mutable Run snapshots."""

    def __init__(self, repository: AgentControlRepository) -> None:
        self._repository = repository

    async def bounds(self, *, workspace_id: str) -> AgentWorkspaceEventStreamBounds:
        return await self._repository.get_workspace_event_stream_bounds(
            workspace_id=workspace_id
        )

    async def list_events(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        after_sequence: int,
        limit: int,
        include_bounds: bool = True,
    ) -> AgentWorkspaceEventPage:
        records = await self._repository.list_workspace_events(
            workspace_id=workspace_id,
            after_sequence=after_sequence,
            limit=limit + 1,
        )
        has_more = len(records) > limit
        scanned = records[:limit]
        selected = tuple(
            record.event
            for record in scanned
            if record.owner_actor_type == actor_type
            and record.owner_actor_id == actor_id
        )
        messages = await self._messages_for_events(
            workspace_id=workspace_id,
            events=selected,
        )
        items = tuple(
            _workspace_event(event, messages=messages) for event in selected
        )
        next_after_sequence = (
            scanned[-1].event.stream_sequence if scanned else after_sequence
        )
        head_sequence = next_after_sequence
        if include_bounds:
            bounds = await self.bounds(workspace_id=workspace_id)
            head_sequence = bounds.head_sequence
        else:
            head_sequence = max(after_sequence, next_after_sequence)
        return AgentWorkspaceEventPage(
            items=items,
            next_after_sequence=next_after_sequence,
            has_more=has_more,
            head_sequence=head_sequence,
        )

    async def _messages_for_events(
        self,
        *,
        workspace_id: str,
        events: tuple[AgentRunEvent, ...],
    ) -> dict[str, AgentMessage]:
        message_ids = tuple(
            dict.fromkeys(
                message_id
                for event in events
                if isinstance((message_id := event.payload.get("message_id")), str)
                and message_id
            )
        )
        records = await self._repository.list_messages_by_ids(
            workspace_id=workspace_id,
            message_ids=message_ids,
        )
        return {message.message_id: message for message in records}


class AgentWorkspaceEventReader:
    """APP-scope reader that opens one short transaction per WebSocket poll."""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def bounds(self, *, workspace_id: str) -> AgentWorkspaceEventStreamBounds:
        async with self._session_factory() as session:
            set_workspace_scope(session, workspace_id)
            service = AgentWorkspaceEventQueryService(AgentControlRepository(session))
            result = await service.bounds(workspace_id=workspace_id)
            await session.rollback()
            return result

    async def list_events(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        after_sequence: int,
        limit: int,
    ) -> AgentWorkspaceEventPage:
        async with self._session_factory() as session:
            set_workspace_scope(session, workspace_id)
            service = AgentWorkspaceEventQueryService(AgentControlRepository(session))
            result = await service.list_events(
                workspace_id=workspace_id,
                actor_type=actor_type,
                actor_id=actor_id,
                after_sequence=after_sequence,
                limit=limit,
                include_bounds=False,
            )
            await session.rollback()
            return result


def cursor_requires_resync(
    *,
    after_sequence: int,
    bounds: AgentWorkspaceEventStreamBounds,
) -> bool:
    if after_sequence > bounds.head_sequence:
        return True
    return (
        bounds.head_sequence > 0
        and after_sequence < bounds.available_from_sequence - 1
    )


def _workspace_event(
    event: AgentRunEvent,
    *,
    messages: dict[str, AgentMessage],
) -> AgentWorkspaceEvent:
    payload = dict(event.payload)
    message_id = payload.get("message_id")
    message = messages.get(message_id) if isinstance(message_id, str) else None
    return AgentWorkspaceEvent(
        event_id=event.event_id,
        stream_sequence=event.stream_sequence,
        session_id=event.session_id,
        run_id=event.run_id,
        run_sequence=event.sequence,
        event_type=AgentRunEventType(event.event_type),
        run=_run_projection(event, payload),
        message=_message_projection(message) if message is not None else None,
        payload=payload,
        occurred_at=event.occurred_at,
    )


def _run_projection(
    event: AgentRunEvent,
    payload: dict[str, Any],
) -> AgentStreamRun | None:
    status = payload.get("status")
    revision = payload.get("revision")
    if not isinstance(status, str) or not isinstance(revision, int):
        return None
    try:
        run_status = AgentRunStatus(status)
    except ValueError:
        return None
    return AgentStreamRun(
        run_id=event.run_id,
        session_id=event.session_id,
        status=run_status,
        revision=revision,
        last_event_sequence=event.sequence,
    )


def _message_projection(message: AgentMessage) -> AgentStreamMessage:
    return AgentStreamMessage(
        message_id=message.message_id,
        session_id=message.session_id,
        run_id=message.run_id,
        sequence=message.sequence,
        role=AgentMessageRole(message.role),
        message_type=AgentMessageType(message.message_type),
        content_schema_version=message.content_schema_version,
        content=dict(message.content),
        pending_input_id=message.pending_input_id,
        created_at=message.created_at,
    )


__all__ = [
    "AgentStreamMessage",
    "AgentStreamRun",
    "AgentWorkspaceEvent",
    "AgentWorkspaceEventPage",
    "AgentWorkspaceEventQueryService",
    "AgentWorkspaceEventReader",
    "cursor_requires_resync",
]
