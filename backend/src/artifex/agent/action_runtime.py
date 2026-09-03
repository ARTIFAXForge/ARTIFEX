"""Fenced persistent Action port for approved local Agent Tools."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from artifex.agent.action_integrity import (
    validate_data_source_create_action,
    validate_emerging_analyze_action,
    validate_job_graph_generate_action,
    validate_job_postings_import_action,
    validate_matching_create_action,
    validate_persisted_action_decision,
    validate_persisted_tool_action,
)
from artifex.agent.authorization import (
    permissions_for_role,
    positive_timestamp_revision,
)
from artifex.agent.contracts import (
    ActionDigestPayload,
    AgentDecisionResume,
    AgentPendingAction,
    DecisionOutcome,
    DecisionSource,
    ObservationStatus,
    ProposedToolCall,
    ResourceBinding,
    RiskAssessment,
    ToolExecutionContext,
    ToolObservation,
)
from artifex.agent.decisions import (
    ActionDecisionContract,
    DecisionCapabilities,
    decision_authorizes_execution,
)
from artifex.agent.digest import action_digest, tool_output_digest
from artifex.agent.events import agent_run_event_hash
from artifex.agent.errors import AgentFoundationError
from artifex.agent.tools.data_sources import (
    CreateDataSourceToolInput,
    CreateDataSourceToolOutput,
    DATA_SOURCE_CREATE_TOOL,
    data_source_create_safe_summary,
)
from artifex.agent.tools.emerging_jobs import (
    EMERGING_ANALYZE_TOOL,
    EmergingAnalyzeToolInput,
    EmergingAnalyzeToolOutput,
    emerging_analyze_output,
    emerging_analyze_resource_bindings,
    emerging_analyze_safe_summary,
    emerging_listed_snapshot_digest,
)
from artifex.agent.tools.execution import ToolActionPortError
from artifex.agent.tools.graphs import (
    GenerateJobGraphToolInput,
    GenerateJobGraphToolOutput,
    JOB_GRAPH_GENERATE_TOOL,
    job_graph_generate_resource_bindings,
    job_graph_generate_safe_summary,
    validate_current_job_graph_source,
)
from artifex.agent.tools.job_postings import (
    ImportJobPostingsToolInput,
    ImportJobPostingsToolOutput,
    JOB_POSTINGS_IMPORT_TOOL,
    job_postings_import_resource_bindings,
    job_postings_import_safe_summary,
    resolved_external_id,
    validate_current_import_source,
)
from artifex.agent.tools.matching import (
    CreateMatchToolInput,
    CreateMatchToolOutput,
    MATCHING_CREATE_TOOL,
    matching_create_output,
    matching_create_resource_bindings,
    matching_create_safe_summary,
    validate_preparation_against_resources,
)
from artifex.agent.tools.spec import RegisteredTool
from artifex.core.settings import Settings
from artifex.cleaning import JobPostingCleaner
from artifex.discovery.pipeline import (
    DEFAULT_MIN_CLUSTER_MEMBERS,
    DEFAULT_NOVELTY_THRESHOLD,
    run_discovery,
)
from artifex.discovery.service import build_run_record
from artifex.identity.permissions import Permission, WorkspaceRole
from artifex.ingestion.data_source_service import (
    CreateDataSourceCommand,
    DataSourceService,
)
from artifex.ingestion.import_service import (
    ImportJobPostingsCommand,
    ImportService,
    RawJobPostingCommand,
    SourceNotFoundError,
)
from artifex.matching.service import (
    BoundMatchConflictError,
    JobNotFoundError,
    MatchingService,
    ResumeNotFoundError,
)
from artifex.models.agent import (
    AgentRun,
    AgentRunEvent,
    AgentRunEventType,
    AgentRunLease,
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
    AgentToolReceipt,
    AgentToolReceiptStatus,
)
from artifex.models.identity import User, Workspace, WorkspaceMembership
from artifex.models.data_source import DataSource
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.agent import RunLeaseClaim
from artifex.storage.postgres.agent_actions import AgentActionRepository
from artifex.storage.postgres.data_sources import DataSourceRepository
from artifex.storage.postgres.discovery import EmergingRoleDiscoveryRepository
from artifex.storage.postgres.jobs import JobRepository
from artifex.storage.postgres.import_tasks import ImportTaskRepository
from artifex.storage.postgres.matching import MatchingRepository
from artifex.storage.postgres.resumes import ResumeRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope


_EVENT_SCHEMA_VERSION = "artifex-agent-event/1.0"


@dataclass(slots=True)
class _LockedAttempt:
    run: AgentRun
    supervision: AgentSupervisionSession
    lease: AgentRunLease
    now: datetime


@dataclass(frozen=True, slots=True)
class _LiveAuthorization:
    permissions: tuple[Permission, ...]
    epoch: int


@dataclass(slots=True)
class _RelockedApprovedExecution:
    locked: _LockedAttempt
    live: _LiveAuthorization
    repository: AgentActionRepository
    invocation: AgentToolInvocation
    action: AgentActionRequest
    decision: AgentActionDecision
    replay: ToolObservation | None = None
    error_code: str | None = None


class _MatchingResourceChangedError(RuntimeError):
    pass


class _EmergingInputChangedError(RuntimeError):
    pass


class AgentToolReceiptOutputIntegrityError(RuntimeError):
    """A persisted succeeded Receipt cannot prove its immutable output."""


class PostgresToolActionPort:
    """Persist proposals and execute approved writes under the Run fence."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        claim: RunLeaseClaim,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._claim = claim
        self._settings = settings

    async def propose(
        self,
        tool: RegisteredTool,
        value: BaseModel,
        call: ProposedToolCall,
        *,
        context: ToolExecutionContext,
        risk: RiskAssessment,
        input_digest: str,
    ) -> AgentPendingAction:
        if not _is_supported_tool_value(tool, value):
            raise ToolActionPortError(
                "TOOL_ACTION_UNSUPPORTED",
                "The persistent Action runtime does not support this Tool",
            )
        self._validate_context(context)
        async with self._session_factory() as session:
            set_workspace_scope(session, self._claim.workspace_id)
            try:
                locked = await self._lock_attempt(session, context=context)
                live = await self._lock_live_authorization(
                    session,
                    locked.run,
                    required=(
                        Permission.AGENT_RUN,
                        *tool.spec.contract.required_permissions,
                    ),
                )
                repository = AgentActionRepository(session)
                existing = await repository.get_invocation_for_call(
                    workspace_id=locked.run.workspace_id,
                    run_id=locked.run.run_id,
                    call_id=call.call_id,
                    for_update=True,
                )
                canonical_input = value.model_dump(mode="json")
                if existing is not None:
                    action = await repository.get_action_for_invocation(
                        workspace_id=locked.run.workspace_id,
                        invocation_id=existing.invocation_id,
                        for_update=True,
                    )
                    if action is None:
                        raise RuntimeError("Agent invocation has no ActionRequest")
                    self._validate_replayed_proposal(
                        existing,
                        action,
                        tool=tool,
                        context=context,
                        canonical_input=canonical_input,
                        input_digest=input_digest,
                    )
                    await session.rollback()
                    return _pending_action(existing, action)

                workspace_id = locked.run.workspace_id
                # Proposal review may perform model or O(n^2) work. Release
                # the Run, lease, and authorization locks first; all proposal
                # inputs are rebound below before immutable records are saved.
                await session.rollback()
                safe_summary, resource_bindings = await self._proposal_review(
                    session,
                    tool=tool,
                    value=value,
                    workspace_id=workspace_id,
                )
                await session.rollback()

                # A duplicate proposal or authorization change may have won
                # while review ran. Re-establish the complete fence and replay
                # the durable proposal before attempting a new insert.
                locked = await self._lock_attempt(session, context=context)
                live = await self._lock_live_authorization(
                    session,
                    locked.run,
                    required=(
                        Permission.AGENT_RUN,
                        *tool.spec.contract.required_permissions,
                    ),
                )
                repository = AgentActionRepository(session)
                existing = await repository.get_invocation_for_call(
                    workspace_id=locked.run.workspace_id,
                    run_id=locked.run.run_id,
                    call_id=call.call_id,
                    for_update=True,
                )
                if existing is not None:
                    action = await repository.get_action_for_invocation(
                        workspace_id=locked.run.workspace_id,
                        invocation_id=existing.invocation_id,
                        for_update=True,
                    )
                    if action is None:
                        raise RuntimeError("Agent invocation has no ActionRequest")
                    self._validate_replayed_proposal(
                        existing,
                        action,
                        tool=tool,
                        context=context,
                        canonical_input=canonical_input,
                        input_digest=input_digest,
                    )
                    pending = _pending_action(existing, action)
                    await session.rollback()
                    return pending

                invocation_id = _new_id("aginv")
                action_id = _new_id("agact")
                payload = ActionDigestPayload(
                    action_id=action_id,
                    invocation_id=invocation_id,
                    workspace_id=context.workspace_id,
                    run_id=context.run_id,
                    on_behalf_of_actor_id=context.actor_id,
                    effective_mode=context.mode,
                    tool=tool.spec.exact_ref,
                    canonical_input_digest=input_digest,
                    purpose=context.purpose,
                    risk=risk,
                    resource_bindings=resource_bindings,
                    required_permissions=tool.spec.contract.required_permissions,
                )
                digest = action_digest(payload)
                now = locked.now
                invocation = AgentToolInvocation(
                    invocation_id=invocation_id,
                    workspace_id=context.workspace_id,
                    run_id=context.run_id,
                    call_id=call.call_id,
                    tool_name=tool.spec.name,
                    tool_version=tool.spec.version,
                    tool_spec_digest=tool.spec.digest,
                    canonical_input=canonical_input,
                    input_digest=input_digest,
                    purpose=context.purpose,
                    actor_id=context.actor_id,
                    authorization_snapshot_id=context.authorization_snapshot_ref.id,
                    authorization_snapshot_revision=(
                        context.authorization_snapshot_ref.revision
                    ),
                    created_at=now,
                )
                action = AgentActionRequest(
                    action_id=action_id,
                    workspace_id=context.workspace_id,
                    run_id=context.run_id,
                    invocation_id=invocation_id,
                    action_version=1,
                    action_digest=digest,
                    action_payload=payload.model_dump(mode="json"),
                    input_digest=input_digest,
                    safe_summary=safe_summary,
                    status=AgentActionStatus.WAITING_DECISION.value,
                    row_version=1,
                    created_at=now,
                    updated_at=now,
                )
                repository.add_invocation(invocation)
                await repository.flush()
                repository.add_action(action)
                await repository.flush()
                # Keep the live authorization row locks until both immutable
                # proposal records are durable.  The required-permission check
                # above is exact for this Tool version.
                if not set(tool.spec.contract.required_permissions).issubset(
                    live.permissions
                ):
                    raise RuntimeError("Tool permission lock was lost before commit")
                await session.commit()
                return _pending_action(invocation, action)
            except BaseException:
                await session.rollback()
                raise

    async def _proposal_review(
        self,
        session,
        *,
        tool: RegisteredTool,
        value: BaseModel,
        workspace_id: str,
    ) -> tuple[dict[str, Any], tuple[ResourceBinding, ...]]:
        exact_ref = (tool.spec.name, tool.spec.version)
        if exact_ref == (
            DATA_SOURCE_CREATE_TOOL.spec.name,
            DATA_SOURCE_CREATE_TOOL.spec.version,
        ) and isinstance(value, CreateDataSourceToolInput):
            return data_source_create_safe_summary(value), ()
        if exact_ref == (
            MATCHING_CREATE_TOOL.spec.name,
            MATCHING_CREATE_TOOL.spec.version,
        ) and isinstance(value, CreateMatchToolInput):
            service = MatchingService(
                MatchingRepository(session),
                JobRepository(session),
                ResumeRepository(session),
                session,
            )
            try:
                preparation = await service.prepare_bound_resume_match(
                    workspace_id=workspace_id,
                    target_job_id=value.target_job_id,
                    resume_id=value.resume_id,
                )
            except JobNotFoundError as error:
                raise ToolActionPortError(
                    "MATCH_JOB_NOT_AVAILABLE",
                    "The target Job has no published version available for matching",
                ) from error
            except ResumeNotFoundError as error:
                raise ToolActionPortError(
                    "MATCH_RESUME_NOT_AVAILABLE",
                    "The Resume has no successful parse run available for matching",
                ) from error
            summary = matching_create_safe_summary(preparation)
            return (
                summary,
                matching_create_resource_bindings(preparation, summary),
            )
        if exact_ref == (
            EMERGING_ANALYZE_TOOL.spec.name,
            EMERGING_ANALYZE_TOOL.spec.version,
        ) and isinstance(value, EmergingAnalyzeToolInput):
            repository = EmergingRoleDiscoveryRepository(session)
            listings = await repository.list_listings()
            await session.rollback()
            # O(n^2) CPU 密集计算，放线程池避免阻塞事件循环
            result = await asyncio.to_thread(
                run_discovery,
                listings,
                novelty_threshold=(
                    value.novelty_threshold
                    if value.novelty_threshold is not None
                    else DEFAULT_NOVELTY_THRESHOLD
                ),
                min_cluster_members=(
                    value.min_cluster_members
                    if value.min_cluster_members is not None
                    else DEFAULT_MIN_CLUSTER_MEMBERS
                ),
            )
            summary = emerging_analyze_safe_summary(result)
            return summary, emerging_analyze_resource_bindings(result, listings)
        if exact_ref == (
            JOB_POSTINGS_IMPORT_TOOL.spec.name,
            JOB_POSTINGS_IMPORT_TOOL.spec.version,
        ) and isinstance(value, ImportJobPostingsToolInput):
            source = await session.scalar(
                select(DataSource).where(DataSource.source_id == value.source_id)
            )
            if source is None:
                raise ToolActionPortError(
                    "IMPORT_SOURCE_NOT_AVAILABLE",
                    "The requested Workspace data source is unavailable",
                )
            summary = job_postings_import_safe_summary(
                value,
                source_id=source.source_id,
                source_name=source.name,
                source_type=source.source_type,
                trust_level=source.trust_level,
                source_status=source.status,
                source_updated_at=source.updated_at,
            )
            return summary, job_postings_import_resource_bindings(summary)
        if exact_ref == (
            JOB_GRAPH_GENERATE_TOOL.spec.name,
            JOB_GRAPH_GENERATE_TOOL.spec.version,
        ) and isinstance(value, GenerateJobGraphToolInput):
            detail = await JobRepository(session).get_published_version_detail(
                value.job_id,
                for_update=False,
            )
            if detail is None:
                raise ToolActionPortError(
                    "JOB_GRAPH_SOURCE_NOT_AVAILABLE",
                    "The requested Job has no published version available",
                )
            summary = job_graph_generate_safe_summary(detail)
            return summary, job_graph_generate_resource_bindings(detail, summary)
        raise ToolActionPortError(
            "TOOL_ACTION_UNSUPPORTED",
            "The persistent Action runtime does not support this Tool",
        )

    async def execute(
        self,
        pending: AgentPendingAction,
        decision_resume: AgentDecisionResume,
        *,
        context: ToolExecutionContext,
    ) -> ToolObservation:
        self._validate_context(context)
        async with self._session_factory() as session:
            set_workspace_scope(session, self._claim.workspace_id)
            try:
                locked = await self._lock_attempt(session, context=context)
                live = await self._lock_live_authorization(
                    session,
                    locked.run,
                    required=(),
                )
                repository = AgentActionRepository(session)
                action = await repository.get_action(
                    workspace_id=context.workspace_id,
                    action_id=pending.action_id,
                    for_update=True,
                )
                if action is None:
                    raise RuntimeError("Pending Agent ActionRequest is unavailable")
                invocation = await repository.get_invocation(
                    workspace_id=context.workspace_id,
                    invocation_id=action.invocation_id,
                    for_update=True,
                )
                decision = await repository.get_current_decision(
                    workspace_id=context.workspace_id,
                    action_id=action.action_id,
                    for_update=True,
                )
                if invocation is None or decision is None:
                    raise RuntimeError("Approved Agent Action is incomplete")
                _, payload = validate_persisted_tool_action(invocation, action)
                self._validate_execution_binding(
                    pending,
                    decision_resume,
                    invocation=invocation,
                    action=action,
                    decision=decision,
                )
                contract = _validated_decision_contract(decision, action)
                receipt = await repository.get_receipt(
                    workspace_id=context.workspace_id,
                    action_id=action.action_id,
                    for_update=True,
                )
                if receipt is not None:
                    _validate_receipt_action_status(action, receipt)
                    try:
                        observation = _receipt_observation(invocation, receipt)
                    except AgentToolReceiptOutputIntegrityError:
                        observation = _invalid_receipt_output_observation(invocation)
                    await session.rollback()
                    return observation

                if contract.outcome is DecisionOutcome.DENY:
                    if action.status != AgentActionStatus.DENIED.value:
                        raise RuntimeError(
                            "Denied Agent Decision has invalid Action state"
                        )
                    observation = ToolObservation(
                        call_id=invocation.call_id,
                        tool_name=invocation.tool_name,
                        tool_version=invocation.tool_version,
                        status=ObservationStatus.DENIED,
                        error_code="ACTION_DENIED",
                        message="The Human decision denied this Action",
                        input_digest=invocation.input_digest,
                    )
                    # ``rollback()`` expires ORM attributes.  Materialize the
                    # persistence-neutral result first so no synchronous lazy
                    # load can escape the AsyncSession greenlet boundary.
                    await session.rollback()
                    return observation

                missing = {
                    Permission.AGENT_RUN,
                    *payload.required_permissions,
                }.difference(live.permissions)
                if missing:
                    return await self._fail_execution(
                        session,
                        locked=locked,
                        repository=repository,
                        invocation=invocation,
                        action=action,
                        decision=decision,
                        context=context,
                        live=live,
                        error_code="TOOL_PERMISSION_MISSING",
                    )
                try:
                    authorized = decision_authorizes_execution(
                        contract,
                        DecisionCapabilities(enabled_sources=(DecisionSource.HUMAN,)),
                        expected_action_id=action.action_id,
                        expected_action_digest=action.action_digest,
                        current_workspace_authz_epoch=live.epoch,
                        current_time=locked.now,
                        live_validator=lambda candidate: _supervised_decision_is_live(
                            candidate,
                            decision=decision,
                            action=action,
                            supervision=locked.supervision,
                        ),
                    )
                except (AgentFoundationError, TypeError, ValueError):
                    authorized = False
                if not authorized:
                    return await self._fail_execution(
                        session,
                        locked=locked,
                        repository=repository,
                        invocation=invocation,
                        action=action,
                        decision=decision,
                        context=context,
                        live=live,
                        error_code="ACTION_DECISION_INVALID",
                    )
                exact_ref = (invocation.tool_name, invocation.tool_version)
                if exact_ref == (
                    DATA_SOURCE_CREATE_TOOL.spec.name,
                    DATA_SOURCE_CREATE_TOOL.spec.version,
                ):
                    return await self._execute_data_source_create(
                        session,
                        locked=locked,
                        repository=repository,
                        invocation=invocation,
                        action=action,
                        decision=decision,
                        context=context,
                        live=live,
                    )
                if exact_ref == (
                    MATCHING_CREATE_TOOL.spec.name,
                    MATCHING_CREATE_TOOL.spec.version,
                ):
                    return await self._execute_matching_create(
                        session,
                        pending=pending,
                        decision_resume=decision_resume,
                        locked=locked,
                        repository=repository,
                        invocation=invocation,
                        action=action,
                        decision=decision,
                        context=context,
                        live=live,
                    )
                if exact_ref == (
                    EMERGING_ANALYZE_TOOL.spec.name,
                    EMERGING_ANALYZE_TOOL.spec.version,
                ):
                    return await self._execute_emerging_analyze(
                        session,
                        pending=pending,
                        decision_resume=decision_resume,
                        locked=locked,
                        repository=repository,
                        invocation=invocation,
                        action=action,
                        decision=decision,
                        context=context,
                        live=live,
                    )
                if exact_ref == (
                    JOB_POSTINGS_IMPORT_TOOL.spec.name,
                    JOB_POSTINGS_IMPORT_TOOL.spec.version,
                ):
                    return await self._execute_job_postings_import(
                        session,
                        locked=locked,
                        repository=repository,
                        invocation=invocation,
                        action=action,
                        decision=decision,
                        context=context,
                        live=live,
                    )
                if exact_ref == (
                    JOB_GRAPH_GENERATE_TOOL.spec.name,
                    JOB_GRAPH_GENERATE_TOOL.spec.version,
                ):
                    return await self._execute_job_graph_generate(
                        session,
                        locked=locked,
                        repository=repository,
                        invocation=invocation,
                        action=action,
                        decision=decision,
                        context=context,
                        live=live,
                    )
                raise RuntimeError("Approved Agent Action Tool is unsupported")
            except BaseException:
                await session.rollback()
                raise

    async def _execute_data_source_create(
        self,
        session,
        *,
        locked: _LockedAttempt,
        repository: AgentActionRepository,
        invocation: AgentToolInvocation,
        action: AgentActionRequest,
        decision: AgentActionDecision,
        context: ToolExecutionContext,
        live: _LiveAuthorization,
    ) -> ToolObservation:
        if (
            invocation.tool_name != DATA_SOURCE_CREATE_TOOL.spec.name
            or invocation.tool_version != DATA_SOURCE_CREATE_TOOL.spec.version
            or invocation.tool_spec_digest != DATA_SOURCE_CREATE_TOOL.spec.digest
        ):
            raise RuntimeError("Persisted Agent Tool spec binding changed")
        value, _ = validate_data_source_create_action(invocation, action)
        if action.status != AgentActionStatus.APPROVED.value:
            raise RuntimeError("Approved Agent Decision has invalid Action state")

        action.status = AgentActionStatus.EXECUTING.value
        action.row_version += 1
        action.updated_at = locked.now
        try:
            async with session.begin_nested():
                service = DataSourceService(DataSourceRepository(session), session)
                result = await service.create_in_transaction(
                    CreateDataSourceCommand(
                        name=value.name,
                        source_type=value.source_type,
                        base_url=(
                            str(value.base_url) if value.base_url is not None else None
                        ),
                        license=value.license,
                        trust_level=value.trust_level,
                        description=value.description,
                    )
                )
                output_model = CreateDataSourceToolOutput(
                    source_id=result.source_id,
                    name=result.name,
                    source_type=result.source_type,
                    base_url=result.base_url,
                    license=result.license,
                    trust_level=result.trust_level,
                    description=result.description,
                    status=result.status,
                )
                output = output_model.model_dump(mode="json")
        except IntegrityError:
            return await self._fail_execution(
                session,
                locked=locked,
                repository=repository,
                invocation=invocation,
                action=action,
                decision=decision,
                context=context,
                live=live,
                error_code="DATA_SOURCE_ALREADY_EXISTS",
            )
        except (TypeError, ValueError):
            return await self._fail_execution(
                session,
                locked=locked,
                repository=repository,
                invocation=invocation,
                action=action,
                decision=decision,
                context=context,
                live=live,
                error_code="TOOL_OUTPUT_INVALID",
            )

        return await self._succeed_execution(
            session,
            locked=locked,
            repository=repository,
            invocation=invocation,
            action=action,
            decision=decision,
            context=context,
            live=live,
            output=output,
        )

    async def _execute_matching_create(
        self,
        session,
        *,
        pending: AgentPendingAction,
        decision_resume: AgentDecisionResume,
        locked: _LockedAttempt,
        repository: AgentActionRepository,
        invocation: AgentToolInvocation,
        action: AgentActionRequest,
        decision: AgentActionDecision,
        context: ToolExecutionContext,
        live: _LiveAuthorization,
    ) -> ToolObservation:
        value, _, resources = validate_matching_create_action(invocation, action)
        if action.status != AgentActionStatus.APPROVED.value:
            raise RuntimeError("Approved Agent Decision has invalid Action state")

        service = MatchingService(
            MatchingRepository(session),
            JobRepository(session),
            ResumeRepository(session),
            session,
        )
        preparation = None
        preparation_error: str | None = None
        try:
            preparation = await service.prepare_bound_resume_match(
                workspace_id=locked.run.workspace_id,
                target_job_id=value.target_job_id,
                resume_id=value.resume_id,
                job_version_id=resources.job_version_id,
                resume_parse_run_id=resources.resume_parse_run_id,
                for_update=False,
            )
        except (JobNotFoundError, ResumeNotFoundError):
            preparation_error = "MATCH_RESOURCE_CHANGED"
        except (TypeError, ValueError):
            preparation_error = "TOOL_OUTPUT_INVALID"
        finally:
            # ``prepare_bound_resume_match`` also rolls back immediately before
            # its model call. This covers failures raised during the read phase.
            await session.rollback()

        reloaded = await self._relock_approved_execution(
            session,
            pending=pending,
            decision_resume=decision_resume,
            context=context,
        )
        if reloaded.replay is not None:
            await session.rollback()
            return reloaded.replay
        if reloaded.error_code is not None:
            return await self._fail_execution(
                session,
                locked=reloaded.locked,
                repository=reloaded.repository,
                invocation=reloaded.invocation,
                action=reloaded.action,
                decision=reloaded.decision,
                context=context,
                live=reloaded.live,
                error_code=reloaded.error_code,
            )
        if preparation_error is not None or preparation is None:
            return await self._fail_execution(
                session,
                locked=reloaded.locked,
                repository=reloaded.repository,
                invocation=reloaded.invocation,
                action=reloaded.action,
                decision=reloaded.decision,
                context=context,
                live=reloaded.live,
                error_code=preparation_error or "TOOL_OUTPUT_INVALID",
            )

        try:
            current_value, _, current_resources = validate_matching_create_action(
                reloaded.invocation,
                reloaded.action,
            )
            summary = matching_create_safe_summary(preparation)
            inputs_unchanged = await service.bound_resume_match_inputs_unchanged(
                preparation
            )
            if (
                current_value != value
                or current_resources != resources
                or not inputs_unchanged
                or not validate_preparation_against_resources(
                    preparation,
                    resources,
                    summary,
                )
            ):
                raise _MatchingResourceChangedError

            reloaded.action.status = AgentActionStatus.EXECUTING.value
            reloaded.action.row_version += 1
            reloaded.action.updated_at = reloaded.locked.now
            async with session.begin_nested():
                result = await service.persist_bound_resume_match(
                    preparation,
                    agent_action_id=reloaded.action.action_id,
                    origin_tool_name=MATCHING_CREATE_TOOL.spec.name,
                    origin_tool_version=MATCHING_CREATE_TOOL.spec.version,
                )
                output_model = matching_create_output(preparation, result)
                output = output_model.model_dump(mode="json")
        except (JobNotFoundError, ResumeNotFoundError, _MatchingResourceChangedError):
            return await self._fail_execution(
                session,
                locked=reloaded.locked,
                repository=reloaded.repository,
                invocation=reloaded.invocation,
                action=reloaded.action,
                decision=reloaded.decision,
                context=context,
                live=reloaded.live,
                error_code="MATCH_RESOURCE_CHANGED",
            )
        except BoundMatchConflictError:
            return await self._fail_execution(
                session,
                locked=reloaded.locked,
                repository=reloaded.repository,
                invocation=reloaded.invocation,
                action=reloaded.action,
                decision=reloaded.decision,
                context=context,
                live=reloaded.live,
                error_code="MATCH_RESULT_CONFLICT",
            )
        except IntegrityError:
            return await self._fail_execution(
                session,
                locked=reloaded.locked,
                repository=reloaded.repository,
                invocation=reloaded.invocation,
                action=reloaded.action,
                decision=reloaded.decision,
                context=context,
                live=reloaded.live,
                error_code="MATCH_RESULT_CONFLICT",
            )
        except (TypeError, ValueError):
            return await self._fail_execution(
                session,
                locked=reloaded.locked,
                repository=reloaded.repository,
                invocation=reloaded.invocation,
                action=reloaded.action,
                decision=reloaded.decision,
                context=context,
                live=reloaded.live,
                error_code="TOOL_OUTPUT_INVALID",
            )

        return await self._succeed_execution(
            session,
            locked=reloaded.locked,
            repository=reloaded.repository,
            invocation=reloaded.invocation,
            action=reloaded.action,
            decision=reloaded.decision,
            context=context,
            live=reloaded.live,
            output=output,
        )

    async def _execute_emerging_analyze(
        self,
        session,
        *,
        pending: AgentPendingAction,
        decision_resume: AgentDecisionResume,
        locked: _LockedAttempt,
        repository: AgentActionRepository,
        invocation: AgentToolInvocation,
        action: AgentActionRequest,
        decision: AgentActionDecision,
        context: ToolExecutionContext,
        live: _LiveAuthorization,
    ) -> ToolObservation:
        if (
            invocation.tool_name != EMERGING_ANALYZE_TOOL.spec.name
            or invocation.tool_version != EMERGING_ANALYZE_TOOL.spec.version
            or invocation.tool_spec_digest != EMERGING_ANALYZE_TOOL.spec.digest
        ):
            raise RuntimeError("Persisted Agent Tool spec binding changed")
        _, _, resources = validate_emerging_analyze_action(invocation, action)
        if action.status != AgentActionStatus.APPROVED.value:
            raise RuntimeError("Approved Agent Decision has invalid Action state")

        workspace_id = locked.run.workspace_id
        emerging_repository = EmergingRoleDiscoveryRepository(session)
        record = None
        output: dict[str, Any] | None = None
        analysis_error: str | None = None
        try:
            listings = await emerging_repository.list_listings()
            if (
                emerging_listed_snapshot_digest(listings)
                != resources.listed_content_hash
            ):
                analysis_error = "EMERGING_INPUT_CHANGED"
        finally:
            # ``listings`` is an immutable DTO snapshot. End every Run/Action,
            # authorization, and listing read lock before O(n^2) clustering.
            await session.rollback()

        if analysis_error is None:
            try:
                result = await asyncio.to_thread(
                    run_discovery,
                    listings,
                    novelty_threshold=resources.novelty_threshold,
                    min_cluster_members=resources.min_cluster_members,
                )
                if (
                    result.analysis_version != resources.analysis_version
                    or result.listed_count != resources.listed_count
                    or result.novel_count != resources.novel_count
                    or result.cluster_count != resources.cluster_count
                    or result.candidate_count != resources.candidate_count
                ):
                    raise _EmergingInputChangedError
                record = build_run_record(workspace_id, result)
                output_model = emerging_analyze_output(record)
                output = output_model.model_dump(mode="json")
            except _EmergingInputChangedError:
                analysis_error = "EMERGING_INPUT_CHANGED"
            except (TypeError, ValueError):
                analysis_error = "TOOL_OUTPUT_INVALID"

        reloaded = await self._relock_approved_execution(
            session,
            pending=pending,
            decision_resume=decision_resume,
            context=context,
        )
        if reloaded.replay is not None:
            await session.rollback()
            return reloaded.replay
        if reloaded.error_code is not None:
            return await self._fail_execution(
                session,
                locked=reloaded.locked,
                repository=reloaded.repository,
                invocation=reloaded.invocation,
                action=reloaded.action,
                decision=reloaded.decision,
                context=context,
                live=reloaded.live,
                error_code=reloaded.error_code,
            )
        if analysis_error is not None or record is None or output is None:
            return await self._fail_execution(
                session,
                locked=reloaded.locked,
                repository=reloaded.repository,
                invocation=reloaded.invocation,
                action=reloaded.action,
                decision=reloaded.decision,
                context=context,
                live=reloaded.live,
                error_code=analysis_error or "TOOL_OUTPUT_INVALID",
            )

        try:
            _, _, current_resources = validate_emerging_analyze_action(
                reloaded.invocation,
                reloaded.action,
            )
            current_listings = await emerging_repository.list_listings()
            if (
                current_resources != resources
                or emerging_listed_snapshot_digest(current_listings)
                != resources.listed_content_hash
            ):
                raise _EmergingInputChangedError
            reloaded.action.status = AgentActionStatus.EXECUTING.value
            reloaded.action.row_version += 1
            reloaded.action.updated_at = reloaded.locked.now
            async with session.begin_nested():
                await emerging_repository.add_run(record)
                await emerging_repository.flush()
        except _EmergingInputChangedError:
            return await self._fail_execution(
                session,
                locked=reloaded.locked,
                repository=reloaded.repository,
                invocation=reloaded.invocation,
                action=reloaded.action,
                decision=reloaded.decision,
                context=context,
                live=reloaded.live,
                error_code="EMERGING_INPUT_CHANGED",
            )
        except IntegrityError:
            return await self._fail_execution(
                session,
                locked=reloaded.locked,
                repository=reloaded.repository,
                invocation=reloaded.invocation,
                action=reloaded.action,
                decision=reloaded.decision,
                context=context,
                live=reloaded.live,
                error_code="EMERGING_RESULT_CONFLICT",
            )

        return await self._succeed_execution(
            session,
            locked=reloaded.locked,
            repository=reloaded.repository,
            invocation=reloaded.invocation,
            action=reloaded.action,
            decision=reloaded.decision,
            context=context,
            live=reloaded.live,
            output=output,
        )

    async def _execute_job_postings_import(
        self,
        session,
        *,
        locked: _LockedAttempt,
        repository: AgentActionRepository,
        invocation: AgentToolInvocation,
        action: AgentActionRequest,
        decision: AgentActionDecision,
        context: ToolExecutionContext,
        live: _LiveAuthorization,
    ) -> ToolObservation:
        value, _, resources = validate_job_postings_import_action(
            invocation,
            action,
        )
        if action.status != AgentActionStatus.APPROVED.value:
            raise RuntimeError("Approved Agent Decision has invalid Action state")

        source = await session.scalar(
            select(DataSource)
            .where(DataSource.source_id == value.source_id)
            .with_for_update()
        )
        if source is None:
            return await self._fail_execution(
                session,
                locked=locked,
                repository=repository,
                invocation=invocation,
                action=action,
                decision=decision,
                context=context,
                live=live,
                error_code="IMPORT_SOURCE_CHANGED",
            )
        current_summary = job_postings_import_safe_summary(
            value,
            source_id=source.source_id,
            source_name=source.name,
            source_type=source.source_type,
            trust_level=source.trust_level,
            source_status=source.status,
            source_updated_at=source.updated_at,
        )
        try:
            source_valid = validate_current_import_source(
                value,
                resources,
                current_summary,
            )
        except (TypeError, ValueError):
            source_valid = False
        if not source_valid:
            return await self._fail_execution(
                session,
                locked=locked,
                repository=repository,
                invocation=invocation,
                action=action,
                decision=decision,
                context=context,
                live=live,
                error_code="IMPORT_SOURCE_CHANGED",
            )

        action.status = AgentActionStatus.EXECUTING.value
        action.row_version += 1
        action.updated_at = locked.now
        try:
            async with session.begin_nested():
                service = ImportService(
                    ImportTaskRepository(session),
                    session,
                    JobPostingCleaner(),
                )
                result = await service.create_job_postings_import_in_transaction(
                    ImportJobPostingsCommand(
                        source_id=value.source_id,
                        items=[
                            RawJobPostingCommand(
                                external_id=resolved_external_id(item),
                                title=None,
                                company=item.company,
                                location=None,
                                raw_text=item.raw_jd,
                                url=(str(item.url) if item.url is not None else None),
                                published_at=item.published_at,
                            )
                            for item in value.items
                        ],
                    )
                )
                output = ImportJobPostingsToolOutput(
                    task_id=result.task_id,
                    status=result.status,
                    accepted_count=result.accepted_count,
                    rejected_count=result.rejected_count,
                    submitted_count=len(value.items),
                ).model_dump(mode="json")
        except SourceNotFoundError:
            return await self._fail_execution(
                session,
                locked=locked,
                repository=repository,
                invocation=invocation,
                action=action,
                decision=decision,
                context=context,
                live=live,
                error_code="IMPORT_SOURCE_CHANGED",
            )
        except IntegrityError:
            return await self._fail_execution(
                session,
                locked=locked,
                repository=repository,
                invocation=invocation,
                action=action,
                decision=decision,
                context=context,
                live=live,
                error_code="IMPORT_CONFLICT",
            )
        except (TypeError, ValueError):
            return await self._fail_execution(
                session,
                locked=locked,
                repository=repository,
                invocation=invocation,
                action=action,
                decision=decision,
                context=context,
                live=live,
                error_code="TOOL_OUTPUT_INVALID",
            )

        return await self._succeed_execution(
            session,
            locked=locked,
            repository=repository,
            invocation=invocation,
            action=action,
            decision=decision,
            context=context,
            live=live,
            output=output,
        )

    async def _execute_job_graph_generate(
        self,
        session,
        *,
        locked: _LockedAttempt,
        repository: AgentActionRepository,
        invocation: AgentToolInvocation,
        action: AgentActionRequest,
        decision: AgentActionDecision,
        context: ToolExecutionContext,
        live: _LiveAuthorization,
    ) -> ToolObservation:
        value, _, resources = validate_job_graph_generate_action(
            invocation,
            action,
        )
        if action.status != AgentActionStatus.APPROVED.value:
            raise RuntimeError("Approved Agent Decision has invalid Action state")

        detail = await JobRepository(session).get_published_version_detail(
            value.job_id,
            for_update=True,
        )
        source_valid = False
        if detail is not None:
            try:
                source_valid = validate_current_job_graph_source(
                    detail,
                    resources,
                    action.safe_summary,
                )
            except (TypeError, ValueError):
                source_valid = False
        if detail is None or not source_valid:
            return await self._fail_execution(
                session,
                locked=locked,
                repository=repository,
                invocation=invocation,
                action=action,
                decision=decision,
                context=context,
                live=live,
                error_code="JOB_GRAPH_SOURCE_CHANGED",
            )

        action.status = AgentActionStatus.EXECUTING.value
        action.row_version += 1
        action.updated_at = locked.now
        try:
            async with session.begin_nested():
                event = OutboxRepository(session).enqueue_job_published(
                    job_id=value.job_id,
                    job_version_id=resources.job_version_id,
                )
                await session.flush()
                output = GenerateJobGraphToolOutput(
                    event_id=event.event_id,
                    job_id=value.job_id,
                    job_version_id=resources.job_version_id,
                ).model_dump(mode="json")
        except IntegrityError:
            return await self._fail_execution(
                session,
                locked=locked,
                repository=repository,
                invocation=invocation,
                action=action,
                decision=decision,
                context=context,
                live=live,
                error_code="JOB_GRAPH_REQUEST_CONFLICT",
            )
        except (TypeError, ValueError):
            return await self._fail_execution(
                session,
                locked=locked,
                repository=repository,
                invocation=invocation,
                action=action,
                decision=decision,
                context=context,
                live=live,
                error_code="TOOL_OUTPUT_INVALID",
            )

        return await self._succeed_execution(
            session,
            locked=locked,
            repository=repository,
            invocation=invocation,
            action=action,
            decision=decision,
            context=context,
            live=live,
            output=output,
        )

    async def _succeed_execution(
        self,
        session,
        *,
        locked: _LockedAttempt,
        repository: AgentActionRepository,
        invocation: AgentToolInvocation,
        action: AgentActionRequest,
        decision: AgentActionDecision,
        context: ToolExecutionContext,
        live: _LiveAuthorization,
        output: dict[str, Any],
    ) -> ToolObservation:
        receipt = AgentToolReceipt(
            receipt_id=_new_id("agrcpt"),
            workspace_id=locked.run.workspace_id,
            run_id=locked.run.run_id,
            invocation_id=invocation.invocation_id,
            action_id=action.action_id,
            decision_id=decision.decision_id,
            status=AgentToolReceiptStatus.SUCCEEDED.value,
            output=output,
            output_digest=tool_output_digest(output),
            error_code=None,
            authorization_snapshot=_receipt_authorization(context, live),
            attempt_count=self._claim.attempt_count,
            worker_id=self._claim.worker_id,
            idempotency_key=f"action:{action.action_id}:decision:{decision.decision_id}",
            created_at=locked.now,
            completed_at=locked.now,
        )
        repository.add_receipt(receipt)
        action.status = AgentActionStatus.SUCCEEDED.value
        action.row_version += 1
        action.updated_at = locked.now
        await self._append_tool_event(
            session,
            locked=locked,
            action=action,
            decision=decision,
            receipt=receipt,
            event_type=AgentRunEventType.RUN_TOOL_SUCCEEDED,
        )
        await repository.flush()
        await session.commit()
        return _receipt_observation(invocation, receipt)

    async def _fail_execution(
        self,
        session,
        *,
        locked: _LockedAttempt,
        repository: AgentActionRepository,
        invocation: AgentToolInvocation,
        action: AgentActionRequest,
        decision: AgentActionDecision,
        context: ToolExecutionContext,
        live: _LiveAuthorization,
        error_code: str,
    ) -> ToolObservation:
        receipt = AgentToolReceipt(
            receipt_id=_new_id("agrcpt"),
            workspace_id=locked.run.workspace_id,
            run_id=locked.run.run_id,
            invocation_id=invocation.invocation_id,
            action_id=action.action_id,
            decision_id=decision.decision_id,
            status=AgentToolReceiptStatus.FAILED.value,
            output=None,
            output_digest=None,
            error_code=error_code,
            authorization_snapshot=_receipt_authorization(context, live),
            attempt_count=self._claim.attempt_count,
            worker_id=self._claim.worker_id,
            idempotency_key=f"action:{action.action_id}:decision:{decision.decision_id}",
            created_at=locked.now,
            completed_at=locked.now,
        )
        repository.add_receipt(receipt)
        action.status = (
            AgentActionStatus.INVALIDATED.value
            if error_code in {"ACTION_DECISION_INVALID", "TOOL_PERMISSION_MISSING"}
            else AgentActionStatus.FAILED.value
        )
        action.row_version += 1
        action.updated_at = locked.now
        await self._append_tool_event(
            session,
            locked=locked,
            action=action,
            decision=decision,
            receipt=receipt,
            event_type=AgentRunEventType.RUN_TOOL_FAILED,
        )
        await repository.flush()
        await session.commit()
        return _receipt_observation(invocation, receipt)

    async def _lock_attempt(
        self,
        session,
        *,
        context: ToolExecutionContext,
    ) -> _LockedAttempt:
        claim = self._claim
        run = await session.scalar(
            select(AgentRun)
            .where(
                AgentRun.workspace_id == claim.workspace_id,
                AgentRun.run_id == claim.run_id,
            )
            .with_for_update()
        )
        if run is None:
            raise RuntimeError("Agent Run disappeared during Tool execution")
        supervision = await session.scalar(
            select(AgentSupervisionSession)
            .where(
                AgentSupervisionSession.workspace_id == claim.workspace_id,
                AgentSupervisionSession.run_id == claim.run_id,
            )
            .with_for_update()
        )
        lease = await session.scalar(
            select(AgentRunLease)
            .where(
                AgentRunLease.workspace_id == claim.workspace_id,
                AgentRunLease.run_id == claim.run_id,
            )
            .with_for_update()
        )
        now = await session.scalar(select(func.clock_timestamp()))
        if supervision is None or lease is None or not isinstance(now, datetime):
            raise RuntimeError("Agent Tool execution fence is incomplete")
        if (
            run.session_id != claim.session_id
            or run.created_by_actor_id != context.actor_id
            or run.status != AgentRunStatus.RUNNING.value
            or supervision.status != AgentSupervisionStatus.ACTIVE.value
            or lease.locked_by != claim.worker_id
            or lease.attempt_count != claim.attempt_count
            or lease.locked_until is None
            or lease.locked_until <= now
        ):
            raise RuntimeError("Agent Tool execution lost its Run fence")
        return _LockedAttempt(run=run, supervision=supervision, lease=lease, now=now)

    async def _lock_live_authorization(
        self,
        session,
        run: AgentRun,
        *,
        required: tuple[Permission, ...],
    ) -> _LiveAuthorization:
        workspace = await session.scalar(
            select(Workspace)
            .where(
                Workspace.workspace_id == run.workspace_id,
                Workspace.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if workspace is None:
            permissions: tuple[Permission, ...] = ()
            epoch = 1
        elif run.created_by_actor_type == "development":
            allowed = (
                self._settings.environment == "development"
                and self._settings.auth_mode == "dev_auto_login"
                and run.created_by_actor_id == "dev:local"
                and run.workspace_id == self._settings.auth_dev_workspace_id
            )
            permissions = (
                permissions_for_role(
                    WorkspaceRole.OWNER,
                    reviewer_can_run_agent=False,
                )
                if allowed
                else ()
            )
            epoch = positive_timestamp_revision(workspace.updated_at)
        elif run.created_by_actor_type == "user":
            user = await session.scalar(
                select(User)
                .where(User.user_id == run.created_by_actor_id)
                .with_for_update()
            )
            membership = await session.scalar(
                select(WorkspaceMembership)
                .where(
                    WorkspaceMembership.workspace_id == run.workspace_id,
                    WorkspaceMembership.user_id == run.created_by_actor_id,
                )
                .with_for_update()
            )
            epoch = positive_timestamp_revision(
                workspace.updated_at,
                user.updated_at if user is not None else None,
                membership.updated_at if membership is not None else None,
            )
            permissions = ()
            if user is not None and user.status == "active" and membership is not None:
                try:
                    role = WorkspaceRole(membership.role)
                except ValueError:
                    pass
                else:
                    permissions = permissions_for_role(
                        role,
                        reviewer_can_run_agent=workspace.reviewer_can_run_agent,
                    )
        else:
            permissions = ()
            epoch = positive_timestamp_revision(workspace.updated_at)
        missing = set(required).difference(permissions)
        if missing:
            raise ToolActionPortError(
                "TOOL_PERMISSION_MISSING",
                "Current actor lacks the exact Tool permissions",
            )
        return _LiveAuthorization(permissions=permissions, epoch=epoch)

    async def _relock_approved_execution(
        self,
        session,
        *,
        pending: AgentPendingAction,
        decision_resume: AgentDecisionResume,
        context: ToolExecutionContext,
    ) -> _RelockedApprovedExecution:
        """Re-establish every execution fence after an external or CPU wait."""

        locked = await self._lock_attempt(session, context=context)
        live = await self._lock_live_authorization(
            session,
            locked.run,
            required=(),
        )
        repository = AgentActionRepository(session)
        action = await repository.get_action(
            workspace_id=context.workspace_id,
            action_id=pending.action_id,
            for_update=True,
        )
        if action is None:
            raise RuntimeError("Pending Agent ActionRequest is unavailable")
        invocation = await repository.get_invocation(
            workspace_id=context.workspace_id,
            invocation_id=action.invocation_id,
            for_update=True,
        )
        decision = await repository.get_current_decision(
            workspace_id=context.workspace_id,
            action_id=action.action_id,
            for_update=True,
        )
        if invocation is None or decision is None:
            raise RuntimeError("Approved Agent Action is incomplete")
        _, payload = validate_persisted_tool_action(invocation, action)
        self._validate_execution_binding(
            pending,
            decision_resume,
            invocation=invocation,
            action=action,
            decision=decision,
        )
        receipt = await repository.get_receipt(
            workspace_id=context.workspace_id,
            action_id=action.action_id,
            for_update=True,
        )
        if receipt is not None:
            _validate_receipt_action_status(action, receipt)
            try:
                replay = _receipt_observation(invocation, receipt)
            except AgentToolReceiptOutputIntegrityError:
                replay = _invalid_receipt_output_observation(invocation)
            return _RelockedApprovedExecution(
                locked=locked,
                live=live,
                repository=repository,
                invocation=invocation,
                action=action,
                decision=decision,
                replay=replay,
            )
        if action.status != AgentActionStatus.APPROVED.value:
            raise RuntimeError("Approved Agent Decision has invalid Action state")

        error_code: str | None = None
        missing = {
            Permission.AGENT_RUN,
            *payload.required_permissions,
        }.difference(live.permissions)
        if missing:
            error_code = "TOOL_PERMISSION_MISSING"
        else:
            try:
                contract = _validated_decision_contract(decision, action)
                authorized = decision_authorizes_execution(
                    contract,
                    DecisionCapabilities(enabled_sources=(DecisionSource.HUMAN,)),
                    expected_action_id=action.action_id,
                    expected_action_digest=action.action_digest,
                    current_workspace_authz_epoch=live.epoch,
                    current_time=locked.now,
                    live_validator=lambda candidate: _supervised_decision_is_live(
                        candidate,
                        decision=decision,
                        action=action,
                        supervision=locked.supervision,
                    ),
                )
            except (AgentFoundationError, TypeError, ValueError):
                authorized = False
            if not authorized:
                error_code = "ACTION_DECISION_INVALID"

        return _RelockedApprovedExecution(
            locked=locked,
            live=live,
            repository=repository,
            invocation=invocation,
            action=action,
            decision=decision,
            error_code=error_code,
        )

    def _validate_context(self, context: ToolExecutionContext) -> None:
        if (
            context.workspace_id != self._claim.workspace_id
            or context.run_id != self._claim.run_id
        ):
            raise RuntimeError("Agent Tool context does not match its Run claim")

    @staticmethod
    def _validate_replayed_proposal(
        invocation: AgentToolInvocation,
        action: AgentActionRequest,
        *,
        tool: RegisteredTool,
        context: ToolExecutionContext,
        canonical_input: dict[str, Any],
        input_digest: str,
    ) -> None:
        if (
            invocation.workspace_id != context.workspace_id
            or invocation.run_id != context.run_id
            or invocation.actor_id != context.actor_id
            or invocation.tool_name != tool.spec.name
            or invocation.tool_version != tool.spec.version
            or invocation.tool_spec_digest != tool.spec.digest
            or invocation.canonical_input != canonical_input
            or invocation.input_digest != input_digest
            or invocation.purpose != context.purpose
            or action.input_digest != input_digest
        ):
            raise RuntimeError("Agent call_id was rebound to a different Action")
        payload = ActionDigestPayload.model_validate(action.action_payload)
        if action_digest(payload) != action.action_digest:
            raise RuntimeError("Persisted Agent Action digest is invalid")
        validate_persisted_tool_action(invocation, action)

    @staticmethod
    def _validate_execution_binding(
        pending: AgentPendingAction,
        resume: AgentDecisionResume,
        *,
        invocation: AgentToolInvocation,
        action: AgentActionRequest,
        decision: AgentActionDecision,
    ) -> None:
        if (
            pending.action_id != action.action_id
            or pending.action_version != action.action_version
            or pending.action_digest != action.action_digest
            or pending.invocation_id != invocation.invocation_id
            or pending.call_id != invocation.call_id
            or pending.tool_name != invocation.tool_name
            or pending.tool_version != invocation.tool_version
            or pending.input_digest != invocation.input_digest
            or resume.action_id != action.action_id
            or resume.action_version != action.action_version
            or resume.action_digest != action.action_digest
            or resume.decision_id != decision.decision_id
            or resume.outcome.value != decision.outcome
            or action.current_decision_id != decision.decision_id
        ):
            raise RuntimeError("Agent Decision resume binding is invalid")

    async def _append_tool_event(
        self,
        session,
        *,
        locked: _LockedAttempt,
        action: AgentActionRequest,
        decision: AgentActionDecision,
        receipt: AgentToolReceipt,
        event_type: AgentRunEventType,
    ) -> None:
        run = locked.run
        run.state_version += 1
        run.event_sequence += 1
        run.updated_at = locked.now
        event_id = _new_id("agevt")
        payload: dict[str, Any] = {
            "status": run.status,
            "revision": run.state_version,
            "action_id": action.action_id,
            "action_version": action.action_version,
            "decision_id": decision.decision_id,
            "receipt_id": receipt.receipt_id,
            "receipt_status": receipt.status,
        }
        if receipt.output_digest is not None:
            payload["output_digest"] = receipt.output_digest
        if receipt.error_code is not None:
            payload["error_code"] = receipt.error_code
        event_hash = agent_run_event_hash(
            event_id=event_id,
            workspace_id=run.workspace_id,
            run_id=run.run_id,
            session_id=run.session_id,
            supervision_session_id=locked.supervision.supervision_session_id,
            sequence=run.event_sequence,
            schema_version=_EVENT_SCHEMA_VERSION,
            event_type=event_type.value,
            actor_type="system",
            actor_id="agent-runtime",
            node="execute_action",
            request_id=None,
            payload=payload,
            previous_event_hash=run.last_event_hash,
            occurred_at=locked.now,
        )
        session.add(
            AgentRunEvent(
                event_id=event_id,
                workspace_id=run.workspace_id,
                run_id=run.run_id,
                session_id=run.session_id,
                supervision_session_id=locked.supervision.supervision_session_id,
                sequence=run.event_sequence,
                schema_version=_EVENT_SCHEMA_VERSION,
                event_type=event_type.value,
                actor_type="system",
                actor_id="agent-runtime",
                node="execute_action",
                request_id=None,
                payload=payload,
                previous_event_hash=run.last_event_hash,
                event_hash=event_hash,
                occurred_at=locked.now,
            )
        )
        run.last_event_hash = event_hash


def _pending_action(
    invocation: AgentToolInvocation,
    action: AgentActionRequest,
) -> AgentPendingAction:
    risk = action.action_payload.get("risk")
    risk_level = risk.get("effective_risk") if isinstance(risk, dict) else None
    if isinstance(risk_level, bool) or not isinstance(risk_level, int):
        raise RuntimeError("Persisted Agent Action risk is invalid")
    return AgentPendingAction(
        action_id=action.action_id,
        action_version=action.action_version,
        action_digest=action.action_digest,
        invocation_id=invocation.invocation_id,
        call_id=invocation.call_id,
        tool_name=invocation.tool_name,
        tool_version=invocation.tool_version,
        input_digest=invocation.input_digest,
        risk_level=risk_level,
        summary=dict(action.safe_summary),
    )


def _receipt_observation(
    invocation: AgentToolInvocation,
    receipt: AgentToolReceipt,
) -> ToolObservation:
    if receipt.status == AgentToolReceiptStatus.SUCCEEDED.value:
        if receipt.output is None or receipt.output_digest != tool_output_digest(
            receipt.output
        ):
            raise AgentToolReceiptOutputIntegrityError(
                "Agent Tool Receipt output digest is invalid"
            )
        exact_ref = (invocation.tool_name, invocation.tool_version)
        if exact_ref == (
            DATA_SOURCE_CREATE_TOOL.spec.name,
            DATA_SOURCE_CREATE_TOOL.spec.version,
        ):
            output = CreateDataSourceToolOutput.model_validate(receipt.output)
        elif exact_ref == (
            MATCHING_CREATE_TOOL.spec.name,
            MATCHING_CREATE_TOOL.spec.version,
        ):
            output = CreateMatchToolOutput.model_validate(receipt.output)
        elif exact_ref == (
            EMERGING_ANALYZE_TOOL.spec.name,
            EMERGING_ANALYZE_TOOL.spec.version,
        ):
            output = EmergingAnalyzeToolOutput.model_validate(receipt.output)
        elif exact_ref == (
            JOB_POSTINGS_IMPORT_TOOL.spec.name,
            JOB_POSTINGS_IMPORT_TOOL.spec.version,
        ):
            output = ImportJobPostingsToolOutput.model_validate(receipt.output)
        elif exact_ref == (
            JOB_GRAPH_GENERATE_TOOL.spec.name,
            JOB_GRAPH_GENERATE_TOOL.spec.version,
        ):
            output = GenerateJobGraphToolOutput.model_validate(receipt.output)
        else:
            raise RuntimeError("Agent Tool Receipt references an unsupported Tool")
        return ToolObservation(
            call_id=invocation.call_id,
            tool_name=invocation.tool_name,
            tool_version=invocation.tool_version,
            status=ObservationStatus.SUCCEEDED,
            output=output.model_dump(mode="json"),
            input_digest=invocation.input_digest,
        )
    if receipt.status != AgentToolReceiptStatus.FAILED.value or not receipt.error_code:
        raise RuntimeError("Agent Tool Receipt status is invalid")
    return ToolObservation(
        call_id=invocation.call_id,
        tool_name=invocation.tool_name,
        tool_version=invocation.tool_version,
        status=ObservationStatus.FAILED,
        error_code=receipt.error_code,
        message="The approved Tool execution failed",
        input_digest=invocation.input_digest,
    )


def _invalid_receipt_output_observation(
    invocation: AgentToolInvocation,
) -> ToolObservation:
    """Fail closed without rewriting an immutable, audit-relevant Receipt."""

    return ToolObservation(
        call_id=invocation.call_id,
        tool_name=invocation.tool_name,
        tool_version=invocation.tool_version,
        status=ObservationStatus.FAILED,
        error_code="TOOL_OUTPUT_INVALID",
        message="The persisted Tool output failed its integrity check",
        input_digest=invocation.input_digest,
    )


def _validate_receipt_action_status(
    action: AgentActionRequest,
    receipt: AgentToolReceipt,
) -> None:
    if receipt.status == AgentToolReceiptStatus.SUCCEEDED.value:
        expected = AgentActionStatus.SUCCEEDED.value
    elif receipt.error_code in {"ACTION_DECISION_INVALID", "TOOL_PERMISSION_MISSING"}:
        expected = AgentActionStatus.INVALIDATED.value
    else:
        expected = AgentActionStatus.FAILED.value
    if action.status != expected:
        raise RuntimeError("Agent Tool Receipt does not match Action status")


def _validated_decision_contract(
    decision: AgentActionDecision,
    action: AgentActionRequest,
) -> ActionDecisionContract:
    try:
        contract = validate_persisted_action_decision(decision, action)
    except RuntimeError as error:
        raise RuntimeError("Persisted Agent Decision contract is invalid") from error
    if decision.source != DecisionSource.HUMAN.value:
        raise RuntimeError("Persisted Agent Decision columns violate its contract")
    return contract


def _supervised_decision_is_live(
    candidate: ActionDecisionContract,
    *,
    decision: AgentActionDecision,
    action: AgentActionRequest,
    supervision: AgentSupervisionSession,
) -> bool:
    """执行前的活体校验：决策仍是 Action 的当前决策，且监督会话的决策边界没有前移。

    比对的是 ``decision_sequence`` 而不是 ``command_sequence``：pause / resume 这类
    运行控制命令只推进后者，不能让已批准但尚未执行的 Action 过期；只有新的决策落库
    或取消运行关闭挂起边界时，决策序号才前移并让旧决策失效。
    """

    return (
        decision.status == AgentDecisionStatus.CURRENT.value
        and action.current_decision_id == candidate.decision_id
        and supervision.decision_sequence == candidate.supervision_ref.revision
        and candidate.policy_ref.id == "agent_policy_ask_me"
        and candidate.policy_ref.revision == 1
    )


def _receipt_authorization(
    context: ToolExecutionContext,
    live: _LiveAuthorization,
) -> dict[str, Any]:
    return {
        "snapshot_ref": context.authorization_snapshot_ref.model_dump(mode="json"),
        "actor_id": context.actor_id,
        "workspace_id": context.workspace_id,
        "permissions": [item.value for item in live.permissions],
        "workspace_authz_epoch": live.epoch,
    }


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


def _is_supported_tool_value(tool: RegisteredTool, value: BaseModel) -> bool:
    exact_ref = (tool.spec.name, tool.spec.version)
    if exact_ref == (
        DATA_SOURCE_CREATE_TOOL.spec.name,
        DATA_SOURCE_CREATE_TOOL.spec.version,
    ):
        return tool.spec.digest == DATA_SOURCE_CREATE_TOOL.spec.digest and isinstance(
            value, CreateDataSourceToolInput
        )
    if exact_ref == (
        MATCHING_CREATE_TOOL.spec.name,
        MATCHING_CREATE_TOOL.spec.version,
    ):
        return tool.spec.digest == MATCHING_CREATE_TOOL.spec.digest and isinstance(
            value, CreateMatchToolInput
        )
    if exact_ref == (
        EMERGING_ANALYZE_TOOL.spec.name,
        EMERGING_ANALYZE_TOOL.spec.version,
    ):
        return tool.spec.digest == EMERGING_ANALYZE_TOOL.spec.digest and isinstance(
            value, EmergingAnalyzeToolInput
        )
    if exact_ref == (
        JOB_POSTINGS_IMPORT_TOOL.spec.name,
        JOB_POSTINGS_IMPORT_TOOL.spec.version,
    ):
        return tool.spec.digest == JOB_POSTINGS_IMPORT_TOOL.spec.digest and isinstance(
            value, ImportJobPostingsToolInput
        )
    if exact_ref == (
        JOB_GRAPH_GENERATE_TOOL.spec.name,
        JOB_GRAPH_GENERATE_TOOL.spec.version,
    ):
        return tool.spec.digest == JOB_GRAPH_GENERATE_TOOL.spec.digest and isinstance(
            value, GenerateJobGraphToolInput
        )
    return False


__all__ = ["PostgresToolActionPort"]
