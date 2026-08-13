"""Durable Agent graph runner for one already-fenced Run attempt.

The runner deliberately owns no long-lived SQLAlchemy transaction.  It loads
the immutable Run command and a fresh, server-owned authorization snapshot in
one short transaction, then lets the fenced checkpoint adapter perform its own
small lease/head transactions while LangGraph is executing.
"""

from __future__ import annotations

from datetime import UTC, datetime
import re
from collections.abc import Callable
from typing import cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from sqlalchemy import and_, select

from artifex.agent.checkpoint import (
    AuthoritativeCheckpointHead,
    FencedCheckpointAdapter,
    PostgresRunLeaseCheckpointHeadPort,
    RunLeaseFence,
)
from artifex.agent.contracts import (
    AGENT_CONTRACT_VERSION,
    AgentAuthorizationSnapshot,
    AgentBudget,
    AgentRunRequest,
    AgentRuntimeCapabilities,
    BudgetState,
    RiskLevel,
    SupervisionMode,
    TerminalReason,
    VersionedRef,
)
from artifex.agent.permissions import ToolAdmissionService
from artifex.agent.planner import AgentTurnPlanner
from artifex.agent.query import (
    AgentGraphState,
    AgentQueryGraph,
    CurrentAgentAuthorizationPort,
)
from artifex.agent.tools import ToolCallPipeline, ToolRegistry
from artifex.agent.worker import (
    AttemptOutcome,
    AttemptOutcomeStatus,
    GraphAttemptRunner,
)
from artifex.core.settings import Settings
from artifex.identity.permissions import (
    Permission,
    WorkspaceRole,
    role_has_permission,
)
from artifex.models.agent import (
    AgentMessage,
    AgentMessageRole,
    AgentMessageType,
    AgentRun,
)
from artifex.models.identity import User, Workspace, WorkspaceMembership
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.agent import RunLeaseClaim
from artifex.storage.postgres.workspace_scope import set_workspace_scope


F1B_RUNTIME_CAPABILITIES = AgentRuntimeCapabilities(
    enabled_modes=(SupervisionMode.ASK_ME,),
    enabled_decision_sources=(),
    maximum_tool_risk=RiskLevel.R2,
)
"""The only runtime capability surface enabled in F1b."""

F1B_TOOL_REGISTRY = ToolRegistry(
    (),
    maximum_risk=F1B_RUNTIME_CAPABILITIES.maximum_tool_risk,
)
"""F1b has no executable business Tool; its visible catalog is always empty."""

_AGENT_BUDGET_SCHEMA_VERSION = "artifex-agent-budget/1.0"
_AGENT_MESSAGE_SCHEMA_VERSION = "artifex-agent-message/1.0"
_SAFE_ERROR_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,99}$")
_TERMINAL_ERROR_FALLBACKS = {
    TerminalReason.DENIED: "AGENT_RUN_DENIED",
    TerminalReason.BUDGET_EXHAUSTED: "AGENT_BUDGET_EXHAUSTED",
    TerminalReason.FAILED: "AGENT_RUN_FAILED",
}


class AgentRuntimeContextError(RuntimeError):
    """Persisted Run context cannot be executed without guessing."""


class AgentRuntimeActorRejectedError(AgentRuntimeContextError):
    """The persisted actor type is outside the F1b execution boundary."""


class PostgresCurrentAgentAuthorizationPort(CurrentAgentAuthorizationPort):
    """Reload current Workspace/RBAC state in one short transaction per call."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        claim: RunLeaseClaim,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._claim = claim
        self._settings = settings

    async def refresh(
        self,
        request: AgentRunRequest,
        previous: AgentAuthorizationSnapshot,
    ) -> AgentAuthorizationSnapshot:
        claim = self._claim
        if (
            request.run_id != claim.run_id
            or request.session_id != claim.session_id
            or previous.workspace_id != claim.workspace_id
        ):
            raise AgentRuntimeContextError(
                "Agent authorization refresh binding mismatch"
            )
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                row = (
                    await session.execute(_attempt_context_statement(claim))
                ).one_or_none()
                if row is None:
                    raise AgentRuntimeContextError(
                        "Agent authorization context is unavailable"
                    )
                run, message, user, workspace, membership = row
                current_request = _run_request(run, message, claim)
                if current_request != request:
                    raise AgentRuntimeContextError(
                        "Persisted Agent command changed during execution"
                    )
                current = _authorization_snapshot(
                    run=run,
                    message=message,
                    user=user,
                    workspace=workspace,
                    membership=membership,
                    claim=claim,
                    settings=self._settings,
                )
                if current.actor_id != previous.actor_id:
                    raise AgentRuntimeContextError(
                        "Agent authorization actor changed during execution"
                    )
                await session.rollback()
                return current
            except BaseException:
                await session.rollback()
                raise


class DurableAgentGraphRunner(GraphAttemptRunner):
    """Execute one fenced AgentQueryGraph attempt against exact DB context."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        checkpoint_saver_factory: Callable[[], BaseCheckpointSaver[str]],
        planner: AgentTurnPlanner,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._checkpoint_saver_factory = checkpoint_saver_factory
        self._planner = planner
        self._settings = settings

    async def run_attempt(self, claim: RunLeaseClaim) -> AttemptOutcome:
        """Run until a graph terminal/waiting boundary or propagate cancellation.

        Expected planner/provider failures are represented by AgentQueryGraph's
        terminal state.  Checkpoint, lease, database, and unexpected execution
        exceptions intentionally escape so the Worker can apply retry policy.
        """

        request, authorization = await self._load_attempt_context(claim)
        source_head = _authoritative_head(claim)
        fence = RunLeaseFence(
            workspace_id=claim.workspace_id,
            run_id=claim.run_id,
            worker_id=claim.worker_id,
            attempt_count=claim.attempt_count,
        )
        checkpoint_port = PostgresRunLeaseCheckpointHeadPort(
            self._session_factory
        )
        checkpoint_adapter = FencedCheckpointAdapter(
            self._checkpoint_saver_factory(),
            checkpoint_port,
            fence,
            expected_head_version=(
                source_head.version if source_head is not None else None
            ),
        )
        checkpoint_config = await checkpoint_adapter.bootstrap_attempt(source_head)

        pipeline = ToolCallPipeline(F1B_TOOL_REGISTRY, ToolAdmissionService())
        graph = AgentQueryGraph(
            self._planner,
            F1B_TOOL_REGISTRY,
            pipeline,
            F1B_RUNTIME_CAPABILITIES,
            checkpointer=checkpoint_adapter,
            authorization_port=PostgresCurrentAgentAuthorizationPort(
                self._session_factory,
                claim,
                self._settings,
            ),
        )
        state = await graph.ainvoke_durable(
            request,
            authorization,
            checkpoint_config=checkpoint_config,
            resume=source_head is not None,
        )
        return _attempt_outcome(state)

    async def _load_attempt_context(
        self,
        claim: RunLeaseClaim,
    ) -> tuple[AgentRunRequest, AgentAuthorizationSnapshot]:
        """Read Run, first user message, and current RBAC in one DB snapshot."""

        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                row = (
                    await session.execute(_attempt_context_statement(claim))
                ).one_or_none()
                if row is None:
                    raise AgentRuntimeContextError(
                        "Agent Run or its first user message is unavailable"
                    )
                run, message, user, workspace, membership = row
                request = _run_request(run, message, claim)
                authorization = _authorization_snapshot(
                    run=run,
                    message=message,
                    user=user,
                    workspace=workspace,
                    membership=membership,
                    claim=claim,
                    settings=self._settings,
                )
                # This is a read-only context transaction.  Closing it before
                # checkpoint bootstrap is part of the runner contract.
                await session.rollback()
                return request, authorization
            except BaseException:
                await session.rollback()
                raise


def _attempt_context_statement(claim: RunLeaseClaim):
    return (
        select(AgentRun, AgentMessage, User, Workspace, WorkspaceMembership)
        .select_from(AgentRun)
        .join(
            AgentMessage,
            and_(
                AgentMessage.workspace_id == AgentRun.workspace_id,
                AgentMessage.run_id == AgentRun.run_id,
                AgentMessage.session_id == AgentRun.session_id,
                AgentMessage.role == AgentMessageRole.USER.value,
                AgentMessage.message_type == AgentMessageType.USER_MESSAGE.value,
            ),
        )
        .outerjoin(User, User.user_id == AgentRun.created_by_actor_id)
        .outerjoin(
            Workspace,
            and_(
                Workspace.workspace_id == AgentRun.workspace_id,
                Workspace.deleted_at.is_(None),
            ),
        )
        .outerjoin(
            WorkspaceMembership,
            and_(
                WorkspaceMembership.workspace_id == AgentRun.workspace_id,
                WorkspaceMembership.user_id == AgentRun.created_by_actor_id,
            ),
        )
        .where(
            AgentRun.workspace_id == claim.workspace_id,
            AgentRun.run_id == claim.run_id,
            AgentRun.session_id == claim.session_id,
        )
        .order_by(AgentMessage.sequence.asc())
        .limit(1)
    )


def _run_request(
    run: AgentRun,
    message: AgentMessage,
    claim: RunLeaseClaim,
) -> AgentRunRequest:
    if run.workspace_id != claim.workspace_id:
        raise AgentRuntimeContextError("Agent Run workspace binding mismatch")
    if run.run_id != claim.run_id or run.session_id != claim.session_id:
        raise AgentRuntimeContextError("Agent Run lease binding mismatch")
    if run.status != claim.status.value:
        raise AgentRuntimeContextError("Agent Run status changed after lease claim")
    if run.contract_version != AGENT_CONTRACT_VERSION:
        raise AgentRuntimeContextError("Agent Run contract version is unsupported")
    if run.budget_schema_version != _AGENT_BUDGET_SCHEMA_VERSION:
        raise AgentRuntimeContextError("Agent budget contract version is unsupported")
    if (
        run.requested_mode != SupervisionMode.ASK_ME.value
        or run.effective_mode != SupervisionMode.ASK_ME.value
    ):
        raise AgentRuntimeContextError("Agent Run mode is outside F1b capabilities")
    if (
        message.workspace_id != run.workspace_id
        or message.run_id != run.run_id
        or message.session_id != run.session_id
        or message.actor_type != run.created_by_actor_type
        or message.actor_id != run.created_by_actor_id
    ):
        raise AgentRuntimeContextError("Agent message actor binding mismatch")
    if message.content_schema_version != _AGENT_MESSAGE_SCHEMA_VERSION:
        raise AgentRuntimeContextError("Agent message contract version is unsupported")
    text = message.content.get("text") if isinstance(message.content, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise AgentRuntimeContextError("Agent first user message is invalid")

    try:
        budget = AgentBudget.model_validate(run.budget_limits)
        return AgentRunRequest(
            run_id=run.run_id,
            session_id=run.session_id,
            workflow_name=run.workflow_name,
            workflow_version=run.workflow_version,
            purpose=run.purpose,
            mode=SupervisionMode(run.effective_mode),
            user_message=text,
            budget=budget,
        )
    except ValueError as error:
        raise AgentRuntimeContextError(
            "Persisted Agent Run command is invalid"
        ) from error


def _authorization_snapshot(
    *,
    run: AgentRun,
    message: AgentMessage,
    user: User | None,
    workspace: Workspace | None,
    membership: WorkspaceMembership | None,
    claim: RunLeaseClaim,
    settings: Settings,
) -> AgentAuthorizationSnapshot:
    actor_type = run.created_by_actor_type
    timestamps: list[datetime | None] = [
        claim.claimed_at,
        run.created_at,
        run.updated_at,
        message.created_at,
    ]

    if actor_type == "api_key":
        raise AgentRuntimeActorRejectedError(
            "API key actors cannot execute Agent Runs in F1b"
        )
    if actor_type == "development":
        if not (
            settings.environment == "development"
            and settings.auth_mode == "dev_auto_login"
            and run.created_by_actor_id == "dev:local"
            and run.workspace_id == settings.auth_dev_workspace_id
            and workspace is not None
        ):
            raise AgentRuntimeActorRejectedError(
                "Development actor is outside the configured local boundary"
            )
        permissions = _permissions_for_role(
            WorkspaceRole.OWNER,
            reviewer_can_run_agent=False,
        )
        timestamps.append(workspace.updated_at)
    elif actor_type == "user":
        access_is_active = (
            user is not None
            and user.status == "active"
            and workspace is not None
            and membership is not None
            and membership.user_id == run.created_by_actor_id
            and membership.workspace_id == run.workspace_id
        )
        timestamps.extend(
            (
                user.updated_at if user is not None else None,
                workspace.updated_at if workspace is not None else None,
                membership.updated_at if membership is not None else None,
            )
        )
        permissions: tuple[Permission, ...] = ()
        if access_is_active:
            try:
                role = WorkspaceRole(membership.role)
            except ValueError:
                # An unknown persisted role is no authority at all.
                pass
            else:
                permissions = _permissions_for_role(
                    role,
                    reviewer_can_run_agent=workspace.reviewer_can_run_agent,
                )
    else:
        raise AgentRuntimeActorRejectedError(
            "Agent Run actor type is unsupported in F1b"
        )

    authz_epoch = _positive_timestamp_revision(*timestamps[4:])
    snapshot_revision = _positive_timestamp_revision(*timestamps)
    return AgentAuthorizationSnapshot(
        snapshot_ref=VersionedRef(
            id=f"authz:{run.run_id}:attempt:{claim.attempt_count}",
            revision=snapshot_revision,
        ),
        actor_id=run.created_by_actor_id,
        workspace_id=run.workspace_id,
        permissions=permissions,
        workspace_authz_epoch=authz_epoch,
    )


def _permissions_for_role(
    role: WorkspaceRole,
    *,
    reviewer_can_run_agent: bool,
) -> tuple[Permission, ...]:
    return tuple(
        permission
        for permission in Permission
        if role_has_permission(
            role,
            permission,
            reviewer_can_run_agent=reviewer_can_run_agent,
        )
    )


def _positive_timestamp_revision(*values: datetime | None) -> int:
    revisions = [1]
    for value in values:
        if value is None:
            continue
        aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
        revisions.append(max(1, int(aware.timestamp() * 1_000_000)))
    return max(revisions)


def _authoritative_head(
    claim: RunLeaseClaim,
) -> AuthoritativeCheckpointHead | None:
    head = claim.checkpoint_head
    if head is None:
        return None
    return AuthoritativeCheckpointHead(
        namespace=head.namespace,
        checkpoint_id=head.checkpoint_id,
        attempt_count=head.attempt_count,
        version=head.version,
    )


def _attempt_outcome(state: AgentGraphState) -> AttemptOutcome:
    try:
        terminal_reason = TerminalReason(state.get("terminal_reason"))
        budget = BudgetState.model_validate(state["budget_state"])
    except (KeyError, TypeError, ValueError) as error:
        raise AgentRuntimeContextError(
            "Agent graph returned an invalid terminal state"
        ) from error

    if terminal_reason is TerminalReason.COMPLETED:
        status = AttemptOutcomeStatus.COMPLETED
        error_code = None
    elif terminal_reason in (
        TerminalReason.WAITING_HUMAN,
        TerminalReason.WAITING_AI,
    ):
        status = AttemptOutcomeStatus.WAITING
        error_code = None
    else:
        status = AttemptOutcomeStatus.FAILED
        error_code = _safe_terminal_error_code(
            state.get("error_code"),
            terminal_reason,
        )

    return AttemptOutcome(
        status=status,
        state=cast(dict[str, object], dict(state)),
        budget=budget.model_dump(mode="json"),
        error=error_code,
    )


def _safe_terminal_error_code(
    value: object,
    terminal_reason: TerminalReason,
) -> str:
    if isinstance(value, str) and _SAFE_ERROR_CODE.fullmatch(value):
        return value
    return _TERMINAL_ERROR_FALLBACKS.get(
        terminal_reason,
        "AGENT_RUN_FAILED",
    )


__all__ = [
    "F1B_RUNTIME_CAPABILITIES",
    "F1B_TOOL_REGISTRY",
    "AgentRuntimeActorRejectedError",
    "AgentRuntimeContextError",
    "DurableAgentGraphRunner",
    "PostgresCurrentAgentAuthorizationPort",
]
