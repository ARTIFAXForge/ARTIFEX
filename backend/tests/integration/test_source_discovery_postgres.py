from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import os
from uuid import uuid4

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.settings import Settings
from artifex.models.data_source import DataSource
from artifex.models.identity import Organization, Workspace
from artifex.models.source_discovery import (
    CandidateStatus,
    CrawlProfile,
    CrawlRunType,
    CrawlTriggerType,
    DataSourceEndpoint,
    JobCandidate,
)
from artifex.storage.postgres import create_postgres_engine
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
        pytest.fail("PostgreSQL integration tests refuse a production environment")
    if "test" not in settings.postgres_db.casefold():
        pytest.fail(
            "PostgreSQL integration tests require ARTIFEX_POSTGRES_DB to contain 'test'"
        )
    return settings


def test_page_commit_and_queued_candidate_claim_are_durable_and_idempotent() -> None:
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
                    observation = ObservedCandidate(
                        source_job_key=f"{source_id}:external_id:REQ-42",
                        identity_kind="external_id",
                        external_job_id="REQ-42",
                        detail_url="https://jobs.example.com/jobs/42",
                        canonical_url=None,
                        api_resource_url=None,
                        title="AI Engineer",
                        location="Shanghai",
                        date_posted=now,
                        description=None,
                        listing_url="https://jobs.example.com/openings?page=1",
                        page_no=1,
                        cursor_token=None,
                        item_index=0,
                        scope_json={},
                        page_param="page",
                    )
                    persist_args = {
                        "claim": claim,
                        "endpoint": endpoint_record,
                        "profile_id": profile_id,
                        "observations": (observation,),
                        "fetched_at": now + timedelta(seconds=1),
                        "checkpoint_type": "page",
                        "checkpoint_json": {
                            "url": observation.listing_url,
                            "page_no": 1,
                            "last_scanned_page": 1,
                        },
                        "boundary_job_key": None,
                        "full_scan": False,
                    }
                    first = await repository.persist_discovery_page(**persist_args)
                    second = await repository.persist_discovery_page(**persist_args)
                    assert len(first.new_candidate_ids) == 1
                    assert second.new_candidate_ids == ()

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
                    repeated = await repository.persist_discovery_page(
                        **{
                            **persist_args,
                            "claim": later_claim,
                            "fetched_at": now + timedelta(seconds=2),
                        }
                    )
                    assert repeated.new_candidate_ids == ()
                    assert repeated.known_count == 1
                    original_run_id = await session.scalar(
                        select(JobCandidate.crawl_run_id).where(
                            JobCandidate.candidate_id == first.new_candidate_ids[0]
                        )
                    )
                    assert original_run_id == run.run_id

                    await session.execute(
                        update(JobCandidate)
                        .where(JobCandidate.candidate_id == first.new_candidate_ids[0])
                        .values(
                            candidate_status=CandidateStatus.QUEUED.value,
                            attempt_count=5,
                            next_retry_at=now,
                        )
                    )
                    candidate_claim = await repository.claim_next_candidate(
                        worker_id="source-candidate-integration",
                        now=now + timedelta(seconds=2),
                        locked_until=now + timedelta(minutes=5),
                        max_attempts=5,
                    )
                    assert candidate_claim is not None
                    assert (
                        candidate_claim.previous_status == CandidateStatus.QUEUED.value
                    )
                    assert candidate_claim.attempt_count == 5
                    assert await repository.release_candidate_claim(
                        candidate_claim,
                        now=now + timedelta(seconds=3),
                    )
                    assert await repository.complete_run(
                        claim,
                        now=now + timedelta(seconds=4),
                        stats_json={"integration": True},
                    )
                    record = await repository.get_run(run.run_id)
                    assert record is not None
                    assert record.pages_fetched == 1
                    assert record.new_candidates == 1
                    assert (
                        record.candidate_status_counts[CandidateStatus.QUEUED.value]
                        == 1
                    )
                    assert record.candidate_processing_complete is False
                finally:
                    await session.close()
                    await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(exercise())
