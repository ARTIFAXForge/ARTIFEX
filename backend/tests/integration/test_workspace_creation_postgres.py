"""Workspace creation idempotency against isolated PostgreSQL schemas."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
import os
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from artifex.core.settings import Settings
from artifex.identity.workspaces import (
    WorkspaceIdempotencyConflictError,
    WorkspaceService,
)
from artifex.models import Base
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.models.identity import (
    Organization,
    OrganizationAuditLog,
    OrganizationCreationIdempotency,
    OrganizationMembership,
    User,
    Workspace,
    WorkspaceCreationIdempotency,
    WorkspaceMembership,
)
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.identity import IdentityRepository


_RUN_POSTGRES_INTEGRATION = "ARTIFEX_RUN_POSTGRES_INTEGRATION"
_ORGANIZATION_ID = "org_workspace_creation"
_USER_ID = "usr_workspace_creator"
_EXISTING_WORKSPACE_ID = "ws_workspace_creation_existing"
_TEST_TABLES = (
    User.__table__,
    Organization.__table__,
    OrganizationMembership.__table__,
    Workspace.__table__,
    WorkspaceMembership.__table__,
    WorkspaceCreationIdempotency.__table__,
    OrganizationCreationIdempotency.__table__,
    OrganizationAuditLog.__table__,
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
    await bind.execute(text(f"SET LOCAL search_path TO {quoted_schema}"))


async def _reset_mysql_tables(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        for table in _TEST_TABLES:
            await connection.execute(text(f"TRUNCATE TABLE `{table.name}`"))
        await connection.execute(text("SET FOREIGN_KEY_CHECKS=1"))


async def _seed_mysql(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.execute(
            User.__table__.insert().values(
                user_id=_USER_ID,
                email="workspace-creator@example.com",
                email_normalized="workspace-creator@example.com",
                display_name="Workspace Creator",
                created_via="password",
                status="active",
            )
        )
        await connection.execute(
            Organization.__table__.insert().values(
                organization_id=_ORGANIZATION_ID,
                name="Workspace Creation Integration",
                slug="workspace-creation-integration",
                created_by_user_id=_USER_ID,
            )
        )
        await connection.execute(
            OrganizationMembership.__table__.insert().values(
                organization_id=_ORGANIZATION_ID,
                user_id=_USER_ID,
                role="owner",
            )
        )
        await connection.execute(
            Workspace.__table__.insert().values(
                workspace_id=_EXISTING_WORKSPACE_ID,
                organization_id=_ORGANIZATION_ID,
                name="Existing Workspace",
                slug="existing-workspace",
                reviewer_can_run_agent=False,
            )
        )
        await connection.execute(
            WorkspaceMembership.__table__.insert().values(
                workspace_id=_EXISTING_WORKSPACE_ID,
                user_id=_USER_ID,
                role="owner",
            )
        )


@asynccontextmanager
async def _isolated_postgres() -> AsyncIterator[tuple[Settings, AsyncEngine, str]]:
    settings = _postgres_test_settings()
    engine = create_postgres_engine(settings)
    if engine.dialect.name == "mysql":
        await _reset_mysql_tables(engine)
        try:
            await _seed_mysql(engine)
            yield settings, engine, ""
        finally:
            await _reset_mysql_tables(engine)
            await engine.dispose()
        return
    schema = f"artifex_test_{uuid4().hex}"
    quoted_schema = engine.dialect.identifier_preparer.quote(schema)
    created = False
    try:
        async with engine.begin() as connection:
            await connection.execute(text(f"CREATE SCHEMA {quoted_schema}"))
            created = True
            await _set_search_path(connection, quoted_schema)
            await connection.run_sync(
                lambda sync_connection: Base.metadata.create_all(
                    sync_connection,
                    tables=list(_TEST_TABLES),
                )
            )
            await connection.execute(
                User.__table__.insert().values(
                    user_id=_USER_ID,
                    email="workspace-creator@example.com",
                    email_normalized="workspace-creator@example.com",
                    display_name="Workspace Creator",
                    created_via="password",
                    status="active",
                )
            )
            await connection.execute(
                Organization.__table__.insert().values(
                    organization_id=_ORGANIZATION_ID,
                    name="Workspace Creation Integration",
                    slug="workspace-creation-integration",
                    created_by_user_id=_USER_ID,
                )
            )
            await connection.execute(
                OrganizationMembership.__table__.insert().values(
                    organization_id=_ORGANIZATION_ID,
                    user_id=_USER_ID,
                    role="owner",
                )
            )
            await connection.execute(
                Workspace.__table__.insert().values(
                    workspace_id=_EXISTING_WORKSPACE_ID,
                    organization_id=_ORGANIZATION_ID,
                    name="Existing Workspace",
                    slug="existing-workspace",
                    reviewer_can_run_agent=False,
                )
            )
            await connection.execute(
                WorkspaceMembership.__table__.insert().values(
                    workspace_id=_EXISTING_WORKSPACE_ID,
                    user_id=_USER_ID,
                    role="owner",
                )
            )
        yield settings, engine, quoted_schema
    finally:
        if created:
            async with engine.begin() as connection:
                await connection.execute(text(f"DROP SCHEMA {quoted_schema} CASCADE"))
        await engine.dispose()


class _ControlledFieldRepository:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.first_call_started = asyncio.Event()
        self.release_first_call = asyncio.Event()

    async def clone_published_catalog(
        self,
        *,
        source_workspace_id: str,
        target_workspace_id: str,
    ) -> int:
        self.calls.append((source_workspace_id, target_workspace_id))
        if len(self.calls) == 1:
            self.first_call_started.set()
            await self.release_first_call.wait()
        return 1


@dataclass(frozen=True, slots=True)
class _CreationOutcome:
    workspace_id: str
    replayed: bool


async def _create_workspace(
    *,
    settings: Settings,
    engine: AsyncEngine,
    quoted_schema: str,
    field_repository: _ControlledFieldRepository,
    name: str,
    idempotency_key: str,
    started: asyncio.Event | None = None,
) -> _CreationOutcome:
    session_factory = create_postgres_session_factory(engine)
    async with session_factory() as session:
        await _set_search_path(session, quoted_schema)
        if started is not None:
            started.set()
        service = WorkspaceService(
            IdentityRepository(session),
            field_repository,  # type: ignore[arg-type]
            settings,
        )
        try:
            result = await service.create_workspace(
                organization_id=_ORGANIZATION_ID,
                user_id=_USER_ID,
                name=name,
                idempotency_key=idempotency_key,
            )
            await session.commit()
        except BaseException:
            await session.rollback()
            raise
        return _CreationOutcome(
            workspace_id=result.workspace.workspace_id,
            replayed=result.replayed,
        )


async def _assert_one_committed_creation(
    *,
    engine: AsyncEngine,
    quoted_schema: str,
    idempotency_key: str,
    expected_workspace_id: str,
) -> None:
    session_factory = create_postgres_session_factory(engine)
    async with session_factory() as observer:
        await _set_search_path(observer, quoted_schema)
        workspace_ids = tuple(
            await observer.scalars(
                select(Workspace.workspace_id).where(
                    Workspace.organization_id == _ORGANIZATION_ID,
                    Workspace.workspace_id != _EXISTING_WORKSPACE_ID,
                )
            )
        )
        membership_rows = (
            await observer.execute(
                select(
                    WorkspaceMembership.user_id,
                    WorkspaceMembership.role,
                ).where(WorkspaceMembership.workspace_id == expected_workspace_id)
            )
        ).all()
        memberships = tuple((row.user_id, row.role) for row in membership_rows)
        receipt_workspace_ids = tuple(
            await observer.scalars(
                select(WorkspaceCreationIdempotency.workspace_id).where(
                    WorkspaceCreationIdempotency.organization_id == _ORGANIZATION_ID,
                    WorkspaceCreationIdempotency.created_by_user_id == _USER_ID,
                    WorkspaceCreationIdempotency.idempotency_key == idempotency_key,
                )
            )
        )
        await observer.rollback()

    assert workspace_ids == (expected_workspace_id,)
    assert memberships == ((_USER_ID, "owner"),)
    assert receipt_workspace_ids == (expected_workspace_id,)


def test_workspace_creation_advisory_lock_exposes_receipt_after_commit() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (_, engine, quoted_schema):
            session_factory = create_postgres_session_factory(engine)
            async with session_factory() as first, session_factory() as second:
                await _set_search_path(first, quoted_schema)
                await _set_search_path(second, quoted_schema)
                first_repository = IdentityRepository(first)
                second_repository = IdentityRepository(second)
                idempotency_key = "workspace-create-visibility"

                await first_repository.lock_workspace_creation(
                    _ORGANIZATION_ID,
                    _USER_ID,
                    idempotency_key,
                )
                first_repository.add(
                    WorkspaceCreationIdempotency(
                        idempotency_id="wci_workspace_creation_visibility",
                        organization_id=_ORGANIZATION_ID,
                        created_by_user_id=_USER_ID,
                        idempotency_key=idempotency_key,
                        request_digest="a" * 64,
                        workspace_id=_EXISTING_WORKSPACE_ID,
                    )
                )
                await first_repository.flush()

                assert (
                    await second_repository.get_workspace_creation_idempotency(
                        _ORGANIZATION_ID,
                        _USER_ID,
                        idempotency_key,
                    )
                    is None
                )
                lock_waiter = asyncio.create_task(
                    second_repository.lock_workspace_creation(
                        _ORGANIZATION_ID,
                        _USER_ID,
                        idempotency_key,
                    )
                )
                try:
                    await asyncio.sleep(0.05)
                    assert not lock_waiter.done()

                    await first.commit()
                    await asyncio.wait_for(lock_waiter, timeout=10)
                    if engine.dialect.name == "mysql":
                        # InnoDB REPEATABLE READ keeps the earlier pre-lock
                        # snapshot until this transaction ends; a real second
                        # creator starts with the lock write and therefore gets
                        # a fresh read view on its first consistent read.
                        await second.commit()
                    visible = (
                        await second_repository.get_workspace_creation_idempotency(
                            _ORGANIZATION_ID,
                            _USER_ID,
                            idempotency_key,
                        )
                    )
                    assert visible is not None
                    assert visible.workspace_id == _EXISTING_WORKSPACE_ID
                finally:
                    await first.rollback()
                    await asyncio.gather(lock_waiter, return_exceptions=True)
                    await second.rollback()

    asyncio.run(exercise())


def test_independent_organization_creation_replays_without_a_workspace() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (settings, engine, quoted_schema):
            session_factory = create_postgres_session_factory(engine)
            field_repository = _ControlledFieldRepository()
            arguments = {
                "user_id": _USER_ID,
                "organization_name": "Independent Organization",
                "idempotency_key": "organization-create-independent",
            }
            outcomes = []
            for _ in range(2):
                async with session_factory() as session:
                    await _set_search_path(session, quoted_schema)
                    service = WorkspaceService(
                        IdentityRepository(session),
                        field_repository,  # type: ignore[arg-type]
                        settings,
                    )
                    outcomes.append(await service.create_organization(**arguments))
                    await session.commit()

            assert outcomes[0].replayed is False
            assert outcomes[1].replayed is True
            assert outcomes[0].organization.organization_id == (
                outcomes[1].organization.organization_id
            )
            assert outcomes[0].workspace is None
            assert outcomes[1].workspace is None
            assert field_repository.calls == []

            async with session_factory() as observer:
                await _set_search_path(observer, quoted_schema)
                organization_ids = tuple(
                    await observer.scalars(
                        select(Organization.organization_id).where(
                            Organization.name == "Independent Organization"
                        )
                    )
                )
                membership_roles = tuple(
                    await observer.scalars(
                        select(OrganizationMembership.role).where(
                            OrganizationMembership.organization_id
                            == outcomes[0].organization.organization_id
                        )
                    )
                )
                receipt_ids = tuple(
                    await observer.scalars(
                        select(OrganizationCreationIdempotency.organization_id).where(
                            OrganizationCreationIdempotency.created_by_user_id
                            == _USER_ID,
                            OrganizationCreationIdempotency.idempotency_key
                            == arguments["idempotency_key"],
                        )
                    )
                )
                audit_actions = tuple(
                    await observer.scalars(
                        select(OrganizationAuditLog.action).where(
                            OrganizationAuditLog.organization_id
                            == outcomes[0].organization.organization_id
                        )
                    )
                )
                await observer.rollback()

            assert organization_ids == (outcomes[0].organization.organization_id,)
            assert membership_roles == ("owner",)
            assert receipt_ids == (outcomes[0].organization.organization_id,)
            assert audit_actions == ("organization.created",)

    asyncio.run(exercise())


def test_concurrent_same_workspace_request_commits_one_set_of_side_effects() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (settings, engine, quoted_schema):
            field_repository = _ControlledFieldRepository()
            idempotency_key = "workspace-create-same-payload"
            second_started = asyncio.Event()
            tasks: list[asyncio.Task[_CreationOutcome]] = []
            try:
                first_task = asyncio.create_task(
                    _create_workspace(
                        settings=settings,
                        engine=engine,
                        quoted_schema=quoted_schema,
                        field_repository=field_repository,
                        name="Concurrent Research",
                        idempotency_key=idempotency_key,
                    )
                )
                tasks.append(first_task)
                await asyncio.wait_for(
                    field_repository.first_call_started.wait(),
                    timeout=10,
                )
                second_task = asyncio.create_task(
                    _create_workspace(
                        settings=settings,
                        engine=engine,
                        quoted_schema=quoted_schema,
                        field_repository=field_repository,
                        name="Concurrent Research",
                        idempotency_key=idempotency_key,
                        started=second_started,
                    )
                )
                tasks.append(second_task)
                await asyncio.wait_for(second_started.wait(), timeout=10)
                await asyncio.sleep(0.05)
                assert not second_task.done()

                field_repository.release_first_call.set()
                first_outcome, second_outcome = await asyncio.gather(*tasks)

                assert first_outcome.replayed is False
                assert second_outcome.replayed is True
                assert second_outcome.workspace_id == first_outcome.workspace_id
                assert field_repository.calls == [
                    (DEFAULT_WORKSPACE_ID, first_outcome.workspace_id)
                ]
                await _assert_one_committed_creation(
                    engine=engine,
                    quoted_schema=quoted_schema,
                    idempotency_key=idempotency_key,
                    expected_workspace_id=first_outcome.workspace_id,
                )
            finally:
                field_repository.release_first_call.set()
                await asyncio.gather(*tasks, return_exceptions=True)

    asyncio.run(exercise())


def test_concurrent_different_payload_for_same_key_commits_one_and_conflicts() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (settings, engine, quoted_schema):
            field_repository = _ControlledFieldRepository()
            idempotency_key = "workspace-create-different-payload"
            second_started = asyncio.Event()
            tasks: list[asyncio.Task[_CreationOutcome]] = []
            try:
                first_task = asyncio.create_task(
                    _create_workspace(
                        settings=settings,
                        engine=engine,
                        quoted_schema=quoted_schema,
                        field_repository=field_repository,
                        name="Concurrent Research",
                        idempotency_key=idempotency_key,
                    )
                )
                tasks.append(first_task)
                await asyncio.wait_for(
                    field_repository.first_call_started.wait(),
                    timeout=10,
                )
                second_task = asyncio.create_task(
                    _create_workspace(
                        settings=settings,
                        engine=engine,
                        quoted_schema=quoted_schema,
                        field_repository=field_repository,
                        name="Different Workspace",
                        idempotency_key=idempotency_key,
                        started=second_started,
                    )
                )
                tasks.append(second_task)
                await asyncio.wait_for(second_started.wait(), timeout=10)
                await asyncio.sleep(0.05)
                assert not second_task.done()

                field_repository.release_first_call.set()
                first_outcome = await first_task
                with pytest.raises(WorkspaceIdempotencyConflictError):
                    await second_task

                assert first_outcome.replayed is False
                assert field_repository.calls == [
                    (DEFAULT_WORKSPACE_ID, first_outcome.workspace_id)
                ]
                await _assert_one_committed_creation(
                    engine=engine,
                    quoted_schema=quoted_schema,
                    idempotency_key=idempotency_key,
                    expected_workspace_id=first_outcome.workspace_id,
                )
            finally:
                field_repository.release_first_call.set()
                await asyncio.gather(*tasks, return_exceptions=True)

    asyncio.run(exercise())
