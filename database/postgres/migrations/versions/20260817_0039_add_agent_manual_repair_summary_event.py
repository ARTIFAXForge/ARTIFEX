"""add the replayable Agent manual-repair summary event

Revision ID: 20260817_0039
Revises: 20260816_0038
Create Date: 2026-08-17
"""

from collections.abc import Sequence

from alembic import op


revision: str = "20260817_0039"
down_revision: str | Sequence[str] | None = "20260816_0038"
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
    "run.manual_repair_summary",
)
_PREVIOUS_EVENT_TYPES = tuple(
    value for value in _EVENT_TYPES if value != "run.manual_repair_summary"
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
