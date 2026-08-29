from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.graph.projection import (
    GraphEvidence,
    GraphSkillRelation,
    GraphSource,
    JobGraphProjection,
)
from artifex.models.data_source import DataSource
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.models.enums import ReviewStatus
from artifex.models.extraction import Evidence
from artifex.models.graph_projection import (
    GraphProjectionState,
    GraphProjectionStatus,
)
from artifex.models.import_task import RawJobPosting
from artifex.models.job import (
    Job,
    JobSkillEvidence,
    JobVersion,
    JobVersionSkill,
)
from artifex.models.skill import Skill


_PROJECTION_LOAD_BATCH_SIZE = 1000
_EVIDENCE_LOAD_BATCH_SIZE = 5000


class GraphProjectionNotFoundError(LookupError):
    pass


class GraphProjectionNotPublishedError(ValueError):
    pass


class GraphProjectionRepository:
    """Read a canonical, published graph snapshot from PostgreSQL."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_latest_published_job_version_ids(self) -> tuple[str, ...]:
        rank = func.row_number().over(
            partition_by=JobVersion.job_id,
            order_by=JobVersion.version.desc(),
        )
        ranked_versions = (
            select(
                JobVersion.job_version_id.label("job_version_id"),
                rank.label("position"),
            )
            .where(JobVersion.review_status == ReviewStatus.PUBLISHED.value)
            .subquery()
        )
        result = await self._session.scalars(
            select(ranked_versions.c.job_version_id)
            .where(ranked_versions.c.position == 1)
            .order_by(ranked_versions.c.job_version_id)
        )
        return tuple(result.all())

    async def list_published_job_version_ids_for_skill(
        self,
        skill_id: str,
    ) -> tuple[str, ...]:
        rank = func.row_number().over(
            partition_by=JobVersion.job_id,
            order_by=JobVersion.version.desc(),
        )
        ranked_versions = (
            select(
                JobVersion.job_version_id.label("job_version_id"),
                rank.label("position"),
            )
            .where(JobVersion.review_status == ReviewStatus.PUBLISHED.value)
            .subquery()
        )
        result = await self._session.scalars(
            select(ranked_versions.c.job_version_id)
            .join(
                JobVersionSkill,
                JobVersionSkill.job_version_id == ranked_versions.c.job_version_id,
            )
            .where(
                ranked_versions.c.position == 1,
                JobVersionSkill.skill_id == skill_id,
            )
            .distinct()
            .order_by(ranked_versions.c.job_version_id)
        )
        return tuple(result.all())

    async def list_latest_published_job_projections(
        self,
    ) -> tuple[JobGraphProjection, ...]:
        version_ids = await self.list_latest_published_job_version_ids()
        return await self.get_published_job_projections(version_ids)

    async def get_published_job_projection(
        self,
        job_version_id: str,
    ) -> JobGraphProjection:
        return (await self.get_published_job_projections((job_version_id,)))[0]

    async def get_published_job_projections(
        self,
        job_version_ids: Sequence[str],
    ) -> tuple[JobGraphProjection, ...]:
        ordered_ids = tuple(dict.fromkeys(job_version_ids))
        if not ordered_ids:
            return ()

        job_rows: list[Mapping[str, Any]] = []
        for version_batch in _batches(ordered_ids, _PROJECTION_LOAD_BATCH_SIZE):
            result = await self._session.execute(
                select(
                    Job.workspace_id.label("workspace_id"),
                    Job.job_id.label("job_id"),
                    Job.normalized_name.label("normalized_name"),
                    Job.field.label("field"),
                    Job.level.label("level"),
                    JobVersion.job_version_id.label("job_version_id"),
                    JobVersion.version.label("version"),
                    JobVersion.job_name.label("job_name"),
                    JobVersion.definition.label("definition"),
                    JobVersion.confidence.label("confidence"),
                    JobVersion.review_status.label("review_status"),
                    JobVersion.published_at.label("published_at"),
                )
                .join(Job, Job.job_id == JobVersion.job_id)
                .where(JobVersion.job_version_id.in_(version_batch))
            )
            job_rows.extend(result.mappings().all())
        job_by_version_id = {str(row["job_version_id"]): row for row in job_rows}
        for version_id in ordered_ids:
            job_row = job_by_version_id.get(version_id)
            if job_row is None:
                raise GraphProjectionNotFoundError(f"岗位版本不存在: {version_id}")
            if job_row["review_status"] != ReviewStatus.PUBLISHED.value:
                raise GraphProjectionNotPublishedError(
                    f"岗位版本尚未发布: {version_id}"
                )

        relation_rows: list[Mapping[str, Any]] = []
        for version_batch in _batches(ordered_ids, _PROJECTION_LOAD_BATCH_SIZE):
            result = await self._session.execute(
                select(
                    JobVersionSkill.job_version_id.label("job_version_id"),
                    JobVersionSkill.job_version_skill_id.label("edge_id"),
                    JobVersionSkill.skill_id.label("skill_id"),
                    JobVersionSkill.requirement_type.label("requirement_type"),
                    JobVersionSkill.weight.label("weight"),
                    JobVersionSkill.confidence.label("relation_confidence"),
                    Skill.name.label("skill_name"),
                    Skill.normalized_name.label("skill_normalized_name"),
                    Skill.category.label("skill_category"),
                    Skill.description.label("skill_description"),
                    Skill.status.label("skill_status"),
                )
                .join(Skill, Skill.skill_id == JobVersionSkill.skill_id)
                .where(JobVersionSkill.job_version_id.in_(version_batch))
                .order_by(
                    JobVersionSkill.job_version_id,
                    JobVersionSkill.job_version_skill_id,
                )
            )
            relation_rows.extend(result.mappings().all())
        relations_by_version_id: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for row in relation_rows:
            relations_by_version_id[str(row["job_version_id"])].append(row)

        relation_ids = [str(row["edge_id"]) for row in relation_rows]
        evidence_by_relation: dict[str, list[GraphEvidence]] = defaultdict(list)
        for relation_batch in _batches(relation_ids, _EVIDENCE_LOAD_BATCH_SIZE):
            result = await self._session.execute(
                select(
                    JobSkillEvidence.job_version_skill_id.label("edge_id"),
                    Evidence.evidence_id.label("evidence_id"),
                    Evidence.segment_id.label("segment_id"),
                    Evidence.text_span.label("text_span"),
                    Evidence.source_text.label("source_text"),
                    Evidence.source_order.label("source_order"),
                    Evidence.confidence.label("evidence_confidence"),
                    Evidence.extractor_version.label("extractor_version"),
                    RawJobPosting.raw_posting_id.label("raw_posting_id"),
                    RawJobPosting.external_id.label("external_id"),
                    RawJobPosting.source_url.label("source_url"),
                    DataSource.source_id.label("source_id"),
                    DataSource.name.label("source_name"),
                    DataSource.source_type.label("source_type"),
                    DataSource.trust_level.label("trust_level"),
                    DataSource.status.label("source_status"),
                )
                .join(
                    Evidence,
                    Evidence.evidence_id == JobSkillEvidence.evidence_id,
                )
                .join(
                    RawJobPosting,
                    RawJobPosting.raw_posting_id == Evidence.raw_posting_id,
                )
                .join(
                    DataSource,
                    DataSource.source_id == RawJobPosting.source_id,
                )
                .where(JobSkillEvidence.job_version_skill_id.in_(relation_batch))
                .order_by(
                    JobSkillEvidence.job_version_skill_id,
                    Evidence.source_order,
                    Evidence.evidence_id,
                )
            )
            for row in result.mappings().all():
                relation_id = str(row["edge_id"])
                evidence_by_relation[relation_id].append(
                    GraphEvidence(
                        evidence_id=str(row["evidence_id"]),
                        segment_id=str(row["segment_id"]),
                        text_span=str(row["text_span"]),
                        source_text=str(row["source_text"]),
                        source_order=int(row["source_order"]),
                        confidence=float(row["evidence_confidence"]),
                        extractor_version=str(row["extractor_version"]),
                        source=GraphSource(
                            source_id=str(row["source_id"]),
                            name=str(row["source_name"]),
                            source_type=str(row["source_type"]),
                            trust_level=str(row["trust_level"]),
                            status=str(row["source_status"]),
                            raw_posting_id=str(row["raw_posting_id"]),
                            external_id=str(row["external_id"]),
                            source_url=(
                                str(row["source_url"])
                                if row["source_url"] is not None
                                else None
                            ),
                        ),
                    )
                )

        return tuple(
            _build_projection(
                job_by_version_id[version_id],
                relations_by_version_id[version_id],
                evidence_by_relation,
            )
            for version_id in ordered_ids
        )

    async def get_current_job_projection(
        self,
        job_id: str,
    ) -> JobGraphProjection:
        return (await self.get_current_job_projections((job_id,)))[0]

    async def get_current_job_projections(
        self,
        job_ids: Sequence[str],
    ) -> tuple[JobGraphProjection, ...]:
        ordered_ids = tuple(dict.fromkeys(job_ids))
        if not ordered_ids:
            return ()

        current_rows: list[Mapping[str, Any]] = []
        for job_batch in _batches(ordered_ids, _PROJECTION_LOAD_BATCH_SIZE):
            result = await self._session.execute(
                select(
                    Job.job_id,
                    Job.current_extraction_revision_id,
                    Job.extraction_revision_no,
                    JobVersion.job_version_id,
                )
                .join(JobVersion, JobVersion.job_id == Job.job_id)
                .where(
                    Job.job_id.in_(job_batch),
                    JobVersion.version == Job.current_version,
                )
            )
            current_rows.extend(result.mappings().all())

        current_by_job_id = {str(row["job_id"]): row for row in current_rows}
        for job_id in ordered_ids:
            current = current_by_job_id.get(job_id)
            if current is None or current["current_extraction_revision_id"] is None:
                raise GraphProjectionNotFoundError(f"岗位当前抽取版本不存在: {job_id}")

        version_ids = tuple(
            str(current_by_job_id[job_id]["job_version_id"]) for job_id in ordered_ids
        )
        projections = await self.get_published_job_projections(version_ids)
        projection_by_version_id = {
            projection.job_version_id: projection for projection in projections
        }
        return tuple(
            replace(
                projection_by_version_id[
                    str(current_by_job_id[job_id]["job_version_id"])
                ],
                projection_revision=int(
                    current_by_job_id[job_id]["extraction_revision_no"]
                    or projection_by_version_id[
                        str(current_by_job_id[job_id]["job_version_id"])
                    ].version
                ),
            )
            for job_id in ordered_ids
        )


def _build_projection(
    job_row: Mapping[str, Any],
    relation_rows: Sequence[Mapping[str, Any]],
    evidence_by_relation: Mapping[str, Sequence[GraphEvidence]],
) -> JobGraphProjection:
    return JobGraphProjection(
        workspace_id=str(job_row.get("workspace_id") or DEFAULT_WORKSPACE_ID),
        job_id=str(job_row["job_id"]),
        job_version_id=str(job_row["job_version_id"]),
        version=int(job_row["version"]),
        normalized_name=str(job_row["normalized_name"]),
        job_name=str(job_row["job_name"]),
        definition=str(job_row["definition"]),
        field=str(job_row["field"]),
        level=str(job_row["level"]),
        status=str(job_row["review_status"]),
        confidence=float(job_row["confidence"]),
        published_at=job_row["published_at"],
        skills=tuple(
            GraphSkillRelation(
                edge_id=str(row["edge_id"]),
                skill_id=str(row["skill_id"]),
                name=str(row["skill_name"]),
                normalized_name=str(row["skill_normalized_name"]),
                category=str(row["skill_category"]),
                description=(
                    str(row["skill_description"])
                    if row["skill_description"] is not None
                    else None
                ),
                status=str(row["skill_status"]),
                requirement_type=str(row["requirement_type"]),
                weight=float(row["weight"]),
                confidence=float(row["relation_confidence"]),
                evidences=tuple(evidence_by_relation[str(row["edge_id"])]),
            )
            for row in relation_rows
        ),
    )


def _batches(values: Sequence[str], size: int) -> tuple[Sequence[str], ...]:
    return tuple(
        values[offset : offset + size] for offset in range(0, len(values), size)
    )


@dataclass(frozen=True, slots=True)
class GraphProjectionFreshnessSummary:
    synced_count: int
    pending_count: int
    failed_count: int
    max_revision_lag: int
    oldest_pending_since: datetime | None
    last_synced_at: datetime | None


@dataclass(frozen=True, slots=True)
class GraphProjectionFailureRow:
    resource_id: str
    desired_revision_no: int
    synced_revision_no: int
    retry_count: int
    next_retry_at: datetime | None
    updated_at: datetime
    last_error: str | None


class GraphProjectionFreshnessRepository:
    """Aggregate projection lag for one workspace's rebuildable graph resources."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def summarize(self) -> GraphProjectionFreshnessSummary:
        """
        统计投影新鲜度。

        ``workspace_id`` 由 do_orm_execute 事件注入，配合显式的 ``resource_type``
        过滤命中 ``ix_graph_projection_states_workspace_freshness``。
        """
        lag = (
            GraphProjectionState.desired_revision_no
            - GraphProjectionState.synced_revision_no
        )
        row = (
            await self._session.execute(
                select(
                    func.count()
                    .filter(
                        GraphProjectionState.status
                        == GraphProjectionStatus.SYNCED.value
                    )
                    .label("synced_count"),
                    func.count()
                    .filter(
                        GraphProjectionState.status
                        == GraphProjectionStatus.PENDING.value
                    )
                    .label("pending_count"),
                    func.count()
                    .filter(
                        GraphProjectionState.status
                        == GraphProjectionStatus.FAILED.value
                    )
                    .label("failed_count"),
                    func.max(lag).label("max_revision_lag"),
                    func.min(GraphProjectionState.updated_at)
                    .filter(
                        GraphProjectionState.status
                        == GraphProjectionStatus.PENDING.value
                    )
                    .label("oldest_pending_since"),
                    func.max(GraphProjectionState.last_synced_at).label(
                        "last_synced_at"
                    ),
                ).where(GraphProjectionState.resource_type == "job")
            )
        ).one()
        return GraphProjectionFreshnessSummary(
            synced_count=int(row.synced_count or 0),
            pending_count=int(row.pending_count or 0),
            failed_count=int(row.failed_count or 0),
            max_revision_lag=max(int(row.max_revision_lag or 0), 0),
            oldest_pending_since=row.oldest_pending_since,
            last_synced_at=row.last_synced_at,
        )

    async def list_failures(self, limit: int) -> tuple[GraphProjectionFailureRow, ...]:
        if limit <= 0:
            return ()
        rows = await self._session.scalars(
            select(GraphProjectionState)
            .where(
                GraphProjectionState.resource_type == "job",
                GraphProjectionState.status == GraphProjectionStatus.FAILED.value,
            )
            .order_by(
                GraphProjectionState.updated_at.desc(),
                GraphProjectionState.state_id.desc(),
            )
            .limit(limit)
        )
        return tuple(
            GraphProjectionFailureRow(
                resource_id=state.resource_id,
                desired_revision_no=int(state.desired_revision_no),
                synced_revision_no=int(state.synced_revision_no),
                retry_count=int(state.retry_count),
                next_retry_at=state.next_retry_at,
                updated_at=state.updated_at,
                last_error=state.last_error,
            )
            for state in rows.all()
        )


__all__ = [
    "GraphProjectionFailureRow",
    "GraphProjectionFreshnessRepository",
    "GraphProjectionFreshnessSummary",
    "GraphProjectionNotFoundError",
    "GraphProjectionNotPublishedError",
    "GraphProjectionRepository",
]
