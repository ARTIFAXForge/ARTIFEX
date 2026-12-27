from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from artifex.agent.control import (
    AgentModelOption,
    AgentRunConflictError,
    AgentRuntimeReadiness,
    CreateAgentRunCommand,
    CreateAgentSessionCommand,
    RunControlCommand,
    RunControlService,
)
from artifex.agent.action_runtime import PostgresToolActionPort
from artifex.agent.action_service import (
    AgentActionService,
    HumanActionDecisionCommand,
)
from artifex.agent.contracts import (
    AgentDecisionResume,
    DecisionOutcome,
    DecisionSource,
    ObservationStatus,
    ProposedToolCall,
    RiskLevel,
    SupervisionMode,
    ToolExecutionContext,
    VersionedRef,
)
from artifex.agent.permissions.admission import ToolAdmissionService
from artifex.agent.stream import AgentWorkspaceEventQueryService
from artifex.agent.tools.data_sources import DATA_SOURCE_CREATE_TOOL
from artifex.agent.tools.graphs import JOB_GRAPH_GENERATE_TOOL
from artifex.agent.tools.job_postings import JOB_POSTINGS_IMPORT_TOOL
from artifex.agent.tools.jobs import bind_job_search_tool
from artifex.agent.tools.matching import MATCHING_CREATE_TOOL
from artifex.agent.tools.execution import ToolCallPipeline
from artifex.agent.tools.registry import ToolRegistry
from artifex.core.settings import Settings
from artifex.core.reasoning import ReasoningEffort
from artifex.cleaning.resume import ResumeCleaningResult
from artifex.extraction.candidate_evidence import (
    CANDIDATE_EVIDENCE_BUILDER_VERSION,
    build_candidate_evidence_profile,
)
from artifex.extraction.resume import (
    ResumeExtractedSkill,
    ResumeExtractionOutcome,
    ResumeExtractionResult,
)
from artifex.identity.permissions import WorkspaceRole
from artifex.identity.types import WorkspaceContext
from artifex.ingestion.resume_worker import ResumeWorker
from artifex.identity.permissions import Permission
from artifex.matching.evidence_engine import MATCHING_ALGORITHM_VERSION
from artifex.matching.service import CreateMatchCommand, MatchingService
from artifex.models.agent import (
    AgentMessage,
    AgentNotification,
    AgentRun,
    AgentRunControlReceipt,
    AgentRunEvent,
    AgentRunLease,
    AgentRunStatus,
    AgentSession,
    AgentSupervisionSession,
    AgentWorkbenchPreference,
    AgentWorkspaceEventStream,
)
from artifex.models.agent_action import (
    AgentActionDecision,
    AgentActionRequest,
    AgentActionStatus,
    AgentToolInvocation,
    AgentToolReceipt,
    AgentToolReceiptStatus,
)
from artifex.models.base import (
    Base,
    DEFAULT_ORGANIZATION_ID,
    DEFAULT_WORKSPACE_ID,
)
from artifex.models.data_source import DataSource
from artifex.models.ecosystem_skill_candidate import (
    EcosystemSkillCandidate,
    EcosystemSkillCandidateEvidence,
    JobVersionSkillEcosystemEvidence,
)
from artifex.models.ecosystem_trend import EcosystemTrendEvidence
from artifex.models.evaluation import EvaluationAcceptanceRun
from artifex.models.extraction import Evidence, ExtractionRevision, ExtractionRun
from artifex.models.identity import Organization, User, Workspace
from artifex.models.import_task import (
    CleanedJobPosting,
    ImportTask,
    ImportTaskItem,
)
from artifex.models.job import (
    Job,
    JobResponsibility,
    JobScenario,
    JobSkillEvidence,
    JobVersion,
    JobVersionSource,
    JobVersionSkill,
)
from artifex.models.matching import MatchResult
from artifex.models.matching_evidence import (
    CandidateCapabilityClaim,
    CandidateEvidenceBuildRun,
    CandidateExperienceEpisode,
    JobMatchRequirement,
    JobSuccessProfileBuildRun,
    MatchRequirementAssessment,
    EvidenceBuildStatus,
)
from artifex.models.occupation_field import OccupationField
from artifex.models.graph_projection import GraphProjectionState
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.resume import (
    Resume,
    ResumeJobSkillMapping,
    ResumeParseRun,
    ResumeReview,
    ResumeRunSkill,
    ResumeSkill,
    ResumeSkillReviewCandidate,
)
from artifex.models.skill import Skill, SkillAlias
from artifex.models.source_discovery import (
    CrawlProfile,
    CrawlRun,
    DataSourceEndpoint,
    JobCandidate,
)
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.agent import (
    AgentAttemptOutcome,
    AgentControlRepository,
    AgentRunLeaseRepository,
)
from artifex.storage.postgres.agent_actions import AgentActionRepository
from artifex.storage.postgres.jobs import JobRepository
from artifex.storage.postgres.matching import MatchingRepository
from artifex.storage.postgres.resumes import ResumeParseClaim, ResumeRepository


_RUN_POSTGRES_INTEGRATION = "ARTIFEX_RUN_POSTGRES_INTEGRATION"
_TEST_TABLES = (
    User.__table__,
    Organization.__table__,
    Workspace.__table__,
    AgentWorkspaceEventStream.__table__,
    AgentSession.__table__,
    AgentRun.__table__,
    AgentRunLease.__table__,
    AgentSupervisionSession.__table__,
    AgentToolInvocation.__table__,
    AgentActionRequest.__table__,
    AgentActionDecision.__table__,
    AgentToolReceipt.__table__,
    DataSource.__table__,
    DataSourceEndpoint.__table__,
    CrawlProfile.__table__,
    CrawlRun.__table__,
    ImportTask.__table__,
    JobCandidate.__table__,
    RawJobPosting.__table__,
    CleanedJobPosting.__table__,
    ImportTaskItem.__table__,
    ExtractionRun.__table__,
    Evidence.__table__,
    ExtractionRevision.__table__,
    OccupationField.__table__,
    Skill.__table__,
    SkillAlias.__table__,
    Job.__table__,
    JobVersion.__table__,
    JobVersionSource.__table__,
    JobResponsibility.__table__,
    JobScenario.__table__,
    JobVersionSkill.__table__,
    JobSkillEvidence.__table__,
    EcosystemTrendEvidence.__table__,
    EcosystemSkillCandidate.__table__,
    EcosystemSkillCandidateEvidence.__table__,
    JobVersionSkillEcosystemEvidence.__table__,
    Resume.__table__,
    ResumeParseRun.__table__,
    ResumeReview.__table__,
    ResumeSkill.__table__,
    ResumeSkillReviewCandidate.__table__,
    ResumeRunSkill.__table__,
    ResumeJobSkillMapping.__table__,
    CandidateEvidenceBuildRun.__table__,
    CandidateExperienceEpisode.__table__,
    CandidateCapabilityClaim.__table__,
    JobSuccessProfileBuildRun.__table__,
    JobMatchRequirement.__table__,
    MatchResult.__table__,
    MatchRequirementAssessment.__table__,
    AgentMessage.__table__,
    AgentRunEvent.__table__,
    AgentRunControlReceipt.__table__,
    AgentWorkbenchPreference.__table__,
    AgentNotification.__table__,
    EvaluationAcceptanceRun.__table__,
)
_TEST_READINESS = AgentRuntimeReadiness(
    worker_ready=True,
    checkpointer_ready=True,
    run_lease_ready=True,
)


def _postgres_test_settings() -> Settings:
    if os.environ.get(_RUN_POSTGRES_INTEGRATION) != "1":
        pytest.skip(f"set {_RUN_POSTGRES_INTEGRATION}=1 with an isolated test database")
    settings = Settings()
    if settings.environment.casefold() in {"prod", "production"}:
        pytest.fail("Integration tests refuse a production environment")
    database = (
        settings.mysql_db
        if settings.db_dialect == "mysql"
        else settings.postgres_db
    )
    if "test" not in database.casefold():
        pytest.fail("Integration tests require the isolated database name to contain 'test'")
    return settings


async def _set_search_path(
    bind: AsyncConnection | AsyncSession,
    quoted_schema: str | None,
) -> None:
    if not quoted_schema:
        return
    dialect = getattr(getattr(bind, "dialect", None), "name", None)
    if dialect is None:
        dialect = bind.get_bind().dialect.name
    if dialect == "mysql":
        return
    await bind.execute(text(f"SET LOCAL search_path TO {quoted_schema}, public"))


async def _install_agent_event_stream_trigger(connection: AsyncConnection) -> None:
    await connection.execute(
        text(
            """
            CREATE FUNCTION assign_agent_workspace_stream_sequence()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                INSERT INTO agent_workspace_event_streams (
                    workspace_id, head_sequence, created_at, updated_at
                ) VALUES (
                    NEW.workspace_id, 0, clock_timestamp(), clock_timestamp()
                )
                ON CONFLICT (workspace_id) DO NOTHING;

                UPDATE agent_workspace_event_streams
                SET head_sequence = head_sequence + 1,
                    updated_at = clock_timestamp()
                WHERE workspace_id = NEW.workspace_id
                RETURNING head_sequence INTO NEW.stream_sequence;
                RETURN NEW;
            END;
            $$;
            """
        )
    )
    await connection.execute(
        text(
            """
            CREATE TRIGGER trg_agent_run_events_workspace_stream_sequence
            BEFORE INSERT ON agent_run_events
            FOR EACH ROW
            EXECUTE FUNCTION assign_agent_workspace_stream_sequence()
            """
        )
    )


async def _reset_mysql_tables(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        for table in _TEST_TABLES:
            await connection.execute(text(f"TRUNCATE TABLE `{table.name}`"))
        await connection.execute(text("SET FOREIGN_KEY_CHECKS=1"))


async def _seed_default_tenant(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.execute(
            Organization.__table__.insert().values(
                organization_id=DEFAULT_ORGANIZATION_ID,
                name="ARTIFEX",
                slug="default",
            )
        )
        await connection.execute(
            Workspace.__table__.insert().values(
                workspace_id=DEFAULT_WORKSPACE_ID,
                organization_id=DEFAULT_ORGANIZATION_ID,
                name="Default Workspace",
                slug="default",
            )
        )


@asynccontextmanager
async def _isolated_postgres() -> AsyncIterator[tuple[AsyncEngine, str]]:
    engine = create_postgres_engine(_postgres_test_settings())
    if engine.dialect.name == "mysql":
        await _reset_mysql_tables(engine)
        try:
            await _seed_default_tenant(engine)
            yield engine, ""
        finally:
            await _reset_mysql_tables(engine)
            await engine.dispose()
        return
    schema = f"artifex_agent_test_{uuid4().hex}"
    quoted_schema = engine.dialect.identifier_preparer.quote(schema)
    created = False
    try:
        async with engine.begin() as connection:
            await connection.execute(text(f"CREATE SCHEMA {quoted_schema}"))
            created = True
            await connection.execute(
                text("CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public")
            )
            # Keep public out of the create_all lookup: otherwise an already
            # migrated public table makes SQLAlchemy skip the isolated copy.
            await connection.execute(text(f"SET LOCAL search_path TO {quoted_schema}"))
            await connection.run_sync(
                lambda sync_connection: Base.metadata.create_all(
                    sync_connection,
                    tables=list(_TEST_TABLES),
                )
            )
            await _set_search_path(connection, quoted_schema)
            await connection.execute(
                Organization.__table__.insert().values(
                    organization_id=DEFAULT_ORGANIZATION_ID,
                    name="ARTIFEX",
                    slug="default",
                )
            )
            await connection.execute(
                Workspace.__table__.insert().values(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    organization_id=DEFAULT_ORGANIZATION_ID,
                    name="Default Workspace",
                    slug="default",
                )
            )
            await _install_agent_event_stream_trigger(connection)
        yield engine, quoted_schema
    finally:
        if created:
            async with engine.begin() as connection:
                await connection.execute(
                    text(f"DROP SCHEMA IF EXISTS {quoted_schema} CASCADE")
                )
        await engine.dispose()


def _run_command(
    session_id: str,
    *,
    actor_type: str = "user",
    actor_id: str = "user_001",
    idempotency_key: str = "create-run-001",
) -> CreateAgentRunCommand:
    return CreateAgentRunCommand(
        workspace_id=DEFAULT_WORKSPACE_ID,
        actor_type=actor_type,
        actor_id=actor_id,
        session_id=session_id,
        idempotency_key=idempotency_key,
        workflow_name="person_job_matching",
        workflow_version="1",
        purpose="分析人岗匹配",
        mode=SupervisionMode.ASK_ME,
        user_message="请分析候选人与目标岗位",
        request_id="request_001",
    )


def _schema_bound_session_factory(factory, quoted_schema: str):
    @asynccontextmanager
    async def open_session() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            if quoted_schema and session.get_bind().dialect.name != "mysql":
                # The Action runtime deliberately rolls back before provider/CPU
                # waits. A session-level path keeps the isolated schema bound
                # across those transaction boundaries; reset it before pooling.
                await session.execute(
                    text(f"SET SESSION search_path TO {quoted_schema}, public")
                )
                await session.commit()
            try:
                yield session
            finally:
                await session.rollback()
                if quoted_schema and session.get_bind().dialect.name != "mysql":
                    await session.execute(text("RESET search_path"))
                    await session.commit()

    return open_session


def test_agent_run_bundle_and_wakeup_commit_atomically() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (engine, quoted_schema):
            factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            async with factory() as session:
                await _set_search_path(session, quoted_schema)
                service = RunControlService(
                    AgentControlRepository(session),
                    _TEST_READINESS,
                )
                created_session = await service.create_session(
                    CreateAgentSessionCommand(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        actor_type="user",
                        actor_id="user_001",
                        title="人岗匹配",
                    )
                )
                created_run = await service.create_run(
                    _run_command(created_session.session_id)
                )
                await session.commit()

            async with factory() as observer:
                await _set_search_path(observer, quoted_schema)
                assert (
                    await observer.scalar(select(func.count()).select_from(AgentRun))
                    == 1
                )
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(AgentSupervisionSession)
                    )
                    == 1
                )
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(AgentMessage)
                    )
                    == 1
                )
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(AgentRunEvent)
                    )
                    == 1
                )
                event = await observer.scalar(select(AgentRunEvent))
                stream = await observer.scalar(select(AgentWorkspaceEventStream))
                assert event is not None
                assert event.stream_sequence == 1
                assert stream is not None
                assert stream.head_sequence == 1
                created_run_row = await observer.get(AgentRun, created_run.run_id)
                assert created_run_row is not None
                assert created_run_row.next_attempt_at is not None

    asyncio.run(exercise())


def test_session_configuration_persists_across_guarded_multi_run_continuation() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (engine, quoted_schema):
            factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            async with factory() as session:
                await _set_search_path(session, quoted_schema)
                service = RunControlService(
                    AgentControlRepository(session),
                    _TEST_READINESS,
                    default_model="deepseek-chat",
                    available_models=(
                        AgentModelOption(
                            id="deepseek-chat",
                            label="DeepSeek Chat",
                            supported_reasoning_efforts=(ReasoningEffort.LOW,),
                        ),
                        AgentModelOption(
                            id="deepseek-reasoner",
                            label="DeepSeek Reasoner",
                            supported_reasoning_efforts=(ReasoningEffort.HIGH,),
                        ),
                    ),
                    default_reasoning_effort=ReasoningEffort.LOW,
                )
                created_session = await service.create_session(
                    CreateAgentSessionCommand(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        actor_type="user",
                        actor_id="user_001",
                        configuration={
                            "model": "deepseek-reasoner",
                            "reasoning_effort": "high",
                        },
                    )
                )
                first = await service.create_run(
                    _run_command(created_session.session_id)
                )
                with pytest.raises(AgentRunConflictError, match="已有进行中的 Run"):
                    await service.create_run(
                        _run_command(
                            created_session.session_id,
                            idempotency_key="create-run-002",
                        )
                    )

                await service.cancel(
                    RunControlCommand(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        actor_type="user",
                        actor_id="user_001",
                        run_id=first.run_id,
                        idempotency_key="cancel-run-001",
                    )
                )
                second = await service.create_run(
                    _run_command(
                        created_session.session_id,
                        idempotency_key="create-run-002",
                    )
                )
                configuration = await service.get_session_configuration(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    actor_type="user",
                    actor_id="user_001",
                    session_id=created_session.session_id,
                )
                history = await service.list_runs(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    actor_type="user",
                    actor_id="user_001",
                    session_id=created_session.session_id,
                    after_sequence=0,
                    limit=10,
                )
                await session.commit()

                assert first.effective_model == "deepseek-reasoner"
                assert second.effective_model == "deepseek-reasoner"
                assert second.effective_reasoning_effort is ReasoningEffort.HIGH
                assert configuration.revision == 1
                assert configuration.configuration.model == "deepseek-reasoner"
                assert [item.run_id for item in history.items] == [
                    first.run_id,
                    second.run_id,
                ]

            async with factory() as observer:
                await _set_search_path(observer, quoted_schema)
                messages = tuple(
                    (
                        await observer.scalars(
                            select(AgentMessage).order_by(AgentMessage.sequence)
                        )
                    ).all()
                )
                assert [message.sequence for message in messages] == [1, 2, 3]
                assert messages[0].content_schema_version == (
                    "artifex-agent-session-configuration/1.0"
                )
                assert messages[2].content["effective_model"] == ("deepseek-reasoner")

    asyncio.run(exercise())


def test_agent_run_bundle_and_wakeup_roll_back_together() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (engine, quoted_schema):
            factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            async with factory() as session:
                await _set_search_path(session, quoted_schema)
                service = RunControlService(
                    AgentControlRepository(session),
                    _TEST_READINESS,
                )
                created_session = await service.create_session(
                    CreateAgentSessionCommand(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        actor_type="user",
                        actor_id="user_001",
                    )
                )
                await service.create_run(_run_command(created_session.session_id))
                await session.rollback()

            async with factory() as observer:
                await _set_search_path(observer, quoted_schema)
                for model in (
                    AgentSession,
                    AgentRun,
                    AgentRunLease,
                    AgentSupervisionSession,
                    AgentMessage,
                    AgentRunEvent,
                    AgentWorkspaceEventStream,
                    AgentRunControlReceipt,
                ):
                    assert (
                        await observer.scalar(select(func.count()).select_from(model))
                        == 0
                    )

    asyncio.run(exercise())


def test_workspace_event_replay_filters_owners_but_advances_global_cursor() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (engine, quoted_schema):
            factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            created_run_ids: dict[str, str] = {}
            async with factory() as session:
                await _set_search_path(session, quoted_schema)
                service = RunControlService(
                    AgentControlRepository(session),
                    _TEST_READINESS,
                )
                for suffix in ("001", "002"):
                    actor_id = f"user_{suffix}"
                    created_session = await service.create_session(
                        CreateAgentSessionCommand(
                            workspace_id=DEFAULT_WORKSPACE_ID,
                            actor_type="user",
                            actor_id=actor_id,
                        )
                    )
                    created_run = await service.create_run(
                        _run_command(
                            created_session.session_id,
                            actor_id=actor_id,
                            idempotency_key=f"create-run-{suffix}",
                        )
                    )
                    created_run_ids[actor_id] = created_run.run_id
                await session.commit()

            async with factory() as observer:
                await _set_search_path(observer, quoted_schema)
                query = AgentWorkspaceEventQueryService(
                    AgentControlRepository(observer)
                )
                page = await query.list_events(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    actor_type="user",
                    actor_id="user_001",
                    after_sequence=0,
                    limit=100,
                )

                assert [item.run_id for item in page.items] == [
                    created_run_ids["user_001"]
                ]
                assert page.items[0].message is not None
                assert page.items[0].message.run_id == created_run_ids["user_001"]
                assert page.next_after_sequence == 2
                assert page.head_sequence == 2
                assert page.has_more is False

                hidden_page = await query.list_events(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    actor_type="user",
                    actor_id="user_002",
                    after_sequence=0,
                    limit=1,
                )
                assert hidden_page.items == ()
                assert hidden_page.next_after_sequence == 1
                assert hidden_page.has_more is True

                visible_page = await query.list_events(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    actor_type="user",
                    actor_id="user_002",
                    after_sequence=hidden_page.next_after_sequence,
                    limit=1,
                )
                assert [item.run_id for item in visible_page.items] == [
                    created_run_ids["user_002"]
                ]
                assert visible_page.next_after_sequence == 2
                assert visible_page.has_more is False

    asyncio.run(exercise())


def test_recovery_sweep_reconciles_exhausted_run_in_postgres() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (engine, quoted_schema):
            factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            async with factory() as session:
                await _set_search_path(session, quoted_schema)
                service = RunControlService(
                    AgentControlRepository(session),
                    _TEST_READINESS,
                )
                created_session = await service.create_session(
                    CreateAgentSessionCommand(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        actor_type="user",
                        actor_id="user_001",
                    )
                )
                created_run = await service.create_run(
                    _run_command(created_session.session_id)
                )
                run = await session.get(
                    AgentRun,
                    created_run.run_id,
                )
                lease = await session.get(
                    AgentRunLease,
                    created_run.run_id,
                )
                assert run is not None
                assert lease is not None
                crashed_at = datetime.now(UTC) - timedelta(minutes=2)
                run.status = AgentRunStatus.RUNNING.value
                run.recovery_count = 3
                run.next_attempt_at = crashed_at
                lease.locked_by = "crashed-worker"
                lease.attempt_count = 4
                lease.claimed_at = crashed_at
                lease.heartbeat_at = crashed_at
                lease.locked_until = crashed_at + timedelta(minutes=1)
                await session.commit()

            async with factory() as worker:
                await _set_search_path(worker, quoted_schema)
                settled = await AgentRunLeaseRepository(
                    worker
                ).settle_next_exhausted_recovery(max_recoveries=3)
                await worker.commit()

                assert settled is not None
                assert settled.outcome is AgentAttemptOutcome.MANUAL_REPAIR

            async with factory() as observer:
                await _set_search_path(observer, quoted_schema)
                run = await observer.get(
                    AgentRun,
                    created_run.run_id,
                )
                lease = await observer.get(
                    AgentRunLease,
                    created_run.run_id,
                )
                assert run is not None
                assert run.status == AgentRunStatus.MANUAL_REPAIR.value
                assert run.next_attempt_at is None
                assert lease is not None
                assert lease.locked_by is None
                assert lease.locked_until is None
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(AgentRunEvent)
                    )
                    == 2
                )

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "source_already_exists",
    [False, True],
    ids=["create", "duplicate"],
)
def test_approved_data_source_action_persists_terminal_receipt_in_postgres(
    source_already_exists: bool,
) -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (engine, quoted_schema):
            factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            action_factory = _schema_bound_session_factory(factory, quoted_schema)
            settings = _postgres_test_settings().model_copy(
                update={
                    "environment": "development",
                    "auth_mode": "dev_auto_login",
                    "auth_dev_workspace_id": DEFAULT_WORKSPACE_ID,
                }
            )
            actor_type = "development"
            actor_id = "dev:local"

            async with factory() as request:
                await _set_search_path(request, quoted_schema)
                control = RunControlService(
                    AgentControlRepository(request),
                    _TEST_READINESS,
                )
                created_session = await control.create_session(
                    CreateAgentSessionCommand(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        actor_type=actor_type,
                        actor_id=actor_id,
                        title="数据源 Agent",
                    )
                )
                created_run = await control.create_run(
                    _run_command(
                        created_session.session_id,
                        actor_type=actor_type,
                        actor_id=actor_id,
                        idempotency_key="create-data-source-run",
                    )
                )
                if source_already_exists:
                    request.add(
                        DataSource(
                            source_id="src_existing_agent_test",
                            workspace_id=DEFAULT_WORKSPACE_ID,
                            name="Agent 测试招聘源",
                            source_type="job_board",
                            base_url="https://existing.example.com",
                            license="authorized",
                            trust_level="high",
                            description="预先存在的数据源",
                            status="active",
                        )
                    )
                await request.commit()

            async with factory() as worker:
                await _set_search_path(worker, quoted_schema)
                claim = await AgentRunLeaseRepository(worker).claim_runnable_run(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    run_id=created_run.run_id,
                    worker_id="agent-worker-1",
                    lease_duration=timedelta(minutes=2),
                )
                assert claim is not None
                await worker.commit()

            context = ToolExecutionContext(
                run_id=created_run.run_id,
                authorization_snapshot_ref=VersionedRef(
                    id=f"authz:{DEFAULT_WORKSPACE_ID}:{actor_id}",
                    revision=1,
                ),
                workspace_id=DEFAULT_WORKSPACE_ID,
                actor_id=actor_id,
                purpose="创建经批准的数据源",
                mode=SupervisionMode.ASK_ME,
                permissions=(Permission.AGENT_RUN, Permission.DATA_MANAGE),
                enabled_decision_sources=(DecisionSource.HUMAN,),
                maximum_tool_risk=RiskLevel.R2,
            )
            pipeline = ToolCallPipeline(
                ToolRegistry((DATA_SOURCE_CREATE_TOOL,)),
                ToolAdmissionService(),
                PostgresToolActionPort(action_factory, claim, settings),
            )
            proposed = await pipeline.execute(
                ProposedToolCall(
                    call_id="call-create-data-source",
                    tool_name=DATA_SOURCE_CREATE_TOOL.spec.name,
                    tool_version=DATA_SOURCE_CREATE_TOOL.spec.version,
                    arguments={
                        "name": "Agent 测试招聘源",
                        "source_type": "job_board",
                        "base_url": "https://jobs.example.com",
                        "license": "authorized",
                        "trust_level": "high",
                        "description": "由首个 Agent Tool 创建",
                    },
                ),
                context=context,
            )
            assert proposed.status is ObservationStatus.WAITING_HUMAN
            pending = proposed.pending_action
            assert pending is not None

            async with factory() as worker:
                await _set_search_path(worker, quoted_schema)
                leases = AgentRunLeaseRepository(worker)
                checkpoint_version = await leases.publish_checkpoint_head(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    run_id=created_run.run_id,
                    worker_id=claim.worker_id,
                    attempt_count=claim.attempt_count,
                    checkpoint_namespace=(
                        f"run:{created_run.run_id}:attempt:{claim.attempt_count}"
                    ),
                    checkpoint_id="checkpoint-action-wait",
                    expected_head_version=None,
                )
                assert checkpoint_version == 1
                settled = await leases.settle_run_attempt(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    run_id=created_run.run_id,
                    worker_id=claim.worker_id,
                    attempt_count=claim.attempt_count,
                    outcome=AgentAttemptOutcome.WAITING_DECISION,
                    budget_state=claim.budget_state,
                    pending_action=pending.model_dump(mode="json"),
                    checkpoint_head_version=checkpoint_version,
                )
                assert settled is not None
                assert settled.status is AgentRunStatus.WAITING_DECISION
                await worker.commit()

            async with factory() as request:
                await _set_search_path(request, quoted_schema)
                action_service = AgentActionService(
                    AgentActionRepository(request),
                    AgentControlRepository(request),
                    request,
                    _TEST_READINESS,
                    environment="development",
                    auth_mode="dev_auto_login",
                    dev_workspace_id=DEFAULT_WORKSPACE_ID,
                )
                approved = await action_service.decide(
                    HumanActionDecisionCommand(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        actor_type=actor_type,
                        actor_id=actor_id,
                        action_id=pending.action_id,
                        outcome=DecisionOutcome.APPROVE,
                        expected_action_digest=pending.action_digest,
                        expected_action_version=pending.action_version,
                        idempotency_key="approve-data-source-action",
                        reason="确认登记该招聘数据源",
                        request_id="approve-request-1",
                    )
                )
                assert approved.current_decision_id is not None
                await request.commit()

            async with factory() as worker:
                await _set_search_path(worker, quoted_schema)
                resumed_claim = await AgentRunLeaseRepository(
                    worker
                ).claim_runnable_run(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    run_id=created_run.run_id,
                    worker_id="agent-worker-2",
                    lease_duration=timedelta(minutes=2),
                )
                assert resumed_claim is not None
                await worker.commit()

            resume = AgentDecisionResume(
                decision_id=approved.current_decision_id,
                action_id=pending.action_id,
                action_version=pending.action_version,
                action_digest=pending.action_digest,
                outcome=DecisionOutcome.APPROVE,
            )
            resumed_pipeline = ToolCallPipeline(
                ToolRegistry((DATA_SOURCE_CREATE_TOOL,)),
                ToolAdmissionService(),
                PostgresToolActionPort(action_factory, resumed_claim, settings),
            )
            executed = await resumed_pipeline.resume_action(
                pending,
                resume,
                context=context,
            )
            replayed = await resumed_pipeline.resume_action(
                pending,
                resume,
                context=context,
            )
            if source_already_exists:
                assert executed.status is ObservationStatus.FAILED
                assert executed.error_code == "DATA_SOURCE_ALREADY_EXISTS"
            else:
                assert executed.status is ObservationStatus.SUCCEEDED
            assert replayed == executed

            async with factory() as observer:
                await _set_search_path(observer, quoted_schema)
                assert (
                    await observer.scalar(select(func.count()).select_from(DataSource))
                    == 1
                )
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(AgentToolInvocation)
                    )
                    == 1
                )
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(AgentActionRequest)
                    )
                    == 1
                )
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(AgentActionDecision)
                    )
                    == 1
                )
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(AgentToolReceipt)
                    )
                    == 1
                )
                receipt = await observer.scalar(select(AgentToolReceipt))
                action = await observer.scalar(select(AgentActionRequest))
                source = await observer.scalar(select(DataSource))
                assert receipt is not None
                assert action is not None
                assert source is not None
                if source_already_exists:
                    assert source.source_id == "src_existing_agent_test"
                    assert receipt.status == AgentToolReceiptStatus.FAILED.value
                    assert receipt.output is None
                    assert receipt.output_digest is None
                    assert receipt.error_code == "DATA_SOURCE_ALREADY_EXISTS"
                    assert action.status == AgentActionStatus.FAILED.value
                    assert (
                        await observer.scalar(select(AgentToolReceipt.output.is_(None)))
                        is True
                    )
                    expected_event_type = "run.tool_failed"
                else:
                    assert receipt.status == AgentToolReceiptStatus.SUCCEEDED.value
                    assert receipt.output is not None
                    assert receipt.output["source_id"] == source.source_id
                    assert receipt.output_digest is not None
                    assert receipt.error_code is None
                    assert action.status == AgentActionStatus.SUCCEEDED.value
                    expected_event_type = "run.tool_succeeded"
                tool_events = (
                    await observer.scalars(
                        select(AgentRunEvent).where(
                            AgentRunEvent.event_type == expected_event_type
                        )
                    )
                ).all()
                assert len(tool_events) == 1

    asyncio.run(exercise())


def test_jd_import_graph_projection_and_job_query_tools_close_in_postgres() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (engine, quoted_schema):
            factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            action_factory = _schema_bound_session_factory(factory, quoted_schema)
            settings = _postgres_test_settings().model_copy(
                update={
                    "environment": "development",
                    "auth_mode": "dev_auto_login",
                    "auth_dev_workspace_id": DEFAULT_WORKSPACE_ID,
                }
            )
            actor_type = "development"
            actor_id = "dev:local"

            async with factory() as request:
                await _set_search_path(request, quoted_schema)
                request.add_all(
                    [
                        DataSource(
                            workspace_id=DEFAULT_WORKSPACE_ID,
                            source_id="src_agent_jd_import",
                            name="Agent JD 导入源",
                            source_type="manual",
                            license="authorized",
                            trust_level="high",
                            status="active",
                        ),
                        OccupationField(
                            workspace_id=DEFAULT_WORKSPACE_ID,
                            code="data_ai",
                            display_name="数据与人工智能",
                            status="published",
                        ),
                    ]
                )
                await request.flush()
                request.add(
                    Job(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        job_id="job_agent_graph",
                        job_number="JOB-AGENT-GRAPH",
                        identity_type="concept",
                        normalized_name="agent_graph_engineer",
                        field="data_ai",
                        level="senior",
                        status="published",
                        current_version=1,
                        published_version=1,
                        note="内部备注不得进入 Agent Tool 输出",
                    )
                )
                await request.flush()
                request.add(
                    JobVersion(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        job_version_id="jobv_agent_graph_1",
                        job_id="job_agent_graph",
                        version=1,
                        job_name="图谱平台工程师",
                        definition="负责岗位知识图谱平台建设",
                        confidence=1,
                        review_status="published",
                    )
                )
                request.add_all(
                    [
                        Skill(
                            workspace_id=DEFAULT_WORKSPACE_ID,
                            skill_id="skill_agent_python",
                            name="Python",
                            normalized_name="python",
                            category="software_development",
                            status="published",
                        ),
                        JobVersionSkill(
                            workspace_id=DEFAULT_WORKSPACE_ID,
                            job_version_skill_id="jvs_agent_python",
                            job_version_id="jobv_agent_graph_1",
                            skill_id="skill_agent_python",
                            requirement_type="required",
                            weight=1,
                            confidence=1,
                        ),
                        JobResponsibility(
                            workspace_id=DEFAULT_WORKSPACE_ID,
                            responsibility_id="resp_agent_graph",
                            job_version_id="jobv_agent_graph_1",
                            content="设计岗位知识图谱",
                            sort_order=1,
                            confidence=1,
                        ),
                        JobScenario(
                            workspace_id=DEFAULT_WORKSPACE_ID,
                            scenario_id="scenario_agent_graph",
                            job_version_id="jobv_agent_graph_1",
                            content="人才能力分析",
                            sort_order=1,
                        ),
                    ]
                )
                request.add(
                    ExtractionRevision(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        revision_id="rev_agent_graph_1",
                        job_id="job_agent_graph",
                        resource_type="job",
                        resource_id="job_agent_graph",
                        revision_no=1,
                        source="import",
                        payload={"normalized_name": "agent_graph_engineer"},
                        payload_digest="a" * 64,
                        schema_version="1.0.0",
                        normalizer_version="1",
                        diff_version="1",
                        diff_summary="seeded",
                    )
                )
                seeded_job = await request.get(Job, "job_agent_graph")
                assert seeded_job is not None
                seeded_job.current_extraction_revision_id = "rev_agent_graph_1"
                seeded_job.extraction_revision_no = 1
                await request.commit()

            query_tool = bind_job_search_tool(action_factory)
            queried = await ToolCallPipeline(
                ToolRegistry((query_tool,)),
                ToolAdmissionService(),
            ).execute(
                ProposedToolCall(
                    call_id="call-query-job",
                    tool_name="jobs.search",
                    tool_version="1",
                    arguments={
                        "job_ids": ["job_agent_graph"],
                        "name_query": "图谱平台",
                        "field_query": "数据与人工",
                        "levels": ["senior"],
                        "skill_names": ["Python"],
                    },
                ),
                context=ToolExecutionContext(
                    run_id="run_read_only_job",
                    authorization_snapshot_ref=VersionedRef(
                        id=f"authz:{DEFAULT_WORKSPACE_ID}:{actor_id}",
                        revision=1,
                    ),
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    actor_id=actor_id,
                    purpose="查询岗位信息",
                    mode=SupervisionMode.ASK_ME,
                    permissions=(Permission.AGENT_RUN, Permission.CATALOG_READ),
                    enabled_decision_sources=(DecisionSource.HUMAN,),
                    maximum_tool_risk=RiskLevel.R2,
                ),
            )
            assert queried.status is ObservationStatus.SUCCEEDED
            assert queried.output is not None
            assert queried.output["items"][0]["job_version_id"] == "jobv_agent_graph_1"
            assert (
                queried.output["items"][0]["required_skills"][0]["matched_filter"]
                is True
            )
            assert queried.output["items"][0]["core_responsibilities"] == [
                "设计岗位知识图谱"
            ]
            assert queried.output["items"][0]["application_scenarios"] == [
                "人才能力分析"
            ]
            assert queried.output["query_backend"] == "postgres"
            assert "内部备注" not in str(queried.output)

            imported, import_replay, import_pending = await _approved_tool_round_trip(
                factory=factory,
                action_factory=action_factory,
                quoted_schema=quoted_schema,
                settings=settings,
                actor_type=actor_type,
                actor_id=actor_id,
                tool=JOB_POSTINGS_IMPORT_TOOL,
                permissions=(Permission.AGENT_RUN, Permission.DATA_MANAGE),
                purpose="导入用户提供的 JD",
                call_id="call-import-jd",
                run_key="jd-import",
                arguments={
                    "source_id": "src_agent_jd_import",
                    "items": [
                        {
                            "external_id": "agent-jd-001",
                            "raw_jd": "图谱平台工程师\n负责 Python 与知识图谱平台建设。",
                            "url": "https://jobs.example.com/agent-jd-001",
                        }
                    ],
                },
            )
            assert imported.status is ObservationStatus.SUCCEEDED
            assert import_replay == imported
            assert imported.output is not None
            assert imported.output["effect"] == "create_job_postings_import_task"
            assert "raw_jd" not in str(import_pending.summary)

            (
                projected,
                projection_replay,
                projection_pending,
            ) = await _approved_tool_round_trip(
                factory=factory,
                action_factory=action_factory,
                quoted_schema=quoted_schema,
                settings=settings,
                actor_type=actor_type,
                actor_id=actor_id,
                tool=JOB_GRAPH_GENERATE_TOOL,
                permissions=(
                    Permission.AGENT_RUN,
                    Permission.KNOWLEDGE_REBUILD,
                ),
                purpose="重新生成岗位图谱",
                call_id="call-generate-job-graph",
                run_key="job-graph",
                arguments={"job_id": "job_agent_graph"},
            )
            assert projected.status is ObservationStatus.SUCCEEDED
            assert projection_replay == projected
            assert projected.output is not None
            assert projected.output["status"] == "queued"
            assert projected.output["job_version_id"] == "jobv_agent_graph_1"
            assert projection_pending.summary["effect"] == "queue_job_graph_projection"

            async with factory() as observer:
                await _set_search_path(observer, quoted_schema)
                assert (
                    await observer.scalar(select(func.count()).select_from(ImportTask))
                    == 1
                )
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(RawJobPosting)
                    )
                    == 1
                )
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(CleanedJobPosting)
                    )
                    == 1
                )
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(ImportTaskItem)
                    )
                    == 1
                )
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(AgentToolReceipt)
                    )
                    == 2
                )
                graph_projection = await observer.scalar(
                    select(GraphProjectionState).where(
                        GraphProjectionState.resource_id == "job_agent_graph"
                    )
                )
                assert graph_projection is not None
                assert graph_projection.desired_revision_no == 1
                assert graph_projection.desired_revision_id == "rev_agent_graph_1"
                receipts = (
                    await observer.scalars(
                        select(AgentToolReceipt).order_by(AgentToolReceipt.created_at)
                    )
                ).all()
                assert {receipt.status for receipt in receipts} == {
                    AgentToolReceiptStatus.SUCCEEDED.value
                }
                assert {
                    receipt.output["effect"]
                    for receipt in receipts
                    if receipt.output is not None
                } == {
                    "create_job_postings_import_task",
                    "queue_job_graph_projection",
                }

    asyncio.run(exercise())


def test_approved_matching_action_binds_versions_and_writes_once_in_postgres() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (engine, quoted_schema):
            factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            action_factory = _schema_bound_session_factory(factory, quoted_schema)
            settings = _postgres_test_settings().model_copy(
                update={
                    "environment": "development",
                    "auth_mode": "dev_auto_login",
                    "auth_dev_workspace_id": DEFAULT_WORKSPACE_ID,
                }
            )
            actor_type = "development"
            actor_id = "dev:local"

            async with factory() as request:
                await _set_search_path(request, quoted_schema)
                await _add_matching_resources(request)
                control = RunControlService(
                    AgentControlRepository(request),
                    _TEST_READINESS,
                )
                created_session = await control.create_session(
                    CreateAgentSessionCommand(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        actor_type=actor_type,
                        actor_id=actor_id,
                        title="人岗匹配 Agent",
                    )
                )
                created_run = await control.create_run(
                    _run_command(
                        created_session.session_id,
                        actor_type=actor_type,
                        actor_id=actor_id,
                        idempotency_key="create-matching-run",
                    )
                )
                await request.commit()

            async with factory() as worker:
                await _set_search_path(worker, quoted_schema)
                claim = await AgentRunLeaseRepository(worker).claim_runnable_run(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    run_id=created_run.run_id,
                    worker_id="agent-matching-worker-1",
                    lease_duration=timedelta(minutes=2),
                )
                assert claim is not None
                await worker.commit()

            context = ToolExecutionContext(
                run_id=created_run.run_id,
                authorization_snapshot_ref=VersionedRef(
                    id=f"authz:{DEFAULT_WORKSPACE_ID}:{actor_id}",
                    revision=1,
                ),
                workspace_id=DEFAULT_WORKSPACE_ID,
                actor_id=actor_id,
                purpose="创建人岗匹配诊断记录",
                mode=SupervisionMode.ASK_ME,
                permissions=(Permission.AGENT_RUN, Permission.ANALYSIS_RUN),
                enabled_decision_sources=(DecisionSource.HUMAN,),
                maximum_tool_risk=RiskLevel.R2,
            )
            pipeline = ToolCallPipeline(
                ToolRegistry((MATCHING_CREATE_TOOL,)),
                ToolAdmissionService(),
                PostgresToolActionPort(action_factory, claim, settings),
            )
            proposed = await pipeline.execute(
                ProposedToolCall(
                    call_id="call-create-match",
                    tool_name=MATCHING_CREATE_TOOL.spec.name,
                    tool_version=MATCHING_CREATE_TOOL.spec.version,
                    arguments={
                        "target_job_id": "job_agent_match",
                        "resume_id": "resume_agent_match",
                    },
                ),
                context=context,
            )
            assert proposed.status is ObservationStatus.WAITING_HUMAN
            pending = proposed.pending_action
            assert pending is not None
            assert pending.summary["job_version_id"] == "jobv_agent_match_1"
            assert pending.summary["resume_parse_run_id"] == "parse_agent_match_1"
            assert pending.summary["employment_decision"] is False

            async with factory() as worker:
                await _set_search_path(worker, quoted_schema)
                leases = AgentRunLeaseRepository(worker)
                checkpoint_version = await leases.publish_checkpoint_head(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    run_id=created_run.run_id,
                    worker_id=claim.worker_id,
                    attempt_count=claim.attempt_count,
                    checkpoint_namespace=(
                        f"run:{created_run.run_id}:attempt:{claim.attempt_count}"
                    ),
                    checkpoint_id="checkpoint-matching-action-wait",
                    expected_head_version=None,
                )
                assert checkpoint_version == 1
                settled = await leases.settle_run_attempt(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    run_id=created_run.run_id,
                    worker_id=claim.worker_id,
                    attempt_count=claim.attempt_count,
                    outcome=AgentAttemptOutcome.WAITING_DECISION,
                    budget_state=claim.budget_state,
                    pending_action=pending.model_dump(mode="json"),
                    checkpoint_head_version=checkpoint_version,
                )
                assert settled is not None
                await worker.commit()

            async with factory() as request:
                await _set_search_path(request, quoted_schema)
                action_service = AgentActionService(
                    AgentActionRepository(request),
                    AgentControlRepository(request),
                    request,
                    _TEST_READINESS,
                    environment="development",
                    auth_mode="dev_auto_login",
                    dev_workspace_id=DEFAULT_WORKSPACE_ID,
                )
                approved = await action_service.decide(
                    HumanActionDecisionCommand(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        actor_type=actor_type,
                        actor_id=actor_id,
                        action_id=pending.action_id,
                        outcome=DecisionOutcome.APPROVE,
                        expected_action_digest=pending.action_digest,
                        expected_action_version=pending.action_version,
                        idempotency_key="approve-matching-action",
                        reason="确认创建一条分析记录",
                    )
                )
                assert approved.current_decision_id is not None
                await request.commit()

            async with factory() as worker:
                await _set_search_path(worker, quoted_schema)
                resumed_claim = await AgentRunLeaseRepository(
                    worker
                ).claim_runnable_run(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    run_id=created_run.run_id,
                    worker_id="agent-matching-worker-2",
                    lease_duration=timedelta(minutes=2),
                )
                assert resumed_claim is not None
                await worker.commit()

            resume = AgentDecisionResume(
                decision_id=approved.current_decision_id,
                action_id=pending.action_id,
                action_version=pending.action_version,
                action_digest=pending.action_digest,
                outcome=DecisionOutcome.APPROVE,
            )
            resumed_pipeline = ToolCallPipeline(
                ToolRegistry((MATCHING_CREATE_TOOL,)),
                ToolAdmissionService(),
                PostgresToolActionPort(action_factory, resumed_claim, settings),
            )
            executed = await resumed_pipeline.resume_action(
                pending,
                resume,
                context=context,
            )
            replayed = await resumed_pipeline.resume_action(
                pending,
                resume,
                context=context,
            )
            assert executed.status is ObservationStatus.SUCCEEDED
            assert replayed == executed
            assert executed.output is not None
            assert executed.output["job_version_id"] == "jobv_agent_match_1"
            assert executed.output["resume_parse_run_id"] == "parse_agent_match_1"
            assert executed.output["employment_decision"] is False

            async with factory() as observer:
                await _set_search_path(observer, quoted_schema)
                assert (
                    await observer.scalar(select(func.count()).select_from(MatchResult))
                    == 1
                )
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(AgentToolReceipt)
                    )
                    == 1
                )
                result = await observer.scalar(select(MatchResult))
                receipt = await observer.scalar(select(AgentToolReceipt))
                assert result is not None
                assert receipt is not None
                assert result.agent_action_id == pending.action_id
                assert result.job_version_id == "jobv_agent_match_1"
                assert result.resume_parse_run_id == "parse_agent_match_1"
                assert result.algorithm_version == MATCHING_ALGORITHM_VERSION
                assert result.interview_recommendation is not None
                assert result.candidate_evidence_run_id == "cev_agent_match"
                assert result.evidence_report is not None
                assert result.evidence_report["evaluator"] == (
                    "conservative_evidence_fallback"
                )
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(JobSuccessProfileBuildRun)
                    )
                    == 1
                )
                assert await observer.scalar(
                    select(func.count()).select_from(MatchRequirementAssessment)
                ) == len(result.evidence_report["assessments"])
                assert any(
                    item["category"] == "responsibility"
                    for item in result.evidence_report["assessments"]
                )
                assert any(
                    item["category"] == "scenario"
                    for item in result.evidence_report["assessments"]
                )
                assert result.origin_tool_name == "matching.create_match"
                assert result.origin_tool_version == "1"
                assert receipt.status == AgentToolReceiptStatus.SUCCEEDED.value
                assert receipt.output is not None
                assert receipt.output["match_id"] == result.match_id

                observer.add(
                    MatchResult(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        match_id="match_invalid_agent_provenance",
                        target_job_id="job_agent_match",
                        origin_tool_name="matching.create_match",
                        origin_tool_version="1",
                        status="succeeded",
                    )
                )
                with pytest.raises((IntegrityError, OperationalError)):
                    await observer.flush()
                await observer.rollback()

    asyncio.run(exercise())


def test_resume_worker_and_match_persist_evidence_chain_in_postgres() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (engine, quoted_schema):
            factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            segment_id = "seg_fedcba9876543210"
            project_text = "独立使用 Python 开发 AI 平台 API 服务，设计大模型推理编排"

            async with factory() as setup:
                await _set_search_path(setup, quoted_schema)
                await _add_matching_resources(setup)
                setup.add(
                    ResumeParseRun(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        parse_run_id="parse_agent_match_2",
                        resume_id="resume_agent_match",
                        run_no=2,
                        status="running",
                        attempt_count=1,
                        skill_review_mode="auto",
                        source_object_key="agent-tests/candidate.pdf",
                        source_file_name="candidate.pdf",
                        source_content_type="application/pdf",
                        source_file_sha256="a" * 64,
                        source_file_size=1024,
                        model_name="integration-test",
                        parser_version="1",
                        prompt_version="3.0.0",
                        schema_version="1.0.0",
                        extractor_version="llm-resume-experience-evidence/3.0.0",
                        extraction_fingerprint="e" * 64,
                        locked_by="resume-evidence-worker",
                        locked_until=datetime.now(UTC) + timedelta(minutes=1),
                    )
                )
                await setup.flush()
                # Worker 成功落盘时只会把「已存在」的 pending 校对行自动确认，
                # 不会凭空新建；上传链路负责建行，这里补上这一步。
                setup.add(
                    ResumeReview(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        review_id="review_agent_match_2",
                        resume_id="resume_agent_match",
                        parse_run_id="parse_agent_match_2",
                        status="pending",
                        auto_confirm_threshold=Decimal("0.9"),
                        profile_overrides={},
                        confirmed_target_ids=[],
                        revision=0,
                    )
                )
                await setup.commit()

            @asynccontextmanager
            async def worker_session() -> AsyncIterator[AsyncSession]:
                async with factory() as session:
                    if quoted_schema and session.get_bind().dialect.name != "mysql":
                        await session.execute(
                            text(f"SET SESSION search_path TO {quoted_schema}")
                        )
                        await session.commit()
                    yield session

            worker = object.__new__(ResumeWorker)
            worker._worker_id = "resume-evidence-worker"
            worker._session_factory = worker_session
            worker._extractor = SimpleNamespace(
                runtime_provider="integration",
                endpoint_hostname="integration.invalid",
                output_strategy="prompted_json",
                runtime_version="integration-runtime/1",
                graph_version="integration-graph/1",
            )
            cleaning = ResumeCleaningResult(
                content_hash="d" * 64,
                segments=[
                    {
                        "segment_id": segment_id,
                        "text": project_text,
                        "section": "project_experience",
                        "position": 0,
                    }
                ],
                warnings=[],
            )
            outcome = ResumeExtractionOutcome(
                result=ResumeExtractionResult(
                    schema_version="1.0.0",
                    education=[],
                    work_experience_years=1,
                    work_experiences=[],
                    project_experiences=[
                        {
                            "title": "AI 平台 API 项目",
                            "description": project_text,
                            "evidence_segment_ids": [segment_id],
                        }
                    ],
                    skills=[
                        ResumeExtractedSkill(
                            resume_skill_id="resume_skill_agent_python",
                            name="Python",
                            category="software_development",
                            confidence=0.95,
                            evidence_segment_ids=[segment_id],
                            resolution_status="resolved",
                            resolution_method="exact_name",
                        )
                    ],
                    overall_confidence=0.95,
                    warnings=[],
                ),
                raw_response={},
                input_tokens=12,
                output_tokens=8,
                latency_ms=25,
            )
            saved = await worker._save_success(
                ResumeParseClaim(
                    parse_run_id="parse_agent_match_2",
                    resume_id="resume_agent_match",
                    attempt_count=1,
                    object_key="agent-tests/candidate.pdf",
                    file_name="candidate.pdf",
                    media_type="application/pdf",
                    workspace_id=DEFAULT_WORKSPACE_ID,
                ),
                cleaning,
                outcome,
            )
            assert saved is True

            async with factory() as request:
                await _set_search_path(request, quoted_schema)
                service = MatchingService(
                    MatchingRepository(request),
                    JobRepository(request),
                    ResumeRepository(request),
                    request,
                )
                detail = await service.create_match(
                    CreateMatchCommand(
                        workspace=WorkspaceContext(
                            workspace_id=DEFAULT_WORKSPACE_ID,
                            organization_id=DEFAULT_ORGANIZATION_ID,
                            role=WorkspaceRole.OWNER,
                            reviewer_can_run_agent=True,
                        ),
                        target_job_id="job_agent_match",
                        resume_id="resume_agent_match",
                    )
                )
                await request.commit()

            async with factory() as observer:
                await _set_search_path(observer, quoted_schema)
                run = await observer.scalar(
                    select(ResumeParseRun).where(
                        ResumeParseRun.parse_run_id == "parse_agent_match_2"
                    )
                )
                evidence_run = await observer.scalar(
                    select(CandidateEvidenceBuildRun).where(
                        CandidateEvidenceBuildRun.resume_parse_run_id
                        == "parse_agent_match_2"
                    )
                )
                skill = await observer.scalar(
                    select(ResumeRunSkill).where(
                        ResumeRunSkill.parse_run_id == "parse_agent_match_2"
                    )
                )
                assert run is not None
                assert evidence_run is not None
                assert skill is not None
                assert run.status == "succeeded"
                assert skill.canonical_skill_id == "skill_agent_python"
                assert evidence_run.profile is not None
                assert len(evidence_run.profile["episodes"]) == 1
                assert evidence_run.profile["capability_claims"]
                assert (
                    await observer.scalar(
                        select(func.count())
                        .select_from(CandidateExperienceEpisode)
                        .where(
                            CandidateExperienceEpisode.evidence_run_id
                            == evidence_run.evidence_run_id
                        )
                    )
                    == 1
                )
                assert detail.candidate_evidence_run_id == evidence_run.evidence_run_id
                assert detail.interview_recommendation is not None
                assert detail.evidence_report is not None
                assert any(
                    item["category"] == "skill" and item["verdict"] == "direct"
                    for item in detail.evidence_report["assessments"]
                )
                assert await observer.scalar(
                    select(func.count())
                    .select_from(MatchRequirementAssessment)
                    .where(
                        MatchRequirementAssessment.match_id == detail.match_id,
                        MatchRequirementAssessment.evidence_run_id
                        == evidence_run.evidence_run_id,
                    )
                ) == len(detail.evidence_report["assessments"])

    asyncio.run(exercise())


async def _approved_tool_round_trip(
    *,
    factory,
    action_factory,
    quoted_schema: str,
    settings: Settings,
    actor_type: str,
    actor_id: str,
    tool,
    permissions: tuple[Permission, ...],
    purpose: str,
    call_id: str,
    run_key: str,
    arguments: dict[str, object],
):
    async with factory() as request:
        await _set_search_path(request, quoted_schema)
        control = RunControlService(
            AgentControlRepository(request),
            _TEST_READINESS,
        )
        created_session = await control.create_session(
            CreateAgentSessionCommand(
                workspace_id=DEFAULT_WORKSPACE_ID,
                actor_type=actor_type,
                actor_id=actor_id,
                title=f"Agent Tool {run_key}",
            )
        )
        created_run = await control.create_run(
            _run_command(
                created_session.session_id,
                actor_type=actor_type,
                actor_id=actor_id,
                idempotency_key=f"create-{run_key}-run",
            )
        )
        await request.commit()

    async with factory() as worker:
        await _set_search_path(worker, quoted_schema)
        claim = await AgentRunLeaseRepository(worker).claim_runnable_run(
            workspace_id=DEFAULT_WORKSPACE_ID,
            run_id=created_run.run_id,
            worker_id=f"agent-{run_key}-worker-1",
            lease_duration=timedelta(minutes=2),
        )
        assert claim is not None
        await worker.commit()

    context = ToolExecutionContext(
        run_id=created_run.run_id,
        authorization_snapshot_ref=VersionedRef(
            id=f"authz:{DEFAULT_WORKSPACE_ID}:{actor_id}",
            revision=1,
        ),
        workspace_id=DEFAULT_WORKSPACE_ID,
        actor_id=actor_id,
        purpose=purpose,
        mode=SupervisionMode.ASK_ME,
        permissions=permissions,
        enabled_decision_sources=(DecisionSource.HUMAN,),
        maximum_tool_risk=RiskLevel.R2,
    )
    pipeline = ToolCallPipeline(
        ToolRegistry((tool,)),
        ToolAdmissionService(),
        PostgresToolActionPort(action_factory, claim, settings),
    )
    proposed = await pipeline.execute(
        ProposedToolCall(
            call_id=call_id,
            tool_name=tool.spec.name,
            tool_version=tool.spec.version,
            arguments=arguments,
        ),
        context=context,
    )
    assert proposed.status is ObservationStatus.WAITING_HUMAN
    pending = proposed.pending_action
    assert pending is not None

    async with factory() as worker:
        await _set_search_path(worker, quoted_schema)
        leases = AgentRunLeaseRepository(worker)
        checkpoint_version = await leases.publish_checkpoint_head(
            workspace_id=DEFAULT_WORKSPACE_ID,
            run_id=created_run.run_id,
            worker_id=claim.worker_id,
            attempt_count=claim.attempt_count,
            checkpoint_namespace=(
                f"run:{created_run.run_id}:attempt:{claim.attempt_count}"
            ),
            checkpoint_id=f"checkpoint-{run_key}-action-wait",
            expected_head_version=None,
        )
        assert checkpoint_version == 1
        settled = await leases.settle_run_attempt(
            workspace_id=DEFAULT_WORKSPACE_ID,
            run_id=created_run.run_id,
            worker_id=claim.worker_id,
            attempt_count=claim.attempt_count,
            outcome=AgentAttemptOutcome.WAITING_DECISION,
            budget_state=claim.budget_state,
            pending_action=pending.model_dump(mode="json"),
            checkpoint_head_version=checkpoint_version,
        )
        assert settled is not None
        await worker.commit()

    async with factory() as request:
        await _set_search_path(request, quoted_schema)
        approved = await AgentActionService(
            AgentActionRepository(request),
            AgentControlRepository(request),
            request,
            _TEST_READINESS,
            environment="development",
            auth_mode="dev_auto_login",
            dev_workspace_id=DEFAULT_WORKSPACE_ID,
        ).decide(
            HumanActionDecisionCommand(
                workspace_id=DEFAULT_WORKSPACE_ID,
                actor_type=actor_type,
                actor_id=actor_id,
                action_id=pending.action_id,
                outcome=DecisionOutcome.APPROVE,
                expected_action_digest=pending.action_digest,
                expected_action_version=pending.action_version,
                idempotency_key=f"approve-{run_key}-action",
                reason=f"批准 {tool.spec.exact_ref}",
            )
        )
        assert approved.current_decision_id is not None
        await request.commit()

    async with factory() as worker:
        await _set_search_path(worker, quoted_schema)
        resumed_claim = await AgentRunLeaseRepository(worker).claim_runnable_run(
            workspace_id=DEFAULT_WORKSPACE_ID,
            run_id=created_run.run_id,
            worker_id=f"agent-{run_key}-worker-2",
            lease_duration=timedelta(minutes=2),
        )
        assert resumed_claim is not None
        await worker.commit()

    resume = AgentDecisionResume(
        decision_id=approved.current_decision_id,
        action_id=pending.action_id,
        action_version=pending.action_version,
        action_digest=pending.action_digest,
        outcome=DecisionOutcome.APPROVE,
    )
    resumed_pipeline = ToolCallPipeline(
        ToolRegistry((tool,)),
        ToolAdmissionService(),
        PostgresToolActionPort(action_factory, resumed_claim, settings),
    )
    executed = await resumed_pipeline.resume_action(
        pending,
        resume,
        context=context,
    )
    replayed = await resumed_pipeline.resume_action(
        pending,
        resume,
        context=context,
    )
    return executed, replayed, pending


async def _add_matching_resources(session: AsyncSession) -> None:
    segment_id = "seg_1234567890abcdef"
    project_text = (
        "独立使用 Python 开发 AI 平台 API 服务，设计大模型推理编排并部署生产服务"
    )
    cleaning_result = {
        "segments": [
            {
                "segment_id": segment_id,
                "section": "project_experience",
                "text": project_text,
            }
        ]
    }
    project_experiences = [
        {
            "title": "AI 平台交付项目",
            "description": project_text,
            "evidence_segment_ids": [segment_id],
        }
    ]
    evidence_profile = build_candidate_evidence_profile(
        parse_run_id="parse_agent_match_1",
        cleaning_result=cleaning_result,
        work_experiences=[],
        project_experiences=project_experiences,
        skills=[{"name": "Python", "evidence_segment_ids": [segment_id]}],
    )
    session.add(
        OccupationField(
            workspace_id=DEFAULT_WORKSPACE_ID,
            code="data_ai",
            display_name="数据与人工智能",
            status="published",
        )
    )
    await session.flush()
    session.add_all(
        [
            Skill(
                workspace_id=DEFAULT_WORKSPACE_ID,
                skill_id="skill_agent_python",
                name="Python",
                normalized_name="python",
                category="software_development",
                status="published",
            ),
            Job(
                workspace_id=DEFAULT_WORKSPACE_ID,
                job_id="job_agent_match",
                job_number="JOB-AGENT-MATCH",
                identity_type="concept",
                normalized_name="ai_engineer_agent_match",
                field="data_ai",
                level="senior",
                status="published",
                current_version=1,
                published_version=1,
            ),
            Resume(
                workspace_id=DEFAULT_WORKSPACE_ID,
                resume_id="resume_agent_match",
                original_file_name="candidate.pdf",
                declared_content_type="application/pdf",
                detected_content_type="application/pdf",
                file_size=1024,
                file_sha256="a" * 64,
                object_key="agent-tests/candidate.pdf",
            ),
            ResumeSkill(
                workspace_id=DEFAULT_WORKSPACE_ID,
                resume_skill_id="resume_skill_agent_python",
                name="Python",
                normalized_name="python_agent_match",
                category="software_development",
                source="integration_test",
                is_active=True,
            ),
        ]
    )
    await session.flush()
    session.add_all(
        [
            JobVersion(
                workspace_id=DEFAULT_WORKSPACE_ID,
                job_version_id="jobv_agent_match_1",
                job_id="job_agent_match",
                version=1,
                job_name="AI 工程师",
                definition="负责 AI 平台建设",
                confidence=1,
                review_status="published",
            ),
            ResumeParseRun(
                workspace_id=DEFAULT_WORKSPACE_ID,
                parse_run_id="parse_agent_match_1",
                resume_id="resume_agent_match",
                run_no=1,
                status="succeeded",
                stage="completed",
                progress=1,
                attempt_count=1,
                skill_review_mode="auto",
                source_object_key="agent-tests/candidate.pdf",
                source_file_name="candidate.pdf",
                source_content_type="application/pdf",
                source_file_sha256="a" * 64,
                source_file_size=1024,
                cleaned_content_hash="b" * 64,
                model_name="integration-test",
                parser_version="1",
                prompt_version="1",
                schema_version="1",
                extractor_version="1",
                extraction_fingerprint="c" * 64,
                cleaning_result=cleaning_result,
                parsed_result={
                    "candidate_name": "候选人",
                    "project_experiences": project_experiences,
                    "work_experiences": [],
                    "evidence_profile": evidence_profile.model_dump(mode="json"),
                },
            ),
        ]
    )
    await session.flush()
    # 匹配只认「已确认校对」的成功解析：MatchingService.create_match 走
    # get_latest_confirmed_run，要求 resume_reviews 里有该 parse_run 的 confirmed 行。
    # 生产链路在上传时建 pending 行、Worker 成功后自动确认；这里直接给终态。
    session.add(
        ResumeReview(
            workspace_id=DEFAULT_WORKSPACE_ID,
            review_id="review_agent_match_1",
            resume_id="resume_agent_match",
            parse_run_id="parse_agent_match_1",
            status="confirmed",
            auto_confirm_threshold=Decimal("0.9"),
            profile_overrides={},
            confirmed_target_ids=[],
            revision=1,
            confirmation_source="auto",
            confirmed_at=datetime.now(UTC),
        )
    )
    await session.flush()
    evidence_run = CandidateEvidenceBuildRun(
        workspace_id=DEFAULT_WORKSPACE_ID,
        evidence_run_id="cev_agent_match",
        resume_id="resume_agent_match",
        resume_parse_run_id="parse_agent_match_1",
        status=EvidenceBuildStatus.SUCCEEDED.value,
        builder_version=CANDIDATE_EVIDENCE_BUILDER_VERSION,
        profile=evidence_profile.model_dump(mode="json"),
    )
    session.add(evidence_run)
    await session.flush()
    for episode in evidence_profile.episodes:
        session.add(
            CandidateExperienceEpisode(
                workspace_id=DEFAULT_WORKSPACE_ID,
                episode_id=episode.episode_id,
                evidence_run_id=evidence_run.evidence_run_id,
                episode_type=episode.episode_type.value,
                title=episode.title,
                ownership=episode.ownership.value,
                evidence_segment_ids=list(episode.evidence_segment_ids),
                episode_data=episode.model_dump(mode="json"),
            )
        )
    await session.flush()
    for claim in evidence_profile.capability_claims:
        session.add(
            CandidateCapabilityClaim(
                workspace_id=DEFAULT_WORKSPACE_ID,
                claim_id=claim.claim_id,
                evidence_run_id=evidence_run.evidence_run_id,
                episode_id=claim.episode_id,
                capability=claim.capability,
                ownership=claim.ownership.value,
                depth=claim.depth,
                inference_state=claim.inference_state.value,
                evidence_segment_ids=list(claim.evidence_segment_ids),
                claim_data=claim.model_dump(mode="json"),
            )
        )
    session.add_all(
        [
            JobResponsibility(
                workspace_id=DEFAULT_WORKSPACE_ID,
                responsibility_id="resp_agent_match_1",
                job_version_id="jobv_agent_match_1",
                content="使用 Python 开发 AI 平台 API 服务",
                confidence=1,
            ),
            JobScenario(
                workspace_id=DEFAULT_WORKSPACE_ID,
                scenario_id="scenario_agent_match_1",
                job_version_id="jobv_agent_match_1",
                content="大模型推理编排应用场景",
            ),
            JobVersionSkill(
                workspace_id=DEFAULT_WORKSPACE_ID,
                job_version_skill_id="jobvskill_agent_python",
                job_version_id="jobv_agent_match_1",
                skill_id="skill_agent_python",
                requirement_type="required",
                weight=1,
                confidence=1,
            ),
            ResumeRunSkill(
                workspace_id=DEFAULT_WORKSPACE_ID,
                resume_run_skill_id="runskill_agent_python",
                parse_run_id="parse_agent_match_1",
                source_skill_index=0,
                resume_skill_id="resume_skill_agent_python",
                canonical_skill_id="skill_agent_python",
                extracted_name="Python",
                normalized_name="python",
                confidence=1,
                evidence_segment_ids=[segment_id],
                resolution_status="resolved",
                resolution_method="exact_name",
            ),
        ]
    )
    await session.flush()


def test_pin_and_archive_keep_agent_session_activity_timestamp_in_postgres() -> None:
    """置顶/归档只是侧栏元数据：必须压住 ORM 的 onupdate，不能改写 updated_at。

    单测里的 SimpleNamespace 假对象触发不了 onupdate，只有真 Postgres 能证明这一点。
    """

    async def exercise() -> None:
        async with _isolated_postgres() as (engine, quoted_schema):
            factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )

            def build_service(session: AsyncSession) -> RunControlService:
                return RunControlService(
                    AgentControlRepository(session),
                    _TEST_READINESS,
                )

            async with factory() as session:
                await _set_search_path(session, quoted_schema)
                created = await build_service(session).create_session(
                    CreateAgentSessionCommand(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        actor_type="user",
                        actor_id="user_001",
                        title="置顶不算活动",
                    )
                )
                await session.commit()

            async with factory() as session:
                await _set_search_path(session, quoted_schema)
                pinned = await build_service(session).set_session_pinned(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    actor_type="user",
                    actor_id="user_001",
                    session_id=created.session_id,
                    pinned=True,
                )
                await session.commit()
            assert pinned.updated_at == created.updated_at

            async with factory() as observer:
                await _set_search_path(observer, quoted_schema)
                stored = await observer.scalar(
                    select(AgentSession).where(
                        AgentSession.session_id == created.session_id
                    )
                )
                assert stored is not None
                assert stored.pinned_at is not None
                assert stored.updated_at == created.updated_at

            async with factory() as session:
                await _set_search_path(session, quoted_schema)
                archived = await build_service(session).set_session_archived(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    actor_type="user",
                    actor_id="user_001",
                    session_id=created.session_id,
                    archived=True,
                )
                await session.commit()
            assert archived.updated_at == created.updated_at

            async with factory() as observer:
                await _set_search_path(observer, quoted_schema)
                stored = await observer.scalar(
                    select(AgentSession).where(
                        AgentSession.session_id == created.session_id
                    )
                )
                assert stored is not None
                assert stored.archived_at is not None
                assert stored.pinned_at is None
                assert stored.updated_at == created.updated_at

    asyncio.run(exercise())
