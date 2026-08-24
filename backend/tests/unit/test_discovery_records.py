from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.source_discovery import list_discovery_records
from artifex.ingestion.source_discovery.service import (
    DiscoveryRecordPageResult,
    SourceDiscoveryService,
)
from artifex.models.source_discovery import CandidateStatus
from artifex.storage.postgres.source_discovery import (
    DiscoveryRecord,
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
