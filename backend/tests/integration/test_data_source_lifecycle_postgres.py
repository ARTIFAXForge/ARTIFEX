from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
import os
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.cleaning import JobPostingCleaner
from artifex.core.settings import Settings
from artifex.ingestion.data_source_service import DataSourceService
from artifex.ingestion.import_service import (
    ImportJobPostingsCommand,
    ImportService,
    RawJobPostingCommand,
)
from artifex.models.data_source import DataSource, DataSourceJobArchiveState
from artifex.models.identity import Organization, Workspace
from artifex.models.import_task import ImportTask, ImportTaskItem
from artifex.models.job import Job, JobVersion
from artifex.models.occupation_field import OccupationField
from artifex.models.outbox import OutboxEvent
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.source_discovery import JobSourceBinding
from artifex.storage.postgres import create_postgres_engine
from artifex.storage.postgres.data_sources import DataSourceRepository
from artifex.storage.postgres.import_tasks import ImportTaskRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.source_discovery import SourceDiscoveryRepository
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


def test_archive_restore_and_delete_source_owned_job_transactionally() -> None:
    async def exercise() -> None:
        engine = create_postgres_engine(_postgres_test_settings())
        suffix = uuid4().hex
        organization_id = f"org_source_lifecycle_{suffix}"
        workspace_id = f"ws_source_lifecycle_{suffix}"
        source_id = f"src_source_lifecycle_{suffix}"
        other_source_id = f"src_source_lifecycle_other_{suffix}"
        job_id = f"job_source_lifecycle_{suffix}"
        job_version_id = f"jobv_source_lifecycle_{suffix}"
        shared_job_id = f"job_source_lifecycle_shared_{suffix}"
        shared_job_version_id = f"jobv_source_lifecycle_shared_{suffix}"
        raw_posting_id = f"raw_source_lifecycle_{suffix}"
        import_task_id = f"task_source_lifecycle_{suffix}"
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
                                name="Source Lifecycle Integration",
                                slug=f"source-lifecycle-{suffix}",
                            ),
                            Workspace(
                                workspace_id=workspace_id,
                                organization_id=organization_id,
                                name="Source Lifecycle Integration",
                                slug="source-lifecycle",
                            ),
                        ]
                    )
                    await session.flush()
                    session.add(
                        OccupationField(
                            workspace_id=workspace_id,
                            code="software_development",
                            display_name="软件研发",
                            status="published",
                        )
                    )
                    await session.flush()
                    source = DataSource(
                        workspace_id=workspace_id,
                        source_id=source_id,
                        name=f"Source Lifecycle {suffix}",
                        source_type="company_site",
                        base_url="https://jobs.example.com/",
                        allowed_domains=["example.com"],
                        crawl_enabled=False,
                        crawl_interval_seconds=3600,
                        trust_level="high",
                        status="active",
                        health_score=Decimal("1"),
                    )
                    other_source = DataSource(
                        workspace_id=workspace_id,
                        source_id=other_source_id,
                        name=f"Other Source Lifecycle {suffix}",
                        source_type="company_site",
                        base_url="https://other.example.com/",
                        allowed_domains=["other.example.com"],
                        crawl_enabled=False,
                        crawl_interval_seconds=3600,
                        trust_level="high",
                        status="active",
                        health_score=Decimal("1"),
                    )
                    job = Job(
                        workspace_id=workspace_id,
                        job_id=job_id,
                        job_number=f"JOB-{suffix[:12].upper()}",
                        identity_type="source_posting",
                        normalized_name=f"source_lifecycle_{suffix}",
                        field="software_development",
                        level="intern",
                        status="published",
                        current_version=1,
                        published_version=1,
                    )
                    version = JobVersion(
                        workspace_id=workspace_id,
                        job_version_id=job_version_id,
                        job_id=job_id,
                        version=1,
                        job_name="Lifecycle Test Job",
                        definition="Lifecycle integration test",
                        confidence=Decimal("1"),
                        review_status="published",
                        published_at=datetime.now(UTC),
                    )
                    binding = JobSourceBinding(
                        workspace_id=workspace_id,
                        binding_id=f"binding_source_lifecycle_{suffix}",
                        job_id=job_id,
                        source_id=source_id,
                        source_job_key=f"{source_id}:external_id:test",
                        external_job_id="test",
                        first_discovered_at=datetime.now(UTC),
                    )
                    shared_job = Job(
                        workspace_id=workspace_id,
                        job_id=shared_job_id,
                        job_number=f"JOB-SHARED-{suffix[:8].upper()}",
                        identity_type="source_posting",
                        normalized_name=f"source_lifecycle_shared_{suffix}",
                        field="software_development",
                        level="intern",
                        status="published",
                        current_version=1,
                        published_version=1,
                    )
                    shared_version = JobVersion(
                        workspace_id=workspace_id,
                        job_version_id=shared_job_version_id,
                        job_id=shared_job_id,
                        version=1,
                        job_name="Shared Lifecycle Test Job",
                        definition="Shared lifecycle integration test",
                        confidence=Decimal("1"),
                        review_status="published",
                        published_at=datetime.now(UTC),
                    )
                    shared_bindings = [
                        JobSourceBinding(
                            workspace_id=workspace_id,
                            binding_id=f"binding_source_lifecycle_shared_{suffix}",
                            job_id=shared_job_id,
                            source_id=source_id,
                            source_job_key=f"{source_id}:external_id:shared",
                            external_job_id="shared",
                            first_discovered_at=datetime.now(UTC),
                        ),
                        JobSourceBinding(
                            workspace_id=workspace_id,
                            binding_id=f"binding_source_lifecycle_other_{suffix}",
                            job_id=shared_job_id,
                            source_id=other_source_id,
                            source_job_key=f"{other_source_id}:external_id:shared",
                            external_job_id="shared",
                            first_discovered_at=datetime.now(UTC),
                        ),
                    ]
                    raw_posting = RawJobPosting(
                        workspace_id=workspace_id,
                        raw_posting_id=raw_posting_id,
                        source_id=source_id,
                        external_id="manual-history",
                        title="Manual import history",
                        raw_text="Manual import history for lifecycle integration test.",
                        content_hash=suffix.ljust(64, "0")[:64],
                        processing_status="processed",
                    )
                    import_task = ImportTask(
                        workspace_id=workspace_id,
                        task_id=import_task_id,
                        source_id=source_id,
                        status="succeeded",
                        origin="manual",
                        review_status="not_required",
                        accepted_count=1,
                        rejected_count=0,
                        processed_count=1,
                        failed_count=0,
                        progress=Decimal("1"),
                    )
                    session.add_all(
                        [
                            source,
                            other_source,
                            job,
                            version,
                            binding,
                            shared_job,
                            shared_version,
                            *shared_bindings,
                            raw_posting,
                            import_task,
                        ]
                    )
                    await session.flush()
                    session.add(
                        ImportTaskItem(
                            workspace_id=workspace_id,
                            task_id=import_task_id,
                            raw_posting_id=raw_posting_id,
                            external_id="manual-history",
                            status="succeeded",
                        )
                    )
                    await session.flush()

                    service = DataSourceService(
                        DataSourceRepository(session),
                        session,
                        SourceDiscoveryRepository(session),
                        OutboxRepository(session),
                    )
                    archived = await service.archive(source_id)
                    await session.flush()
                    assert archived.status == "archived"
                    assert archived.affected_job_count == 1
                    assert archived.shared_job_count == 1
                    assert job.status == "archived"
                    assert version.review_status == "archived"
                    assert shared_job.status == "published"
                    assert shared_version.review_status == "published"
                    assert (
                        await session.scalar(
                            select(func.count())
                            .select_from(DataSourceJobArchiveState)
                            .where(DataSourceJobArchiveState.source_id == source_id)
                        )
                        == 1
                    )
                    manual_after_archive = await ImportService(
                        ImportTaskRepository(session),
                        session,
                        JobPostingCleaner(),
                    ).create_job_postings_import_in_transaction(
                        ImportJobPostingsCommand(
                            source_id=source_id,
                            items=[
                                RawJobPostingCommand(
                                    external_id="manual-after-archive",
                                    title="Archived Source Manual Import",
                                    company="Source Lifecycle Integration",
                                    location="Remote",
                                    raw_text=(
                                        "Archived Source Manual Import\n"
                                        "Verify that source lifecycle status does not "
                                        "block an explicit manual import."
                                    ),
                                    url="https://jobs.example.com/manual-after-archive",
                                    published_at=None,
                                )
                            ],
                        )
                    )
                    assert manual_after_archive.accepted_count == 1
                    assert manual_after_archive.rejected_count == 0
                    restored = await service.unarchive(source_id)
                    await session.flush()
                    assert restored.status == "active"
                    assert restored.affected_job_count == 1
                    assert restored.shared_job_count == 1
                    assert job.status == "published"
                    assert job.published_version == 1
                    assert version.review_status == "published"

                    deleted = await service.delete(source_id)
                    await session.flush()
                    assert deleted.affected_job_count == 1
                    assert deleted.shared_job_count == 1
                    assert (
                        await session.scalar(
                            select(DataSource.source_id).where(
                                DataSource.source_id == source_id
                            )
                        )
                        is None
                    )
                    assert (
                        await session.scalar(
                            select(Job.job_id).where(Job.job_id == job_id)
                        )
                        is None
                    )
                    assert (
                        await session.scalar(
                            select(Job.job_id).where(Job.job_id == shared_job_id)
                        )
                        == shared_job_id
                    )
                    assert (
                        await session.scalar(
                            select(func.count())
                            .select_from(JobSourceBinding)
                            .where(
                                JobSourceBinding.job_id == shared_job_id,
                                JobSourceBinding.source_id == source_id,
                            )
                        )
                        == 0
                    )
                    assert (
                        await session.scalar(
                            select(func.count())
                            .select_from(JobSourceBinding)
                            .where(
                                JobSourceBinding.job_id == shared_job_id,
                                JobSourceBinding.source_id == other_source_id,
                            )
                        )
                        == 1
                    )
                    assert (
                        await session.scalar(
                            select(ImportTask.task_id).where(
                                ImportTask.task_id == import_task_id
                            )
                        )
                        is None
                    )
                    assert (
                        await session.scalar(
                            select(ImportTask.task_id).where(
                                ImportTask.task_id == manual_after_archive.task_id
                            )
                        )
                        is None
                    )
                    assert (
                        await session.scalar(
                            select(RawJobPosting.raw_posting_id).where(
                                RawJobPosting.raw_posting_id == raw_posting_id
                            )
                        )
                        is None
                    )
                    # 归档 → 恢复 → 删除各落一条主事件；发布/归档类事件还会各带一条
                    # 检索索引伴生事件（job.retrieval.updated / job.retrieval.deleted）。
                    job_event_types = list(
                        await session.scalars(
                            select(OutboxEvent.event_type)
                            .where(
                                OutboxEvent.aggregate_type == "job",
                                OutboxEvent.aggregate_id == job_id,
                            )
                            .order_by(OutboxEvent.created_at, OutboxEvent.event_type)
                        )
                    )
                    assert sorted(job_event_types) == sorted(
                        [
                            "job.archived",
                            "job.retrieval.deleted",
                            "job.published",
                            "job.retrieval.updated",
                            "job.archived",
                            "job.retrieval.deleted",
                        ]
                    )
                finally:
                    await session.close()
                    await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(exercise())
