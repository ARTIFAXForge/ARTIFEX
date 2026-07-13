from __future__ import annotations

from hashlib import sha256
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.schemas.data_source import ImportJobPostingsRequest
from artifex.models.data_source import DataSource
from artifex.models.import_task import (
    ImportTask,
    ImportTaskItem,
    RawJobPosting,
    TaskStatus,
)


class SourceNotFoundError(Exception):
    pass


class ImportTaskRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_job_postings_import(
        self, payload: ImportJobPostingsRequest
    ) -> ImportTask:
        source = await self._session.get(DataSource, payload.source_id)
        if source is None:
            raise SourceNotFoundError(payload.source_id)

        external_ids = [item.external_id for item in payload.items]
        result = await self._session.scalars(
            select(RawJobPosting.external_id).where(
                RawJobPosting.source_id == payload.source_id,
                RawJobPosting.external_id.in_(external_ids),
            )
        )
        duplicates = set(result.all())
        seen: set[str] = set()
        recorded: set[str] = set()
        task_id = f"task_import_{uuid4().hex}"
        accepted_count = 0
        rejected_count = 0
        records: list[object] = []

        for item in payload.items:
            if item.external_id in duplicates or item.external_id in seen:
                rejected_count += 1
                if item.external_id not in recorded:
                    recorded.add(item.external_id)
                    records.append(
                        ImportTaskItem(
                            task_id=task_id,
                            external_id=item.external_id,
                            status="rejected",
                            error_code="DUPLICATE_EXTERNAL_ID",
                            error_message="同一来源中的 external_id 已存在或在本次请求中重复",
                        )
                    )
                continue

            seen.add(item.external_id)
            recorded.add(item.external_id)
            accepted_count += 1
            raw_posting_id = f"raw_job_{uuid4().hex}"
            records.extend(
                [
                    RawJobPosting(
                        raw_posting_id=raw_posting_id,
                        source_id=payload.source_id,
                        external_id=item.external_id,
                        title=item.title,
                        company=item.company,
                        location=item.location,
                        raw_text=item.raw_text,
                        source_url=str(item.url) if item.url is not None else None,
                        content_hash=sha256(item.raw_text.encode("utf-8")).hexdigest(),
                        published_at=item.published_at,
                        processing_status=TaskStatus.PENDING.value,
                    ),
                    ImportTaskItem(
                        task_id=task_id,
                        raw_posting_id=raw_posting_id,
                        external_id=item.external_id,
                        status="accepted",
                    ),
                ]
            )

        task = ImportTask(
            task_id=task_id,
            source_id=payload.source_id,
            status=TaskStatus.PENDING.value,
            accepted_count=accepted_count,
            rejected_count=rejected_count,
            processed_count=0,
            failed_count=0,
            progress=0,
            message="岗位数据已接收，等待处理",
        )
        self._session.add(task)
        self._session.add_all(records)
        await self._session.flush()
        return task

    async def get(self, task_id: str) -> ImportTask | None:
        return await self._session.get(ImportTask, task_id)
