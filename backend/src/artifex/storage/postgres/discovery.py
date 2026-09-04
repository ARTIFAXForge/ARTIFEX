"""定向岗位生成的证据读写仓储。

读取侧：把已发布岗位的技能画像组装为 :class:`artifex.discovery.schema.JobListing`
（分析层语料）与 :class:`artifex.discovery.service_types.GenerationReferenceJob`
（生成证据包），并支持生成请求的幂等重放查询。
"""

from __future__ import annotations

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from artifex.discovery.schema import JobListing, ListingSkill
from artifex.discovery.service_types import (
    GenerationReferenceJob,
    GenerationReferenceSkill,
    GenerationReplayRecord,
)
from artifex.models.enums import ReviewStatus
from artifex.models.extraction import ExtractionRevision, ExtractionRevisionIdempotency
from artifex.models.job import (
    Job,
    JobResponsibility,
    JobScenario,
    JobVersion,
    JobVersionSkill,
)
from artifex.models.job_quality import GeneratedJobQualityEvaluation
from artifex.models.skill import Skill

PUBLISHED_JOB_STATUS = ReviewStatus.PUBLISHED.value


class EmergingRoleDiscoveryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_listings(self) -> tuple[JobListing, ...]:
        """Read only each published Job's authoritative published head."""
        statement = (
            select(
                Job.job_id,
                Job.normalized_name,
                Job.field,
                JobVersion.job_version_id,
                JobVersion.job_name,
                Skill.skill_id,
                Skill.name,
                JobVersionSkill.requirement_type,
                JobVersionSkill.weight,
            )
            .select_from(JobVersion)
            .join(Job, Job.job_id == JobVersion.job_id)
            .outerjoin(
                JobVersionSkill,
                JobVersionSkill.job_version_id == JobVersion.job_version_id,
            )
            .outerjoin(Skill, Skill.skill_id == JobVersionSkill.skill_id)
            .where(
                Job.status == PUBLISHED_JOB_STATUS,
                Job.published_version.is_not(None),
                JobVersion.version == Job.published_version,
                JobVersion.review_status == PUBLISHED_JOB_STATUS,
                or_(
                    Skill.skill_id.is_(None),
                    and_(
                        Skill.status == PUBLISHED_JOB_STATUS,
                        Skill.merged_into_skill_id.is_(None),
                    ),
                ),
            )
            .order_by(Job.job_id, JobVersion.job_version_id, Skill.skill_id)
        )
        rows = (await self._session.execute(statement)).all()
        # 岗位五要素里的职责 / 场景单独按已发布头版本读取：并进上面的技能连接会
        # 让行数按「技能 × 职责 × 场景」膨胀。
        responsibilities = await self._list_published_head_texts(JobResponsibility)
        scenarios = await self._list_published_head_texts(JobScenario)

        grouped: dict[str, list[list[object]]] = {}
        for row in rows:
            key = (row.job_id, row.job_version_id)
            grouped.setdefault(key, []).append(row)

        listings: list[JobListing] = []
        for (job_id, job_version_id), item_rows in grouped.items():
            first = item_rows[0]
            skills: list[ListingSkill] = []
            for row in item_rows:
                if row.skill_id is None:
                    continue
                skills.append(
                    ListingSkill(
                        skill_id=row.skill_id,
                        name=row.name,
                        weight=float(row.weight if row.weight is not None else 1.0),
                        requirement_type=row.requirement_type,
                    )
                )
            listings.append(
                JobListing(
                    job_id=job_id,
                    job_version_id=job_version_id,
                    # 候选池展示的是可读岗位名，不是 slug 化的 normalized_name
                    name=str(first.job_name or first.normalized_name),
                    field=str(first.field),
                    skills=tuple(skills),
                    responsibilities=responsibilities.get(job_version_id, ()),
                    application_scenarios=scenarios.get(job_version_id, ()),
                )
            )
        return tuple(listings)

    async def _list_published_head_texts(
        self,
        model: type[JobResponsibility] | type[JobScenario],
    ) -> dict[str, tuple[str, ...]]:
        """按已发布岗位的权威头版本读取职责 / 场景文本（保持 sort_order 顺序）。"""
        rows = (
            await self._session.execute(
                select(model.job_version_id, model.content)
                .select_from(model)
                .join(JobVersion, JobVersion.job_version_id == model.job_version_id)
                .join(Job, Job.job_id == JobVersion.job_id)
                .where(
                    Job.status == PUBLISHED_JOB_STATUS,
                    Job.published_version.is_not(None),
                    JobVersion.version == Job.published_version,
                    JobVersion.review_status == PUBLISHED_JOB_STATUS,
                )
                .order_by(model.job_version_id, model.sort_order, model.content)
            )
        ).all()
        grouped: dict[str, list[str]] = {}
        for row in rows:
            grouped.setdefault(str(row.job_version_id), []).append(str(row.content))
        return {key: tuple(values) for key, values in grouped.items()}

    async def list_generation_references(
        self,
        job_version_ids: tuple[str, ...],
    ) -> tuple[GenerationReferenceJob, ...]:
        """Load only current published heads and their evidence in bounded batches."""

        ordered_ids = tuple(dict.fromkeys(job_version_ids))[:12]
        if not ordered_ids:
            return ()
        rows = (
            await self._session.execute(
                select(Job, JobVersion)
                .join(Job, Job.job_id == JobVersion.job_id)
                .where(
                    Job.status == PUBLISHED_JOB_STATUS,
                    Job.published_version.is_not(None),
                    JobVersion.review_status == PUBLISHED_JOB_STATUS,
                    JobVersion.version == Job.published_version,
                    JobVersion.job_version_id.in_(ordered_ids),
                )
                .options(
                    selectinload(JobVersion.skills).selectinload(JobVersionSkill.skill),
                    selectinload(JobVersion.skills).selectinload(
                        JobVersionSkill.evidences
                    ),
                    selectinload(JobVersion.responsibilities),
                    selectinload(JobVersion.scenarios),
                )
            )
        ).all()
        by_id: dict[str, GenerationReferenceJob] = {}
        for job, version in rows:
            active_skills = tuple(
                GenerationReferenceSkill(
                    skill_id=relation.skill_id,
                    name=relation.skill.name,
                    category=relation.skill.category,
                    requirement_type=relation.requirement_type,
                    weight=float(relation.weight),
                    confidence=float(relation.confidence),
                    evidence_ids=tuple(item.evidence_id for item in relation.evidences),
                )
                for relation in version.skills
                if relation.skill.status == PUBLISHED_JOB_STATUS
                and relation.skill.merged_into_skill_id is None
            )
            by_id[version.job_version_id] = GenerationReferenceJob(
                job_id=job.job_id,
                job_version_id=version.job_version_id,
                name=version.job_name,
                field=job.field,
                level=job.level,
                definition=version.definition,
                responsibilities=tuple(
                    item.content for item in version.responsibilities
                ),
                application_scenarios=tuple(item.content for item in version.scenarios),
                skills=active_skills,
            )
        return tuple(by_id[item] for item in ordered_ids if item in by_id)

    async def find_generation_replay(
        self,
        idempotency_key: str,
    ) -> GenerationReplayRecord | None:
        """Locate a prefixed generation key across jobs in the same Workspace."""

        row = (
            await self._session.execute(
                select(ExtractionRevisionIdempotency, ExtractionRevision, Job)
                .join(
                    ExtractionRevision,
                    ExtractionRevision.revision_id
                    == ExtractionRevisionIdempotency.revision_id,
                )
                .join(Job, Job.job_id == ExtractionRevisionIdempotency.job_id)
                .where(ExtractionRevisionIdempotency.idempotency_key == idempotency_key)
                .limit(1)
            )
        ).first()
        if row is None:
            return None
        request, revision, job = row
        job_version_id = request.response.get("job_version_id")
        if not isinstance(job_version_id, str) or not job_version_id:
            return None
        generated_quality = await self._session.scalar(
            select(GeneratedJobQualityEvaluation)
            .where(
                GeneratedJobQualityEvaluation.job_version_id == job_version_id,
                GeneratedJobQualityEvaluation.score_scope == "generated_role",
            )
            .order_by(
                GeneratedJobQualityEvaluation.created_at.desc(),
                GeneratedJobQualityEvaluation.evaluation_id.desc(),
            )
            .limit(1)
        )
        return GenerationReplayRecord(
            job_id=job.job_id,
            job_number=job.job_number,
            job_version_id=job_version_id,
            revision_id=revision.revision_id,
            revision_no=revision.revision_no,
            payload=dict(revision.payload),
            generated_quality_evaluation_id=(
                generated_quality.evaluation_id
                if generated_quality is not None
                else None
            ),
            generated_quality=(
                dict(generated_quality.evaluation_result)
                if generated_quality is not None
                else None
            ),
        )


__all__ = ["EmergingRoleDiscoveryRepository"]
