"""Human supervision service for immutable Agent ActionRequests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.agent.action_integrity import (
    AgentActionIntegrityError,
    validate_persisted_action_decision,
    validate_persisted_tool_action,
)
from artifex.agent.authorization import (
    permissions_for_role,
    positive_timestamp_revision,
)
from artifex.agent.contracts import (
    ActionDigestPayload,
    DecisionOutcome,
    DecisionPath,
    DecisionSource,
    VersionedRef,
)
from artifex.agent.artifacts import AgentRunArtifact, project_receipt_artifact
from artifex.agent.control import (
    AgentRunNotFoundError,
    AgentRuntimeReadiness,
    AgentRunsUnavailableError,
)
from artifex.agent.decisions import HumanDecisionActor, create_action_decision
from artifex.agent.digest import canonical_digest
from artifex.agent.events import agent_run_event_hash
from artifex.identity.permissions import Permission, WorkspaceRole
from artifex.models.agent import (
    AgentRun,
    AgentRunEvent,
    AgentRunEventType,
    AgentRunStatus,
    AgentSupervisionSession,
    AgentSupervisionStatus,
)
from artifex.models.agent_action import (
    AgentActionDecision,
    AgentActionRequest,
    AgentActionStatus,
    AgentDecisionStatus,
    AgentToolInvocation,
)
from artifex.models.identity import User, Workspace, WorkspaceMembership
from artifex.storage.postgres.agent import AgentControlRepository
from artifex.storage.postgres.agent_actions import AgentActionRepository
from artifex.storage.postgres.outbox import OutboxRepository


_EVENT_SCHEMA_VERSION = "artifex-agent-event/1.0"
_DECISION_REQUEST_DOMAIN = "artifex.agent-human-decision-request.v1"
_ASK_ME_POLICY_REF = VersionedRef(id="agent_policy_ask_me", revision=1)


class AgentActionNotFoundError(LookupError):
    pass


class AgentActionConflictError(RuntimeError):
    pass


class AgentActionIdempotencyConflictError(AgentActionConflictError):
    pass


class AgentActionPermissionError(PermissionError):
    pass


@dataclass(frozen=True, slots=True)
class HumanActionDecisionCommand:
    workspace_id: str
    actor_type: str
    actor_id: str
    action_id: str
    outcome: DecisionOutcome
    expected_action_digest: str
    expected_action_version: int
    idempotency_key: str
    reason: str | None = None
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class AgentActionSnapshot:
    action_id: str
    run_id: str
    invocation_id: str
    tool_name: str
    tool_version: str
    action_version: int
    action_digest: str
    input_digest: str
    risk_level: int
    status: AgentActionStatus
    summary: dict[str, Any]
    current_decision_id: str | None
    current_decision_source: DecisionSource | None
    current_decision_outcome: DecisionOutcome | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class _PermissionSnapshot:
    ref: VersionedRef
    workspace_authz_epoch: int
    permissions: tuple[Permission, ...]

    def json(self, *, actor_type: str, actor_id: str) -> dict[str, Any]:
        return {
            "snapshot_ref": self.ref.model_dump(mode="json"),
            "workspace_authz_epoch": self.workspace_authz_epoch,
            "actor_type": actor_type,
            "actor_id": actor_id,
            "permissions": [item.value for item in self.permissions],
        }


class AgentActionService:
    """Read and decide Actions owned by the current interactive actor."""

    def __init__(
        self,
        repository: AgentActionRepository,
        control_repository: AgentControlRepository,
        outbox_repository: OutboxRepository,
        session: AsyncSession,
        readiness: AgentRuntimeReadiness,
        *,
        environment: str,
        auth_mode: str,
        dev_workspace_id: str,
    ) -> None:
        self._repository = repository
        self._control_repository = control_repository
        self._outbox_repository = outbox_repository
        self._session = session
        self._readiness = readiness
        self._environment = environment
        self._auth_mode = auth_mode
        self._dev_workspace_id = dev_workspace_id

    async def get_action(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        action_id: str,
    ) -> AgentActionSnapshot:
        bundle = await self._repository.get_owned_action_bundle(
            workspace_id=workspace_id,
            action_id=action_id,
            actor_type=actor_type,
            actor_id=actor_id,
        )
        if bundle is None:
            raise AgentActionNotFoundError(action_id)
        _, _, invocation, action = bundle
        _validate_action_integrity(invocation, action)
        decision = await self._repository.get_current_decision(
            workspace_id=workspace_id,
            action_id=action_id,
        )
        if decision is not None:
            _validate_decision_integrity(decision, action)
        return _action_snapshot(action, invocation, decision)

    async def list_run_artifacts(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        run_id: str,
        limit: int,
    ) -> tuple[AgentRunArtifact, ...]:
        """Project the artifacts one owner's Run produced, oldest-first.

        Raises :class:`AgentRunNotFoundError` when the Run is not the caller's,
        so a foreign Run is indistinguishable from a missing one. Read-only
        Runs return an empty tuple: R0/R1 Tools write no receipt.
        """

        rows = await self._repository.list_owned_run_receipts(
            workspace_id=workspace_id,
            run_id=run_id,
            actor_type=actor_type,
            actor_id=actor_id,
            limit=limit,
        )
        if rows is None:
            raise AgentRunNotFoundError(run_id)
        artifacts = []
        for invocation, receipt in rows:
            artifact = project_receipt_artifact(
                tool_name=invocation.tool_name,
                tool_version=invocation.tool_version,
                action_id=receipt.action_id,
                invocation_id=invocation.invocation_id,
                output=receipt.output,
                produced_at=receipt.completed_at,
            )
            if artifact is not None:
                artifacts.append(artifact)
        return tuple(artifacts)

    async def decide(
        self,
        command: HumanActionDecisionCommand,
    ) -> AgentActionSnapshot:
        if command.outcome not in {
            DecisionOutcome.APPROVE,
            DecisionOutcome.DENY,
        }:
            raise AgentActionConflictError("人工 Decision 只能 approve 或 deny")
        bundle = await self._repository.get_owned_action_bundle(
            workspace_id=command.workspace_id,
            action_id=command.action_id,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            for_update=True,
        )
        if bundle is None:
            raise AgentActionNotFoundError(command.action_id)
        run, supervision, invocation, action = bundle
        action_payload = _validate_action_integrity(invocation, action)
        request_digest = _decision_request_digest(command)
        replay = await self._repository.get_idempotent_decision(
            workspace_id=command.workspace_id,
            action_id=command.action_id,
            idempotency_key=command.idempotency_key,
        )
        if replay is not None:
            if replay.request_digest != request_digest:
                raise AgentActionIdempotencyConflictError(command.idempotency_key)
            _validate_decision_integrity(replay, action)
            return _action_snapshot(action, invocation, replay)

        if not self._readiness.accepts_runs:
            raise AgentRunsUnavailableError(
                "Agent 运行时未就绪，拒绝接受新的 Action Decision"
            )
        if (
            action.action_digest != command.expected_action_digest
            or action.action_version != command.expected_action_version
        ):
            raise AgentActionConflictError("Action 已变化，请刷新后重试")
        if (
            AgentRunStatus(run.status) is not AgentRunStatus.WAITING_DECISION
            or AgentSupervisionStatus(supervision.status)
            is not AgentSupervisionStatus.WAITING_DECISION
            or supervision.pending_action_id != action.action_id
            or supervision.pending_action_version != action.action_version
            or action.status != AgentActionStatus.WAITING_DECISION.value
        ):
            raise AgentActionConflictError("Action 当前不在 waiting_decision 状态")
        current = await self._repository.get_current_decision(
            workspace_id=command.workspace_id,
            action_id=command.action_id,
            for_update=True,
        )
        if current is not None:
            raise AgentActionConflictError("Action 已存在当前 Decision")

        permission_snapshot = await self._lock_permission_snapshot(
            workspace_id=command.workspace_id,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            required_permissions=(
                Permission.AGENT_RUN,
                *action_payload.required_permissions,
            ),
        )
        next_supervision_revision = supervision.command_sequence + 1
        # 决策契约绑定的是监督会话的决策序号，而不是 command_sequence：后者每条
        # 运行控制命令都会前移，approve → pause → resume 之后本次批准就会在执行前
        # 的活体校验里被判为过期；决策序号只在决策边界（决策落库、取消）前移。
        next_decision_revision = supervision.decision_sequence + 1
        decision_id = _new_id("agdec")
        contract = create_action_decision(
            decision_id=decision_id,
            action_id=action.action_id,
            action_digest_value=action.action_digest,
            decision_path=DecisionPath.HUMAN_REVIEW,
            supervision_ref=VersionedRef(
                id=supervision.supervision_session_id,
                revision=max(1, next_decision_revision),
            ),
            workspace_authz_epoch=permission_snapshot.workspace_authz_epoch,
            policy_ref=_ASK_ME_POLICY_REF,
            actor=HumanDecisionActor(
                actor_id=command.actor_id,
                permission_snapshot_ref=permission_snapshot.ref,
                decision_nonce=_new_id("decnonce"),
            ),
            outcome=command.outcome,
            reason_codes=(
                "human_approved"
                if command.outcome is DecisionOutcome.APPROVE
                else "human_denied",
            ),
        )
        now = datetime.now(UTC)
        decision = AgentActionDecision(
            decision_id=decision_id,
            workspace_id=run.workspace_id,
            run_id=run.run_id,
            action_id=action.action_id,
            source=DecisionSource.HUMAN.value,
            outcome=command.outcome.value,
            decision_path=DecisionPath.HUMAN_REVIEW.value,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            reason_text=command.reason,
            decision_contract=contract.model_dump(mode="json"),
            permission_snapshot=permission_snapshot.json(
                actor_type=command.actor_type,
                actor_id=command.actor_id,
            ),
            decision_binding_digest=contract.decision_binding_digest,
            decision_digest=contract.decision_digest,
            idempotency_key=command.idempotency_key,
            request_digest=request_digest,
            status=AgentDecisionStatus.CURRENT.value,
            valid_until=contract.valid_until,
            created_at=now,
        )
        self._repository.add_decision(decision)
        action.current_decision_id = decision_id
        action.status = (
            AgentActionStatus.APPROVED.value
            if command.outcome is DecisionOutcome.APPROVE
            else AgentActionStatus.DENIED.value
        )
        action.row_version += 1
        action.updated_at = now

        run.status = AgentRunStatus.QUEUED.value
        run.next_attempt_at = now
        run.state_version += 1
        run.updated_at = now
        supervision.status = AgentSupervisionStatus.ACTIVE.value
        supervision.command_sequence = next_supervision_revision
        supervision.decision_sequence = next_decision_revision
        supervision.pending_action_id = None
        supervision.pending_action_version = None
        supervision.updated_at = now

        await self._append_decision_event(
            run=run,
            supervision=supervision,
            decision=decision,
            action=action,
            request_id=command.request_id,
            now=now,
        )
        self._outbox_repository.enqueue_agent_run_wakeup(run.run_id)
        await self._repository.flush()
        return _action_snapshot(action, invocation, decision)

    async def _lock_permission_snapshot(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        required_permissions: tuple[Permission, ...],
    ) -> _PermissionSnapshot:
        workspace = await self._session.scalar(
            select(Workspace)
            .where(
                Workspace.workspace_id == workspace_id,
                Workspace.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if workspace is None:
            raise AgentActionPermissionError("Workspace 已失效")
        timestamps: list[datetime | None] = [workspace.updated_at]
        if actor_type == "development":
            if not (
                self._environment == "development"
                and self._auth_mode == "dev_auto_login"
                and actor_id == "dev:local"
                and workspace_id == self._dev_workspace_id
            ):
                raise AgentActionPermissionError("Development actor 不在本地边界内")
            role = WorkspaceRole.OWNER
        elif actor_type == "user":
            user = await self._session.scalar(
                select(User).where(User.user_id == actor_id).with_for_update()
            )
            membership = await self._session.scalar(
                select(WorkspaceMembership)
                .where(
                    WorkspaceMembership.workspace_id == workspace_id,
                    WorkspaceMembership.user_id == actor_id,
                )
                .with_for_update()
            )
            if user is None or user.status != "active" or membership is None:
                raise AgentActionPermissionError("当前主体已失去 Workspace 访问权")
            timestamps.extend((user.updated_at, membership.updated_at))
            try:
                role = WorkspaceRole(membership.role)
            except ValueError as error:
                raise AgentActionPermissionError("Workspace 角色无效") from error
        else:
            raise AgentActionPermissionError("Agent Action 不允许该主体类型审批")

        permissions = permissions_for_role(
            role,
            reviewer_can_run_agent=workspace.reviewer_can_run_agent,
        )
        missing = set(required_permissions).difference(permissions)
        if missing:
            raise AgentActionPermissionError(
                "当前主体缺少 Action 所需权限: "
                + ",".join(sorted(item.value for item in missing))
            )
        epoch = positive_timestamp_revision(*timestamps)
        return _PermissionSnapshot(
            ref=VersionedRef(
                id=f"authz:{workspace_id}:{actor_id}",
                revision=epoch,
            ),
            workspace_authz_epoch=epoch,
            permissions=permissions,
        )

    async def _append_decision_event(
        self,
        *,
        run: AgentRun,
        supervision: AgentSupervisionSession,
        decision: AgentActionDecision,
        action: AgentActionRequest,
        request_id: str | None,
        now: datetime,
    ) -> None:
        run.event_sequence += 1
        event_id = _new_id("agevt")
        payload: dict[str, Any] = {
            "status": run.status,
            "revision": run.state_version,
            "action_id": action.action_id,
            "action_version": action.action_version,
            "action_digest": action.action_digest,
            "decision_id": decision.decision_id,
            "decision_source": decision.source,
            "decision_outcome": decision.outcome,
        }
        event_hash = agent_run_event_hash(
            event_id=event_id,
            workspace_id=run.workspace_id,
            run_id=run.run_id,
            session_id=run.session_id,
            supervision_session_id=supervision.supervision_session_id,
            sequence=run.event_sequence,
            schema_version=_EVENT_SCHEMA_VERSION,
            event_type=AgentRunEventType.RUN_ACTION_DECIDED.value,
            actor_type=decision.actor_type,
            actor_id=decision.actor_id,
            node="wait_decision",
            request_id=request_id,
            payload=payload,
            previous_event_hash=run.last_event_hash,
            occurred_at=now,
        )
        self._control_repository.add_event(
            AgentRunEvent(
                event_id=event_id,
                workspace_id=run.workspace_id,
                run_id=run.run_id,
                session_id=run.session_id,
                supervision_session_id=supervision.supervision_session_id,
                sequence=run.event_sequence,
                schema_version=_EVENT_SCHEMA_VERSION,
                event_type=AgentRunEventType.RUN_ACTION_DECIDED.value,
                actor_type=decision.actor_type,
                actor_id=decision.actor_id,
                node="wait_decision",
                request_id=request_id,
                payload=payload,
                previous_event_hash=run.last_event_hash,
                event_hash=event_hash,
                occurred_at=now,
            )
        )
        run.last_event_hash = event_hash


def _decision_request_digest(command: HumanActionDecisionCommand) -> str:
    return canonical_digest(
        _DECISION_REQUEST_DOMAIN,
        {
            "workspace_id": command.workspace_id,
            "actor_type": command.actor_type,
            "actor_id": command.actor_id,
            "action_id": command.action_id,
            "outcome": command.outcome,
            "expected_action_digest": command.expected_action_digest,
            "expected_action_version": command.expected_action_version,
            "idempotency_key": command.idempotency_key,
            "reason": command.reason,
        },
    )


def _validate_action_integrity(
    invocation: AgentToolInvocation,
    action: AgentActionRequest,
) -> ActionDigestPayload:
    try:
        _, payload = validate_persisted_tool_action(invocation, action)
    except AgentActionIntegrityError as error:
        raise AgentActionConflictError("Action 完整性校验失败") from error
    return payload


def _validate_decision_integrity(
    decision: AgentActionDecision,
    action: AgentActionRequest,
) -> None:
    try:
        validate_persisted_action_decision(decision, action)
    except AgentActionIntegrityError as error:
        raise AgentActionConflictError("Decision 完整性校验失败") from error


def _action_snapshot(
    action: AgentActionRequest,
    invocation: AgentToolInvocation,
    decision: AgentActionDecision | None,
) -> AgentActionSnapshot:
    risk = action.action_payload.get("risk")
    risk_level = risk.get("effective_risk") if isinstance(risk, dict) else None
    if isinstance(risk_level, bool) or not isinstance(risk_level, int):
        raise AgentActionConflictError("Action 风险投影损坏")
    return AgentActionSnapshot(
        action_id=action.action_id,
        run_id=action.run_id,
        invocation_id=action.invocation_id,
        tool_name=invocation.tool_name,
        tool_version=invocation.tool_version,
        action_version=action.action_version,
        action_digest=action.action_digest,
        input_digest=action.input_digest,
        risk_level=risk_level,
        status=AgentActionStatus(action.status),
        summary=dict(action.safe_summary),
        current_decision_id=(decision.decision_id if decision is not None else None),
        current_decision_source=(
            DecisionSource(decision.source) if decision is not None else None
        ),
        current_decision_outcome=(
            DecisionOutcome(decision.outcome) if decision is not None else None
        ),
        created_at=action.created_at,
        updated_at=action.updated_at,
    )


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


__all__ = [
    "AgentActionConflictError",
    "AgentActionIdempotencyConflictError",
    "AgentActionNotFoundError",
    "AgentActionPermissionError",
    "AgentActionService",
    "AgentActionSnapshot",
    "HumanActionDecisionCommand",
]
