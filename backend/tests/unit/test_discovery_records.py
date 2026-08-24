from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.source_discovery import (
    list_discovery_records,
    list_source_discovery_runs,
)
from artifex.ingestion.source_discovery.service import (
    DiscoveryRecordPageResult,
    DiscoveryRunRecordPageResult,
    SourceDiscoveryService,
)
from artifex.models.source_discovery import CandidateStatus
from artifex.storage.postgres.source_discovery import (
    DiscoveryRecord,
    DiscoveredJobPreview,
    DiscoveryRunRecord,
    SourceDiscoveryRepository,
)


def make_record() -> DiscoveryRecord:
    return DiscoveryRecord(
        candidate_id="candidate_internal_001",
        job_id="job_internal_001",
        job_number="JOB-2026-021",
        job_title="智能体应用工程师",
        source_name="示例招聘官网",
        location="上海",
        source_url="https://jobs.example.com/21",
        status=CandidateStatus.INGESTED.value,
        date_posted=datetime(2026, 8, 23, 8, 0, tzinfo=UTC),
        first_discovered_at=datetime(2026, 8, 24, 8, 0, tzinfo=UTC),
        updated_at=datetime(2026, 8, 24, 8, 5, tzinfo=UTC),
        error_message=None,
    )


def test_repository_lists_discovery_records_with_business_context() -> None:
    record = make_record()
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=1)
    result = MagicMock()
    result.all.return_value = [SimpleNamespace(**asdict(record))]
    session.execute = AsyncMock(return_value=result)

    items, total = asyncio.run(
        SourceDiscoveryRepository(session).list_discovery_records(
            page=1,
            page_size=20,
            status=CandidateStatus.INGESTED.value,
            source_id="source_internal_001",
            keyword="智能体",
        )
    )

    assert items == [record]
    assert total == 1
    count_sql = str(
        session.scalar.await_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    page_sql = str(
        session.execute.await_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    assert "JOIN data_sources" in page_sql
    assert "LEFT OUTER JOIN job_source_bindings" in page_sql
    assert "job_candidates.candidate_status = 'ingested'" in count_sql
    assert "job_candidates.source_id = 'source_internal_001'" in count_sql


def test_service_normalizes_discovery_record_filters() -> None:
    repository = MagicMock(spec=SourceDiscoveryRepository)
    repository.list_discovery_records = AsyncMock(return_value=([make_record()], 2))
    service = SourceDiscoveryService(repository)

    result = asyncio.run(
        service.list_discovery_records(
            page=1,
            page_size=1,
            status=CandidateStatus.INGESTED,
            source_id="source_internal_001",
            keyword="  智能体  ",
        )
    )

    assert result.items == (make_record(),)
    assert result.has_next is True
    repository.list_discovery_records.assert_awaited_once_with(
        page=1,
        page_size=1,
        status="ingested",
        source_id="source_internal_001",
        keyword="智能体",
    )


def test_discovery_record_endpoint_returns_page() -> None:
    service = MagicMock(spec=SourceDiscoveryService)
    service.list_discovery_records = AsyncMock(
        return_value=DiscoveryRecordPageResult(
            items=(make_record(),),
            page=1,
            page_size=20,
            total=1,
            has_next=False,
        )
    )

    result = asyncio.run(
        list_discovery_records(
            service=service,
            page=1,
            page_size=20,
            record_status=CandidateStatus.INGESTED,
            source_id="source_internal_001",
            keyword="智能体",
        )
    )

    assert result["data"]["items"][0]["job_number"] == "JOB-2026-021"
    assert result["data"]["items"][0]["source_name"] == "示例招聘官网"


def make_run_record() -> DiscoveryRunRecord:
    return DiscoveryRunRecord(
        run_id="crawl_internal_001",
        source_name="示例招聘官网",
        run_type="incremental",
        trigger_type="manual",
        status="succeeded",
        reason="manual",
        pages_fetched=2,
        items_discovered=8,
        known_items=3,
        new_jobs=5,
        imported_jobs=3,
        locator_updates=1,
        failed_items=0,
        error_summary=None,
        duration_ms=1540,
        input_tokens=120,
        output_tokens=80,
        total_tokens=200,
        token_usage_available=True,
        new_job_previews=(
            DiscoveredJobPreview(title="智能体应用工程师", location="上海"),
        ),
        started_at=datetime(2026, 8, 24, 8, 0, tzinfo=UTC),
        finished_at=datetime(2026, 8, 24, 8, 0, 1, 540_000, tzinfo=UTC),
        created_at=datetime(2026, 8, 24, 8, 0, tzinfo=UTC),
        updated_at=datetime(2026, 8, 24, 8, 0, 1, 540_000, tzinfo=UTC),
    )


def test_repository_lists_one_business_record_per_discovery_run() -> None:
    run = SimpleNamespace(
        run_id="crawl_internal_001",
        run_type="incremental",
        trigger_type="manual",
        status="succeeded",
        reason="manual",
        pages_fetched=2,
        items_discovered=8,
        known_items=3,
        new_candidates=5,
        new_jobs_created=3,
        locator_updates=1,
        failed_items=0,
        error_summary=None,
        stats_json={
            "llm_usage": {
                "input_tokens": 120,
                "output_tokens": 80,
            }
        },
        started_at=datetime(2026, 8, 24, 8, 0, tzinfo=UTC),
        finished_at=datetime(2026, 8, 24, 8, 0, 1, 540_000, tzinfo=UTC),
        created_at=datetime(2026, 8, 24, 8, 0, tzinfo=UTC),
        updated_at=datetime(2026, 8, 24, 8, 0, 1, 540_000, tzinfo=UTC),
    )
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=1)
    page_result = MagicMock()
    page_result.all.return_value = [(run, "示例招聘官网")]
    preview_result = MagicMock()
    preview_result.all.return_value = [
        ("crawl_internal_001", "智能体应用工程师", "上海"),
    ]
    session.execute = AsyncMock(side_effect=[page_result, preview_result])

    items, total = asyncio.run(
        SourceDiscoveryRepository(session).list_discovery_runs(
            page=1,
            page_size=20,
            status="succeeded",
            source_id="source_internal_001",
            keyword="官网",
        )
    )

    assert total == 1
    assert items[0].source_name == "示例招聘官网"
    assert items[0].new_jobs == 5
    assert items[0].duration_ms == 1540
    assert items[0].total_tokens == 200
    assert items[0].new_job_previews == (
        DiscoveredJobPreview(title="智能体应用工程师", location="上海"),
    )
    count_sql = str(
        session.scalar.await_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    page_sql = str(
        session.execute.await_args_list[0].args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    assert "JOIN data_sources" in page_sql
    assert "crawl_runs.run_type IN" in count_sql
    assert "crawl_runs.status = 'succeeded'" in count_sql


def test_service_lists_discovery_runs_with_normalized_keyword() -> None:
    repository = MagicMock(spec=SourceDiscoveryRepository)
    repository.list_discovery_runs = AsyncMock(return_value=([make_run_record()], 2))
    service = SourceDiscoveryService(repository)

    result = asyncio.run(
        service.list_discovery_runs(
            page=1,
            page_size=1,
            status="succeeded",
            source_id="source_internal_001",
            keyword="  官网  ",
        )
    )

    assert result.items == (make_run_record(),)
    assert result.has_next is True
    repository.list_discovery_runs.assert_awaited_once_with(
        page=1,
        page_size=1,
        status="succeeded",
        source_id="source_internal_001",
        keyword="官网",
    )


def test_discovery_run_record_endpoint_does_not_return_identifiers() -> None:
    service = MagicMock(spec=SourceDiscoveryService)
    service.list_discovery_runs = AsyncMock(
        return_value=DiscoveryRunRecordPageResult(
            items=(make_run_record(),),
            page=1,
            page_size=20,
            total=1,
            has_next=False,
        )
    )

    result = asyncio.run(
        list_source_discovery_runs(
            service=service,
            page=1,
            page_size=20,
            run_status=None,
            source_id=None,
            keyword=None,
        )
    )

    item = result["data"]["items"][0]
    assert item["source_name"] == "示例招聘官网"
    assert item["new_jobs"] == 5
    assert "run_id" not in item
    assert "source_id" not in item
    assert "candidate_id" not in item
