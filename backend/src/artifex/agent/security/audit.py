"""Redacted, structured security decisions suitable for an audit sink."""

from __future__ import annotations

from datetime import datetime, timezone
from collections.abc import Callable
from typing import Protocol
from pydantic import Field
from artifex.agent.contracts import RiskLevel, StrictContract
from artifex.storage.postgres.workspace_scope import set_workspace_scope


class AuditEvent(StrictContract):
    action_id: str
    run_id: str
    workspace_id: str
    session_id: str | None = None
    tool_name: str
    action_fingerprint: str
    risk_level: RiskLevel
    capability_check: str
    resource_scope_check: str
    network_check: str
    data_egress_check: str
    repeat_check: str
    budget_check: str
    policy_decision: str
    approval_required: bool
    approval_id: str | None = None
    target_resource: str | None = None
    operation_type: str
    result: str | None = None
    idempotency_key: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AuditSink(Protocol):
    def record(self, event: AuditEvent) -> None: ...


class InMemoryAuditSink:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    def record(self, event: AuditEvent) -> None:
        self.events.append(event)


class SqlAlchemyAuditSink:
    """Add sanitized security decisions to the existing audit_logs table.

    Transaction ownership remains with the request/worker scope; this sink
    deliberately never commits.
    """

    def __init__(self, session: object) -> None:
        self._session = session

    def record(self, event: AuditEvent) -> None:
        from artifex.models.audit import AuditLog

        self._session.add(
            AuditLog(
                workspace_id=event.workspace_id,
                actor_type="agent",
                actor_id=event.run_id,
                action="agent.security.decision",
                resource_type="agent_action",
                resource_id=event.action_id,
                before_data=None,
                after_data={
                    "tool_name": event.tool_name,
                    "fingerprint": event.action_fingerprint,
                    "risk_level": int(event.risk_level),
                    "capability_check": event.capability_check,
                    "resource_scope_check": event.resource_scope_check,
                    "network_check": event.network_check,
                    "data_egress_check": event.data_egress_check,
                    "repeat_check": event.repeat_check,
                    "budget_check": event.budget_check,
                    "policy_decision": event.policy_decision,
                    "approval_required": event.approval_required,
                    "approval_id": event.approval_id,
                    "operation_type": event.operation_type,
                    "result": event.result,
                    "idempotency_key": event.idempotency_key,
                },
                request_id=event.action_id,
            )
        )


class AsyncSqlAlchemyAuditSink:
    """Persist queued security decisions through short async DB transactions."""

    def __init__(self, session_factory: Callable[[], object]) -> None:
        self._session_factory = session_factory
        self._pending: list[AuditEvent] = []

    def record(self, event: AuditEvent) -> None:
        self._pending.append(event)

    async def flush(self) -> None:
        if not self._pending:
            return
        from artifex.models.audit import AuditLog

        pending = list(self._pending)
        # The application-level factory has no tenant scope.  A flush can
        # contain decisions from more than one workspace, so persist each
        # workspace in its own explicitly scoped transaction.
        for workspace_id in dict.fromkeys(event.workspace_id for event in pending):
            workspace_events = [
                event for event in pending if event.workspace_id == workspace_id
            ]
            async with self._session_factory() as session:
                set_workspace_scope(session, workspace_id)
                for event in workspace_events:
                    session.add(
                        AuditLog(
                            workspace_id=event.workspace_id,
                            actor_type="agent",
                            actor_id=event.run_id,
                            action="agent.security.decision",
                            resource_type="agent_action",
                            resource_id=event.action_id,
                            before_data=None,
                            after_data={
                                "tool_name": event.tool_name,
                                "fingerprint": event.action_fingerprint,
                                "risk_level": int(event.risk_level),
                                "capability_check": event.capability_check,
                                "resource_scope_check": event.resource_scope_check,
                                "network_check": event.network_check,
                                "data_egress_check": event.data_egress_check,
                                "repeat_check": event.repeat_check,
                                "budget_check": event.budget_check,
                                "policy_decision": event.policy_decision,
                                "approval_required": event.approval_required,
                                "approval_id": event.approval_id,
                                "operation_type": event.operation_type,
                                "result": event.result,
                                "idempotency_key": event.idempotency_key,
                            },
                            request_id=event.action_id,
                        )
                    )
                await session.commit()
        del self._pending[: len(pending)]


__all__ = [
    "AsyncSqlAlchemyAuditSink",
    "AuditEvent",
    "AuditSink",
    "InMemoryAuditSink",
    "SqlAlchemyAuditSink",
]
