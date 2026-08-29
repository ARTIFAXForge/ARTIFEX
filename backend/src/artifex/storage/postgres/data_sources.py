from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.data_source import (
    DataSource,
    DataSourceJobArchiveState,
    SourceType,
)
from artifex.models.graph_projection import GraphProjectionState
from artifex.models.import_task import CleanedJobPosting, ImportTask
from artifex.models.job import Job, JobVersion, JobVersionSource
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.resume import ResumeParseRun
from artifex.models.source_discovery import JobCandidate, JobSourceBinding


@dataclass(frozen=True, slots=True)
class SourceJobPartition:
    exclusive_job_ids: tuple[str, ...]
    shared_job_ids: tuple[str, ...]


class DataSourceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, data_source: DataSource) -> None:
        self._session.add(data_source)

    def add_job_archive_state(self, state: DataSourceJobArchiveState) -> None:
        self._session.add(state)

    async def flush(self) -> None:
        await self._session.flush()

    async def get_by_id(
        self,
        source_id: str,
        *,
        for_update: bool = False,
    ) -> DataSource | None:
        statement = select(DataSource).where(DataSource.source_id == source_id)
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_by_name_and_type(
        self,
        *,
        name: str,
        source_type: SourceType,
        for_update: bool = False,
    ) -> DataSource | None:
        statement = select(DataSource).where(
            DataSource.name == name,
            DataSource.source_type == source_type.value,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        source_type: SourceType | None = None,
        keyword: str | None = None,
    ) -> tuple[list[DataSource], int]:
        filters = []
        if source_type is not None:
            filters.append(DataSource.source_type == source_type.value)
        if keyword is not None:
            escaped = (
                keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            filters.append(DataSource.name.ilike(f"%{escaped}%", escape="\\"))

        total = await self._session.scalar(
            select(func.count()).select_from(DataSource).where(*filters)
        )
        result = await self._session.scalars(
            select(DataSource)
            .where(*filters)
            .order_by(DataSource.created_at.desc(), DataSource.source_id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.all()), int(total or 0)

    async def partition_source_jobs(
        self,
        *,
        workspace_id: str,
        source_id: str,
    ) -> SourceJobPartition:
        """Split linked jobs into source-exclusive and multi-source records."""

        binding_job_ids = set(
            (
                await self._session.scalars(
                    select(JobSourceBinding.job_id).where(
                        JobSourceBinding.workspace_id == workspace_id,
                        JobSourceBinding.source_id == source_id,
                    )
                )
            ).all()
        )
        provenance_job_ids = set(
            (
                await self._session.scalars(
                    select(JobVersion.job_id)
                    .join(
                        JobVersionSource,
                        JobVersionSource.job_version_id == JobVersion.job_version_id,
                    )
                    .join(
                        RawJobPosting,
                        RawJobPosting.raw_posting_id == JobVersionSource.raw_posting_id,
                    )
                    .where(
                        JobVersion.workspace_id == workspace_id,
                        RawJobPosting.workspace_id == workspace_id,
                        RawJobPosting.source_id == source_id,
                    )
                )
            ).all()
        )
        linked_job_ids = binding_job_ids | provenance_job_ids
        if not linked_job_ids:
            return SourceJobPartition((), ())

        sources_by_job: dict[str, set[str]] = defaultdict(set)
        binding_pairs = await self._session.execute(
            select(JobSourceBinding.job_id, JobSourceBinding.source_id).where(
                JobSourceBinding.workspace_id == workspace_id,
                JobSourceBinding.job_id.in_(linked_job_ids),
            )
        )
        for job_id, linked_source_id in binding_pairs:
            sources_by_job[str(job_id)].add(str(linked_source_id))

        provenance_pairs = await self._session.execute(
            select(JobVersion.job_id, RawJobPosting.source_id)
            .join(
                JobVersionSource,
                JobVersionSource.job_version_id == JobVersion.job_version_id,
            )
            .join(
                RawJobPosting,
                RawJobPosting.raw_posting_id == JobVersionSource.raw_posting_id,
            )
            .where(
                JobVersion.workspace_id == workspace_id,
                RawJobPosting.workspace_id == workspace_id,
                JobVersion.job_id.in_(linked_job_ids),
            )
        )
        for job_id, linked_source_id in provenance_pairs:
            sources_by_job[str(job_id)].add(str(linked_source_id))

        exclusive = tuple(
            sorted(
                job_id
                for job_id in linked_job_ids
                if sources_by_job[job_id] <= {source_id}
            )
        )
        shared = tuple(sorted(linked_job_ids - set(exclusive)))
        return SourceJobPartition(exclusive, shared)

    async def list_current_jobs_for_update(
        self,
        job_ids: tuple[str, ...],
    ) -> list[tuple[Job, JobVersion]]:
        if not job_ids:
            return []
        rows = await self._session.execute(
            select(Job, JobVersion)
            .join(
                JobVersion,
                (JobVersion.job_id == Job.job_id)
                & (JobVersion.version == Job.current_version),
            )
            .where(Job.job_id.in_(job_ids))
            .order_by(Job.job_id.asc())
            .with_for_update()
        )
        return [(job, version) for job, version in rows.all()]

    async def list_job_archive_states_for_update(
        self,
        source_id: str,
    ) -> list[DataSourceJobArchiveState]:
        rows = await self._session.scalars(
            select(DataSourceJobArchiveState)
            .where(DataSourceJobArchiveState.source_id == source_id)
            .order_by(DataSourceJobArchiveState.job_id.asc())
            .with_for_update()
        )
        return list(rows.all())

    async def delete_job_archive_states(self, source_id: str) -> None:
        await self._session.execute(
            delete(DataSourceJobArchiveState).where(
                DataSourceJobArchiveState.source_id == source_id
            )
        )

    async def delete_source_records(
        self,
        *,
        source: DataSource,
        exclusive_job_ids: tuple[str, ...],
    ) -> None:
        """Delete source-owned records after graph-removal events are queued."""

        source_raw_ids = select(RawJobPosting.raw_posting_id).where(
            RawJobPosting.workspace_id == source.workspace_id,
            RawJobPosting.source_id == source.source_id,
        )

        if exclusive_job_ids:
            await self._session.execute(
                delete(GraphProjectionState).where(
                    GraphProjectionState.workspace_id == source.workspace_id,
                    GraphProjectionState.resource_type == "job",
                    GraphProjectionState.resource_id.in_(exclusive_job_ids),
                )
            )
            # 简历解析运行会记录「本次针对哪个岗位解析」。该外键是 RESTRICT，
            # 不先解绑就删岗位会直接抛完整性错误（删除数据源变成 500）。
            # target_job_id 本就可空，解析记录本身不应该阻挡数据源清理。
            await self._session.execute(
                update(ResumeParseRun)
                .where(ResumeParseRun.target_job_id.in_(exclusive_job_ids))
                .values(target_job_id=None)
            )
            await self._session.execute(
                delete(Job).where(Job.job_id.in_(exclusive_job_ids))
            )

        # Shared jobs keep their PostgreSQL record, but lose provenance that
        # points at raw postings owned by the deleted source.
        await self._session.execute(
            delete(JobVersionSource).where(
                JobVersionSource.raw_posting_id.in_(source_raw_ids)
            )
        )

        # A duplicate posting from another source may reference this source's
        # canonical row. Dropping that derived cleaning row lets it be safely
        # reprocessed after its canonical source disappears.
        await self._session.execute(
            delete(CleanedJobPosting).where(
                CleanedJobPosting.canonical_raw_posting_id.in_(source_raw_ids)
            )
        )
        await self._session.execute(
            delete(JobCandidate).where(JobCandidate.source_id == source.source_id)
        )
        await self._session.execute(
            delete(JobSourceBinding).where(
                JobSourceBinding.source_id == source.source_id
            )
        )
        await self._session.execute(
            delete(ImportTask).where(ImportTask.source_id == source.source_id)
        )
        await self._session.execute(
            delete(RawJobPosting).where(RawJobPosting.source_id == source.source_id)
        )
        await self._session.delete(source)


__all__ = ["DataSourceRepository", "SourceJobPartition"]
