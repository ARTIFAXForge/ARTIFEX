from __future__ import annotations

from collections import defaultdict
from dataclasses import replace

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
from artifex.models.import_task import RawJobPosting
from artifex.models.job import (
    Job,
    JobSkillEvidence,
    JobVersion,
    JobVersionSkill,
)
from artifex.models.skill import Skill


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
                JobVersionSkill.job_version_id
                == ranked_versions.c.job_version_id,
            )
            .where(
                ranked_versions.c.position == 1,
                JobVersionSkill.skill_id == skill_id,
            )
            .distinct()
            .order_by(ranked_versions.c.job_version_id)
        )
        return tuple(result.all())

    async def get_published_job_projection(
        self,
        job_version_id: str,
    ) -> JobGraphProjection:
        job_row = (
            await self._session.execute(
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
                .where(JobVersion.job_version_id == job_version_id)
            )
        ).mappings().one_or_none()
        if job_row is None:
            raise GraphProjectionNotFoundError(
                f"岗位版本不存在: {job_version_id}"
            )
        if job_row["review_status"] != ReviewStatus.PUBLISHED.value:
            raise GraphProjectionNotPublishedError(
                f"岗位版本尚未发布: {job_version_id}"
            )

        relation_rows = (
            await self._session.execute(
                select(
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
                .where(JobVersionSkill.job_version_id == job_version_id)
                .order_by(JobVersionSkill.job_version_skill_id)
            )
        ).mappings().all()

        relation_ids = [str(row["edge_id"]) for row in relation_rows]
        evidence_by_relation: dict[str, list[GraphEvidence]] = defaultdict(list)
        if relation_ids:
            evidence_rows = (
                await self._session.execute(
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
                    .where(JobSkillEvidence.job_version_skill_id.in_(relation_ids))
                    .order_by(
                        JobSkillEvidence.job_version_skill_id,
                        Evidence.source_order,
                        Evidence.evidence_id,
                    )
                )
            ).mappings().all()
            for row in evidence_rows:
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

        return JobGraphProjection(
            workspace_id=str(
                job_row.get("workspace_id") or DEFAULT_WORKSPACE_ID
            ),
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

    async def get_current_job_projection(
        self,
        job_id: str,
    ) -> JobGraphProjection:
        current = (
            await self._session.execute(
                select(
                    Job.current_extraction_revision_id,
                    Job.extraction_revision_no,
                    JobVersion.job_version_id,
                )
                .join(JobVersion, JobVersion.job_id == Job.job_id)
                .where(
                    Job.job_id == job_id,
                    JobVersion.version == Job.current_version,
                )
            )
        ).mappings().one_or_none()
        if current is None or current["current_extraction_revision_id"] is None:
            raise GraphProjectionNotFoundError(
                f"岗位当前抽取版本不存在: {job_id}"
            )
        projection = await self.get_published_job_projection(
            str(current["job_version_id"])
        )
        return replace(
            projection,
            projection_revision=int(
                current["extraction_revision_no"] or projection.version
            ),
        )


__all__ = [
    "GraphProjectionNotFoundError",
    "GraphProjectionNotPublishedError",
    "GraphProjectionRepository",
]
