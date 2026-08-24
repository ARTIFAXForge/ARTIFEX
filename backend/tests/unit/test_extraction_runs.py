from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.extraction_runs import (
    clear_extraction_runs,
    list_extraction_runs,
)
from artifex.models.extraction import ExtractionStatus
from artifex.ontology.extraction_run_service import (
    ExtractionRunClearResult,
    ExtractionRunPageResult,
    ExtractionRunQueryService,
)
from artifex.storage.postgres.extractions import (
    ExtractionRepository,
    ExtractionRunRecord,
)


def make_record() -> ExtractionRunRecord:
    return ExtractionRunRecord(
        extraction_id="extract_internal_001",
        job_id="job_internal_001",
        job_number="JOB-2026-001",
        job_name="机器学习工程师",
        source_name="示例招聘官网",
        status=ExtractionStatus.SUCCEEDED.value,
        model_name="qwen-example",
        prompt_version="prompt/1.0",
        schema_version="1.3.0",
        input_tokens=1200,
        output_tokens=380,
        latency_ms=2450,
        error_message=None,
        created_at=datetime(2026, 8, 24, 9, 30, tzinfo=UTC),
        finished_at=datetime(2026, 8, 24, 9, 30, 2, tzinfo=UTC),
    )


def test_repository_lists_visible_extraction_runs_with_readable_context() -> None:
    record = make_record()
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=1)
    row_result = MagicMock()
    row_result.all.return_value = [SimpleNamespace(**asdict(record))]
    session.execute = AsyncMock(return_value=row_result)

    items, total = asyncio.run(
        ExtractionRepository(session).list_runs(
            page=2,
            page_size=1,
            status=ExtractionStatus.SUCCEEDED.value,
            keyword="机器学习",
        )
    )

    assert items == [record]
    assert total == 1
    count_sql = str(
        session.scalar.await_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    page_statement = session.execute.await_args.args[0]
    page_sql = str(page_statement.compile(compile_kwargs={"literal_binds": True}))
    assert "JOIN raw_job_postings" in page_sql
    assert "JOIN data_sources" in page_sql
    assert "extraction_runs.deleted_at IS NULL" in count_sql
    assert "extraction_runs.status = 'succeeded'" in count_sql
    assert page_statement._offset_clause.value == 1
    assert page_statement._limit_clause.value == 1


def test_repository_soft_deletes_visible_extraction_runs() -> None:
    deleted_at = datetime(2026, 8, 24, 10, 0, tzinfo=UTC)
    session = MagicMock(spec=AsyncSession)
    result = MagicMock(rowcount=3)
    session.execute = AsyncMock(return_value=result)

    count = asyncio.run(
        ExtractionRepository(session).soft_delete_runs(deleted_at=deleted_at)
    )

    assert count == 3
    sql = str(
        session.execute.await_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    assert "UPDATE extraction_runs" in sql
    assert "extraction_runs.deleted_at IS NULL" in sql


def test_extraction_run_service_lists_and_clears_records() -> None:
    repository = MagicMock(spec=ExtractionRepository)
    repository.list_runs = AsyncMock(return_value=([make_record()], 3))
    repository.soft_delete_runs = AsyncMock(return_value=3)
    service = ExtractionRunQueryService(repository)

    page = asyncio.run(
        service.list_runs(
            page=1,
            page_size=2,
            status=ExtractionStatus.SUCCEEDED,
            keyword="  机器学习  ",
        )
    )
    cleared = asyncio.run(service.clear_runs())

    assert page.items == (make_record(),)
    assert page.has_next is True
    assert cleared.deleted_count == 3
    repository.list_runs.assert_awaited_once_with(
        page=1,
        page_size=2,
        status="succeeded",
        keyword="机器学习",
    )
    repository.soft_delete_runs.assert_awaited_once()


def test_extraction_run_endpoints_return_pages_and_clear_results() -> None:
    service = MagicMock(spec=ExtractionRunQueryService)
    service.list_runs = AsyncMock(
        return_value=ExtractionRunPageResult(
            items=(make_record(),),
            page=1,
            page_size=20,
            total=1,
            has_next=False,
        )
    )
    service.clear_runs = AsyncMock(
        return_value=ExtractionRunClearResult(
            deleted_count=1,
            deleted_at=datetime(2026, 8, 24, 10, 0, tzinfo=UTC),
        )
    )

    listed = asyncio.run(
        list_extraction_runs(
            service=service,
            page=1,
            page_size=20,
            run_status=ExtractionStatus.SUCCEEDED,
            keyword="机器学习",
        )
    )
    cleared = asyncio.run(clear_extraction_runs(service=service))

    assert listed["data"]["items"][0]["job_number"] == "JOB-2026-001"
    assert cleared["data"]["deleted_count"] == 1
