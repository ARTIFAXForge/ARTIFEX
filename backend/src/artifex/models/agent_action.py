"""Persistent Agent Tool invocation, Action, Decision, and Receipt records."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    BigInteger,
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

from artifex.models.base import Base, WorkspaceScoped


class AgentActionStatus(StrEnum):
    WAITING_DECISION = "waiting_decision"
    APPROVED = "approved"
    DENIED = "denied"
    EXECUTING = "executing"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    INVALIDATED = "invalidated"
    MANUAL_REPAIR = "manual_repair"


class AgentDecisionStatus(StrEnum):
    CURRENT = "current"
    SUPERSEDED = "superseded"
    INVALIDATED = "invalidated"
    EXPIRED = "expired"


class AgentToolReceiptStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"


_ACTION_STATUS_VALUES = ", ".join(repr(item.value) for item in AgentActionStatus)
_DECISION_STATUS_VALUES = ", ".join(
    repr(item.value) for item in AgentDecisionStatus
)
_RECEIPT_STATUS_VALUES = ", ".join(
    repr(item.value) for item in AgentToolReceiptStatus
)


class AgentToolInvocation(WorkspaceScoped, Base):
    __tablename__ = "agent_tool_invocations"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "invocation_id",
            name="uq_agent_tool_invocations_workspace_invocation",
        ),
        UniqueConstraint(
            "workspace_id",
            "run_id",
            "invocation_id",
            name="uq_agent_tool_invocations_workspace_run_invocation",
        ),
        UniqueConstraint(
            "workspace_id",
            "run_id",
            "call_id",
            name="uq_agent_tool_invocations_run_call",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["agent_runs.workspace_id", "agent_runs.run_id"],
            name="fk_agent_tool_invocations_workspace_run",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "tool_spec_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_tool_invocations_spec_digest",
        ),
        CheckConstraint(
            "input_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_tool_invocations_input_digest",
        ),
        CheckConstraint(
            "authorization_snapshot_revision > 0",
            name="ck_agent_tool_invocations_authz_revision",
        ),
        Index(
            "ix_agent_tool_invocations_run_created",
            "workspace_id",
            "run_id",
            "created_at",
            "invocation_id",
        ),
    )

    invocation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    call_id: Mapped[str] = mapped_column(String(200), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(200), nullable=False)
    tool_version: Mapped[str] = mapped_column(String(32), nullable=False)
    tool_spec_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical_input: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    input_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    actor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    authorization_snapshot_id: Mapped[str] = mapped_column(String(200), nullable=False)
    authorization_snapshot_revision: Mapped[int] = mapped_column(
        BigInteger, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AgentActionRequest(WorkspaceScoped, Base):
    __tablename__ = "agent_action_requests"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "action_id",
            name="uq_agent_action_requests_workspace_action",
        ),
        UniqueConstraint(
            "workspace_id",
            "run_id",
            "action_id",
            name="uq_agent_action_requests_workspace_run_action",
        ),
        UniqueConstraint(
            "workspace_id",
            "invocation_id",
            name="uq_agent_action_requests_invocation",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["agent_runs.workspace_id", "agent_runs.run_id"],
            name="fk_agent_action_requests_workspace_run",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id", "invocation_id"],
            [
                "agent_tool_invocations.workspace_id",
                "agent_tool_invocations.run_id",
                "agent_tool_invocations.invocation_id",
            ],
            name="fk_agent_action_requests_workspace_run_invocation",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id", "action_id", "current_decision_id"],
            [
                "agent_action_decisions.workspace_id",
                "agent_action_decisions.run_id",
                "agent_action_decisions.action_id",
                "agent_action_decisions.decision_id",
            ],
            name="fk_agent_action_requests_current_decision",
            deferrable=True,
            initially="DEFERRED",
            use_alter=True,
        ),
        CheckConstraint(
            "action_version > 0",
            name="ck_agent_action_requests_version",
        ),
        CheckConstraint(
            "action_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_action_requests_digest",
        ),
        CheckConstraint(
            "input_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_action_requests_input_digest",
        ),
        CheckConstraint(
            f"status IN ({_ACTION_STATUS_VALUES})",
            name="ck_agent_action_requests_status",
        ),
        CheckConstraint(
            "row_version > 0",
            name="ck_agent_action_requests_row_version",
        ),
        Index(
            "ix_agent_action_requests_run_status",
            "workspace_id",
            "run_id",
            "status",
            "created_at",
            "action_id",
        ),
    )

    action_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    invocation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    action_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    action_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    action_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    input_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    safe_summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default=AgentActionStatus.WAITING_DECISION.value,
        server_default=text("'waiting_decision'"),
    )
    current_decision_id: Mapped[str | None] = mapped_column(String(64))
    row_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class AgentActionDecision(WorkspaceScoped, Base):
    __tablename__ = "agent_action_decisions"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "decision_id",
            name="uq_agent_action_decisions_workspace_decision",
        ),
        UniqueConstraint(
            "workspace_id",
            "run_id",
            "action_id",
            "decision_id",
            name="uq_agent_action_decisions_workspace_run_action_decision",
        ),
        UniqueConstraint(
            "workspace_id",
            "action_id",
            "idempotency_key",
            name="uq_agent_action_decisions_idempotency",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["agent_runs.workspace_id", "agent_runs.run_id"],
            name="fk_agent_action_decisions_workspace_run",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id", "action_id"],
            [
                "agent_action_requests.workspace_id",
                "agent_action_requests.run_id",
                "agent_action_requests.action_id",
            ],
            name="fk_agent_action_decisions_workspace_run_action",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "source IN ('human', 'ai', 'policy')",
            name="ck_agent_action_decisions_source",
        ),
        CheckConstraint(
            "outcome IN ('approve', 'deny', 'escalate', 'abstain')",
            name="ck_agent_action_decisions_outcome",
        ),
        CheckConstraint(
            f"status IN ({_DECISION_STATUS_VALUES})",
            name="ck_agent_action_decisions_status",
        ),
        CheckConstraint(
            "decision_binding_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_action_decisions_binding_digest",
        ),
        CheckConstraint(
            "decision_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_action_decisions_digest",
        ),
        CheckConstraint(
            "request_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_action_decisions_request_digest",
        ),
        Index(
            "uq_agent_action_decisions_current",
            "workspace_id",
            "action_id",
            unique=True,
            postgresql_where=text("status = 'current'"),
        ),
        Index(
            "ix_agent_action_decisions_action_created",
            "workspace_id",
            "action_id",
            "created_at",
            "decision_id",
        ),
    )

    decision_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    action_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    decision_path: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    reason_text: Mapped[str | None] = mapped_column(Text)
    decision_contract: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    permission_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    decision_binding_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    decision_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=AgentDecisionStatus.CURRENT.value,
        server_default=text("'current'"),
    )
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AgentToolReceipt(WorkspaceScoped, Base):
    __tablename__ = "agent_tool_receipts"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "receipt_id",
            name="uq_agent_tool_receipts_workspace_receipt",
        ),
        UniqueConstraint(
            "workspace_id",
            "action_id",
            "idempotency_key",
            name="uq_agent_tool_receipts_idempotency",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["agent_runs.workspace_id", "agent_runs.run_id"],
            name="fk_agent_tool_receipts_workspace_run",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id", "invocation_id"],
            [
                "agent_tool_invocations.workspace_id",
                "agent_tool_invocations.run_id",
                "agent_tool_invocations.invocation_id",
            ],
            name="fk_agent_tool_receipts_workspace_run_invocation",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id", "action_id"],
            [
                "agent_action_requests.workspace_id",
                "agent_action_requests.run_id",
                "agent_action_requests.action_id",
            ],
            name="fk_agent_tool_receipts_workspace_run_action",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "run_id", "action_id", "decision_id"],
            [
                "agent_action_decisions.workspace_id",
                "agent_action_decisions.run_id",
                "agent_action_decisions.action_id",
                "agent_action_decisions.decision_id",
            ],
            name="fk_agent_tool_receipts_workspace_run_action_decision",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            f"status IN ({_RECEIPT_STATUS_VALUES})",
            name="ck_agent_tool_receipts_status",
        ),
        CheckConstraint(
            "attempt_count > 0",
            name="ck_agent_tool_receipts_attempt_count",
        ),
        CheckConstraint(
            "(status = 'succeeded' AND output IS NOT NULL AND "
            "output_digest IS NOT NULL AND error_code IS NULL) OR "
            "(status = 'failed' AND output IS NULL AND "
            "output_digest IS NULL AND error_code IS NOT NULL)",
            name="ck_agent_tool_receipts_result_shape",
        ),
        CheckConstraint(
            "output_digest IS NULL OR output_digest ~ '^[0-9a-f]{64}$'",
            name="ck_agent_tool_receipts_output_digest",
        ),
        Index(
            "uq_agent_tool_receipts_success",
            "workspace_id",
            "action_id",
            unique=True,
            postgresql_where=text("status = 'succeeded'"),
        ),
        Index(
            "ix_agent_tool_receipts_action_created",
            "workspace_id",
            "action_id",
            "created_at",
            "receipt_id",
        ),
        # The artifact projection reads one Run's succeeded receipts in
        # completion order. Without this the query degrades into a scan of a
        # table that grows with every approved Tool call in the Workspace.
        Index(
            "ix_agent_tool_receipts_run_status",
            "workspace_id",
            "run_id",
            "status",
            "completed_at",
            "receipt_id",
        ),
    )

    receipt_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    invocation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    action_id: Mapped[str] = mapped_column(String(64), nullable=False)
    decision_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    output_digest: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(100))
    authorization_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False)
    worker_id: Mapped[str] = mapped_column(String(200), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = [
    "AgentActionDecision",
    "AgentActionRequest",
    "AgentActionStatus",
    "AgentDecisionStatus",
    "AgentToolInvocation",
    "AgentToolReceipt",
    "AgentToolReceiptStatus",
]
