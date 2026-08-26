from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import UTC, datetime
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.source_discovery import (
    list_discovery_records,
    list_source_discovery_runs,
)
from artifex.ingestion.source_discovery.service import (
    DiscoveryRecordPageResult,
    DiscoveryRunRecordPageResult,
    DiscoverySourceNotFoundError,
    DiscoveryTimeRangeInvalidError,
    SourceDiscoveryService,
)
from artifex.models.source_discovery import (
    CandidateStatus,
    CrawlRunStatus,
    CrawlRunType,
    CrawlTriggerType,
)
from artifex.storage.postgres.source_discovery import (
    CrawlRunRecord,
    DiscoveryRecord,
    DiscoveredJobPreview,
    DiscoveryRunRecord,
    SourceDiscoveryRepository,
)


def make_record() -> DiscoveryRecord:
    return DiscoveryRecord(
        candidate_id="candidate_internal_001",
        source_id="source_internal_001",
        discovery_run_id="crawl_internal_001",
        import_task_id="task_internal_001",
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


def make_run() -> CrawlRunRecord:
    timestamp = datetime(2026, 8, 24, 8, 0, tzinfo=UTC)
    return CrawlRunRecord(
        run_id="crawl_internal_001",
        source_id="source_internal_001",
        endpoint_id="endpoint_internal_001",
        profile_id="profile_internal_001",
        run_type="incremental",
        trigger_type="scheduled",
        status="succeeded",
        reason="scheduled",
        pages_fetched=3,
        items_discovered=5,
        known_items=2,
        new_candidates=3,
        new_jobs_created=1,
        locator_updates=1,
        failed_items=0,
        error_summary=None,
        stats_json={"duration_ms": 100},
        candidate_status_counts={status.value: 0 for status in CandidateStatus},
        candidate_processing_complete=True,
        started_at=timestamp,
        finished_at=timestamp,
        created_at=timestamp,
        updated_at=timestamp,
    )


def make_run_model() -> SimpleNamespace:
    run = make_run()
    values = asdict(run)
    values.pop("candidate_status_counts")
    values.pop("candidate_processing_complete")
    return SimpleNamespace(**values)


def test_repository_lists_discovery_runs_by_created_time() -> None:
    run = make_run_model()
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=1)
    scalar_result = MagicMock()
    scalar_result.all.return_value = [run]
    session.scalars = AsyncMock(return_value=scalar_result)
    session.execute = AsyncMock(
        return_value=[
            (
                run.run_id,
                CandidateStatus.INGESTED.value,
                1,
            )
        ]
    )
    created_from = datetime(2026, 8, 24, 0, 0, tzinfo=UTC)
    created_to = datetime(2026, 8, 25, 0, 0, tzinfo=UTC)

    items, total = asyncio.run(
        SourceDiscoveryRepository(session).list_runs(
            page=1,
            page_size=20,
            source_id="source_internal_001",
            status=CrawlRunStatus.SUCCEEDED.value,
            run_type=CrawlRunType.INCREMENTAL.value,
            trigger_type=CrawlTriggerType.SCHEDULED.value,
            created_from=created_from,
            created_to=created_to,
        )
    )

    assert total == 1
    assert items[0].run_id == run.run_id
    assert items[0].candidate_status_counts[CandidateStatus.INGESTED.value] == 1
    assert items[0].candidate_processing_complete is True
    count_sql = str(
        session.scalar.await_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    page_sql = str(
        session.scalars.await_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    assert "crawl_runs.source_id = 'source_internal_001'" in count_sql
    assert "crawl_runs.status = 'succeeded'" in count_sql
    assert "crawl_runs.run_type = 'incremental'" in count_sql
    assert "crawl_runs.trigger_type = 'scheduled'" in count_sql
    assert "crawl_runs.created_at >=" in count_sql
    assert "crawl_runs.created_at <" in count_sql
    assert "crawl_runs.created_at <=" not in count_sql
    assert "ORDER BY crawl_runs.created_at DESC, crawl_runs.run_id DESC" in page_sql


def test_service_lists_raw_discovery_runs() -> None:
    created_from = datetime(2026, 8, 24, 0, 0, tzinfo=UTC)
    created_to = datetime(2026, 8, 25, 0, 0, tzinfo=UTC)
    repository = MagicMock(spec=SourceDiscoveryRepository)
    repository.get_source = AsyncMock(return_value=SimpleNamespace())
    repository.list_runs = AsyncMock(return_value=([make_run()], 2))
    service = SourceDiscoveryService(repository)

    service_result = asyncio.run(
        service.list_runs(
            page=1,
            page_size=1,
            source_id="source_internal_001",
            status=CrawlRunStatus.SUCCEEDED,
            run_type=CrawlRunType.INCREMENTAL,
            trigger_type=CrawlTriggerType.SCHEDULED,
            created_from=created_from,
            created_to=created_to,
        )
    )

    assert service_result.has_next is True
    repository.list_runs.assert_awaited_once_with(
        page=1,
        page_size=1,
        source_id="source_internal_001",
        status="succeeded",
        run_type="incremental",
        trigger_type="scheduled",
        created_from=created_from,
        created_to=created_to,
    )


@pytest.mark.parametrize(
    ("method_name", "range_kwargs"),
    [
        (
            "list_runs",
            {
                "created_from": datetime(2026, 8, 25, tzinfo=UTC),
                "created_to": datetime(2026, 8, 25, tzinfo=UTC),
            },
        ),
        (
            "list_discovery_records",
            {
                "first_discovered_from": datetime(2026, 8, 26, tzinfo=UTC),
                "first_discovered_to": datetime(2026, 8, 25, tzinfo=UTC),
            },
        ),
    ],
)
def test_service_rejects_non_increasing_time_ranges(
    method_name: str,
    range_kwargs: dict[str, datetime],
) -> None:
    repository = MagicMock(spec=SourceDiscoveryRepository)
    service = SourceDiscoveryService(repository)
    common = {
        "page": 1,
        "page_size": 20,
        "source_id": None,
    }
    if method_name == "list_runs":
        arguments = {
            **common,
            "status": None,
            "run_type": None,
            "trigger_type": None,
            **range_kwargs,
        }
    else:
        arguments = {
            **common,
            "status": None,
            "discovery_run_id": None,
            "keyword": None,
            **range_kwargs,
        }

    with pytest.raises(DiscoveryTimeRangeInvalidError):
        asyncio.run(getattr(service, method_name)(**arguments))


@pytest.mark.parametrize(
    ("method_name", "range_kwargs"),
    [
        (
            "list_runs",
            {
                "created_from": datetime(2026, 8, 24),
                "created_to": datetime(2026, 8, 25),
            },
        ),
        (
            "list_runs",
            {
                "created_from": datetime(2026, 8, 24),
                "created_to": datetime(2026, 8, 25, tzinfo=UTC),
            },
        ),
        (
            "list_discovery_records",
            {
                "first_discovered_from": datetime(2026, 8, 24),
                "first_discovered_to": datetime(2026, 8, 25),
            },
        ),
        (
            "list_discovery_records",
            {
                "first_discovered_from": datetime(2026, 8, 24, tzinfo=UTC),
                "first_discovered_to": datetime(2026, 8, 25),
            },
        ),
    ],
)
def test_service_rejects_naive_or_mixed_timezone_ranges(
    method_name: str,
    range_kwargs: dict[str, datetime],
) -> None:
    repository = MagicMock(spec=SourceDiscoveryRepository)
    service = SourceDiscoveryService(repository)
    common = {"page": 1, "page_size": 20, "source_id": None}
    if method_name == "list_runs":
        arguments = {
            **common,
            "status": None,
            "run_type": None,
            "trigger_type": None,
            **range_kwargs,
        }
    else:
        arguments = {
            **common,
            "status": None,
            "discovery_run_id": None,
            "keyword": None,
            **range_kwargs,
        }

    with pytest.raises(
        DiscoveryTimeRangeInvalidError,
        match="必须包含时区偏移",
    ):
        asyncio.run(getattr(service, method_name)(**arguments))


@pytest.mark.parametrize(
    "method_name",
    ["list_runs", "list_discovery_records"],
)
def test_service_rejects_unknown_explicit_source(method_name: str) -> None:
    repository = MagicMock(spec=SourceDiscoveryRepository)
    repository.get_source = AsyncMock(return_value=None)
    service = SourceDiscoveryService(repository)
    common = {
        "page": 1,
        "page_size": 20,
        "source_id": "source_missing",
    }
    if method_name == "list_runs":
        arguments = {
            **common,
            "status": None,
            "run_type": None,
            "trigger_type": None,
            "created_from": None,
            "created_to": None,
        }
    else:
        arguments = {
            **common,
            "status": None,
            "discovery_run_id": None,
            "keyword": None,
            "first_discovered_from": None,
            "first_discovered_to": None,
        }

    with pytest.raises(DiscoverySourceNotFoundError):
        asyncio.run(getattr(service, method_name)(**arguments))


@pytest.mark.parametrize(
    ("endpoint", "service_method", "error", "expected_status", "expected_code"),
    [
        (
            list_source_discovery_runs,
            "list_discovery_runs",
            DiscoveryTimeRangeInvalidError(
                "created_from 必须早于 created_to"
            ),
            400,
            "VALIDATION_ERROR",
        ),
        (
            list_discovery_records,
            "list_discovery_records",
            DiscoverySourceNotFoundError("source_secret"),
            404,
            "DATA_SOURCE_NOT_FOUND",
        ),
    ],
)
def test_list_endpoints_map_filter_errors(
    endpoint,
    service_method: str,
    error: Exception,
    expected_status: int,
    expected_code: str,
) -> None:
    service = MagicMock(spec=SourceDiscoveryService)
    setattr(service, service_method, AsyncMock(side_effect=error))
    if service_method == "list_discovery_runs":
        response = asyncio.run(
            endpoint(
                service=service,
                page=1,
                page_size=20,
                source_id="source_internal_001",
                run_status=None,
                run_type=None,
                trigger_type=None,
                keyword=None,
                created_from=datetime(2026, 8, 25, tzinfo=UTC),
                created_to=datetime(2026, 8, 25, tzinfo=UTC),
            )
        )
    else:
        response = asyncio.run(
            endpoint(
                service=service,
                page=1,
                page_size=20,
                record_status=None,
                source_id="source_secret",
                discovery_run_id=None,
                keyword=None,
                first_discovered_from=None,
                first_discovered_to=None,
            )
        )

    payload = json.loads(response.body)
    assert response.status_code == expected_status
    assert payload["error"]["code"] == expected_code
    assert "source_secret" not in payload["error"]["message"]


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
            discovery_run_id="crawl_internal_001",
            keyword="智能体",
            first_discovered_from=datetime(2026, 8, 24, 0, 0, tzinfo=UTC),
            first_discovered_to=datetime(2026, 8, 25, 0, 0, tzinfo=UTC),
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
    assert "job_candidates.crawl_run_id = 'crawl_internal_001'" in count_sql
    assert "job_candidates.first_discovered_at >=" in count_sql
    assert "job_candidates.first_discovered_at <" in count_sql
    assert "job_candidates.first_discovered_at <=" not in count_sql


def test_service_normalizes_discovery_record_filters() -> None:
    repository = MagicMock(spec=SourceDiscoveryRepository)
    repository.get_source = AsyncMock(return_value=SimpleNamespace())
    repository.list_discovery_records = AsyncMock(return_value=([make_record()], 2))
    service = SourceDiscoveryService(repository)

    result = asyncio.run(
        service.list_discovery_records(
            page=1,
            page_size=1,
            status=CandidateStatus.INGESTED,
            source_id="source_internal_001",
            discovery_run_id="crawl_internal_001",
            keyword="  智能体  ",
            first_discovered_from=datetime(2026, 8, 24, 0, 0, tzinfo=UTC),
            first_discovered_to=datetime(2026, 8, 25, 0, 0, tzinfo=UTC),
        )
    )

    assert result.items == (make_record(),)
    assert result.has_next is True
    repository.list_discovery_records.assert_awaited_once_with(
        page=1,
        page_size=1,
        status="ingested",
        source_id="source_internal_001",
        discovery_run_id="crawl_internal_001",
        keyword="智能体",
        first_discovered_from=datetime(2026, 8, 24, 0, 0, tzinfo=UTC),
        first_discovered_to=datetime(2026, 8, 25, 0, 0, tzinfo=UTC),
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
            discovery_run_id="crawl_internal_001",
            keyword="智能体",
            first_discovered_from=datetime(2026, 8, 24, 0, 0, tzinfo=UTC),
            first_discovered_to=datetime(2026, 8, 25, 0, 0, tzinfo=UTC),
        )
    )

    assert result["data"]["items"][0]["job_number"] == "JOB-2026-021"
    assert result["data"]["items"][0]["source_name"] == "示例招聘官网"
    assert result["data"]["items"][0]["source_id"] == "source_internal_001"
    assert result["data"]["items"][0]["discovery_run_id"] == "crawl_internal_001"
    assert result["data"]["items"][0]["import_task_id"] == "task_internal_001"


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
    created_from = datetime(2026, 8, 24, 0, 0, tzinfo=UTC)
    created_to = datetime(2026, 8, 25, 0, 0, tzinfo=UTC)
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
            run_type="incremental",
            trigger_type="manual",
            keyword="官网",
            created_from=created_from,
            created_to=created_to,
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
    preview_sql = str(
        session.execute.await_args_list[1].args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    assert "JOIN data_sources" in page_sql
    assert "crawl_runs.run_type IN" in count_sql
    assert "crawl_runs.run_type = 'incremental'" in count_sql
    assert "crawl_runs.trigger_type = 'manual'" in count_sql
    assert "crawl_runs.status = 'succeeded'" in count_sql
    assert "crawl_runs.created_at >=" in count_sql
    assert "crawl_runs.created_at <" in count_sql
    assert "crawl_runs.created_at <=" not in count_sql
    assert "row_number() OVER (PARTITION BY job_candidates.crawl_run_id" in preview_sql
    assert "preview_rank <= 5" in preview_sql


def test_service_lists_discovery_runs_with_normalized_keyword() -> None:
    repository = MagicMock(spec=SourceDiscoveryRepository)
    repository.get_source = AsyncMock(return_value=SimpleNamespace())
    repository.list_discovery_runs = AsyncMock(return_value=([make_run_record()], 2))
    service = SourceDiscoveryService(repository)

    result = asyncio.run(
        service.list_discovery_runs(
            page=1,
            page_size=1,
            status="succeeded",
            source_id="source_internal_001",
            run_type=CrawlRunType.INCREMENTAL,
            trigger_type=CrawlTriggerType.MANUAL,
            keyword="  官网  ",
            created_from=None,
            created_to=None,
        )
    )

    assert result.items == (make_run_record(),)
    assert result.has_next is True
    repository.list_discovery_runs.assert_awaited_once_with(
        page=1,
        page_size=1,
        status="succeeded",
        source_id="source_internal_001",
        run_type="incremental",
        trigger_type="manual",
        keyword="官网",
        created_from=None,
        created_to=None,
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
            run_type=None,
            trigger_type=None,
            keyword=None,
            created_from=None,
            created_to=None,
        )
    )

    item = result["data"]["items"][0]
    assert item["source_name"] == "示例招聘官网"
    assert item["new_jobs"] == 5
    assert "run_id" not in item
    assert "source_id" not in item
    assert "candidate_id" not in item
