"""Durable Agent graph runner for one already-fenced Run attempt.

The runner deliberately owns no long-lived SQLAlchemy transaction.  It loads
the immutable Run command and a fresh, server-owned authorization snapshot in
one short transaction, then lets the fenced checkpoint adapter perform its own
small lease/head transactions while LangGraph is executing.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import re
from collections.abc import Callable, Mapping
from typing import Any, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.agent.checkpoint import (
    AuthoritativeCheckpointHead,
    FencedCheckpointAdapter,
    PostgresRunLeaseCheckpointHeadPort,
    RunLeaseFence,
)
from artifex.agent.context import ContextMessage, estimate_tokens
from artifex.agent.action_runtime import PostgresToolActionPort
from artifex.agent.authorization import (
    permissions_for_role,
    positive_timestamp_revision,
)
from artifex.agent.action_integrity import (
    validate_persisted_action_decision,
    validate_persisted_tool_action,
)
from artifex.agent.contracts import (
    AGENT_CONTRACT_VERSION,
    AgentAuthorizationSnapshot,
    AgentBudget,
    AgentInputExchange,
    AgentInputRequest,
    AgentInputResponse,
    AgentDecisionResume,
    AgentPendingAction,
    AgentRunRequest,
    AgentRuntimeCapabilities,
    ApprovalPolicy,
    BudgetState,
    DecisionSource,
    RiskLevel,
    SupervisionMode,
    TerminalReason,
    VersionedRef,
)
from artifex.agent.events import (
    agent_message_content_hash,
    agent_run_request_digest,
)
from artifex.agent.permissions import ToolAdmissionService
from artifex.agent.progress import PostgresAgentProgressSink
from artifex.agent.planner import AgentTurnPlanner
from artifex.agent.query import (
    AgentGraphState,
    AgentQueryGraph,
    CurrentAgentAuthorizationPort,
)
from artifex.agent.tools import ToolCallPipeline, ToolRegistry
from artifex.agent.security import (
    AgentCapability,
    AsyncSqlAlchemyAuditSink,
    SafetyGateway,
    default_manifests,
)
from artifex.agent.security.manifests import validate_manifest_alignment
from artifex.agent.tools.career import (
    LEARNING_PATH_GET_TOOL,
    MATCH_SEARCH_TOOL,
    RECOMMENDATION_GET_TOOL,
    RESUME_PROFILE_GET_TOOL,
    bind_learning_path_get_tool,
    bind_match_search_tool,
    bind_recommendation_get_tool,
    bind_resume_profile_get_tool,
)
from artifex.agent.tools.catalog import (
    FIELD_SEARCH_TOOL,
    SKILL_SEARCH_TOOL,
    bind_field_search_tool,
    bind_skill_search_tool,
)
from artifex.agent.tools.data_sources import (
    DATA_SOURCE_CREATE_TOOL,
    DATA_SOURCE_SEARCH_TOOL,
    bind_data_source_search_tool,
)
from artifex.agent.tools.emerging_jobs_generate import (
    EMERGING_GENERATE_TOOL,
)
from artifex.agent.tools.graph_reads import (
    FIELD_GRAPH_GET_TOOL,
    JOB_GRAPH_GET_TOOL,
    bind_field_graph_get_tool,
    bind_job_graph_get_tool,
)
from artifex.agent.tools.graphs import JOB_GRAPH_GENERATE_TOOL
from artifex.agent.tools.intelligence import (
    ECOSYSTEM_TRENDS_TOOL,
    JOB_EVOLUTION_GET_TOOL,
    JOB_QUALITY_GET_TOOL,
    JOB_STATUS_GET_TOOL,
    bind_ecosystem_trends_tool,
    bind_job_evolution_get_tool,
    bind_job_quality_get_tool,
    bind_job_status_get_tool,
)
from artifex.agent.tools.job_postings import JOB_POSTINGS_IMPORT_TOOL
from artifex.agent.tools.jobs import JOB_SEARCH_TOOL, bind_job_search_tool
from artifex.agent.tools.matching import (
    MATCHING_CREATE_TOOL,
    RESUME_SEARCH_TOOL,
    bind_resume_search_tool,
)
from artifex.agent.tools.operations import (
    EVALUATION_GET_TOOL,
    IMPORT_STATUS_TOOL,
    SOURCE_DISCOVERY_RUNS_TOOL,
    bind_evaluation_get_tool,
    bind_import_status_tool,
    bind_source_discovery_runs_tool,
)
from artifex.agent.tools.web_search import (
    WEB_SEARCH_TOOL,
    bind_web_search_tool,
)
from artifex.agent.worker import (
    AgentRunCancellationRequestedError,
    AttemptOutcome,
    AttemptOutcomeStatus,
    GraphAttemptRunner,
)
from artifex.core.reasoning import ReasoningEffort
from artifex.core.settings import Settings
from artifex.identity.permissions import (
    Permission,
    WorkspaceRole,
)
from artifex.models.agent import (
    AgentMessage,
    AgentMessageRole,
    AgentMessageType,
    AgentRun,
    AgentRunStatus,
    AgentWorkbenchPreference,
)
from artifex.models.agent_action import (
    AgentActionDecision,
    AgentActionRequest,
    AgentActionStatus,
    AgentDecisionStatus,
    AgentToolInvocation,
)
from artifex.models.identity import User, Workspace, WorkspaceMembership
from artifex.discovery.job_generator import DirectedJobGenerationService
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.neo4j import Neo4jSessionFactory
from artifex.storage.postgres.agent import RunLeaseClaim
from artifex.storage.postgres.workspace_scope import set_workspace_scope
from artifex.storage.qdrant.catalog import CatalogSemanticIndex
from artifex.websearch import WebSearchService, build_web_search_service


F1B_RUNTIME_CAPABILITIES = AgentRuntimeCapabilities(
    enabled_modes=(SupervisionMode.ASK_ME,),
    enabled_decision_sources=(DecisionSource.HUMAN,),
    maximum_tool_risk=RiskLevel.R2,
)
"""Current runtime: ask_me plus formal Human decisions for R2 Tools."""

_F1B_FROZEN_TOOLS = (
    DATA_SOURCE_CREATE_TOOL,
    DATA_SOURCE_SEARCH_TOOL,
    FIELD_SEARCH_TOOL,
    SKILL_SEARCH_TOOL,
    JOB_SEARCH_TOOL,
    JOB_QUALITY_GET_TOOL,
    JOB_STATUS_GET_TOOL,
    JOB_EVOLUTION_GET_TOOL,
    JOB_GRAPH_GET_TOOL,
    FIELD_GRAPH_GET_TOOL,
    JOB_GRAPH_GENERATE_TOOL,
    JOB_POSTINGS_IMPORT_TOOL,
    IMPORT_STATUS_TOOL,
    SOURCE_DISCOVERY_RUNS_TOOL,
    MATCHING_CREATE_TOOL,
    MATCH_SEARCH_TOOL,
    RECOMMENDATION_GET_TOOL,
    LEARNING_PATH_GET_TOOL,
    RESUME_SEARCH_TOOL,
    RESUME_PROFILE_GET_TOOL,
    EMERGING_GENERATE_TOOL,
    ECOSYSTEM_TRENDS_TOOL,
    EVALUATION_GET_TOOL,
    WEB_SEARCH_TOOL,
)
validate_manifest_alignment(_F1B_FROZEN_TOOLS, default_manifests())

F1B_TOOL_REGISTRY = ToolRegistry(
    _F1B_FROZEN_TOOLS,
    maximum_risk=F1B_RUNTIME_CAPABILITIES.maximum_tool_risk,
)
"""Frozen Tool contracts; production reads bind a server-owned handler below."""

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
        neo4j_session_factory: Neo4jSessionFactory | None = None,
        web_search_service: WebSearchService | None = None,
        catalog_semantic_index: CatalogSemanticIndex | None = None,
        directed_job_generation_factory: Callable[
            [AsyncSession], DirectedJobGenerationService
        ]
        | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._checkpoint_saver_factory = checkpoint_saver_factory
        self._planner = planner
        self._settings = settings
        self._directed_job_generation_factory = directed_job_generation_factory
        self._web_search_service = web_search_service or build_web_search_service(
            settings
        )
        bound_tools = (
            DATA_SOURCE_CREATE_TOOL,
            bind_data_source_search_tool(session_factory),
            bind_field_search_tool(session_factory),
            bind_skill_search_tool(session_factory),
            bind_job_search_tool(
                session_factory,
                neo4j_session_factory,
                catalog_semantic_index,
                semantic_mode=(
                    getattr(settings, "job_semantic_search_mode", "off")
                    if getattr(settings, "embedding_enabled", False)
                    else "off"
                ),
                semantic_candidate_k=getattr(
                    settings,
                    "job_semantic_search_candidate_k",
                    50,
                ),
            ),
            bind_job_quality_get_tool(session_factory),
            bind_job_status_get_tool(session_factory),
            bind_job_evolution_get_tool(session_factory),
            bind_job_graph_get_tool(session_factory),
            bind_field_graph_get_tool(session_factory),
            JOB_GRAPH_GENERATE_TOOL,
            JOB_POSTINGS_IMPORT_TOOL,
            bind_import_status_tool(session_factory),
            bind_source_discovery_runs_tool(session_factory),
            MATCHING_CREATE_TOOL,
            bind_match_search_tool(session_factory),
            bind_recommendation_get_tool(session_factory),
            bind_learning_path_get_tool(session_factory),
            bind_resume_search_tool(session_factory),
            bind_resume_profile_get_tool(session_factory),
            EMERGING_GENERATE_TOOL,
            bind_ecosystem_trends_tool(session_factory),
            bind_evaluation_get_tool(session_factory),
            bind_web_search_tool(self._web_search_service),
        )
        validate_manifest_alignment(bound_tools, default_manifests())
        self._tool_registry = ToolRegistry(
            bound_tools,
            maximum_risk=F1B_RUNTIME_CAPABILITIES.maximum_tool_risk,
        )

    async def run_attempt(self, claim: RunLeaseClaim) -> AttemptOutcome:
        """Run until a graph terminal/waiting boundary or propagate cancellation.

        Expected planner/provider failures are represented by AgentQueryGraph's
        terminal state.  Checkpoint, lease, database, and unexpected execution
        exceptions intentionally escape so the Worker can apply retry policy.
        """

        request, authorization, context_history = await self._load_attempt_context(
            claim
        )
        source_head = _authoritative_head(claim)
        fence = RunLeaseFence(
            workspace_id=claim.workspace_id,
            run_id=claim.run_id,
            worker_id=claim.worker_id,
            attempt_count=claim.attempt_count,
        )
        checkpoint_port = PostgresRunLeaseCheckpointHeadPort(self._session_factory)
        checkpoint_adapter = FencedCheckpointAdapter(
            self._checkpoint_saver_factory(),
            checkpoint_port,
            fence,
            expected_head_version=(
                source_head.version if source_head is not None else None
            ),
        )
        checkpoint_config = await checkpoint_adapter.bootstrap_attempt(source_head)
        pending_input, pending_action, pending_budget = await _checkpoint_pending(
            checkpoint_adapter,
            checkpoint_config,
        )
        resume_input: Mapping[str, object] | None = None
        resume_decision: Mapping[str, object] | None = None
        if pending_input is not None:
            if source_head is None:
                raise AgentRuntimeContextError(
                    "A first Agent attempt cannot contain a pending input"
                )
            resume_input = await self._load_input_response(
                claim,
                pending_input=pending_input,
                source_head=source_head,
            )
            if resume_input is None:
                if pending_budget is None:
                    raise AgentRuntimeContextError(
                        "Pending Agent input has no checkpointed budget state"
                    )
                head_version = checkpoint_adapter.published_head_version
                if head_version is None or head_version < 1:
                    raise AgentRuntimeContextError(
                        "Pending Agent input has no published checkpoint head"
                    )
                pending_payload = pending_input.model_dump(mode="json")
                budget_payload = pending_budget.model_dump(mode="json")
                return AttemptOutcome(
                    status=AttemptOutcomeStatus.WAITING,
                    state={
                        "pending_input": pending_payload,
                        "budget_state": budget_payload,
                        "__interrupt__": True,
                    },
                    budget=budget_payload,
                    pending_input=pending_payload,
                    checkpoint_head_version=head_version,
                )
        if pending_action is not None:
            if source_head is None:
                raise AgentRuntimeContextError(
                    "A first Agent attempt cannot contain a pending Action"
                )
            resume_decision = await self._load_action_decision(
                claim,
                pending_action=pending_action,
            )
            if resume_decision is None:
                if pending_budget is None:
                    raise AgentRuntimeContextError(
                        "Pending Agent Action has no checkpointed budget state"
                    )
                head_version = checkpoint_adapter.published_head_version
                if head_version is None or head_version < 1:
                    raise AgentRuntimeContextError(
                        "Pending Agent Action has no published checkpoint head"
                    )
                pending_payload = pending_action.model_dump(mode="json")
                budget_payload = pending_budget.model_dump(mode="json")
                return AttemptOutcome(
                    status=AttemptOutcomeStatus.WAITING,
                    state={
                        "pending_action": pending_payload,
                        "budget_state": budget_payload,
                        "__interrupt__": True,
                    },
                    budget=budget_payload,
                    pending_action=pending_payload,
                    checkpoint_head_version=head_version,
                )

        registry = self._tool_registry
        pipeline = ToolCallPipeline(
            registry,
            ToolAdmissionService(),
            PostgresToolActionPort(
                self._session_factory,
                claim,
                self._settings,
                directed_job_generation_factory=self._directed_job_generation_factory,
            ),
            safety_gateway=SafetyGateway(
                manifests=default_manifests(),
                audit=AsyncSqlAlchemyAuditSink(self._session_factory),
            ),
            safety_capability=AgentCapability(
                allowed_tools=frozenset(
                    entry.name
                    for entry in registry.visible_tools(
                        mode=request.mode,
                        permissions=authorization.permissions,
                        maximum_risk=F1B_RUNTIME_CAPABILITIES.maximum_tool_risk,
                    )
                ),
                readable_resources=frozenset(
                    {
                        "data_sources",
                        "ecosystem_trends",
                        "evaluations",
                        "evolution",
                        "fields",
                        "imports",
                        "job_graphs",
                        "job_status",
                        "jobs",
                        "knowledge",
                        "learning_paths",
                        "matches",
                        "quality",
                        "recommendations",
                        "resumes",
                        "skills",
                        "source_discovery",
                        "web",
                    }
                ),
                writable_resources=frozenset(
                    {
                        "data_sources",
                        "jobs",
                        "job_graphs",
                        "job_postings",
                        "matches",
                    }
                ),
                allowed_workspace_ids=frozenset({authorization.workspace_id}),
                max_risk_level=F1B_RUNTIME_CAPABILITIES.maximum_tool_risk,
            ),
        )
        graph = AgentQueryGraph(
            self._planner,
            registry,
            pipeline,
            F1B_RUNTIME_CAPABILITIES,
            checkpointer=checkpoint_adapter,
            authorization_port=PostgresCurrentAgentAuthorizationPort(
                self._session_factory,
                claim,
                self._settings,
            ),
            progress_sink=PostgresAgentProgressSink(
                self._session_factory,
                claim,
            ),
        )
        invoke_arguments: dict[str, Any] = {
            "checkpoint_config": checkpoint_config,
            "resume": source_head is not None,
            "resume_input": resume_input,
            "context_history": context_history,
        }
        if resume_decision is not None:
            invoke_arguments["resume_decision"] = resume_decision
        state = await graph.ainvoke_durable(
            request,
            authorization,
            **invoke_arguments,
        )
        return _attempt_outcome(
            state,
            checkpoint_head_version=checkpoint_adapter.published_head_version,
        )

    async def _load_attempt_context(
        self,
        claim: RunLeaseClaim,
    ) -> tuple[AgentRunRequest, AgentAuthorizationSnapshot, tuple[ContextMessage, ...]]:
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
                preference = await session.scalar(
                    select(AgentWorkbenchPreference).where(
                        AgentWorkbenchPreference.workspace_id == claim.workspace_id,
                        AgentWorkbenchPreference.actor_type
                        == run.created_by_actor_type,
                        AgentWorkbenchPreference.actor_id == run.created_by_actor_id,
                    )
                )
                history_enabled = (
                    preference.history_enabled if preference is not None else True
                )
                retention_days = (
                    preference.history_retention_days
                    if preference is not None
                    else 90
                )
                history_rows = []
                if history_enabled:
                    history_rows = list(
                        (
                            await session.scalars(
                                select(AgentMessage)
                                .where(
                                    AgentMessage.workspace_id == claim.workspace_id,
                                    AgentMessage.session_id == claim.session_id,
                                    AgentMessage.sequence < message.sequence,
                                    AgentMessage.created_at
                                    >= datetime.now(UTC)
                                    - timedelta(days=retention_days),
                                    AgentMessage.content_schema_version
                                    == _AGENT_MESSAGE_SCHEMA_VERSION,
                                )
                                .order_by(AgentMessage.sequence.asc())
                            )
                        ).all()
                    )
                context_history = tuple(
                    _context_message(item)
                    for item in history_rows
                    if item.message_type
                    in (
                        AgentMessageType.USER_MESSAGE.value,
                        AgentMessageType.ASSISTANT_MESSAGE.value,
                        AgentMessageType.SYSTEM_MESSAGE.value,
                    )
                )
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
                return request, authorization, context_history
            except BaseException:
                await session.rollback()
                raise

    async def _load_input_response(
        self,
        claim: RunLeaseClaim,
        *,
        pending_input: AgentInputRequest,
        source_head: AuthoritativeCheckpointHead,
    ) -> Mapping[str, object] | None:
        """Load the one response bound to the checkpoint's pending input.

        The response transaction is deliberately separate from checkpoint
        bootstrap and graph execution.  A missing or malformed response never
        becomes an implicit ``Command(resume=...)`` value.
        """

        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                result = await session.scalars(
                    _pending_input_messages_statement(
                        claim,
                        pending_input_id=pending_input.pending_input_id,
                    )
                )
                messages = tuple(result.all())
                requests = tuple(
                    message
                    for message in messages
                    if message.message_type == AgentMessageType.INPUT_REQUEST.value
                )
                responses = tuple(
                    message
                    for message in messages
                    if message.message_type == AgentMessageType.INPUT_RESPONSE.value
                )
                if len(requests) > 1 or len(responses) > 1:
                    raise AgentRuntimeContextError(
                        "Pending Agent input has duplicate persisted messages"
                    )
                if not requests and not responses:
                    await session.rollback()
                    return None
                if not requests:
                    raise AgentRuntimeContextError(
                        "Pending Agent input response has no persisted request"
                    )
                _validate_input_request_message(
                    requests[0],
                    pending_input=pending_input,
                    maximum_checkpoint_version=source_head.version,
                )
                if not responses:
                    raise AgentRuntimeContextError(
                        "A materialized pending Agent input has no response"
                    )
                response = _input_response_content(
                    responses[0],
                    pending_input=pending_input,
                    maximum_checkpoint_version=source_head.version,
                )
                await session.rollback()
                return response
            except BaseException:
                await session.rollback()
                raise

    async def _load_action_decision(
        self,
        claim: RunLeaseClaim,
        *,
        pending_action: AgentPendingAction,
    ) -> Mapping[str, object] | None:
        """Load the current formal Decision bound to an interrupted Action."""

        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                row = (
                    await session.execute(
                        select(AgentActionRequest, AgentActionDecision)
                        .outerjoin(
                            AgentActionDecision,
                            and_(
                                AgentActionDecision.workspace_id
                                == AgentActionRequest.workspace_id,
                                AgentActionDecision.action_id
                                == AgentActionRequest.action_id,
                                AgentActionDecision.status
                                == AgentDecisionStatus.CURRENT.value,
                            ),
                        )
                        .where(
                            AgentActionRequest.workspace_id == claim.workspace_id,
                            AgentActionRequest.run_id == claim.run_id,
                            AgentActionRequest.action_id == pending_action.action_id,
                        )
                    )
                ).one_or_none()
                if row is None:
                    raise AgentRuntimeContextError(
                        "Pending Agent Action has no persisted ActionRequest"
                    )
                action, decision = row
                invocation = await session.scalar(
                    select(AgentToolInvocation).where(
                        AgentToolInvocation.workspace_id == claim.workspace_id,
                        AgentToolInvocation.run_id == claim.run_id,
                        AgentToolInvocation.invocation_id == action.invocation_id,
                    )
                )
                if invocation is None:
                    raise AgentRuntimeContextError(
                        "Pending Agent Action has no persisted ToolInvocation"
                    )
                try:
                    validate_persisted_tool_action(invocation, action)
                except (RuntimeError, ValueError) as error:
                    raise AgentRuntimeContextError(
                        "Pending Agent Action violates its persisted Tool binding"
                    ) from error
                if (
                    action.action_version != pending_action.action_version
                    or action.action_digest != pending_action.action_digest
                    or action.invocation_id != pending_action.invocation_id
                    or action.input_digest != pending_action.input_digest
                ):
                    raise AgentRuntimeContextError(
                        "Pending Agent Action differs from its checkpoint"
                    )
                if decision is None:
                    if action.status != AgentActionStatus.WAITING_DECISION.value:
                        raise AgentRuntimeContextError(
                            "Pending Agent Action has no current Decision"
                        )
                    await session.rollback()
                    return None
                try:
                    contract = validate_persisted_action_decision(decision, action)
                    resume = AgentDecisionResume(
                        decision_id=decision.decision_id,
                        action_id=action.action_id,
                        action_version=action.action_version,
                        action_digest=action.action_digest,
                        outcome=contract.outcome,
                    )
                except (RuntimeError, ValueError) as error:
                    raise AgentRuntimeContextError(
                        "Persisted Agent Decision violates its contract"
                    ) from error
                if (
                    contract.action_id != action.action_id
                    or contract.action_digest != action.action_digest
                    or decision.source != DecisionSource.HUMAN.value
                    or decision.outcome != contract.outcome.value
                    or action.current_decision_id != decision.decision_id
                ):
                    raise AgentRuntimeContextError(
                        "Persisted Agent Decision is not current for its Action"
                    )
                await session.rollback()
                return resume.model_dump(mode="json")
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


def _pending_input_messages_statement(
    claim: RunLeaseClaim,
    *,
    pending_input_id: str,
):
    return (
        select(AgentMessage)
        .where(
            AgentMessage.workspace_id == claim.workspace_id,
            AgentMessage.run_id == claim.run_id,
            AgentMessage.session_id == claim.session_id,
            AgentMessage.message_type.in_(
                (
                    AgentMessageType.INPUT_REQUEST.value,
                    AgentMessageType.INPUT_RESPONSE.value,
                )
            ),
            AgentMessage.pending_input_id == pending_input_id,
        )
        .order_by(AgentMessage.sequence)
    )


def _context_message(message: AgentMessage) -> ContextMessage:
    if not isinstance(message.content, dict):
        raise AgentRuntimeContextError("Persisted Agent context message is invalid")
    text = message.content.get("text")
    if not isinstance(text, str) or not text.strip():
        raise AgentRuntimeContextError("Persisted Agent context message has no text")
    try:
        role = {
            AgentMessageRole.USER.value: "user",
            AgentMessageRole.ASSISTANT.value: "assistant",
            AgentMessageRole.SYSTEM.value: "system",
        }[message.role]
    except KeyError as error:
        raise AgentRuntimeContextError(
            "Persisted Agent context role is invalid"
        ) from error
    return ContextMessage(
        sequence=message.sequence,
        role=role,
        text=text.strip(),
        token_count=estimate_tokens(text),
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
        if (
            claim.status is AgentRunStatus.RUNNING
            and run.status == AgentRunStatus.CANCELLING.value
        ):
            raise AgentRunCancellationRequestedError(
                "Agent Run entered cancelling after lease claim"
            )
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
    if not isinstance(message.content, dict):
        raise AgentRuntimeContextError("Agent first user message is invalid")
    content = dict(message.content)
    if message.content_hash != agent_message_content_hash(
        schema_version=_AGENT_MESSAGE_SCHEMA_VERSION,
        content=content,
    ):
        raise AgentRuntimeContextError(
            "Persisted Agent first user message content hash does not match"
        )
    text = content.get("text")
    if not isinstance(text, str) or not text.strip():
        raise AgentRuntimeContextError("Agent first user message is invalid")

    requested_model = content.get("requested_model")
    effective_model = content.get("effective_model")
    requested_approval_policy = content.get("requested_approval_policy")
    effective_approval_policy = content.get(
        "approval_policy", ApprovalPolicy.ALWAYS_ASK.value
    )
    if requested_model is not None and not isinstance(requested_model, str):
        raise AgentRuntimeContextError("Agent requested model snapshot is invalid")
    if effective_model is not None and not isinstance(effective_model, str):
        raise AgentRuntimeContextError("Agent effective model snapshot is invalid")

    try:
        budget = AgentBudget.model_validate(run.budget_limits)
        requested_mode = SupervisionMode(run.requested_mode)
        request_payload: dict[str, object] = {
            "workspace_id": run.workspace_id,
            "actor_type": run.created_by_actor_type,
            "actor_id": run.created_by_actor_id,
            "session_id": run.session_id,
            "workflow_name": run.workflow_name,
            "workflow_version": run.workflow_version,
            "purpose": run.purpose,
            "mode": requested_mode,
            "user_message": text,
            "budget": budget,
        }
        if run.requested_reasoning_effort is not None:
            request_payload["reasoning_effort"] = ReasoningEffort(
                run.requested_reasoning_effort
            )
        if requested_model is not None:
            request_payload["model"] = requested_model
        if requested_approval_policy is not None:
            request_payload["approval_policy"] = ApprovalPolicy(
                requested_approval_policy
            )
        request_digest = agent_run_request_digest(request_payload)
        if run.request_digest != request_digest:
            raise AgentRuntimeContextError(
                "Persisted Agent Run request digest does not match"
            )
        return AgentRunRequest(
            run_id=run.run_id,
            session_id=run.session_id,
            workflow_name=run.workflow_name,
            workflow_version=run.workflow_version,
            purpose=run.purpose,
            mode=SupervisionMode(run.effective_mode),
            model=effective_model,
            reasoning_effort=(
                ReasoningEffort(run.effective_reasoning_effort)
                if run.effective_reasoning_effort is not None
                else None
            ),
            approval_policy=ApprovalPolicy(effective_approval_policy),
            user_message=text,
            budget=budget,
            request_id=message.request_id,
        )
    except (TypeError, ValueError) as error:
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
        permissions = permissions_for_role(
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
                permissions = permissions_for_role(
                    role,
                    reviewer_can_run_agent=workspace.reviewer_can_run_agent,
                )
    else:
        raise AgentRuntimeActorRejectedError(
            "Agent Run actor type is unsupported in F1b"
        )

    authz_epoch = positive_timestamp_revision(*timestamps[4:])
    snapshot_revision = positive_timestamp_revision(*timestamps)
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


async def _checkpoint_pending(
    checkpoint_adapter: FencedCheckpointAdapter,
    checkpoint_config: Mapping[str, Any],
) -> tuple[AgentInputRequest | None, AgentPendingAction | None, BudgetState | None]:
    """Read one pending durable boundary from the exact checkpoint."""

    saved = await checkpoint_adapter.aget_tuple(cast(Any, checkpoint_config))
    if saved is None:
        raise AgentRuntimeContextError(
            "The exact bootstrapped Agent checkpoint is unavailable"
        )
    checkpoint = saved.checkpoint
    channel_values = checkpoint.get("channel_values")
    if not isinstance(channel_values, Mapping):
        raise AgentRuntimeContextError(
            "The exact Agent checkpoint has invalid channel values"
        )
    input_value = channel_values.get("pending_input")
    action_value = channel_values.get("pending_action")
    if input_value is not None and action_value is not None:
        raise AgentRuntimeContextError(
            "The exact Agent checkpoint has multiple pending boundaries"
        )
    if input_value is None and action_value is None:
        return None, None, None
    try:
        budget = BudgetState.model_validate(channel_values.get("budget_state"))
        pending_input = (
            AgentInputRequest.model_validate(input_value)
            if input_value is not None
            else None
        )
        pending_action = (
            AgentPendingAction.model_validate(action_value)
            if action_value is not None
            else None
        )
    except ValueError as error:
        raise AgentRuntimeContextError(
            "The exact Agent checkpoint has an invalid pending boundary"
        ) from error
    return pending_input, pending_action, budget


def _pending_input_identity(
    pending_input: Mapping[str, object],
) -> tuple[str, int]:
    pending_input_id = pending_input.get("pending_input_id")
    pending_input_version = pending_input.get("pending_input_version")
    if not isinstance(pending_input_id, str) or not pending_input_id.strip():
        raise AgentRuntimeContextError("Pending Agent input has an invalid ID")
    if (
        isinstance(pending_input_version, bool)
        or not isinstance(pending_input_version, int)
        or pending_input_version < 1
    ):
        raise AgentRuntimeContextError("Pending Agent input has an invalid version")
    return pending_input_id, pending_input_version


def _validate_input_request_message(
    message: AgentMessage,
    *,
    pending_input: AgentInputRequest,
    maximum_checkpoint_version: int,
) -> None:
    if (
        message.message_type != AgentMessageType.INPUT_REQUEST.value
        or message.role
        not in {
            AgentMessageRole.ASSISTANT.value,
            AgentMessageRole.SYSTEM.value,
        }
        or message.pending_input_id != pending_input.pending_input_id
        or message.content_schema_version != _AGENT_MESSAGE_SCHEMA_VERSION
        or not isinstance(message.content, Mapping)
    ):
        raise AgentRuntimeContextError(
            "Persisted Agent input request has invalid bindings"
        )
    content = dict(message.content)
    required_keys = {
        "pending_input_id",
        "pending_input_version",
        "checkpoint_version",
        "questions",
    }
    if set(content) != required_keys:
        raise AgentRuntimeContextError(
            "Persisted Agent input request has an invalid schema"
        )
    if message.content_hash != agent_message_content_hash(
        schema_version=_AGENT_MESSAGE_SCHEMA_VERSION,
        content=content,
    ):
        raise AgentRuntimeContextError(
            "Persisted Agent input request content hash does not match"
        )
    checkpoint_version = content.pop("checkpoint_version")
    if (
        isinstance(checkpoint_version, bool)
        or not isinstance(checkpoint_version, int)
        or not 0 < checkpoint_version <= maximum_checkpoint_version
    ):
        raise AgentRuntimeContextError(
            "Persisted Agent input request does not match its checkpoint"
        )
    try:
        persisted = AgentInputRequest.model_validate(content)
    except ValueError as error:
        raise AgentRuntimeContextError(
            "Persisted Agent input request violates its contract"
        ) from error
    if persisted != pending_input:
        raise AgentRuntimeContextError(
            "Persisted Agent input request differs from its checkpoint"
        )


def _input_response_content(
    message: AgentMessage,
    *,
    pending_input: AgentInputRequest,
    maximum_checkpoint_version: int,
) -> Mapping[str, object]:
    """Validate the DB-owned resume value before giving it to LangGraph."""

    if (
        message.message_type != AgentMessageType.INPUT_RESPONSE.value
        or message.role != AgentMessageRole.USER.value
        or message.pending_input_id != pending_input.pending_input_id
        or message.content_schema_version != _AGENT_MESSAGE_SCHEMA_VERSION
        or not isinstance(message.content, Mapping)
    ):
        raise AgentRuntimeContextError(
            "Persisted Agent input response has invalid bindings"
        )
    content = dict(message.content)
    required_keys = {
        "pending_input_id",
        "pending_input_version",
        "checkpoint_version",
        "answers",
    }
    if set(content) != required_keys:
        raise AgentRuntimeContextError(
            "Persisted Agent input response has an invalid schema"
        )
    if message.content_hash != agent_message_content_hash(
        schema_version=_AGENT_MESSAGE_SCHEMA_VERSION,
        content=content,
    ):
        raise AgentRuntimeContextError(
            "Persisted Agent input response content hash does not match"
        )
    response_version = content.get("pending_input_version")
    checkpoint_version = content.get("checkpoint_version")
    answers = content.get("answers")
    valid_checkpoint_version = (
        not isinstance(checkpoint_version, bool)
        and isinstance(checkpoint_version, int)
        and 0 < checkpoint_version <= maximum_checkpoint_version
    )
    valid_answers = (
        isinstance(answers, Mapping)
        and bool(answers)
        and all(
            isinstance(question_id, str)
            and bool(question_id.strip())
            and isinstance(answer, str)
            and bool(answer.strip())
            for question_id, answer in answers.items()
        )
    )
    if (
        content.get("pending_input_id") != pending_input.pending_input_id
        or isinstance(response_version, bool)
        or response_version != pending_input.pending_input_version
        or not valid_checkpoint_version
        or not valid_answers
    ):
        raise AgentRuntimeContextError(
            "Persisted Agent input response does not match its checkpoint"
        )
    try:
        response = AgentInputResponse(
            pending_input_id=pending_input.pending_input_id,
            pending_input_version=pending_input.pending_input_version,
            answers=dict(cast(Mapping[str, str], answers)),
        )
        AgentInputExchange(request=pending_input, response=response)
    except ValueError as error:
        raise AgentRuntimeContextError(
            "Persisted Agent input response does not answer its request"
        ) from error
    return response.model_dump(mode="json")


def _attempt_outcome(
    state: AgentGraphState,
    *,
    checkpoint_head_version: int | None = None,
) -> AttemptOutcome:
    try:
        budget = BudgetState.model_validate(state["budget_state"])
    except (KeyError, TypeError, ValueError) as error:
        raise AgentRuntimeContextError(
            "Agent graph returned an invalid terminal state"
        ) from error

    raw_pending_input = state.get("pending_input")
    raw_pending_action = state.get("pending_action")
    has_interrupt = bool(state.get("__interrupt__"))
    if raw_pending_input is not None or raw_pending_action is not None or has_interrupt:
        if (
            (raw_pending_input is None) == (raw_pending_action is None)
            or not has_interrupt
            or checkpoint_head_version is None
            or checkpoint_head_version < 1
        ):
            raise AgentRuntimeContextError(
                "Agent graph returned an invalid durable wait boundary"
            )
        pending_input_payload: dict[str, Any] | None = None
        pending_action_payload: dict[str, Any] | None = None
        try:
            if raw_pending_input is not None:
                pending_input_payload = AgentInputRequest.model_validate(
                    raw_pending_input
                ).model_dump(mode="json")
            if raw_pending_action is not None:
                pending_action_payload = AgentPendingAction.model_validate(
                    raw_pending_action
                ).model_dump(mode="json")
        except ValueError as error:
            raise AgentRuntimeContextError(
                "Agent graph returned an invalid durable wait contract"
            ) from error
        return AttemptOutcome(
            status=AttemptOutcomeStatus.WAITING,
            state=cast(dict[str, object], dict(state)),
            budget=budget.model_dump(mode="json"),
            pending_input=pending_input_payload,
            pending_action=pending_action_payload,
            checkpoint_head_version=checkpoint_head_version,
        )

    try:
        terminal_reason = TerminalReason(state.get("terminal_reason"))
    except (TypeError, ValueError) as error:
        raise AgentRuntimeContextError(
            "Agent graph returned an invalid terminal state"
        ) from error

    if terminal_reason is TerminalReason.COMPLETED:
        status = AttemptOutcomeStatus.COMPLETED
        error_code = None
        final_response = state.get("final_response")
        if not isinstance(final_response, str) or not final_response.strip():
            raise AgentRuntimeContextError(
                "Completed Agent graph returned no final response"
            )
    elif terminal_reason in (
        TerminalReason.WAITING_HUMAN,
        TerminalReason.WAITING_AI,
    ):
        # Tool-level wait markers are not themselves a durable product object.
        # F1c accepts waits only through the typed interrupt/pending-input path.
        status = AttemptOutcomeStatus.FAILED
        error_code = "AGENT_WAIT_BOUNDARY_INVALID"
        final_response = None
    else:
        status = AttemptOutcomeStatus.FAILED
        error_code = _safe_terminal_error_code(
            state.get("error_code"),
            terminal_reason,
        )
        final_response = None

    return AttemptOutcome(
        status=status,
        state=cast(dict[str, object], dict(state)),
        budget=budget.model_dump(mode="json"),
        error=error_code,
        checkpoint_head_version=checkpoint_head_version,
        final_response=final_response,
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
