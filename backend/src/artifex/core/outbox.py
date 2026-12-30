"""Transactional Outbox emitter for Python services writing to MySQL 8.4.

Rows inserted into ``outbox_events`` inside the caller's active MySQL transaction
are picked up from MySQL binlog by Canal Outbox Event Router and published
synchronously to the row's target Kafka topic (e.g. ``artifex.events.catalog``).
"""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def emit_outbox_event(
    session: AsyncSession,
    *,
    workspace_id: str,
    topic: str,
    event_type: str,
    aggregate_type: str,
    aggregate_id: str,
    payload: dict[str, Any] | None = None,
) -> str:
    """Insert a transactional outbox event inside the active SQLAlchemy session."""
    event_id = f"evt_{uuid4().hex}"
    await session.execute(
        text(
            """
            INSERT INTO outbox_events (
                event_id, workspace_id, topic, event_type, aggregate_type, aggregate_id,
                payload, status, retry_count, created_at
            ) VALUES (
                :event_id, :workspace_id, :topic, :event_type, :aggregate_type, :aggregate_id,
                CAST(:payload AS JSON), 'pending', 0, NOW(6)
            )
            """
        ),
        {
            "event_id": event_id,
            "workspace_id": workspace_id or "ws_default",
            "topic": topic,
            "event_type": event_type,
            "aggregate_type": aggregate_type,
            "aggregate_id": aggregate_id,
            "payload": json.dumps(payload or {}, ensure_ascii=False, default=str),
        },
    )
    return event_id


__all__ = ["emit_outbox_event"]
