from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

from artifex.models import Base
from artifex.models.import_task import TaskStatus
from artifex.models.raw_job_posting import RawJobPosting
from artifex.storage.postgres.raw_job_postings import RawJobPostingRepository


def make_raw_posting(**overrides: object) -> RawJobPosting:
    values = {
        "raw_posting_id": "raw_job_001",
        "source_id": "src_test_001",
        "external_id": "job_001",
        "title": "AI Engineer",
        "company": "Example",
        "location": "Shanghai",
        "raw_text": "Build reliable AI systems.",
        "source_url": "https://example.com/jobs/1",
        "content_hash": "a" * 64,
        "processing_status": TaskStatus.PENDING.value,
    }
    values.update(overrides)
    return RawJobPosting(**values)


def test_raw_job_posting_table_is_registered_in_metadata() -> None:
    table = Base.metadata.tables["raw_job_postings"]

    assert table.primary_key.columns.keys() == ["raw_posting_id"]
    assert {
        "source_id",
        "external_id",
        "title",
        "raw_text",
        "content_hash",
        "processing_status",
    } <= set(table.columns.keys())
    assert any(
        constraint.name == "uq_raw_job_postings_source_external"
        for constraint in table.constraints
    )


def test_repository_adds_raw_postings() -> None:
    session = MagicMock()
    raw_posting = make_raw_posting()

    repository = RawJobPostingRepository(session)
    repository.add(raw_posting)
    repository.add_all([raw_posting])

    session.add.assert_called_once_with(raw_posting)
    session.add_all.assert_called_once_with([raw_posting])


def test_repository_returns_existing_external_ids() -> None:
    session = MagicMock()
    scalar_result = MagicMock()
    scalar_result.all.return_value = ["job_001", "job_002"]
    session.scalars = AsyncMock(return_value=scalar_result)

    result = asyncio.run(
        RawJobPostingRepository(session).existing_external_ids(
            source_id="src_test_001",
            external_ids=["job_001", "job_002", "job_003"],
        )
    )

    assert result == {"job_001", "job_002"}
    query = str(session.scalars.await_args.args[0])
    assert "raw_job_postings.source_id" in query
    assert "raw_job_postings.external_id" in query


def test_repository_skips_empty_external_id_lookup() -> None:
    session = MagicMock()
    session.scalars = AsyncMock()

    result = asyncio.run(
        RawJobPostingRepository(session).existing_external_ids(
            source_id="src_test_001",
            external_ids=[],
        )
    )

    assert result == set()
    session.scalars.assert_not_awaited()


def test_repository_gets_raw_posting_by_source_external_id() -> None:
    session = MagicMock()
    raw_posting = make_raw_posting()
    session.scalar = AsyncMock(return_value=raw_posting)

    result = asyncio.run(
        RawJobPostingRepository(session).get_by_source_external_id(
            source_id="src_test_001",
            external_id="job_001",
        )
    )

    assert result is raw_posting
    query = str(session.scalar.await_args.args[0])
    assert "raw_job_postings.source_id" in query
    assert "raw_job_postings.external_id" in query


def test_repository_updates_processing_status_with_task_status() -> None:
    raw_posting = make_raw_posting()
    session = MagicMock()
    session.get = AsyncMock(return_value=raw_posting)
    session.flush = AsyncMock()

    result = asyncio.run(
        RawJobPostingRepository(session).update_processing_status(
            raw_posting_id="raw_job_001",
            status=TaskStatus.SUCCEEDED,
        )
    )

    assert result is raw_posting
    assert raw_posting.processing_status == TaskStatus.SUCCEEDED.value
    session.flush.assert_awaited_once()


def test_repository_rejects_invalid_processing_status_string() -> None:
    raw_posting = make_raw_posting()
    session = MagicMock()
    session.get = AsyncMock(return_value=raw_posting)
    session.flush = AsyncMock()

    try:
        asyncio.run(
            RawJobPostingRepository(session).update_processing_status(
                raw_posting_id="raw_job_001",
                status="suceeded",  # type: ignore[arg-type]
            )
        )
    except TypeError as exc:
        assert "TaskStatus" in str(exc)
    else:
        raise AssertionError("Expected invalid status to fail before flush")

    assert raw_posting.processing_status == TaskStatus.PENDING.value
    session.flush.assert_not_awaited()
