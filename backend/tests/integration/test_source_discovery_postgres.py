from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import os
from uuid import uuid4

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.settings import Settings
from artifex.ingestion.job_status import RefreshEnrollment
from artifex.models.data_source import DataSource
from artifex.models.identity import Organization, Workspace
from artifex.models.import_task import (
    ImportItemStatus,
    ImportReviewStatus,
    ImportTask,
    ImportTaskItem,
    ImportTaskOrigin,
    TaskStatus,
)
from artifex.models.job import Job
from artifex.models.job_comprehensive_quality import (
    JobStatusObservation,
    JobStatusRefreshState,
)
from artifex.models.occupation_field import OccupationField
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.source_discovery import (
    CandidateStatus,
    CrawlProfile,
    CrawlRun,
    CrawlRunType,
    CrawlTriggerType,
    DataSourceEndpoint,
    JobCandidate,
    JobSourceBinding,
)
from artifex.storage.postgres import create_postgres_engine
from artifex.storage.postgres.import_tasks import ImportTaskRepository
from artifex.storage.postgres.job_status import (
    DISCOVERY_LISTING_MONITORED_REASON,
    DISCOVERY_LISTING_STATUS_POLICY_VERSION,
    DiscoveryListingObservation,
    JobStatusRepository,
)
from artifex.storage.postgres.source_discovery import (
    ObservedCandidate,
    SourceDiscoveryRepository,
)
from artifex.storage.postgres.workspace_scope import set_workspace_scope


_RUN_POSTGRES_INTEGRATION = "ARTIFEX_RUN_POSTGRES_INTEGRATION"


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


def test_discovery_page_inserts_candidates_in_one_postgres_statement() -> None:
    async def exercise() -> None:
        engine = create_postgres_engine(_postgres_test_settings())
        suffix = uuid4().hex
        workspace_id = f"ws_source_batch_{suffix}"
        source_id = f"src_source_batch_{suffix}"
        endpoint_id = f"endpoint_source_batch_{suffix}"
        profile_id = f"profile_source_batch_{suffix}"
        now = datetime.now(UTC)
        candidate_inserts: list[str] = []

        @event.listens_for(engine.sync_engine, "before_cursor_execute")
        def capture_candidate_inserts(
            _connection,
            _cursor,
            statement,
            _parameters,
            _context,
            _executemany,
        ) -> None:
            if "INTO job_candidates" in statement:
                candidate_inserts.append(statement)

        try:
            async with engine.connect() as connection:
                transaction = await connection.begin()
                session = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    set_workspace_scope(session, workspace_id)
                    organization_id = f"org_source_batch_{suffix}"
                    session.add_all(
                        [
                            Organization(
                                organization_id=organization_id,
                                name="Source Batch Integration",
                                slug=f"source-batch-{suffix}",
                            ),
                            Workspace(
                                workspace_id=workspace_id,
                                organization_id=organization_id,
                                name="Source Batch Integration",
                                slug="source-batch",
                            ),
                        ]
                    )
                    await session.flush()
                    source = DataSource(
                        workspace_id=workspace_id,
                        source_id=source_id,
                        name=f"Source Batch {suffix}",
                        source_type="company_site",
                        base_url="https://jobs.example.com/",
                        allowed_domains=["example.com"],
                        crawl_enabled=True,
                        crawl_interval_seconds=3600,
                        trust_level="medium",
                        status="active",
                        health_score=Decimal("1"),
                    )
                    session.add_all(
                        [
                            source,
                            DataSourceEndpoint(
                                workspace_id=workspace_id,
                                endpoint_id=endpoint_id,
                                source_id=source_id,
                                name="Open roles",
                                url="https://jobs.example.com/openings",
                                endpoint_type="listing",
                                fetch_mode="http",
                                scope_json={},
                                priority=10,
                                enabled=True,
                                endpoint_status="active",
                            ),
                        ]
                    )
                    await session.flush()
                    session.add(
                        CrawlProfile(
                            workspace_id=workspace_id,
                            profile_id=profile_id,
                            source_id=source_id,
                            version=1,
                            profile_json={
                                "schema_version": "source-crawl-profile/1.0",
                                "endpoints": [],
                            },
                            confidence=Decimal("1"),
                            test_report_json={},
                            profile_status="active",
                            created_by="integration-test",
                            activated_at=now,
                        )
                    )
                    await session.flush()
                    source.active_profile_id = profile_id
                    repository = SourceDiscoveryRepository(session)
                    await repository.create_run(
                        workspace_id=workspace_id,
                        source_id=source_id,
                        run_type=CrawlRunType.FULL,
                        trigger_type=CrawlTriggerType.MANUAL,
                        endpoint_ids=(endpoint_id,),
                        profile_id=profile_id,
                    )
                    claim = await repository.claim_next_run(
                        worker_id="source-batch-integration",
                        now=now,
                        locked_until=now + timedelta(minutes=5),
                    )
                    assert claim is not None
                    endpoint = (await repository.list_endpoints(source_id))[0]
                    observations = tuple(
                        ObservedCandidate(
                            source_job_key=f"{source_id}:external_id:REQ-{index:03d}",
                            identity_kind="external_id",
                            external_job_id=f"REQ-{index:03d}",
                            detail_url=None,
                            canonical_url=None,
                            api_resource_url=None,
                            title=f"Platform Engineer {index:03d}",
                            location="Shanghai",
                            date_posted=now,
                            description="Build reliable systems. " * 5,
                            listing_url="https://jobs.example.com/openings?page=1",
                            page_no=1,
                            cursor_token=None,
                            item_index=index,
                            scope_json={},
                            page_param="page",
                        )
                        for index in range(100)
                    )
                    result = await repository.persist_discovery_page(
                        claim=claim,
                        endpoint=endpoint,
                        profile_id=profile_id,
                        observations=observations,
                        fetched_at=now + timedelta(seconds=1),
                        checkpoint_type="page",
                        checkpoint_json={"page_no": 1},
                        boundary_job_key=None,
                        full_scan=True,
                    )
                    assert len(result.new_candidate_ids) == 100
                    assert result.known_count == 0
                    assert len(candidate_inserts) == 1
                    assert (
                        await session.scalar(
                            select(func.count())
                            .select_from(JobCandidate)
                            .where(JobCandidate.source_id == source_id)
                        )
                        == 100
                    )
                    replayed = await repository.persist_discovery_page(
                        claim=claim,
                        endpoint=endpoint,
                        profile_id=profile_id,
                        observations=observations,
                        fetched_at=now + timedelta(seconds=2),
                        checkpoint_type="page",
                        checkpoint_json={"page_no": 1},
                        boundary_job_key=None,
                        full_scan=True,
                    )
                    assert replayed.new_candidate_ids == ()
                    assert len(candidate_inserts) == 1
                finally:
                    await session.close()
                    await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_discovered_candidates_share_one_source_review_across_runs() -> None:
    async def exercise() -> None:
        engine = create_postgres_engine(_postgres_test_settings())
        suffix = uuid4().hex
        organization_id = f"org_source_discovery_{suffix}"
        workspace_id = f"ws_source_discovery_{suffix}"
        source_id = f"src_source_discovery_{suffix}"
        endpoint_id = f"endpoint_source_discovery_{suffix}"
        profile_id = f"profile_source_discovery_{suffix}"
        now = datetime.now(UTC)
        try:
            async with engine.connect() as connection:
                transaction = await connection.begin()
                session = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    set_workspace_scope(session, workspace_id)
                    session.add_all(
                        [
                            Organization(
                                organization_id=organization_id,
                                name="Source Discovery Integration",
                                slug=f"source-discovery-{suffix}",
                            ),
                            Workspace(
                                workspace_id=workspace_id,
                                organization_id=organization_id,
                                name="Source Discovery Integration",
                                slug="source-discovery",
                            ),
                        ]
                    )
                    await session.flush()
                    source = DataSource(
                        workspace_id=workspace_id,
                        source_id=source_id,
                        name=f"Source Discovery {suffix}",
                        source_type="job_board",
                        base_url="https://jobs.example.com/",
                        allowed_domains=["example.com"],
                        crawl_enabled=True,
                        crawl_interval_seconds=3600,
                        trust_level="medium",
                        status="active",
                        health_score=Decimal("1"),
                    )
                    endpoint = DataSourceEndpoint(
                        workspace_id=workspace_id,
                        endpoint_id=endpoint_id,
                        source_id=source_id,
                        name="Open roles",
                        url="https://jobs.example.com/openings",
                        endpoint_type="listing",
                        fetch_mode="browser",
                        scope_json={},
                        priority=10,
                        enabled=True,
                        endpoint_status="active",
                    )
                    session.add_all([source, endpoint])
                    await session.flush()
                    session.add(
                        CrawlProfile(
                            workspace_id=workspace_id,
                            profile_id=profile_id,
                            source_id=source_id,
                            version=1,
                            profile_json={
                                "schema_version": "source-crawl-profile/1.0",
                                "endpoints": [],
                            },
                            confidence=Decimal("1"),
                            test_report_json={},
                            profile_status="active",
                            created_by="integration-test",
                            activated_at=now,
                        )
                    )
                    await session.flush()
                    source.active_profile_id = profile_id
                    repository = SourceDiscoveryRepository(session)
                    run = await repository.create_run(
                        workspace_id=workspace_id,
                        source_id=source_id,
                        run_type=CrawlRunType.INCREMENTAL,
                        trigger_type=CrawlTriggerType.MANUAL,
                        endpoint_ids=(endpoint_id,),
                        reason="integration-test",
                        profile_id=profile_id,
                    )
                    await session.flush()
                    claim = await repository.claim_next_run(
                        worker_id="source-discovery-integration",
                        now=now,
                        locked_until=now + timedelta(minutes=5),
                    )
                    assert claim is not None
                    endpoint_record = (await repository.list_endpoints(source_id))[0]
                    observations = tuple(
                        ObservedCandidate(
                            source_job_key=(f"{source_id}:external_id:REQ-{index:03d}"),
                            identity_kind="external_id",
                            external_job_id=f"REQ-{index:03d}",
                            detail_url=(f"https://jobs.example.com/jobs/{index:03d}"),
                            canonical_url=None,
                            api_resource_url=None,
                            title=f"AI Engineer {index:03d}",
                            location="Shanghai",
                            date_posted=now,
                            description=None,
                            listing_url=("https://jobs.example.com/openings?page=1"),
                            page_no=1,
                            cursor_token=None,
                            item_index=index,
                            scope_json={},
                            page_param="page",
                        )
                        for index in range(51)
                    )
                    persist_args = {
                        "claim": claim,
                        "endpoint": endpoint_record,
                        "profile_id": profile_id,
                        "observations": observations,
                        "fetched_at": now + timedelta(seconds=1),
                        "checkpoint_type": "page",
                        "checkpoint_json": {
                            "url": observations[0].listing_url,
                            "page_no": 1,
                            "last_scanned_page": 1,
                        },
                        "boundary_job_key": None,
                        "full_scan": False,
                    }
                    first = await repository.persist_discovery_page(**persist_args)
                    second = await repository.persist_discovery_page(**persist_args)
                    assert len(first.new_candidate_ids) == 51
                    assert second.new_candidate_ids == ()
                    assert await repository.complete_run(
                        claim,
                        now=now + timedelta(seconds=2),
                        stats_json={"integration": True},
                    )

                    first_task_ids = await repository.package_discovered_candidates(
                        now=now + timedelta(seconds=3)
                    )
                    await session.flush()
                    assert len(first_task_ids) == 1

                    later_run = await repository.create_run(
                        workspace_id=workspace_id,
                        source_id=source_id,
                        run_type=CrawlRunType.INCREMENTAL,
                        trigger_type=CrawlTriggerType.MANUAL,
                        endpoint_ids=(endpoint_id,),
                        reason="integration-test-repeat",
                        profile_id=profile_id,
                    )
                    await session.flush()
                    later_claim = await repository.claim_next_run(
                        worker_id="source-discovery-integration-repeat",
                        now=now,
                        locked_until=now + timedelta(minutes=5),
                    )
                    assert later_claim is not None
                    assert later_claim.run_id == later_run.run_id
                    later_observations = (
                        *observations,
                        replace(
                            observations[0],
                            source_job_key=f"{source_id}:external:REQ-NEW-051",
                            external_job_id="REQ-NEW-051",
                            detail_url="https://jobs.example.com/jobs/new-051",
                            title="AI Engineer New 051",
                            item_index=51,
                        ),
                    )
                    repeated = await repository.persist_discovery_page(
                        **{
                            **persist_args,
                            "claim": later_claim,
                            "observations": later_observations,
                            "fetched_at": now + timedelta(seconds=2),
                        }
                    )
                    assert len(repeated.new_candidate_ids) == 1
                    assert repeated.known_count == 51
                    assert await repository.complete_run(
                        later_claim,
                        now=now + timedelta(seconds=3),
                        stats_json={"repeat": True},
                    )
                    original_run_id = await session.scalar(
                        select(JobCandidate.crawl_run_id).where(
                            JobCandidate.candidate_id == first.new_candidate_ids[0]
                        )
                    )
                    assert original_run_id == run.run_id

                    task_ids = await repository.package_discovered_candidates(
                        now=now + timedelta(seconds=4)
                    )
                    await session.flush()
                    assert task_ids == first_task_ids
                    task_item_counts = [
                        int(
                            await session.scalar(
                                select(func.count())
                                .select_from(ImportTaskItem)
                                .where(ImportTaskItem.task_id == task_id)
                            )
                            or 0
                        )
                        for task_id in task_ids
                    ]
                    assert task_item_counts == [52]
                    tasks = list(
                        (
                            await session.scalars(
                                select(ImportTask)
                                .where(ImportTask.task_id.in_(task_ids))
                                .order_by(ImportTask.created_at, ImportTask.task_id)
                            )
                        ).all()
                    )
                    assert all(
                        task.review_status == ImportReviewStatus.PENDING.value
                        and task.accepted_count == 0
                        and task.discovery_run_count == 2
                        and task.discovery_run_id is None
                        for task in tasks
                    )

                    assert (
                        await repository.claim_next_candidate(
                            worker_id="source-candidate-before-review",
                            now=now + timedelta(seconds=4),
                            locked_until=now + timedelta(minutes=5),
                            max_attempts=5,
                        )
                        is None
                    )
                    selected_item_id = await session.scalar(
                        select(func.min(ImportTaskItem.item_id)).where(
                            ImportTaskItem.task_id == task_ids[0]
                        )
                    )
                    assert selected_item_id is not None
                    review = await repository.review_candidate_import_task(
                        task_id=task_ids[0],
                        approve=True,
                        selected_item_ids=(int(selected_item_id),),
                        actor_id="actor_integration_admin",
                        now=now + timedelta(seconds=5),
                    )
                    assert review is not None
                    assert review.selected_count == 1
                    assert review.rejected_count == 0
                    assert review.pending_count == 51
                    assert review.import_task_id not in {None, task_ids[0]}
                    pending_task = await session.scalar(
                        select(ImportTask).where(ImportTask.task_id == task_ids[0])
                    )
                    selected_task = await session.scalar(
                        select(ImportTask).where(
                            ImportTask.task_id == review.import_task_id
                        )
                    )
                    assert pending_task is not None
                    assert selected_task is not None
                    assert pending_task.review_status == ImportReviewStatus.PENDING.value
                    assert pending_task.accepted_count == 0
                    assert selected_task.review_status == ImportReviewStatus.PREPARING.value
                    assert selected_task.accepted_count == 1
                    remaining_item_count = int(
                        await session.scalar(
                            select(func.count())
                            .select_from(ImportTaskItem)
                            .where(ImportTaskItem.task_id == task_ids[0])
                        )
                        or 0
                    )
                    selected_item_count = int(
                        await session.scalar(
                            select(func.count())
                            .select_from(ImportTaskItem)
                            .where(ImportTaskItem.task_id == review.import_task_id)
                        )
                        or 0
                    )
                    assert (remaining_item_count, selected_item_count) == (51, 1)
                    candidate_claim = await repository.claim_next_candidate(
                        worker_id="source-candidate-integration",
                        now=now + timedelta(seconds=6),
                        locked_until=now + timedelta(minutes=5),
                        max_attempts=5,
                    )
                    assert candidate_claim is not None
                    assert (
                        candidate_claim.previous_status
                        == CandidateStatus.APPROVED.value
                    )
                    assert candidate_claim.attempt_count == 1
                    assert await repository.release_candidate_claim(
                        candidate_claim,
                        now=now + timedelta(seconds=7),
                    )
                    cancelled_task_ids = await ImportTaskRepository(
                        session
                    ).cancel_tasks(
                        [str(review.import_task_id)],
                        now=now + timedelta(seconds=8),
                    )
                    assert cancelled_task_ids == [review.import_task_id]
                    await session.flush()
                    assert selected_task.status == TaskStatus.CANCELLED.value
                    selected_item_status = await session.scalar(
                        select(ImportTaskItem.status).where(
                            ImportTaskItem.task_id == review.import_task_id
                        )
                    )
                    selected_candidate_status = await session.scalar(
                        select(JobCandidate.candidate_status).where(
                            JobCandidate.import_task_id == review.import_task_id
                        )
                    )
                    assert selected_item_status == ImportItemStatus.REJECTED.value
                    assert selected_candidate_status == CandidateStatus.DISMISSED.value
                    remaining_review = await repository.review_candidate_import_task(
                        task_id=task_ids[0],
                        approve=True,
                        select_all=True,
                        selected_item_ids=(),
                        actor_id="actor_integration_admin",
                        now=now + timedelta(seconds=9),
                    )
                    assert remaining_review is not None
                    assert remaining_review.import_task_id == task_ids[0]
                    assert remaining_review.selected_count == 51
                    assert remaining_review.rejected_count == 0
                    assert remaining_review.pending_count == 0
                    record = await repository.get_run(run.run_id)
                    assert record is not None
                    assert record.pages_fetched == 1
                    assert record.new_candidates == 51
                    assert (
                        record.candidate_status_counts[CandidateStatus.APPROVED.value]
                        == 50
                    )
                    assert (
                        record.candidate_status_counts[
                            CandidateStatus.PENDING_REVIEW.value
                        ]
                        == 0
                    )
                    assert record.candidate_status_counts.get(
                        CandidateStatus.DISMISSED.value,
                        0,
                    ) == 1
                    assert record.candidate_processing_complete is False

                    scheduled_now = now + timedelta(seconds=10)
                    source.next_discovery_at = scheduled_now
                    assert (
                        await repository.schedule_due_runs(now=scheduled_now, limit=5)
                        == 1
                    )
                    scheduled_claim = await repository.claim_next_run(
                        worker_id="source-discovery-scheduled",
                        now=scheduled_now,
                        locked_until=scheduled_now + timedelta(minutes=5),
                    )
                    assert scheduled_claim is not None
                    assert await repository.fail_run(
                        scheduled_claim,
                        now=scheduled_now + timedelta(seconds=1),
                        error_summary="HTTP_429: source rate limited",
                        retryable=True,
                        retry_base=timedelta(seconds=30),
                        retry_max=timedelta(hours=1),
                    )
                    retry_at = source.next_discovery_at
                    assert retry_at == scheduled_now + timedelta(seconds=31)
                    assert (
                        await repository.schedule_due_runs(now=retry_at, limit=5) == 1
                    )
                    scheduled_keys = (
                        await session.scalars(
                            select(CrawlRun.dedupe_key).where(
                                CrawlRun.source_id == source_id,
                                CrawlRun.trigger_type
                                == CrawlTriggerType.SCHEDULED.value,
                            )
                        )
                    ).all()
                    assert len(scheduled_keys) == 2
                    assert len(set(scheduled_keys)) == 2
                finally:
                    await session.close()
                    await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_scheduled_runs_are_profile_scoped_and_retry_safe() -> None:
    async def exercise() -> None:
        engine = create_postgres_engine(_postgres_test_settings())
        suffix = uuid4().hex
        organization_id = f"org_source_schedule_{suffix}"
        workspace_id = f"ws_source_schedule_{suffix}"
        source_id = f"src_source_schedule_{suffix}"
        first_profile_id = f"profile_source_schedule_first_{suffix}"
        second_profile_id = f"profile_source_schedule_second_{suffix}"
        now = datetime(2026, 8, 24, 12, 0, tzinfo=UTC)
        later = now + timedelta(minutes=10)
        try:
            async with engine.connect() as connection:
                transaction = await connection.begin()
                session = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    set_workspace_scope(session, workspace_id)
                    session.add_all(
                        [
                            Organization(
                                organization_id=organization_id,
                                name="Source Schedule Integration",
                                slug=f"source-schedule-{suffix}",
                            ),
                            Workspace(
                                workspace_id=workspace_id,
                                organization_id=organization_id,
                                name="Source Schedule Integration",
                                slug="source-schedule",
                            ),
                        ]
                    )
                    await session.flush()
                    source = DataSource(
                        workspace_id=workspace_id,
                        source_id=source_id,
                        name=f"Source Schedule {suffix}",
                        source_type="job_board",
                        base_url="https://schedule.example.com/",
                        allowed_domains=["schedule.example.com"],
                        crawl_enabled=True,
                        crawl_interval_seconds=86400,
                        trust_level="medium",
                        status="active",
                        health_score=Decimal("1"),
                        next_discovery_at=now,
                    )
                    session.add(source)
                    await session.flush()
                    session.add(
                        CrawlProfile(
                            workspace_id=workspace_id,
                            profile_id=first_profile_id,
                            source_id=source_id,
                            version=1,
                            profile_json={
                                "schema_version": "source-crawl-profile/1.0",
                                "endpoints": [],
                            },
                            confidence=Decimal("1"),
                            test_report_json={},
                            profile_status="active",
                            created_by="integration-test",
                            activated_at=now,
                        )
                    )
                    await session.flush()
                    source.active_profile_id = first_profile_id
                    repository = SourceDiscoveryRepository(session)

                    assert await repository.schedule_due_runs(now=now) == 1
                    await session.flush()

                    session.add(
                        CrawlProfile(
                            workspace_id=workspace_id,
                            profile_id=second_profile_id,
                            source_id=source_id,
                            version=2,
                            profile_json={
                                "schema_version": "source-crawl-profile/1.0",
                                "endpoints": [],
                            },
                            confidence=Decimal("1"),
                            test_report_json={},
                            profile_status="active",
                            created_by="integration-test",
                            activated_at=later,
                        )
                    )
                    await session.flush()
                    source.active_profile_id = second_profile_id
                    source.next_discovery_at = later
                    await session.flush()

                    assert await repository.schedule_due_runs(now=later) == 1
                    await session.flush()
                    runs = list(
                        (
                            await session.scalars(
                                select(CrawlRun)
                                .where(CrawlRun.source_id == source_id)
                                .order_by(CrawlRun.profile_id)
                            )
                        ).all()
                    )
                    assert len(runs) == 2
                    # dedupe_key = scheduled:<source>:<scheduled_for ISO 微秒>:<run_type>:<profile>；
                    # 两次调度都是该 profile 的首次全量扫描，scheduled_for 取调度时刻本身。
                    first_scheduled_for = now.isoformat(timespec="microseconds")
                    second_scheduled_for = later.isoformat(timespec="microseconds")
                    assert {
                        (run.profile_id, run.run_type, run.dedupe_key) for run in runs
                    } == {
                        (
                            first_profile_id,
                            CrawlRunType.FULL.value,
                            f"scheduled:{source_id}:{first_scheduled_for}"
                            f":full:{first_profile_id}",
                        ),
                        (
                            second_profile_id,
                            CrawlRunType.FULL.value,
                            f"scheduled:{source_id}:{second_scheduled_for}"
                            f":full:{second_profile_id}",
                        ),
                    }

                    # #195 之后 dedupe_key 按 scheduled_for 而不是按时间窗口：把
                    # next_discovery_at 拨到重试时刻会真正排一次增量运行；而同一
                    # scheduled_for 重复调度只命中唯一约束、不会再插一行。
                    retry_at = later + timedelta(minutes=1)
                    source.next_discovery_at = retry_at
                    await session.flush()
                    assert await repository.schedule_due_runs(now=retry_at) == 1
                    await session.flush()
                    retry_scheduled_for = retry_at.isoformat(timespec="microseconds")
                    retry_runs = list(
                        (
                            await session.scalars(
                                select(CrawlRun).where(
                                    CrawlRun.source_id == source_id,
                                    CrawlRun.run_type == CrawlRunType.INCREMENTAL.value,
                                )
                            )
                        ).all()
                    )
                    assert [
                        (run.profile_id, run.reason, run.dedupe_key) for run in retry_runs
                    ] == [
                        (
                            second_profile_id,
                            "scheduled_interval",
                            f"scheduled:{source_id}:{retry_scheduled_for}"
                            f":incremental:{second_profile_id}",
                        )
                    ]
                    assert source.next_discovery_at == retry_at + timedelta(days=1)

                    source.next_discovery_at = retry_at
                    await session.flush()
                    assert await repository.schedule_due_runs(now=retry_at) == 1
                    await session.flush()
                    assert (
                        await session.scalar(
                            select(func.count())
                            .select_from(CrawlRun)
                            .where(CrawlRun.source_id == source_id)
                        )
                        == 3
                    )
                    assert source.next_discovery_at == retry_at + timedelta(days=1)
                finally:
                    await session.close()
                    await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_discovery_listing_status_tracks_only_automatically_imported_jobs() -> None:
    async def exercise() -> None:
        engine = create_postgres_engine(_postgres_test_settings())
        suffix = uuid4().hex
        organization_id = f"org_listing_status_{suffix}"
        workspace_id = f"ws_listing_status_{suffix}"
        source_id = f"src_listing_status_{suffix}"
        endpoint_id = f"endpoint_listing_status_{suffix}"
        profile_id = f"profile_listing_status_{suffix}"
        now = datetime.now(UTC)
        seeded_at = now - timedelta(hours=1)
        posting_names = ("auto_present", "auto_missing", "manual")
        source_job_keys = {
            name: f"{source_id}:external_id:{name}" for name in posting_names
        }
        raw_posting_ids = {
            name: f"raw_listing_status_{name}_{suffix}" for name in posting_names
        }

        try:
            async with engine.connect() as connection:
                transaction = await connection.begin()
                session = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    set_workspace_scope(session, workspace_id)
                    session.add_all(
                        [
                            Organization(
                                organization_id=organization_id,
                                name="Listing Status Integration",
                                slug=f"listing-status-{suffix}",
                            ),
                            Workspace(
                                workspace_id=workspace_id,
                                organization_id=organization_id,
                                name="Listing Status Integration",
                                slug="listing-status",
                            ),
                        ]
                    )
                    await session.flush()
                    session.add(
                        OccupationField(
                            workspace_id=workspace_id,
                            code="software_development",
                            display_name="软件开发",
                            status="published",
                        )
                    )
                    source = DataSource(
                        workspace_id=workspace_id,
                        source_id=source_id,
                        name=f"Listing Status {suffix}",
                        source_type="company_site",
                        base_url="https://jobs.example.com/",
                        allowed_domains=["example.com"],
                        crawl_enabled=True,
                        crawl_interval_seconds=3600,
                        trust_level="medium",
                        status="active",
                        health_score=Decimal("1"),
                    )
                    session.add_all(
                        [
                            source,
                            DataSourceEndpoint(
                                workspace_id=workspace_id,
                                endpoint_id=endpoint_id,
                                source_id=source_id,
                                name="Open roles",
                                url="https://jobs.example.com/openings",
                                endpoint_type="listing",
                                fetch_mode="http",
                                scope_json={},
                                priority=10,
                                enabled=True,
                                endpoint_status="active",
                            ),
                        ]
                    )
                    await session.flush()
                    session.add(
                        CrawlProfile(
                            workspace_id=workspace_id,
                            profile_id=profile_id,
                            source_id=source_id,
                            version=1,
                            profile_json={
                                "schema_version": "source-crawl-profile/1.0",
                                "endpoints": [],
                            },
                            confidence=Decimal("1"),
                            test_report_json={},
                            profile_status="active",
                            created_by="integration-test",
                            activated_at=seeded_at,
                        )
                    )
                    await session.flush()
                    source.active_profile_id = profile_id

                    repository = SourceDiscoveryRepository(session)
                    status_repository = JobStatusRepository(session)
                    initial_run = await repository.create_run(
                        workspace_id=workspace_id,
                        source_id=source_id,
                        run_type=CrawlRunType.FULL,
                        trigger_type=CrawlTriggerType.MANUAL,
                        endpoint_ids=(endpoint_id,),
                        reason="listing-status-seed",
                        profile_id=profile_id,
                    )
                    initial_claim = await repository.claim_next_run(
                        worker_id="listing-status-seed",
                        now=seeded_at,
                        locked_until=seeded_at + timedelta(minutes=10),
                    )
                    assert initial_claim is not None
                    assert await repository.complete_run(
                        initial_claim,
                        now=seeded_at + timedelta(minutes=1),
                        stats_json={},
                    )

                    discovery_task_id = f"task_listing_discovery_{suffix}"
                    manual_task_id = f"task_listing_manual_{suffix}"
                    session.add_all(
                        [
                            ImportTask(
                                workspace_id=workspace_id,
                                task_id=discovery_task_id,
                                source_id=source_id,
                                status="succeeded",
                                origin=ImportTaskOrigin.DISCOVERY.value,
                                review_status=ImportReviewStatus.APPROVED.value,
                                discovery_run_id=initial_run.run_id,
                                discovery_run_count=1,
                                accepted_count=2,
                                processed_count=2,
                                progress=Decimal("1"),
                            ),
                            ImportTask(
                                workspace_id=workspace_id,
                                task_id=manual_task_id,
                                source_id=source_id,
                                status="succeeded",
                                origin=ImportTaskOrigin.MANUAL.value,
                                review_status=ImportReviewStatus.NOT_REQUIRED.value,
                                accepted_count=1,
                                processed_count=1,
                                progress=Decimal("1"),
                            ),
                        ]
                    )
                    for index, name in enumerate(posting_names):
                        session.add_all(
                            [
                                Job(
                                    workspace_id=workspace_id,
                                    job_id=f"job_listing_status_{name}_{suffix}",
                                    job_number=f"JOB-{suffix[:12]}-{index}",
                                    identity_type="source_posting",
                                    normalized_name=f"listing status {name}",
                                    field="software_development",
                                    level="intermediate",
                                    status="published",
                                    current_version=1,
                                    published_version=1,
                                ),
                                RawJobPosting(
                                    workspace_id=workspace_id,
                                    raw_posting_id=raw_posting_ids[name],
                                    source_id=source_id,
                                    external_id=source_job_keys[name],
                                    title=f"Listing status {name}",
                                    raw_text=f"Reliable listing status for {name}.",
                                    source_url=f"https://jobs.example.com/jobs/{name}",
                                    content_hash=sha256(name.encode()).hexdigest(),
                                    published_at=seeded_at,
                                    collected_at=seeded_at,
                                    processing_status="processed",
                                ),
                            ]
                        )
                    await session.flush()

                    for name in posting_names:
                        session.add(
                            JobSourceBinding(
                                workspace_id=workspace_id,
                                binding_id=f"binding_listing_status_{name}_{suffix}",
                                job_id=f"job_listing_status_{name}_{suffix}",
                                source_id=source_id,
                                source_job_key=source_job_keys[name],
                                external_job_id=name,
                                first_discovered_at=seeded_at,
                                last_observed_in_listing_at=seeded_at,
                            )
                        )
                        if name != "manual":
                            session.add(
                                JobCandidate(
                                    workspace_id=workspace_id,
                                    candidate_id=f"candidate_listing_{name}_{suffix}",
                                    source_id=source_id,
                                    endpoint_id=endpoint_id,
                                    crawl_run_id=initial_run.run_id,
                                    source_job_key=source_job_keys[name],
                                    identity_kind="external_id",
                                    external_job_id=name,
                                    observed_title=f"Listing status {name}",
                                    discovery_context_json={},
                                    candidate_status=CandidateStatus.INGESTED.value,
                                    import_task_id=discovery_task_id,
                                    first_discovered_at=seeded_at,
                                )
                            )
                    await session.flush()

                    for name in posting_names:
                        session.add(
                            ImportTaskItem(
                                workspace_id=workspace_id,
                                task_id=(
                                    manual_task_id
                                    if name == "manual"
                                    else discovery_task_id
                                ),
                                raw_posting_id=raw_posting_ids[name],
                                candidate_id=(
                                    None
                                    if name == "manual"
                                    else f"candidate_listing_{name}_{suffix}"
                                ),
                                external_id=source_job_keys[name],
                                status=ImportItemStatus.SUCCEEDED.value,
                            )
                        )
                        await status_repository.upsert_refresh_state(
                            workspace_id=workspace_id,
                            raw_posting_id=raw_posting_ids[name],
                            enrollment=RefreshEnrollment(
                                refreshability="eligible",
                                normalized_source_url=(
                                    f"https://jobs.example.com/jobs/{name}"
                                ),
                                status="pending",
                                next_refresh_at=seeded_at,
                            ),
                            now=seeded_at,
                        )
                    await session.flush()

                    assert (
                        await status_repository.record_discovery_observations(
                            workspace_id=workspace_id,
                            observations=tuple(
                                DiscoveryListingObservation(
                                    raw_posting_id=raw_posting_ids[name],
                                    source_id=source_id,
                                    source_job_key=source_job_keys[name],
                                    crawl_run_id=initial_run.run_id,
                                    endpoint_id=endpoint_id,
                                    observed_status="active",
                                    observed_at=seeded_at,
                                    listing_url="https://jobs.example.com/openings",
                                )
                                for name in ("auto_present", "auto_missing")
                            ),
                            now=seeded_at,
                        )
                        == 2
                    )
                    endpoint = (await repository.list_endpoints(source_id))[0]

                    async def scan(
                        *,
                        name: str,
                        present: tuple[str, ...],
                        complete: bool,
                        scanned_at: datetime,
                    ) -> str:
                        run = await repository.create_run(
                            workspace_id=workspace_id,
                            source_id=source_id,
                            run_type=(
                                CrawlRunType.FULL
                                if complete
                                else CrawlRunType.INCREMENTAL
                            ),
                            trigger_type=CrawlTriggerType.SCHEDULED,
                            endpoint_ids=(endpoint_id,),
                            reason=name,
                            profile_id=profile_id,
                        )
                        claim = await repository.claim_next_run(
                            worker_id=f"listing-status-{name}",
                            now=scanned_at,
                            locked_until=scanned_at + timedelta(minutes=5),
                        )
                        assert claim is not None
                        assert claim.run_id == run.run_id
                        observations = tuple(
                            ObservedCandidate(
                                source_job_key=source_job_keys[posting_name],
                                identity_kind="external_id",
                                external_job_id=posting_name,
                                detail_url=None,
                                canonical_url=None,
                                api_resource_url=None,
                                title=f"Listing status {posting_name}",
                                location="Shanghai",
                                date_posted=seeded_at,
                                description=None,
                                listing_url="https://jobs.example.com/openings?page=1",
                                page_no=1,
                                cursor_token=None,
                                item_index=index,
                                scope_json={},
                                page_param="page",
                            )
                            for index, posting_name in enumerate(present)
                        )
                        persist_args = {
                            "claim": claim,
                            "endpoint": endpoint,
                            "profile_id": profile_id,
                            "observations": observations,
                            "fetched_at": scanned_at + timedelta(seconds=1),
                            "checkpoint_type": "page",
                            "checkpoint_json": {"page_no": 1},
                            "boundary_job_key": None,
                            "full_scan": complete,
                        }
                        first = await repository.persist_discovery_page(**persist_args)
                        assert first.known_count == len(present)
                        assert first.active_status_count == len(
                            [posting for posting in present if posting != "manual"]
                        )
                        replayed = await repository.persist_discovery_page(
                            **persist_args
                        )
                        assert replayed.active_status_count == 0
                        assert await repository.complete_run(
                            claim,
                            now=scanned_at + timedelta(seconds=2),
                            stats_json={
                                "endpoints": [
                                    {
                                        "endpoint_id": endpoint_id,
                                        "status": "succeeded",
                                        "listing_exhausted": complete,
                                        "repeated_page": False,
                                        "stopped_by_known_streak": not complete,
                                        "invalid_items": 0,
                                        "items": len(present),
                                        "total_available": (
                                            len(present) if complete else len(present) + 1
                                        ),
                                    }
                                ]
                            },
                        )
                        return run.run_id

                    await scan(
                        name="partial",
                        present=("auto_present", "manual"),
                        complete=False,
                        scanned_at=now,
                    )
                    still_active = await status_repository.get_latest_observation(
                        raw_posting_ids["auto_missing"]
                    )
                    assert still_active is not None
                    assert still_active.observed_status == "active"

                    full_run_id = await scan(
                        name="full",
                        present=("auto_present", "manual"),
                        complete=True,
                        scanned_at=now + timedelta(minutes=1),
                    )
                    inactive = await status_repository.get_latest_observation(
                        raw_posting_ids["auto_missing"]
                    )
                    assert inactive is not None
                    assert inactive.observed_status == "inactive"
                    assert inactive.evidence_payload["listing_scan_complete"] is True
                    assert inactive.evidence_payload["crawl_run_id"] == full_run_id
                    assert (
                        inactive.classification_policy_version
                        == DISCOVERY_LISTING_STATUS_POLICY_VERSION
                    )
                    full_run = await session.get(CrawlRun, full_run_id)
                    assert full_run is not None
                    assert full_run.stats_json["listing_status"] == {
                        "fully_scanned_endpoint_ids": [endpoint_id],
                        "inactive_observations": 1,
                    }

                    await scan(
                        name="reopened",
                        present=("auto_missing",),
                        complete=False,
                        scanned_at=now + timedelta(minutes=2),
                    )
                    reopened = await status_repository.get_latest_observation(
                        raw_posting_ids["auto_missing"]
                    )
                    assert reopened is not None
                    assert reopened.observed_status == "active"

                    manual_state = await session.get(
                        JobStatusRefreshState, raw_posting_ids["manual"]
                    )
                    assert manual_state is not None
                    assert manual_state.refreshability == "eligible"
                    assert manual_state.status == "pending"
                    assert (
                        await session.scalar(
                            select(func.count())
                            .select_from(JobStatusObservation)
                            .where(
                                JobStatusObservation.raw_posting_id
                                == raw_posting_ids["manual"]
                            )
                        )
                        == 0
                    )
                    for name in ("auto_present", "auto_missing"):
                        auto_state = await session.get(
                            JobStatusRefreshState, raw_posting_ids[name]
                        )
                        assert auto_state is not None
                        assert auto_state.refreshability == "disabled"
                        assert auto_state.status == "suspended"
                        assert (
                            auto_state.disabled_reason
                            == DISCOVERY_LISTING_MONITORED_REASON
                        )
                        assert (
                            await session.scalar(
                                select(func.count())
                                .select_from(JobStatusObservation)
                                .where(
                                    JobStatusObservation.raw_posting_id
                                    == raw_posting_ids[name]
                                )
                            )
                            == 3
                        )
                finally:
                    await session.close()
                    await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(exercise())
