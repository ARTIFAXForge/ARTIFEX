from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.storage.postgres.dataset import (
    DatasetSourceRepository,
    DatasetSourceRow,
)


def test_dataset_repository_rejects_negative_limit_before_query() -> None:
    result = MagicMock()
    result.all.return_value = []
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock(return_value=result)

    with pytest.raises(ValueError, match="limit"):
        asyncio.run(
            DatasetSourceRepository(session).list_canonical_cleaned_jobs(limit=-1)
        )

    session.execute.assert_not_awaited()


def test_dataset_repository_reads_only_canonical_cleaned_rows() -> None:
    database_row = SimpleNamespace(
        raw_posting_id="raw_1",
        source="Example Jobs",
        external_id="job_1",
        title="AI Engineer",
        company="Example Inc.",
        location="Remote",
        raw_text="Build reliable AI systems.",
        content_hash="a" * 64,
        cleaning_result={"normalized_title": "AI Engineer"},
    )
    result = MagicMock()
    result.all.return_value = [database_row]
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock(return_value=result)

    rows = asyncio.run(
        DatasetSourceRepository(session).list_canonical_cleaned_jobs(limit=5)
    )

    assert rows == [
        DatasetSourceRow(
            raw_job_id="raw_1",
            source="Example Jobs",
            external_id="job_1",
            title="AI Engineer",
            company="Example Inc.",
            location="Remote",
            raw_text="Build reliable AI systems.",
            content_hash="a" * 64,
            cleaning_result={"normalized_title": "AI Engineer"},
        )
    ]
    statement = session.execute.await_args.args[0]
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    assert "cleaned_job_postings.canonical_raw_posting_id IS NULL" in sql
    assert "ORDER BY raw_job_postings.raw_posting_id" in sql
    assert "LIMIT 5" in sql
