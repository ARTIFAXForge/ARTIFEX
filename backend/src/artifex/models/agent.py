from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    FetchedValue,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from artifex.core.reasoning import ReasoningEffort
from artifex.models.base import Base, WorkspaceScoped


class AgentRunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_INPUT = "waiting_input"
    WAITING_DECISION = "waiting_decision"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    MANUAL_REPAIR = "manual_repair"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"


class AgentSupervisionStatus(StrEnum):
    ACTIVE = "active"
    PAUSE_REQUESTED = "pause_requested"
    WAITING_INPUT = "waiting_input"
    WAITING_DECISION = "waiting_decision"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    MANUAL_REPAIR = "manual_repair"
    CANCELLED = "cancelled"


class AgentMessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class AgentMessageType(StrEnum):
    USER_MESSAGE = "user_message"
    ASSISTANT_MESSAGE = "assistant_message"
    SYSTEM_MESSAGE = "system_message"
    INPUT_REQUEST = "input_request"
    INPUT_RESPONSE = "input_response"


class AgentRunEventType(StrEnum):
    RUN_CREATED = "run.created"
    RUN_STARTED = "run.started"
    RUN_PROGRESS = "run.progress"
    RUN_MESSAGE_DELTA = "run.message_delta"
    RUN_TOOL_CALLED = "run.tool_called"
    RUN_TOOL_RESULT = "run.tool_result"
    RUN_RETRY_SCHEDULED = "run.retry_scheduled"
    RUN_INPUT_REQUESTED = "run.input_requested"
    RUN_INPUT_RECEIVED = "run.input_received"
    RUN_ACTION_REQUESTED = "run.action_requested"
    RUN_ACTION_DECIDED = "run.action_decided"
    RUN_TOOL_SUCCEEDED = "run.tool_succeeded"
    RUN_TOOL_FAILED = "run.tool_failed"
    RUN_PAUSE_REQUESTED = "run.pause_requested"
    RUN_PAUSE_CANCELLED = "run.pause_cancelled"
    RUN_PAUSED = "run.paused"
    RUN_RESUMED = "run.resumed"
    RUN_CANCEL_REQUESTED = "run.cancel_requested"
    RUN_CANCELLED = "run.cancelled"
    RUN_COMPLETED = "run.completed"
    RUN_FAILED = "run.failed"
    RUN_MANUAL_REPAIR = "run.manual_repair"
    RUN_MANUAL_REPAIR_SUMMARY = "run.manual_repair_summary"


class AgentNotificationKind(StrEnum):
    WAITING_INPUT = "waiting_input"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"


_RUN_STATUS_VALUES = ", ".join(repr(value.value) for value in AgentRunStatus)
_REASONING_EFFORT_VALUES = ", ".join(
    repr(value.value) for value in ReasoningEffort
)
_SUPERVISION_STATUS_VALUES = ", ".join(
    repr(value.value) for value in AgentSupervisionStatus
)
_MESSAGE_ROLE_VALUES = ", ".join(repr(value.value) for value in AgentMessageRole)
_MESSAGE_TYPE_VALUES = ", ".join(repr(value.value) for value in AgentMessageType)
_RUN_EVENT_TYPE_VALUES = ", ".join(repr(value.value) for value in AgentRunEventType)
_NOTIFICATION_KIND_VALUES = ", ".join(
    repr(value.value) for value in AgentNotificationKind
)
_TERMINAL_RUN_STATUS_VALUES = "'completed', 'failed', 'manual_repair', 'cancelled'"
_TERMINAL_SUPERVISION_STATUS_VALUES = (
    "'completed', 'failed', 'manual_repair', 'cancelled'"
)


class AgentWorkspaceEventStream(WorkspaceScoped, Base):
    __tablename__ = "agent_workspace_event_streams"
    __table_args__ = (
        CheckConstraint(
            "head_sequence >= 0",
            name="ck_agent_workspace_event_streams_head_sequence",
        ),
    )

    workspace_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("workspaces.workspace_id", ondelete="CASCADE"),
        primary_key=True,
    )
    head_sequence: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class AgentSession(WorkspaceScoped, Base):
    __tablename__ = "agent_sessions"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "session_id",
            name="uq_agent_sessions_workspace_session",
        ),
        CheckConstraint(
            "message_sequence >= 0",
            name="ck_agent_sessions_message_sequence",
        ),
        Index(
            "ix_agent_sessions_owner_updated",
            "workspace_id",
            "owner_actor_id",
            "updated_at",
            "session_id",
        ),
        Index(
            "ix_agent_sessions_owner_archive_pin_updated",
            "workspace_id",
            "owner_actor_id",
            "archived_at",
            "pinned_at",
            "updated_at",
            "session_id",
        ),
    )

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_actor_type: Mapped[str] = mapped_column(String(30), nullable=False)
    owner_actor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    title: Mapped[str | None] = mapped_column(String(300))
    pinned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    message_sequence: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class AgentWorkbenchPreference(WorkspaceScoped, Base):
    """Server-owned Agent defaults for one actor inside one Workspace."""

    __tablename__ = "agent_workbench_preferences"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "actor_type",
            "actor_id",
            name="uq_agent_workbench_preferences_actor",
        ),
        CheckConstraint("revision >= 1", name="ck_agent_workbench_preferences_revision"),
        CheckConstraint(
            "history_retention_days >= 1 AND history_retention_days <= 365",
            name="ck_agent_workbench_preferences_history_retention",
        ),
    )

    preference_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor_type: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    revision: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )
    notifications: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    history_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    history_retention_days: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=90,
        server_default=text("90"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class AgentRun(WorkspaceScoped, Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "run_id",
            name="uq_agent_runs_workspace_run",
        ),
        UniqueConstraint(
            "workspace_id",
            "run_id",
            "session_id",
            name="uq_agent_runs_workspace_run_session",
        ),
        UniqueConstraint(
            "workspace_id",
            "session_id",
            "request_idempotency_key",
            name="uq_agent_runs_session_idempotency",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["agent_sessions.workspace_id", "agent_sessions.session_id"],
            name="fk_agent_runs_workspace_session",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "requested_mode = 'ask_me' AND effective_mode = 'ask_me'",
            name="ck_agent_runs_ask_me_mode",
        ),
        CheckConstraint(
            "(requested_reasoning_effort IS NULL OR "
            f"requested_reasoning_effort IN ({_REASONING_EFFORT_VALUES})) AND "
            "(effective_reasoning_effort IS NULL OR "
            f"effective_reasoning_effort IN ({_REASONING_EFFORT_VALUES})) AND "
            "(requested_reasoning_effort IS NULL OR "
            "requested_reasoning_effort = effective_reasoning_effort)",
            name="ck_agent_runs_reasoning_effort",
        ),
        CheckConstraint(
            f"status IN ({_RUN_STATUS_VALUES})",
            name="ck_agent_runs_status",
        ),
        CheckConstraint(
            "state_version >= 0",
            name="ck_agent_runs_state_version",
        ),
        CheckConstraint(
            "event_sequence >= 0",
            name="ck_agent_runs_event_sequence",
        ),
        CheckConstraint(
            "request_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_runs_request_digest",
        ),
        CheckConstraint(
            "last_event_hash IS NULL OR last_event_hash ~ '^[0-9a-f]{64}$'",
            name="ck_agent_runs_last_event_hash",
        ),
        CheckConstraint(
            "(event_sequence = 0 AND last_event_hash IS NULL) OR "
            "(event_sequence > 0 AND last_event_hash IS NOT NULL)",
            name="ck_agent_runs_event_head",
        ),
        CheckConstraint(
            "(checkpoint_head_namespace IS NULL AND checkpoint_head_id IS NULL "
            "AND checkpoint_head_attempt IS NULL AND "
            "checkpoint_head_version IS NULL) OR "
            "(checkpoint_head_namespace IS NOT NULL AND "
            "checkpoint_head_id IS NOT NULL AND "
            "checkpoint_head_attempt IS NOT NULL AND "
            "checkpoint_head_version IS NOT NULL)",
            name="ck_agent_runs_checkpoint_head_tuple",
        ),
        CheckConstraint(
            "checkpoint_head_attempt IS NULL OR checkpoint_head_attempt >= 0",
            name="ck_agent_runs_checkpoint_attempt",
        ),
        CheckConstraint(
            "checkpoint_head_version IS NULL OR checkpoint_head_version >= 0",
            name="ck_agent_runs_checkpoint_version",
        ),
        CheckConstraint(
            "recovery_count >= 0",
            name="ck_agent_runs_recovery_count",
        ),
        CheckConstraint(
            f"(status IN ({_TERMINAL_RUN_STATUS_VALUES}) "
            "AND finished_at IS NOT NULL AND terminal_reason IS NOT NULL) OR "
            f"(status NOT IN ({_TERMINAL_RUN_STATUS_VALUES}) "
            "AND finished_at IS NULL AND terminal_reason IS NULL)",
            name="ck_agent_runs_terminal_state",
        ),
        Index(
            "ix_agent_runs_session_created",
            "workspace_id",
            "session_id",
            "created_at",
            "run_id",
        ),
        Index(
            "ix_agent_runs_status_updated",
            "workspace_id",
            "status",
            "updated_at",
            "run_id",
        ),
        Index(
            "ix_agent_runs_recovery_due",
            "status",
            "next_attempt_at",
            "run_id",
            postgresql_where=text("status IN ('queued', 'running', 'cancelling')"),
        ),
    )

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by_actor_type: Mapped[str] = mapped_column(String(30), nullable=False)
    created_by_actor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    contract_version: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="artifex-agent/1.0",
        server_default=text("'artifex-agent/1.0'"),
    )
    workflow_name: Mapped[str] = mapped_column(String(100), nullable=False)
    workflow_version: Mapped[str] = mapped_column(String(50), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    requested_mode: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="ask_me",
        server_default=text("'ask_me'"),
    )
    effective_mode: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="ask_me",
        server_default=text("'ask_me'"),
    )
    requested_reasoning_effort: Mapped[str | None] = mapped_column(String(20))
    effective_reasoning_effort: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default=AgentRunStatus.QUEUED.value,
        server_default=text("'queued'"),
    )
    state_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    request_idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    budget_schema_version: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="artifex-agent-budget/1.0",
        server_default=text("'artifex-agent-budget/1.0'"),
    )
    budget_limits: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    budget_state: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    event_sequence: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    last_event_hash: Mapped[str | None] = mapped_column(String(64))
    terminal_reason: Mapped[str | None] = mapped_column(String(100))
    error_code: Mapped[str | None] = mapped_column(String(100))
    checkpoint_head_namespace: Mapped[str | None] = mapped_column(String(500))
    checkpoint_head_id: Mapped[str | None] = mapped_column(String(200))
    checkpoint_head_attempt: Mapped[int | None] = mapped_column(Integer)
    checkpoint_head_version: Mapped[int | None] = mapped_column(Integer)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recovery_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class AgentRunLease(WorkspaceScoped, Base):
    __tablename__ = "agent_run_leases"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "run_id",
            name="uq_agent_run_leases_workspace_run",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["agent_runs.workspace_id", "agent_runs.run_id"],
            name="fk_agent_run_leases_workspace_run",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "attempt_count >= 0",
            name="ck_agent_run_leases_attempt_count",
        ),
        CheckConstraint(
            "(locked_by IS NULL AND locked_until IS NULL "
            "AND claimed_at IS NULL AND heartbeat_at IS NULL) OR "
            "(locked_by IS NOT NULL AND locked_until IS NOT NULL "
            "AND claimed_at IS NOT NULL AND heartbeat_at IS NOT NULL)",
            name="ck_agent_run_leases_active_shape",
        ),
        CheckConstraint(
            "locked_by IS NULL OR attempt_count > 0",
            name="ck_agent_run_leases_active_attempt",
        ),
        CheckConstraint(
            "heartbeat_at IS NULL OR heartbeat_at >= claimed_at",
            name="ck_agent_run_leases_heartbeat_order",
        ),
        CheckConstraint(
            "locked_until IS NULL OR locked_until > heartbeat_at",
            name="ck_agent_run_leases_expiry_order",
        ),
        Index(
            "ix_agent_run_leases_expiry",
            "locked_until",
            "run_id",
            postgresql_where=text("locked_by IS NOT NULL"),
        ),
    )

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    locked_by: Mapped[str | None] = mapped_column(String(200))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentNotification(WorkspaceScoped, Base):
    """Durable cross-device inbox entry for a Run attention boundary."""

    __tablename__ = "agent_notifications"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "run_id",
            "source_event_sequence",
            "kind",
            name="uq_agent_notifications_run_event_kind",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id", "session_id"],
            [
                "agent_runs.workspace_id",
                "agent_runs.run_id",
                "agent_runs.session_id",
            ],
            name="fk_agent_notifications_workspace_run_session",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            f"kind IN ({_NOTIFICATION_KIND_VALUES})",
            name="ck_agent_notifications_kind",
        ),
        CheckConstraint(
            "source_event_sequence > 0",
            name="ck_agent_notifications_source_event_sequence",
        ),
        Index(
            "ix_agent_notifications_actor_created",
            "workspace_id",
            "actor_type",
            "actor_id",
            "created_at",
            "notification_id",
        ),
        Index(
            "ix_agent_notifications_actor_unread",
            "workspace_id",
            "actor_type",
            "actor_id",
            "read_at",
            postgresql_where=text("read_at IS NULL"),
        ),
    )

    notification_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    source_event_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivery_attempt_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    delivery_locked_by: Mapped[str | None] = mapped_column(String(200))
    delivery_locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    delivery_next_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    web_push_delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    email_delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    delivery_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    delivery_last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class AgentPushSubscription(WorkspaceScoped, Base):
    """One browser Web Push subscription owned by an Agent user."""

    __tablename__ = "agent_push_subscriptions"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "actor_type",
            "actor_id",
            "endpoint_hash",
            name="uq_agent_push_subscriptions_actor_endpoint",
        ),
        Index(
            "ix_agent_push_subscriptions_actor_active",
            "workspace_id",
            "actor_type",
            "actor_id",
            "disabled_at",
        ),
    )

    subscription_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor_type: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    endpoint_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    p256dh: Mapped[str] = mapped_column(Text, nullable=False)
    auth: Mapped[str] = mapped_column(Text, nullable=False)
    user_agent: Mapped[str | None] = mapped_column(String(500))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class AgentSupervisionSession(WorkspaceScoped, Base):
    __tablename__ = "agent_supervision_sessions"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            name="uq_agent_supervision_sessions_run",
        ),
        UniqueConstraint(
            "workspace_id",
            "supervision_session_id",
            "run_id",
            name="uq_agent_supervision_workspace_session_run",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["agent_runs.workspace_id", "agent_runs.run_id"],
            name="fk_agent_supervision_workspace_run",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id", "pending_action_id"],
            [
                "agent_action_requests.workspace_id",
                "agent_action_requests.run_id",
                "agent_action_requests.action_id",
            ],
            name="fk_agent_supervision_pending_action",
            deferrable=True,
            initially="DEFERRED",
            use_alter=True,
        ),
        CheckConstraint(
            "requested_mode = 'ask_me' AND effective_mode = 'ask_me'",
            name="ck_agent_supervision_ask_me_mode",
        ),
        CheckConstraint(
            f"status IN ({_SUPERVISION_STATUS_VALUES})",
            name="ck_agent_supervision_status",
        ),
        CheckConstraint(
            "command_sequence >= 0",
            name="ck_agent_supervision_command_sequence",
        ),
        CheckConstraint(
            "decision_sequence >= 0",
            name="ck_agent_supervision_decision_sequence",
        ),
        CheckConstraint(
            "(pending_input_id IS NULL AND pending_input_version IS NULL) OR "
            "(pending_input_id IS NOT NULL AND pending_input_version IS NOT NULL)",
            name="ck_agent_supervision_pending_input_pair",
        ),
        CheckConstraint(
            "(pending_action_id IS NULL AND pending_action_version IS NULL) OR "
            "(pending_action_id IS NOT NULL AND pending_action_version IS NOT NULL)",
            name="ck_agent_supervision_pending_action_pair",
        ),
        CheckConstraint(
            "pending_input_version IS NULL OR pending_input_version >= 0",
            name="ck_agent_supervision_pending_input_version",
        ),
        CheckConstraint(
            "pending_action_version IS NULL OR pending_action_version > 0",
            name="ck_agent_supervision_pending_action_version",
        ),
        CheckConstraint(
            "(status = 'waiting_input' AND pending_input_id IS NOT NULL) OR "
            "(status <> 'waiting_input' AND pending_input_id IS NULL)",
            name="ck_agent_supervision_pending_input_state",
        ),
        CheckConstraint(
            "(status = 'waiting_decision' AND pending_action_id IS NOT NULL) OR "
            "(status <> 'waiting_decision' AND pending_action_id IS NULL)",
            name="ck_agent_supervision_pending_action_state",
        ),
        CheckConstraint(
            "pending_input_id IS NULL OR pending_action_id IS NULL",
            name="ck_agent_supervision_single_pending_boundary",
        ),
        CheckConstraint(
            f"(status IN ({_TERMINAL_SUPERVISION_STATUS_VALUES}) "
            "AND closed_at IS NOT NULL) OR "
            f"(status NOT IN ({_TERMINAL_SUPERVISION_STATUS_VALUES}) "
            "AND closed_at IS NULL)",
            name="ck_agent_supervision_closed_state",
        ),
        Index(
            "ix_agent_supervision_status_updated",
            "workspace_id",
            "status",
            "updated_at",
            "supervision_session_id",
        ),
    )

    supervision_session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_mode: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="ask_me",
        server_default=text("'ask_me'"),
    )
    effective_mode: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="ask_me",
        server_default=text("'ask_me'"),
    )
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default=AgentSupervisionStatus.ACTIVE.value,
        server_default=text("'active'"),
    )
    command_sequence: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    # 决策边界修订号：只在人工决策落库、或取消运行关闭挂起边界时前移。R2 Action 的
    # 决策契约把 supervision_ref.revision 绑在它上面，而不是绑在每条运行控制命令
    # （pause / resume / 回答提问）都会前移的 command_sequence 上——否则
    # approve → pause → resume 就会让已批准但尚未执行的 Action 被判为过期而永久失效。
    decision_sequence: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    pending_input_id: Mapped[str | None] = mapped_column(String(64))
    pending_input_version: Mapped[int | None] = mapped_column(Integer)
    pending_action_id: Mapped[str | None] = mapped_column(String(64))
    pending_action_version: Mapped[int | None] = mapped_column(Integer)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class AgentRunControlReceipt(WorkspaceScoped, Base):
    __tablename__ = "agent_run_control_receipts"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "run_id",
            "idempotency_key",
            name="uq_agent_run_control_receipts_idempotency",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["agent_runs.workspace_id", "agent_runs.run_id"],
            name="fk_agent_run_control_receipts_workspace_run",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "command_type IN ('pause', 'resume', 'cancel')",
            name="ck_agent_run_control_receipts_command_type",
        ),
        CheckConstraint(
            "request_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_run_control_receipts_request_digest",
        ),
        CheckConstraint(
            "result_event_sequence > 0",
            name="ck_agent_run_control_receipts_event_sequence",
        ),
        Index(
            "ix_agent_run_control_receipts_run_created",
            "workspace_id",
            "run_id",
            "created_at",
            "command_id",
        ),
    )

    command_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    command_type: Mapped[str] = mapped_column(String(20), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    result_event_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_type: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    request_id: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class AgentMessage(WorkspaceScoped, Base):
    __tablename__ = "agent_messages"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "session_id",
            "sequence",
            name="uq_agent_messages_session_sequence",
        ),
        UniqueConstraint(
            "workspace_id",
            "session_id",
            "idempotency_key",
            name="uq_agent_messages_session_idempotency",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "session_id"],
            ["agent_sessions.workspace_id", "agent_sessions.session_id"],
            name="fk_agent_messages_workspace_session",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id", "session_id"],
            [
                "agent_runs.workspace_id",
                "agent_runs.run_id",
                "agent_runs.session_id",
            ],
            name="fk_agent_messages_workspace_run_session",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "sequence > 0",
            name="ck_agent_messages_sequence",
        ),
        CheckConstraint(
            f"role IN ({_MESSAGE_ROLE_VALUES})",
            name="ck_agent_messages_role",
        ),
        CheckConstraint(
            f"message_type IN ({_MESSAGE_TYPE_VALUES})",
            name="ck_agent_messages_type",
        ),
        CheckConstraint(
            "content_hash ~ '^[0-9a-f]{64}$'",
            name="ck_agent_messages_content_hash",
        ),
        CheckConstraint(
            "(actor_type IS NULL) = (actor_id IS NULL)",
            name="ck_agent_messages_actor_pair",
        ),
        CheckConstraint(
            "role <> 'user' OR actor_id IS NOT NULL",
            name="ck_agent_messages_user_actor",
        ),
        CheckConstraint(
            "(message_type IN ('input_request', 'input_response') "
            "AND run_id IS NOT NULL AND pending_input_id IS NOT NULL) OR "
            "(message_type NOT IN ('input_request', 'input_response') "
            "AND pending_input_id IS NULL)",
            name="ck_agent_messages_pending_input_shape",
        ),
        CheckConstraint(
            "message_type <> 'input_response' OR role = 'user'",
            name="ck_agent_messages_input_response_role",
        ),
        CheckConstraint(
            "message_type <> 'input_request' OR role IN ('assistant', 'system')",
            name="ck_agent_messages_input_request_role",
        ),
        Index(
            "ix_agent_messages_session_replay",
            "workspace_id",
            "session_id",
            "sequence",
        ),
        Index(
            "ix_agent_messages_run_replay",
            "workspace_id",
            "run_id",
            "sequence",
            postgresql_where=text("run_id IS NOT NULL"),
        ),
        Index(
            "uq_agent_messages_pending_input_response",
            "workspace_id",
            "run_id",
            "pending_input_id",
            unique=True,
            postgresql_where=text(
                "message_type = 'input_response' AND run_id IS NOT NULL "
                "AND pending_input_id IS NOT NULL"
            ),
        ),
    )

    message_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    run_id: Mapped[str | None] = mapped_column(String(64))
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    message_type: Mapped[str] = mapped_column(String(30), nullable=False)
    content_schema_version: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="artifex-agent-message/1.0",
        server_default=text("'artifex-agent-message/1.0'"),
    )
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_type: Mapped[str | None] = mapped_column(String(30))
    actor_id: Mapped[str | None] = mapped_column(String(200))
    pending_input_id: Mapped[str | None] = mapped_column(String(64))
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    request_id: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class AgentRunEvent(WorkspaceScoped, Base):
    __tablename__ = "agent_run_events"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "sequence",
            name="uq_agent_run_events_run_sequence",
        ),
        UniqueConstraint(
            "run_id",
            "event_hash",
            name="uq_agent_run_events_run_hash",
        ),
        UniqueConstraint(
            "workspace_id",
            "stream_sequence",
            name="uq_agent_run_events_workspace_stream_sequence",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id", "session_id"],
            [
                "agent_runs.workspace_id",
                "agent_runs.run_id",
                "agent_runs.session_id",
            ],
            name="fk_agent_run_events_workspace_run_session",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "supervision_session_id", "run_id"],
            [
                "agent_supervision_sessions.workspace_id",
                "agent_supervision_sessions.supervision_session_id",
                "agent_supervision_sessions.run_id",
            ],
            name="fk_agent_run_events_workspace_supervision_run",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "sequence > 0",
            name="ck_agent_run_events_sequence",
        ),
        CheckConstraint(
            "stream_sequence > 0",
            name="ck_agent_run_events_stream_sequence",
        ),
        CheckConstraint(
            f"event_type IN ({_RUN_EVENT_TYPE_VALUES})",
            name="ck_agent_run_events_type",
        ),
        CheckConstraint(
            "event_hash ~ '^[0-9a-f]{64}$'",
            name="ck_agent_run_events_event_hash",
        ),
        CheckConstraint(
            "previous_event_hash IS NULL OR "
            "previous_event_hash ~ '^[0-9a-f]{64}$'",
            name="ck_agent_run_events_previous_hash",
        ),
        CheckConstraint(
            "(sequence = 1 AND previous_event_hash IS NULL) OR "
            "(sequence > 1 AND previous_event_hash IS NOT NULL)",
            name="ck_agent_run_events_hash_chain",
        ),
        CheckConstraint(
            "(actor_type IS NULL) = (actor_id IS NULL)",
            name="ck_agent_run_events_actor_pair",
        ),
        Index(
            "ix_agent_run_events_replay",
            "workspace_id",
            "run_id",
            "sequence",
        ),
        Index(
            "ix_agent_run_events_occurred",
            "workspace_id",
            "occurred_at",
            "event_id",
        ),
    )

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    supervision_session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    stream_sequence: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        server_default=FetchedValue(),
    )
    schema_version: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="artifex-agent-event/1.0",
        server_default=text("'artifex-agent-event/1.0'"),
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    actor_type: Mapped[str | None] = mapped_column(String(30))
    actor_id: Mapped[str | None] = mapped_column(String(200))
    node: Mapped[str | None] = mapped_column(String(100))
    request_id: Mapped[str | None] = mapped_column(String(100))
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    previous_event_hash: Mapped[str | None] = mapped_column(String(64))
    event_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


__all__ = [
    "AgentMessage",
    "AgentMessageRole",
    "AgentMessageType",
    "AgentNotification",
    "AgentNotificationKind",
    "AgentPushSubscription",
    "AgentRun",
    "AgentRunControlReceipt",
    "AgentRunEvent",
    "AgentRunEventType",
    "AgentRunLease",
    "AgentRunStatus",
    "AgentSession",
    "AgentSupervisionSession",
    "AgentSupervisionStatus",
    "AgentWorkspaceEventStream",
    "AgentWorkbenchPreference",
]
