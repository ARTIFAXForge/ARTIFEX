"""Canonical hashes for append-only Agent messages and run events."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from artifex.agent.digest import canonical_digest


AGENT_MESSAGE_CONTENT_DOMAIN = "artifex.agent-message-content.v1"
AGENT_RUN_EVENT_DOMAIN = "artifex.agent-run-event.v1"
AGENT_RUN_REQUEST_DOMAIN = "artifex.agent-run-request.v1"


def agent_message_content_hash(
    *,
    schema_version: str,
    content: dict[str, Any],
) -> str:
    return canonical_digest(
        AGENT_MESSAGE_CONTENT_DOMAIN,
        {
            "schema_version": schema_version,
            "content": content,
        },
    )


def agent_run_request_digest(payload: object) -> str:
    """Bind an idempotency key to one exact, canonical create-Run command."""

    return canonical_digest(AGENT_RUN_REQUEST_DOMAIN, payload)


def agent_run_event_hash(
    *,
    event_id: str,
    workspace_id: str,
    run_id: str,
    session_id: str,
    supervision_session_id: str,
    sequence: int,
    schema_version: str,
    event_type: str,
    actor_type: str,
    actor_id: str,
    node: str | None,
    request_id: str | None,
    payload: dict[str, Any],
    previous_event_hash: str | None,
    occurred_at: datetime,
) -> str:
    """Hash the immutable, redacted event envelope and its predecessor."""

    return canonical_digest(
        AGENT_RUN_EVENT_DOMAIN,
        {
            "event_id": event_id,
            "workspace_id": workspace_id,
            "run_id": run_id,
            "session_id": session_id,
            "supervision_session_id": supervision_session_id,
            "sequence": sequence,
            "schema_version": schema_version,
            "event_type": event_type,
            "actor_type": actor_type,
            "actor_id": actor_id,
            "node": node,
            "request_id": request_id,
            "payload": payload,
            "previous_event_hash": previous_event_hash,
            "occurred_at": occurred_at,
        },
    )


__all__ = [
    "AGENT_MESSAGE_CONTENT_DOMAIN",
    "AGENT_RUN_EVENT_DOMAIN",
    "AGENT_RUN_REQUEST_DOMAIN",
    "agent_message_content_hash",
    "agent_run_event_hash",
    "agent_run_request_digest",
]
