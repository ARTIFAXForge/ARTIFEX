"""Durable F1a Agent Session and Run control-plane service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from artifex.agent.contracts import (
    AGENT_CONTRACT_VERSION,
    AgentBudget,
    BudgetState,
    SupervisionMode,
)
from artifex.agent.digest import canonical_digest
from artifex.agent.events import (
    agent_message_content_hash,
    agent_run_event_hash,
    agent_run_request_digest,
)
from artifex.models.agent import (
    AgentMessage,
    AgentMessageRole,
    AgentMessageType,
    AgentRun,
    AgentRunEvent,
    AgentRunStatus,
    AgentSession,
    AgentSupervisionSession,
    AgentSupervisionStatus,
)
from artifex.storage.postgres.agent import AgentControlRepository
from artifex.storage.postgres.outbox import OutboxRepository


_MESSAGE_SCHEMA_VERSION = "artifex-agent-message/1.0"
_EVENT_SCHEMA_VERSION = "artifex-agent-event/1.0"
_BUDGET_SCHEMA_VERSION = "artifex-agent-budget/1.0"
_CONTROL_REASON_DOMAIN = "artifex.agent-control-reason.v1"


class AgentSessionNotFoundError(LookupError):
    pass


class AgentRunNotFoundError(LookupError):
    pass


class AgentRunConflictError(RuntimeError):
    pass


class AgentRunIdempotencyConflictError(AgentRunConflictError):
    pass


class AgentRunsUnavailableError(RuntimeError):
    pass


class AgentControlIntegrityError(RuntimeError):
    pass


class AgentControlCommand(StrEnum):
    PAUSE = "pause"
    RESUME = "resume"
    CANCEL = "cancel"


@dataclass(slots=True)
class AgentRuntimeReadiness:
    """Server-owned readiness proof for durable Run processing.

    This process-local source starts all-false. Only runtime lifecycle code may
    mark components ready after live probes; request data and environment flags
    are never accepted as proof of readiness.
    """

    worker_ready: bool = False
    checkpointer_ready: bool = False
    run_lease_ready: bool = False

    def mark_checkpointer_ready(self) -> None:
        self.checkpointer_ready = True

    def mark_run_lease_ready(self) -> None:
        self.run_lease_ready = True

    def mark_worker_ready(self) -> None:
        self.worker_ready = True

    def mark_runtime_ready(self) -> None:
        """Compatibility helper for tests after all live probes succeed."""

        self.mark_checkpointer_ready()
        self.mark_run_lease_ready()
        self.mark_worker_ready()

    def mark_not_ready(self) -> None:
        """Fail closed before shutdown or after a runtime component fails."""

        self.worker_ready = False
        self.checkpointer_ready = False
        self.run_lease_ready = False

    @property
    def accepts_runs(self) -> bool:
        return self.worker_ready and self.checkpointer_ready and self.run_lease_ready

    @property
    def missing_components(self) -> tuple[str, ...]:
        components = (
            ("agent_worker", self.worker_ready),
            ("postgres_checkpointer", self.checkpointer_ready),
            ("run_lease", self.run_lease_ready),
        )
        return tuple(name for name, ready in components if not ready)


# Kept for focused service tests and non-container callers. The application IoC
# owns a separate instance so one app lifecycle can never unlock another.
F1A_RUNTIME_NOT_READY = AgentRuntimeReadiness()


@dataclass(frozen=True, slots=True)
class CreateAgentSessionCommand:
    workspace_id: str
    actor_type: str
    actor_id: str
    title: str | None = None


@dataclass(frozen=True, slots=True)
class CreateAgentRunCommand:
    workspace_id: str
    actor_type: str
    actor_id: str
    session_id: str
    idempotency_key: str
    workflow_name: str
    workflow_version: str
    purpose: str
    mode: SupervisionMode
    user_message: str
    request_id: str | None = None
    budget: AgentBudget = AgentBudget()


@dataclass(frozen=True, slots=True)
class RunControlCommand:
    workspace_id: str
    actor_type: str
    actor_id: str
    run_id: str
    reason: str | None = None
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class AgentSessionResult:
    session_id: str
    workspace_id: str
    created_by_actor_id: str
    title: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class AgentRunSnapshot:
    run_id: str
    session_id: str
    supervision_session_id: str
    workspace_id: str
    created_by_actor_id: str
    workflow_name: str
    workflow_version: str
    purpose: str
    requested_mode: SupervisionMode
    effective_mode: SupervisionMode
    status: AgentRunStatus
    revision: int
    command_sequence: int
    last_event_sequence: int
    budget_limits: AgentBudget
    budget_usage: BudgetState
    terminal_reason: str | None
    error_code: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class AgentRunEventResult:
    event_id: str
    run_id: str
    sequence: int
    event_type: str
    payload: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class AgentRunEventPageResult:
    items: tuple[AgentRunEventResult, ...]
    next_after_sequence: int
    has_more: bool


class RunControlService:
    """Application service for the durable, non-executing F1a control plane.

    The request-scoped SQLAlchemy transaction owns atomicity. This service and
    ``OutboxRepository`` must therefore receive repositories backed by the same
    session; neither repository commits independently.
    """

    def __init__(
        self,
        repository: AgentControlRepository,
        outbox_repository: OutboxRepository,
        readiness: AgentRuntimeReadiness,
    ) -> None:
        self._repository = repository
        self._outbox_repository = outbox_repository
        self._readiness = readiness

    async def create_session(
        self,
        command: CreateAgentSessionCommand,
    ) -> AgentSessionResult:
        now = datetime.now(UTC)
        session = AgentSession(
            session_id=_new_id("agsess"),
            workspace_id=command.workspace_id,
            owner_actor_type=command.actor_type,
            owner_actor_id=command.actor_id,
            title=command.title,
            message_sequence=0,
            created_at=now,
            updated_at=now,
        )
        self._repository.add_session(session)
        await self._repository.flush()
        return _session_result(session)

    async def create_run(
        self,
        command: CreateAgentRunCommand,
    ) -> AgentRunSnapshot:
        self._require_run_processing_available()
        if command.mode is not SupervisionMode.ASK_ME:
            raise AgentRunConflictError("F1a 只允许 ask_me 监督模式")

        agent_session = await self._repository.get_session_for_owner(
            workspace_id=command.workspace_id,
            session_id=command.session_id,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            for_update=True,
        )
        if agent_session is None:
            raise AgentSessionNotFoundError(command.session_id)

        request_digest = _create_run_request_digest(command)
        existing = await self._repository.get_idempotent_run(
            workspace_id=command.workspace_id,
            session_id=command.session_id,
            idempotency_key=command.idempotency_key,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
        )
        if existing is not None:
            if existing.request_digest != request_digest:
                raise AgentRunIdempotencyConflictError(command.idempotency_key)
            return await self._run_result(existing)

        now = datetime.now(UTC)
        run_id = _new_id("agrun")
        supervision_id = _new_id("agsup")
        message_id = _new_id("agmsg")
        event_id = _new_id("agevt")
        agent_session.message_sequence += 1

        budget_limits = command.budget.model_dump(mode="json")
        budget_state = BudgetState().model_dump(mode="json")
        run = AgentRun(
            run_id=run_id,
            workspace_id=command.workspace_id,
            session_id=command.session_id,
            created_by_actor_type=command.actor_type,
            created_by_actor_id=command.actor_id,
            contract_version=AGENT_CONTRACT_VERSION,
            workflow_name=command.workflow_name,
            workflow_version=command.workflow_version,
            purpose=command.purpose,
            requested_mode=SupervisionMode.ASK_ME.value,
            effective_mode=SupervisionMode.ASK_ME.value,
            status=AgentRunStatus.QUEUED.value,
            state_version=1,
            request_idempotency_key=command.idempotency_key,
            request_digest=request_digest,
            budget_schema_version=_BUDGET_SCHEMA_VERSION,
            budget_limits=budget_limits,
            budget_state=budget_state,
            event_sequence=1,
            next_attempt_at=now,
            recovery_count=0,
            created_at=now,
            updated_at=now,
        )
        supervision = AgentSupervisionSession(
            supervision_session_id=supervision_id,
            workspace_id=command.workspace_id,
            run_id=run_id,
            requested_mode=SupervisionMode.ASK_ME.value,
            effective_mode=SupervisionMode.ASK_ME.value,
            status=AgentSupervisionStatus.ACTIVE.value,
            command_sequence=0,
            created_at=now,
            updated_at=now,
        )
        message_content = {"text": command.user_message}
        message = AgentMessage(
            message_id=message_id,
            workspace_id=command.workspace_id,
            session_id=command.session_id,
            run_id=run_id,
            sequence=agent_session.message_sequence,
            role=AgentMessageRole.USER.value,
            message_type=AgentMessageType.USER_MESSAGE.value,
            content_schema_version=_MESSAGE_SCHEMA_VERSION,
            content=message_content,
            content_hash=agent_message_content_hash(
                schema_version=_MESSAGE_SCHEMA_VERSION,
                content=message_content,
            ),
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            idempotency_key=f"run:{run_id}:initial",
            request_id=command.request_id,
            created_at=now,
        )
        event_payload: dict[str, Any] = {
            "workflow_name": command.workflow_name,
            "workflow_version": command.workflow_version,
            "requested_mode": SupervisionMode.ASK_ME.value,
            "effective_mode": SupervisionMode.ASK_ME.value,
            "status": AgentRunStatus.QUEUED.value,
        }
        event_hash = agent_run_event_hash(
            event_id=event_id,
            workspace_id=command.workspace_id,
            run_id=run_id,
            session_id=command.session_id,
            supervision_session_id=supervision_id,
            sequence=1,
            schema_version=_EVENT_SCHEMA_VERSION,
            event_type="run.created",
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            node=None,
            request_id=command.request_id,
            payload=event_payload,
            previous_event_hash=None,
            occurred_at=now,
        )
        first_event = AgentRunEvent(
            event_id=event_id,
            workspace_id=command.workspace_id,
            run_id=run_id,
            session_id=command.session_id,
            supervision_session_id=supervision_id,
            sequence=1,
            schema_version=_EVENT_SCHEMA_VERSION,
            event_type="run.created",
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            request_id=command.request_id,
            payload=event_payload,
            previous_event_hash=None,
            event_hash=event_hash,
            occurred_at=now,
        )
        run.last_event_hash = event_hash

        await self._repository.add_run_bundle(
            run=run,
            supervision=supervision,
            message=message,
            first_event=first_event,
        )
        self._outbox_repository.enqueue_agent_run_wakeup(run_id)
        await self._repository.flush()
        return _build_run_result(run, supervision)

    async def get_run(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        run_id: str,
    ) -> AgentRunSnapshot:
        run = await self._repository.get_run_for_owner(
            workspace_id=workspace_id,
            run_id=run_id,
            actor_type=actor_type,
            actor_id=actor_id,
        )
        if run is None:
            raise AgentRunNotFoundError(run_id)
        return await self._run_result(run)

    async def list_events(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        run_id: str,
        after_sequence: int,
        limit: int,
    ) -> AgentRunEventPageResult:
        run = await self._repository.get_run_for_owner(
            workspace_id=workspace_id,
            run_id=run_id,
            actor_type=actor_type,
            actor_id=actor_id,
        )
        if run is None:
            raise AgentRunNotFoundError(run_id)
        records = await self._repository.list_events(
            workspace_id=workspace_id,
            run_id=run_id,
            after_sequence=after_sequence,
            limit=limit + 1,
        )
        has_more = len(records) > limit
        selected = records[:limit]
        items = tuple(
            AgentRunEventResult(
                event_id=event.event_id,
                run_id=event.run_id,
                sequence=event.sequence,
                event_type=event.event_type,
                payload=dict(event.payload),
                created_at=event.occurred_at,
            )
            for event in selected
        )
        next_after_sequence = items[-1].sequence if items else after_sequence
        return AgentRunEventPageResult(
            items=items,
            next_after_sequence=next_after_sequence,
            has_more=has_more,
        )

    async def pause(self, command: RunControlCommand) -> AgentRunSnapshot:
        run, supervision = await self._lock_owned_run(command)
        status = AgentRunStatus(run.status)
        if status is AgentRunStatus.PAUSED or (
            status is AgentRunStatus.RUNNING
            and supervision.status == AgentSupervisionStatus.PAUSE_REQUESTED.value
        ):
            return _build_run_result(run, supervision)
        if status in _TERMINAL_RUN_STATUSES or status is AgentRunStatus.CANCELLING:
            raise AgentRunConflictError(f"不能暂停 {status.value} Run")
        if status in {
            AgentRunStatus.WAITING_INPUT,
            AgentRunStatus.WAITING_DECISION,
        }:
            raise AgentRunConflictError(
                f"F1a 不会改写 {status.value} 的挂起上下文"
            )

        if status is AgentRunStatus.RUNNING:
            supervision.status = AgentSupervisionStatus.PAUSE_REQUESTED.value
            event_type = "run.pause_requested"
        else:
            run.status = AgentRunStatus.PAUSED.value
            run.next_attempt_at = None
            supervision.status = AgentSupervisionStatus.PAUSED.value
            event_type = "run.paused"
        return await self._record_control_event(
            run=run,
            supervision=supervision,
            command=command,
            event_type=event_type,
        )

    async def resume(self, command: RunControlCommand) -> AgentRunSnapshot:
        self._require_run_processing_available()
        run, supervision = await self._lock_owned_run(command)
        status = AgentRunStatus(run.status)
        if status in {AgentRunStatus.QUEUED, AgentRunStatus.RUNNING} and (
            supervision.status != AgentSupervisionStatus.PAUSE_REQUESTED.value
        ):
            return _build_run_result(run, supervision)
        if status in _TERMINAL_RUN_STATUSES or status is AgentRunStatus.CANCELLING:
            raise AgentRunConflictError(f"不能恢复 {status.value} Run")

        if (
            status is AgentRunStatus.RUNNING
            and supervision.status == AgentSupervisionStatus.PAUSE_REQUESTED.value
        ):
            supervision.status = AgentSupervisionStatus.ACTIVE.value
            return await self._record_control_event(
                run=run,
                supervision=supervision,
                command=command,
                event_type="run.pause_cancelled",
            )
        if status is not AgentRunStatus.PAUSED:
            raise AgentRunConflictError(f"只有 paused Run 可以恢复，当前为 {status.value}")

        run.status = AgentRunStatus.QUEUED.value
        run.next_attempt_at = datetime.now(UTC)
        supervision.status = AgentSupervisionStatus.ACTIVE.value
        result = await self._record_control_event(
            run=run,
            supervision=supervision,
            command=command,
            event_type="run.resumed",
        )
        self._outbox_repository.enqueue_agent_run_wakeup(run.run_id)
        await self._repository.flush()
        return result

    async def cancel(self, command: RunControlCommand) -> AgentRunSnapshot:
        run, supervision = await self._lock_owned_run(command)
        status = AgentRunStatus(run.status)
        if status in {AgentRunStatus.CANCELLING, AgentRunStatus.CANCELLED}:
            return _build_run_result(run, supervision)
        if status in {
            AgentRunStatus.COMPLETED,
            AgentRunStatus.FAILED,
            AgentRunStatus.MANUAL_REPAIR,
        }:
            raise AgentRunConflictError(f"不能取消 {status.value} Run")

        if status is AgentRunStatus.RUNNING:
            run.status = AgentRunStatus.CANCELLING.value
            run.next_attempt_at = datetime.now(UTC)
            result = await self._record_control_event(
                run=run,
                supervision=supervision,
                command=command,
                event_type="run.cancel_requested",
            )
            self._outbox_repository.enqueue_agent_run_wakeup(run.run_id)
            await self._repository.flush()
            return result

        now = datetime.now(UTC)
        run.status = AgentRunStatus.CANCELLED.value
        run.next_attempt_at = None
        run.terminal_reason = AgentRunStatus.CANCELLED.value
        run.finished_at = now
        supervision.status = AgentSupervisionStatus.CANCELLED.value
        supervision.pending_input_id = None
        supervision.pending_input_version = None
        supervision.closed_at = now
        return await self._record_control_event(
            run=run,
            supervision=supervision,
            command=command,
            event_type="run.cancelled",
            now=now,
        )

    async def _lock_owned_run(
        self,
        command: RunControlCommand,
    ) -> tuple[AgentRun, AgentSupervisionSession]:
        run = await self._repository.get_run_for_owner(
            workspace_id=command.workspace_id,
            run_id=command.run_id,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            for_update=True,
        )
        if run is None:
            raise AgentRunNotFoundError(command.run_id)
        supervision = await self._repository.get_supervision_for_run(
            workspace_id=command.workspace_id,
            run_id=run.run_id,
            for_update=True,
        )
        if supervision is None:
            raise AgentControlIntegrityError(
                f"Run {run.run_id} 缺少唯一监督会话"
            )
        return run, supervision

    async def _record_control_event(
        self,
        *,
        run: AgentRun,
        supervision: AgentSupervisionSession,
        command: RunControlCommand,
        event_type: str,
        now: datetime | None = None,
    ) -> AgentRunSnapshot:
        occurred_at = now or datetime.now(UTC)
        run.state_version += 1
        run.event_sequence += 1
        run.updated_at = occurred_at
        supervision.command_sequence += 1
        supervision.updated_at = occurred_at
        payload = _control_event_payload(run, command.reason)
        event_id = _new_id("agevt")
        event_hash = agent_run_event_hash(
            event_id=event_id,
            workspace_id=run.workspace_id,
            run_id=run.run_id,
            session_id=run.session_id,
            supervision_session_id=supervision.supervision_session_id,
            sequence=run.event_sequence,
            schema_version=_EVENT_SCHEMA_VERSION,
            event_type=event_type,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            node=None,
            request_id=command.request_id,
            payload=payload,
            previous_event_hash=run.last_event_hash,
            occurred_at=occurred_at,
        )
        event = AgentRunEvent(
            event_id=event_id,
            workspace_id=run.workspace_id,
            run_id=run.run_id,
            session_id=run.session_id,
            supervision_session_id=supervision.supervision_session_id,
            sequence=run.event_sequence,
            schema_version=_EVENT_SCHEMA_VERSION,
            event_type=event_type,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            request_id=command.request_id,
            payload=payload,
            previous_event_hash=run.last_event_hash,
            event_hash=event_hash,
            occurred_at=occurred_at,
        )
        run.last_event_hash = event_hash
        self._repository.add_event(event)
        await self._repository.flush()
        return _build_run_result(run, supervision)

    async def _run_result(self, run: AgentRun) -> AgentRunSnapshot:
        supervision = await self._repository.get_supervision_for_run(
            workspace_id=run.workspace_id,
            run_id=run.run_id,
        )
        if supervision is None:
            raise AgentControlIntegrityError(
                f"Run {run.run_id} 缺少唯一监督会话"
            )
        return _build_run_result(run, supervision)

    def _require_run_processing_available(self) -> None:
        if not self._readiness.accepts_runs:
            missing = ",".join(self._readiness.missing_components)
            raise AgentRunsUnavailableError(
                "Agent 运行时尚未就绪，拒绝创建或恢复 Run: " + missing
            )


_TERMINAL_RUN_STATUSES = frozenset(
    {
        AgentRunStatus.COMPLETED,
        AgentRunStatus.FAILED,
        AgentRunStatus.MANUAL_REPAIR,
        AgentRunStatus.CANCELLED,
    }
)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


def _session_result(session: AgentSession) -> AgentSessionResult:
    return AgentSessionResult(
        session_id=session.session_id,
        workspace_id=session.workspace_id,
        created_by_actor_id=session.owner_actor_id,
        title=session.title,
        created_at=session.created_at,
        updated_at=session.updated_at,
    )


def _build_run_result(
    run: AgentRun,
    supervision: AgentSupervisionSession,
) -> AgentRunSnapshot:
    return AgentRunSnapshot(
        run_id=run.run_id,
        session_id=run.session_id,
        supervision_session_id=supervision.supervision_session_id,
        workspace_id=run.workspace_id,
        created_by_actor_id=run.created_by_actor_id,
        workflow_name=run.workflow_name,
        workflow_version=run.workflow_version,
        purpose=run.purpose,
        requested_mode=SupervisionMode(run.requested_mode),
        effective_mode=SupervisionMode(run.effective_mode),
        status=AgentRunStatus(run.status),
        revision=run.state_version,
        command_sequence=supervision.command_sequence,
        last_event_sequence=run.event_sequence,
        budget_limits=AgentBudget.model_validate(run.budget_limits),
        budget_usage=BudgetState.model_validate(run.budget_state),
        terminal_reason=run.terminal_reason,
        error_code=run.error_code,
        created_at=run.created_at,
        updated_at=run.updated_at,
    )


def _create_run_request_digest(command: CreateAgentRunCommand) -> str:
    return agent_run_request_digest(
        {
            "workspace_id": command.workspace_id,
            "actor_type": command.actor_type,
            "actor_id": command.actor_id,
            "session_id": command.session_id,
            "workflow_name": command.workflow_name,
            "workflow_version": command.workflow_version,
            "purpose": command.purpose,
            "mode": command.mode,
            "user_message": command.user_message,
            "budget": command.budget,
        }
    )


def _control_event_payload(
    run: AgentRun,
    reason: str | None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "status": run.status,
        "revision": run.state_version,
    }
    if reason is not None:
        payload["reason_digest"] = canonical_digest(_CONTROL_REASON_DOMAIN, reason)
    return payload


__all__ = [
    "AgentControlCommand",
    "AgentControlIntegrityError",
    "AgentRunConflictError",
    "AgentRunEventPageResult",
    "AgentRunEventResult",
    "AgentRunIdempotencyConflictError",
    "AgentRunNotFoundError",
    "AgentRunSnapshot",
    "AgentRuntimeReadiness",
    "AgentRunsUnavailableError",
    "AgentSessionNotFoundError",
    "AgentSessionResult",
    "CreateAgentRunCommand",
    "CreateAgentSessionCommand",
    "F1A_RUNTIME_NOT_READY",
    "RunControlCommand",
    "RunControlService",
]
