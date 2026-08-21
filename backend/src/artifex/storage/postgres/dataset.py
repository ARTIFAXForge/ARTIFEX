from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.data_source import DataSource
from artifex.models.import_task import CleanedJobPosting
from artifex.models.raw_job_posting import RawJobPosting


@dataclass(frozen=True, slots=True)
class DatasetSourceRow:
    raw_job_id: str
    source: str
    external_id: str
    title: str
    company: str | None
    location: str | None
    raw_text: str
    content_hash: str
    cleaning_result: dict[str, Any]


class DatasetSourceRepository:
    """Read-only source access for offline dataset construction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_canonical_cleaned_jobs(
        self,
        *,
        limit: int | None = None,
    ) -> list[DatasetSourceRow]:
        if limit is not None and limit < 0:
            raise ValueError("limit 不能为负数")
        statement = (
            select(
                RawJobPosting.raw_posting_id,
                DataSource.name.label("source"),
                RawJobPosting.external_id,
                RawJobPosting.title,
                RawJobPosting.company,
                RawJobPosting.location,
                RawJobPosting.raw_text,
                CleanedJobPosting.content_hash,
                CleanedJobPosting.cleaning_result,
            )
            .join(
                CleanedJobPosting,
                CleanedJobPosting.raw_posting_id == RawJobPosting.raw_posting_id,
            )
            .join(DataSource, DataSource.source_id == RawJobPosting.source_id)
            .where(CleanedJobPosting.canonical_raw_posting_id.is_(None))
            .order_by(RawJobPosting.raw_posting_id)
        )
        if limit is not None:
            statement = statement.limit(limit)
        rows = (await self._session.execute(statement)).all()
        return [
            DatasetSourceRow(
                raw_job_id=row.raw_posting_id,
                source=row.source,
                external_id=row.external_id,
                title=row.title,
                company=row.company,
                location=row.location,
                raw_text=row.raw_text,
                content_hash=row.content_hash,
                cleaning_result=row.cleaning_result,
            )
            for row in rows
        ]


__all__ = ["DatasetSourceRepository", "DatasetSourceRow"]
