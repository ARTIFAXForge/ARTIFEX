"""Derive observability input from the durable Agent run-event stream.

The Agent runtime persists run events as ``agent_run_events`` rows carrying an
immutable hash-chained envelope (``events.agent_run_event_hash``).  This module
reads that *event-plane* and rewrites it into ``UsageRecord`` rows so the
offline aggregator can answer the business口径 of the Agent 实施方案:

- 人工介入率（expert intervention）from ``run.action_requested`` / whether a
  human approved/denied an Action;
- ``accepted`` from the supervision decision outcome on
  ``run.action_decided``, which feeds ``cost per accepted outcome``;
- empty-result / failure bookkeeping from terminal events.

It intentionally does not require the recorder write path — it consumes the
event log left by the production runtime, so dashboards can be rebuilt from
already-published events.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Iterator

from artifex.agent.observability.records import UsageRecord
from artifex.models.agent import AgentRunEventType


ACCEPTED_ACTION_OUTCOMES: frozenset[str] = frozenset({"approve", "approved"})
DENIED_ACTION_OUTCOMES: frozenset[str] = frozenset({"deny", "denied", "blocked"})


@dataclass(frozen=True, slots=True)
class RunEventSource:
    """Minimal durable event envelope consumed by the adapter.

    This mirrors the projector fields used by ``stream.AgentWorkspaceEvent`` so
    a live or historical event can be normalised identically whether it came
    from SQLAlchemy (``AgentRunEvent``) or a replay file.
    """

    event_type: str
    run_id: str | None = None
    session_id: str | None = None
    workspace_id: str | None = None
    actor_type: str | None = None
    actor_id: str | None = None
    node: str | None = None
    payload: dict[str, Any] | None = None
    occurred_at: datetime | None = None
    event_id: str | None = None


def from_run_event(event: RunEventSource) -> UsageRecord | None:
    """Build one indexed usage record from a run event, or ``None`` to skip.

    Only events that carry observable signal are emitted:
    - ``tool_called``/``tool_succeeded`` record a tool invocation (accepted,
      no tokens);
    - ``action_requested`` marks a supervision (HITL) decision was needed;
    - ``action_decided`` records whether the human/accepted outcome counts as
      an accepted result (drives ``cost per accepted``);
    - terminal events provide success/failure and empty-result bookkeeping.
    """
    event_type = AgentRunEventType(event.event_type)
    payload = dict(event.payload or {})

    if event_type is AgentRunEventType.RUN_TOOL_CALLED:
        return _record(
            event,
            node="tool_call",
            outcome="succeeded",
            metadata={"tool": payload.get("tool_name") or payload.get("tool")},
        )
    if event_type is AgentRunEventType.RUN_TOOL_FAILED:
        return _record(
            event,
            node="tool_call",
            outcome="failed",
            metadata={"tool": payload.get("tool_name") or payload.get("tool")},
        )
    if event_type is AgentRunEventType.RUN_ACTION_REQUESTED:
        return _record(
            event,
            node=event.node or "action",
            outcome="waiting_human",
            expert_reviewed=True,
            metadata={"action": payload.get("action_id") or payload.get("summary")},
        )
    if event_type is AgentRunEventType.RUN_ACTION_DECIDED:
        outcome = str(payload.get("outcome") or "")
        accepted = outcome in ACCEPTED_ACTION_OUTCOMES
        expert_reviewed = bool(
            payload.get("source") in {"human", "HUMAN"}
            or payload.get("decision_source") in {"human", "HUMAN"}
            or payload.get("actor_type") == "human"
        )
        return _record(
            event,
            node=event.node or "action",
            outcome="accepted" if accepted else "denied",
            accepted=accepted,
            expert_reviewed=expert_reviewed,
            metadata={"action": payload.get("action_id"), "decision": outcome},
        )
    if event_type in {
        AgentRunEventType.RUN_FAILED,
        AgentRunEventType.RUN_MANUAL_REPAIR,
    }:
        return _record(event, node=event.node or "run", outcome="failed")
    if event_type is AgentRunEventType.RUN_COMPLETED:
        return _record(event, node=event.node or "run", outcome="completed")
    return None


def _record(
    event: RunEventSource,
    *,
    node: str,
    outcome: str,
    accepted: bool = False,
    expert_reviewed: bool = False,
    metadata: dict[str, Any] | None = None,
) -> UsageRecord:
    return UsageRecord(
        record_id=event.event_id or f"ev_{id(event)}",
        occurred_at=event.occurred_at or datetime.now(UTC),
        run_id=event.run_id,
        session_id=event.session_id,
        workspace_id=event.workspace_id,
        actor_id=event.actor_id,
        node=node,
        model="agent-run-event",
        provider="agent",
        requests=0,
        input_tokens=0,
        output_tokens=0,
        latency_ms=None,
        outcome=outcome,
        accepted=accepted,
        expert_reviewed=expert_reviewed,
        metadata=dict(metadata or {}),
    )


def records_from_event_file(path: Path) -> Iterator[UsageRecord]:
    """Parse NDJSON of event envelopes (one ``RunEventSource`` per line)."""

    import json

    with path.open("r", encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except ValueError:
                continue
            if isinstance(payload, dict):
                try:
                    record = from_run_event(_coerce(payload))
                except ValueError:
                    # Unknown event_type or malformed envelope: skip the line
                    # instead of aborting the whole event file aggregation.
                    continue
                if record is not None:
                    yield record


def _coerce(data: dict[str, Any]) -> RunEventSource:
    return RunEventSource(
        event_type=data["event_type"],
        run_id=data.get("run_id"),
        session_id=data.get("session_id"),
        workspace_id=data.get("workspace_id"),
        actor_type=data.get("actor_type"),
        actor_id=data.get("actor_id"),
        node=data.get("node"),
        payload=data.get("payload") or {},
        occurred_at=_parse_datetime(data.get("occurred_at")),
        event_id=data.get("event_id"),
    )


def _parse_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=UTC)
            return parsed.astimezone(UTC)
        except ValueError:
            return None
    return None


FromRunEvent = Callable[[RunEventSource], UsageRecord | None]


__all__ = [
    "ACCEPTED_ACTION_OUTCOMES",
    "DENIED_ACTION_OUTCOMES",
    "RunEventSource",
    "from_run_event",
    "records_from_event_file",
]