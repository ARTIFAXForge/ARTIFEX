from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx2
import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from artifex.core.settings import Settings
from artifex.evaluation.job_comprehensive_quality import (
    JobComprehensiveEvaluationResult,
    summarize_current_job_quality,
)
from artifex.ingestion.job_status import (
    JobStatusClassification,
    RefreshEnrollment,
)
from artifex.ingestion.status_refresh_worker import StatusRefreshWorker
from artifex.models import Base
from artifex.models.base import DEFAULT_ORGANIZATION_ID, DEFAULT_WORKSPACE_ID
from artifex.models.data_source import DataSource
from artifex.models.identity import Organization, User, Workspace
from artifex.models.job_comprehensive_quality import (
    JobStatusObservation,
    JobStatusRefreshState,
)
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.source_discovery import CrawlProfile
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.job_status import (
    DiscoveryListingObservation,
    JobStatusRepository,
    status_observation_input,
)
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)
from artifex.websearch import (
    OfflineSearchProvider,
    WebSearchService,
    WebSearchServiceConfig,
)


_RUN_POSTGRES_INTEGRATION = "ARTIFEX_RUN_POSTGRES_INTEGRATION"
_TEST_TABLES = (
    User.__table__,
    Organization.__table__,
    Workspace.__table__,
    DataSource.__table__,
    CrawlProfile.__table__,
    RawJobPosting.__table__,
    JobStatusObservation.__table__,
    JobStatusRefreshState.__table__,
)
NOW = datetime(2026, 8, 22, 8, tzinfo=UTC)
FIXTURES = Path(__file__).parents[1] / "fixtures"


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


async def _set_local_search_path(
    bind: AsyncConnection,
    quoted_schema: str | None,
) -> None:
    if not quoted_schema or bind.dialect.name == "mysql":
        return
    await bind.execute(text(f"SET LOCAL search_path TO {quoted_schema}"))


async def _set_session_search_path(
    session: AsyncSession,
    quoted_schema: str | None,
) -> None:
    if not quoted_schema or session.get_bind().dialect.name == "mysql":
        return
    await session.execute(text(f"SET search_path TO {quoted_schema}"))


async def _seed_status_fixtures(connection) -> None:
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
    await connection.execute(
        DataSource.__table__.insert().values(
            workspace_id=DEFAULT_WORKSPACE_ID,
            source_id="src_jobs",
            name="Fixture Jobs",
            source_type="job_board",
            trust_level="high",
            status="active",
        )
    )
    await connection.execute(
        RawJobPosting.__table__.insert().values(
            workspace_id=DEFAULT_WORKSPACE_ID,
            raw_posting_id="raw_job_001",
            source_id="src_jobs",
            external_id="job-123",
            title="高级后端工程师",
            company="示例科技",
            raw_text="负责后端系统开发。",
            source_url="https://jobs.example.com/job/job-123",
            content_hash="a" * 64,
            published_at=NOW - timedelta(days=1),
            collected_at=NOW,
            processing_status="completed",
        )
    )


async def _reset_mysql_tables(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        for table in _TEST_TABLES:
            await connection.execute(text(f"TRUNCATE TABLE `{table.name}`"))
        await connection.execute(text("SET FOREIGN_KEY_CHECKS=1"))


@asynccontextmanager
async def _isolated_postgres() -> AsyncIterator[tuple[AsyncEngine, str]]:
    engine = create_postgres_engine(_postgres_test_settings())
    if engine.dialect.name == "mysql":
        await _reset_mysql_tables(engine)
        try:
            async with engine.begin() as connection:
                await _seed_status_fixtures(connection)
            yield engine, ""
        finally:
            await _reset_mysql_tables(engine)
            await engine.dispose()
        return
    schema = f"artifex_status_test_{uuid4().hex}"
    quoted_schema = engine.dialect.identifier_preparer.quote(schema)
    created = False
    try:
        async with engine.begin() as connection:
            await connection.execute(text(f"CREATE SCHEMA {quoted_schema}"))
            await _set_local_search_path(connection, quoted_schema)
            await connection.run_sync(
                lambda sync_connection: Base.metadata.create_all(
                    sync_connection,
                    tables=list(_TEST_TABLES),
                )
            )
            await _seed_status_fixtures(connection)
        created = True
        yield engine, quoted_schema
    finally:
        if created:
            async with engine.begin() as connection:
                await connection.execute(text(f"DROP SCHEMA {quoted_schema} CASCADE"))
        await engine.dispose()


def _observation(
    observation_id: str,
    refresh_attempt_id: str,
    observed_at: datetime,
) -> JobStatusObservation:
    return JobStatusObservation(
        workspace_id=DEFAULT_WORKSPACE_ID,
        observation_id=observation_id,
        refresh_attempt_id=refresh_attempt_id,
        raw_posting_id="raw_job_001",
        observed_status="active",
        observed_at=observed_at,
        evidence_type="page_marker",
        evidence_digest="e" * 64,
        evidence_payload={"http_status": 200, "marker": "open"},
        source_snapshot_ref=None,
        classification_policy_version="fixture-classifier-v1",
        confidence=Decimal("0.9900"),
        observation_origin="realtime",
    )


def test_postgres_refresh_claim_fencing_and_attempt_idempotency() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (engine, quoted_schema):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            async with session_factory() as session:
                await _set_session_search_path(session, quoted_schema)
                set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
                await JobStatusRepository(session).upsert_refresh_state(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    raw_posting_id="raw_job_001",
                    enrollment=RefreshEnrollment(
                        refreshability="eligible",
                        normalized_source_url=("https://jobs.example.com/job/job-123"),
                        status="pending",
                        next_refresh_at=NOW,
                    ),
                    now=NOW,
                )
                await session.commit()

            async with (
                session_factory() as owner,
                session_factory() as competitor,
            ):
                await _set_session_search_path(owner, quoted_schema)
                await _set_session_search_path(competitor, quoted_schema)
                set_workspace_scope_bypass(owner)
                set_workspace_scope_bypass(competitor)
                first = await JobStatusRepository(owner).claim_due(
                    worker_id="worker-1",
                    now=NOW,
                    locked_until=NOW + timedelta(seconds=1),
                )
                assert first is not None
                assert (
                    await JobStatusRepository(competitor).claim_due(
                        worker_id="worker-2",
                        now=NOW,
                        locked_until=NOW + timedelta(minutes=1),
                    )
                    is None
                )
                await competitor.rollback()
                await owner.commit()

            takeover_at = NOW + timedelta(seconds=2)
            async with session_factory() as takeover:
                await _set_session_search_path(takeover, quoted_schema)
                set_workspace_scope_bypass(takeover)
                second = await JobStatusRepository(takeover).claim_due(
                    worker_id="worker-2",
                    now=takeover_at,
                    locked_until=takeover_at + timedelta(minutes=1),
                )
                assert second is not None
                assert second.reclaimed is True
                assert second.attempt_count == first.attempt_count + 1
                assert second.refresh_attempt_id == first.refresh_attempt_id
                await takeover.commit()

            async with session_factory() as stale_owner:
                await _set_session_search_path(stale_owner, quoted_schema)
                set_workspace_scope(stale_owner, DEFAULT_WORKSPACE_ID)
                assert (
                    await JobStatusRepository(stale_owner).complete_claim(
                        first,
                        observation=_observation(
                            "jobobs_stale",
                            first.refresh_attempt_id,
                            takeover_at,
                        ),
                        next_refresh_at=takeover_at + timedelta(days=1),
                        now=takeover_at,
                        http_status=200,
                        etag=None,
                        last_modified=None,
                        pending_status=None,
                        pending_status_count=0,
                        pending_status_first_seen_at=None,
                    )
                    is False
                )
                await stale_owner.rollback()

            async with session_factory() as winner:
                await _set_session_search_path(winner, quoted_schema)
                set_workspace_scope(winner, DEFAULT_WORKSPACE_ID)
                assert await JobStatusRepository(winner).complete_claim(
                    second,
                    observation=_observation(
                        "jobobs_winner",
                        second.refresh_attempt_id,
                        takeover_at,
                    ),
                    next_refresh_at=takeover_at + timedelta(days=1),
                    now=takeover_at,
                    http_status=200,
                    etag='"new"',
                    last_modified=None,
                    pending_status=None,
                    pending_status_count=0,
                    pending_status_first_seen_at=None,
                )
                await winner.commit()

            async with session_factory() as observer:
                await _set_session_search_path(observer, quoted_schema)
                set_workspace_scope(observer, DEFAULT_WORKSPACE_ID)
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(JobStatusObservation)
                    )
                    == 1
                )
                state = await observer.get(
                    JobStatusRefreshState,
                    "raw_job_001",
                )
                assert state is not None
                assert state.status == "waiting"
                assert state.refresh_attempt_id is None
                assert state.attempt_count == second.attempt_count
                await observer.rollback()

    asyncio.run(exercise())


def test_discovery_replay_preserves_a_newer_postgres_refresh_lease() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (engine, quoted_schema):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            observation = DiscoveryListingObservation(
                raw_posting_id="raw_job_001",
                source_id="src_jobs",
                source_job_key="src_jobs:external_id:job-123",
                crawl_run_id="crawl_replayed",
                endpoint_id="endpoint_jobs",
                observed_status="active",
                observed_at=NOW,
                listing_url="https://jobs.example.com/openings",
            )
            enrollment = RefreshEnrollment(
                refreshability="eligible",
                normalized_source_url="https://jobs.example.com/job/job-123",
                status="pending",
                next_refresh_at=NOW,
            )
            async with session_factory() as session:
                await _set_session_search_path(session, quoted_schema)
                set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
                repository = JobStatusRepository(session)
                await repository.upsert_refresh_state(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    raw_posting_id="raw_job_001",
                    enrollment=enrollment,
                    now=NOW,
                )
                assert await repository.record_discovery_observations(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    observations=(observation,),
                    now=NOW,
                ) == 1
                await session.commit()

            async with session_factory() as session:
                await _set_session_search_path(session, quoted_schema)
                set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
                repository = JobStatusRepository(session)
                await repository.upsert_refresh_state(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    raw_posting_id="raw_job_001",
                    enrollment=enrollment,
                    now=NOW + timedelta(seconds=1),
                )
                claim = await repository.claim_due(
                    worker_id="newer-worker",
                    now=NOW + timedelta(seconds=1),
                    locked_until=NOW + timedelta(minutes=5),
                )
                assert claim is not None
                await session.commit()

            async with session_factory() as session:
                await _set_session_search_path(session, quoted_schema)
                set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
                repository = JobStatusRepository(session)
                assert await repository.record_discovery_observations(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    observations=(observation,),
                    now=NOW + timedelta(seconds=2),
                ) == 0
                await session.commit()

            async with session_factory() as session:
                await _set_session_search_path(session, quoted_schema)
                set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
                state = await session.get(JobStatusRefreshState, "raw_job_001")
                assert state is not None
                assert state.status == "running"
                assert state.locked_by == "newer-worker"
                assert state.refresh_attempt_id == claim.refresh_attempt_id

    asyncio.run(exercise())


def test_postgres_allows_same_evidence_in_new_attempt_but_bounds_payload() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (engine, quoted_schema):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            async with session_factory() as session:
                await _set_session_search_path(session, quoted_schema)
                set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
                session.add_all(
                    (
                        _observation("jobobs_1", "jdrfr_1", NOW),
                        _observation(
                            "jobobs_2",
                            "jdrfr_2",
                            NOW + timedelta(days=1),
                        ),
                    )
                )
                await session.commit()

            async with session_factory() as observer:
                await _set_session_search_path(observer, quoted_schema)
                set_workspace_scope(observer, DEFAULT_WORKSPACE_ID)
                assert (
                    await observer.scalar(
                        select(func.count()).select_from(JobStatusObservation)
                    )
                    == 2
                )
                await observer.rollback()

            async with session_factory() as oversized:
                await _set_session_search_path(oversized, quoted_schema)
                set_workspace_scope(oversized, DEFAULT_WORKSPACE_ID)
                invalid = _observation("jobobs_large", "jdrfr_large", NOW)
                invalid.evidence_payload = {"excerpt": "x" * 9000}
                oversized.add(invalid)
                with pytest.raises((IntegrityError, OperationalError)):
                    await oversized.commit()
                await oversized.rollback()

    asyncio.run(exercise())


def test_status_observations_remain_workspace_scoped() -> None:
    async def exercise() -> None:
        async with _isolated_postgres() as (engine, quoted_schema):
            session_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
            async with session_factory() as session:
                await _set_session_search_path(session, quoted_schema)
                set_workspace_scope_bypass(session)
                await session.execute(
                    Workspace.__table__.insert().values(
                        workspace_id="ws_other",
                        organization_id=DEFAULT_ORGANIZATION_ID,
                        name="Other Workspace",
                        slug="other",
                    )
                )
                await session.execute(
                    DataSource.__table__.insert().values(
                        workspace_id="ws_other",
                        source_id="src_other",
                        name="Other Jobs",
                        source_type="job_board",
                        trust_level="high",
                        status="active",
                    )
                )
                await session.execute(
                    RawJobPosting.__table__.insert().values(
                        workspace_id="ws_other",
                        raw_posting_id="raw_job_other",
                        source_id="src_other",
                        external_id="job-other",
                        title="Other Job",
                        raw_text="Other content",
                        source_url="https://jobs.example.com/job/job-other",
                        content_hash="b" * 64,
                        collected_at=NOW,
                        processing_status="completed",
                    )
                )
                session.add(_observation("jobobs_default", "jdrfr_default", NOW))
                session.add(
                    JobStatusObservation(
                        workspace_id="ws_other",
                        observation_id="jobobs_other",
                        refresh_attempt_id="jdrfr_other",
                        raw_posting_id="raw_job_other",
                        observed_status="active",
                        observed_at=NOW,
                        evidence_type="page_marker",
                        evidence_digest="f" * 64,
                        evidence_payload={"http_status": 200},
                        source_snapshot_ref=None,
                        classification_policy_version="fixture-classifier-v1",
                        confidence=Decimal("0.9900"),
                        observation_origin="realtime",
                    )
                )
                await session.commit()

            async with session_factory() as session:
                await _set_session_search_path(session, quoted_schema)
                set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
                visible = (await session.scalars(select(JobStatusObservation))).all()
                assert [item.observation_id for item in visible] == ["jobobs_default"]
                assert (
                    await JobStatusRepository(session).get_latest_observation(
                        "raw_job_other"
                    )
                    is None
                )

    asyncio.run(exercise())


def test_controlled_worker_e2e_updates_current_score_without_copying_snapshot() -> None:
    class ControlledClassifier:
        version = "controlled-classifier-v1"

        def classify(self, **kwargs: object) -> JobStatusClassification:
            response = kwargs["response"]
            body = response.content.decode("utf-8")  # type: ignore[union-attr]
            if "explicitly-closed" in body:
                return JobStatusClassification(
                    observed_status="closed",
                    evidence_type="page_marker",
                    machine_reason_code="POSTING_EXPLICITLY_CLOSED",
                    matched_marker_ids=("posting-id", "closed-status"),
                    matched_posting_identity="job-123",
                    confidence=0.99,
                )
            return JobStatusClassification(
                observed_status="active",
                evidence_type="page_marker",
                machine_reason_code="POSTING_OPEN_AND_APPLY_AVAILABLE",
                matched_marker_ids=("posting-id", "open-status", "apply-action"),
                matched_posting_identity="job-123",
                confidence=0.99,
            )

    async def exercise() -> None:
        async with _isolated_postgres() as (engine, quoted_schema):
            started_at = datetime.now(UTC)
            base_factory = create_postgres_session_factory(
                engine,
                workspace_id=DEFAULT_WORKSPACE_ID,
            )

            @asynccontextmanager
            async def session_factory() -> AsyncIterator[AsyncSession]:
                async with base_factory() as session:
                    await _set_session_search_path(session, quoted_schema)
                    yield session

            async with session_factory() as session:
                set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
                await JobStatusRepository(session).upsert_refresh_state(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    raw_posting_id="raw_job_001",
                    enrollment=RefreshEnrollment(
                        refreshability="eligible",
                        normalized_source_url=("https://jobs.example.com/job/job-123"),
                        status="pending",
                        next_refresh_at=started_at - timedelta(seconds=1),
                    ),
                    now=started_at,
                )
                await session.commit()

            page = {"mode": "active"}

            def handler(request: httpx2.Request) -> httpx2.Response:
                if page["mode"] == "rate_limited":
                    return httpx2.Response(429, request=request)
                body = (
                    b"<html>explicitly-closed</html>"
                    if page["mode"] == "closed"
                    else b"<html>open apply</html>"
                )
                return httpx2.Response(
                    200,
                    headers={"content-type": "text/html"},
                    content=body,
                    request=request,
                )

            async def resolver(_host: str, _port: int) -> tuple[str, ...]:
                return ("93.184.216.34",)

            async with httpx2.AsyncClient(
                transport=httpx2.MockTransport(handler),
                follow_redirects=False,
            ) as client:
                web_search = WebSearchService(
                    OfflineSearchProvider(),
                    client=client,
                    config=WebSearchServiceConfig(
                        domain_minimum_interval_seconds=0,
                    ),
                    resolver=resolver,
                )
                worker = StatusRefreshWorker(
                    session_factory,  # type: ignore[arg-type]
                    web_search,
                    ControlledClassifier(),
                    SimpleNamespace(
                        status_refresh_poll_interval_seconds=0.01,
                        status_refresh_lease_seconds=60.0,
                        status_refresh_lease_renew_interval_seconds=20.0,
                    ),  # type: ignore[arg-type]
                    worker_id="status-e2e-worker",
                )
                assert await worker.run_once() is True

                async with session_factory() as session:
                    set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
                    active = await JobStatusRepository(session).get_latest_observation(
                        "raw_job_001"
                    )
                    assert active is not None
                    assert active.observed_status == "active"
                    await session.execute(
                        update(JobStatusRefreshState)
                        .where(JobStatusRefreshState.raw_posting_id == "raw_job_001")
                        .values(
                            next_refresh_at=datetime.now(UTC) - timedelta(seconds=1)
                        )
                    )
                    await session.commit()

                page["mode"] = "closed"
                assert await worker.run_once() is True

                async with session_factory() as session:
                    set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
                    closed = await JobStatusRepository(session).get_latest_observation(
                        "raw_job_001"
                    )
                    assert closed is not None
                    assert closed.observed_status == "closed"
                    assert (
                        await session.scalar(
                            select(func.count()).select_from(JobStatusObservation)
                        )
                        == 2
                    )
                    await session.execute(
                        update(JobStatusRefreshState)
                        .where(JobStatusRefreshState.raw_posting_id == "raw_job_001")
                        .values(
                            next_refresh_at=datetime.now(UTC) - timedelta(seconds=1)
                        )
                    )
                    await session.commit()

                page["mode"] = "rate_limited"
                assert await worker.run_once() is True

            async with session_factory() as session:
                set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
                latest = await JobStatusRepository(session).get_latest_observation(
                    "raw_job_001"
                )
                state = await session.get(JobStatusRefreshState, "raw_job_001")
                assert latest is not None
                assert latest.observed_status == "closed"
                assert state is not None
                assert state.last_error_code == "HTTP_429"
                assert state.consecutive_failures == 1
                assert (
                    await session.scalar(
                        select(func.count()).select_from(JobStatusObservation)
                    )
                    == 2
                )
                latest_input = status_observation_input(latest)
                latest_observed_at = latest.observed_at
                await session.rollback()

            snapshot = JobComprehensiveEvaluationResult.model_validate_json(
                (FIXTURES / "jd_comprehensive_quality_scored.json").read_text()
            )
            snapshot_before = snapshot.model_dump(mode="json")
            current = summarize_current_job_quality(
                snapshot_evaluation_id="jdeval_static_001",
                snapshot=snapshot,
                published_at=NOW - timedelta(days=3),
                collected_at=NOW - timedelta(days=1),
                source_type="job_board",
                latest_observation=latest_input,
                query_as_of=latest_observed_at + timedelta(minutes=1),
            )
            assert current.observed_status == "closed"
            assert current.market_freshness_score == 0.0
            assert current.current_active_count_eligible is False
            assert current.jd_overall_score is not None
            assert snapshot.model_dump(mode="json") == snapshot_before

    asyncio.run(exercise())
