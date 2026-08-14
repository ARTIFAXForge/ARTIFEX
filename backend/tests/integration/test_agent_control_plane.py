from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import os
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from artifex.agent.control import (
    AgentRuntimeReadiness,
    CreateAgentRunCommand,
    CreateAgentSessionCommand,
    RunControlService,
)
from artifex.agent.contracts import SupervisionMode
from artifex.core.settings import Settings
from artifex.models.agent import (
    AgentMessage,
    AgentRun,
    AgentRunControlReceipt,
    AgentRunEvent,
    AgentRunLease,
    AgentSession,
    AgentSupervisionSession,
    AgentWorkspaceEventStream,
)
from artifex.models.base import (
    Base,
    DEFAULT_ORGANIZATION_ID,
    DEFAULT_WORKSPACE_ID,
)
from artifex.models.identity import Organization, User, Workspace
from artifex.models.outbox import OutboxEvent
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.agent import AgentControlRepository
from artifex.storage.postgres.outbox import OutboxRepository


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
    AgentMessage.__table__,
    AgentRunEvent.__table__,
    AgentRunControlReceipt.__table__,
    OutboxEvent.__table__,
)
_TEST_READINESS = AgentRuntimeReadiness(
    worker_ready=True,
    checkpointer_ready=True,
    run_lease_ready=True,
)


def _postgres_test_settings() -> Settings:
    if os.environ.get(_RUN_POSTGRES_INTEGRATION) != "1":
        pytest.skip(
            f"set {_RUN_POSTGRES_INTEGRATION}=1 with an isolated test database"
        )
    settings = Settings()
    if settings.environment.casefold() in {"prod", "production"}:
        pytest.fail("PostgreSQL integration tests refuse a production environment")
    if "test" not in settings.postgres_db.casefold():
        pytest.fail(
            "PostgreSQL integration tests require ARTIFEX_POSTGRES_DB "
            "to contain 'test'"
        )
    return settings


async def _set_search_path(
    bind: AsyncConnection | AsyncSession,
    quoted_schema: str,
) -> None:
    await bind.execute(text(f"SET LOCAL search_path TO {quoted_schema}"))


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


@asynccontextmanager
async def _isolated_postgres() -> AsyncIterator[tuple[AsyncEngine, str]]:
    engine = create_postgres_engine(_postgres_test_settings())
    schema = f"artifex_agent_test_{uuid4().hex}"
    quoted_schema = engine.dialect.identifier_preparer.quote(schema)
    created = False
    try:
        async with engine.begin() as connection:
            await connection.execute(text(f"CREATE SCHEMA {quoted_schema}"))
            await _set_search_path(connection, quoted_schema)
            await connection.run_sync(
                lambda sync_connection: Base.metadata.create_all(
                    sync_connection,
                    tables=list(_TEST_TABLES),
                )
            )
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
        created = True
        yield engine, quoted_schema
    finally:
        if created:
            async with engine.begin() as connection:
                await connection.execute(text(f"DROP SCHEMA {quoted_schema} CASCADE"))
        await engine.dispose()


def _run_command(session_id: str) -> CreateAgentRunCommand:
    return CreateAgentRunCommand(
        workspace_id=DEFAULT_WORKSPACE_ID,
        actor_type="user",
        actor_id="user_001",
        session_id=session_id,
        idempotency_key="create-run-001",
        workflow_name="person_job_matching",
        workflow_version="1",
        purpose="分析人岗匹配",
        mode=SupervisionMode.ASK_ME,
        user_message="请分析候选人与目标岗位",
        request_id="request_001",
    )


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
                    OutboxRepository(session),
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
                assert await observer.scalar(select(func.count()).select_from(AgentRun)) == 1
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(AgentSupervisionSession)
                    )
                    == 1
                )
                assert (
                    await observer.scalar(select(func.count()).select_from(AgentMessage))
                    == 1
                )
                assert (
                    await observer.scalar(select(func.count()).select_from(AgentRunEvent))
                    == 1
                )
                event = await observer.scalar(select(AgentRunEvent))
                stream = await observer.scalar(select(AgentWorkspaceEventStream))
                assert event is not None
                assert event.stream_sequence == 1
                assert stream is not None
                assert stream.head_sequence == 1
                outbox = await observer.scalar(select(OutboxEvent))
                assert outbox is not None
                assert outbox.event_type == "agent.run.wakeup"
                assert outbox.aggregate_id == created_run.run_id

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
                    OutboxRepository(session),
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
                    OutboxEvent,
                ):
                    assert await observer.scalar(
                        select(func.count()).select_from(model)
                    ) == 0

    asyncio.run(exercise())
