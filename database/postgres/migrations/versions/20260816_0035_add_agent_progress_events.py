"""add safe Agent progress and Tool timeline event types

Revision ID: 20260816_0035
Revises: 20260816_0034
Create Date: 2026-08-16
"""

from collections.abc import Sequence

from alembic import op


revision: str = "20260816_0035"
down_revision: str | Sequence[str] | None = "20260816_0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_EVENT_TYPES = (
    "run.created",
    "run.started",
    "run.progress",
    "run.tool_called",
    "run.tool_result",
    "run.retry_scheduled",
    "run.input_requested",
    "run.input_received",
    "run.action_requested",
    "run.action_decided",
    "run.tool_succeeded",
    "run.tool_failed",
    "run.pause_requested",
    "run.pause_cancelled",
    "run.paused",
    "run.resumed",
    "run.cancel_requested",
    "run.cancelled",
    "run.completed",
    "run.failed",
    "run.manual_repair",
)
_PREVIOUS_EVENT_TYPES = tuple(
    value
    for value in _EVENT_TYPES
    if value not in {"run.progress", "run.tool_called", "run.tool_result"}
)


def _event_check(values: tuple[str, ...]) -> str:
    return ", ".join(repr(value) for value in values)


def upgrade() -> None:
    op.drop_constraint("ck_agent_run_events_type", "agent_run_events", type_="check")
    op.create_check_constraint(
        "ck_agent_run_events_type",
        "agent_run_events",
        f"event_type IN ({_event_check(_EVENT_TYPES)})",
    )


def downgrade() -> None:
    op.drop_constraint("ck_agent_run_events_type", "agent_run_events", type_="check")
    op.create_check_constraint(
        "ck_agent_run_events_type",
        "agent_run_events",
        f"event_type IN ({_event_check(_PREVIOUS_EVENT_TYPES)})",
    )
