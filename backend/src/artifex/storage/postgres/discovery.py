"""新兴岗位发现的数据读写仓储。

读取侧：把已发布/已批准岗位概念的技能画像组装为不可变的
:class:`artifex.discovery.schema.JobListing`，交给算法；写入侧：持久化分析运行、
候选、成员与技能画像。
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from artifex.discovery.schema import JobListing, ListingSkill
from artifex.discovery.service_types import (
    CandidateRecord,
    DiscoveryRunRecord,
    MemberRecord,
    SkillRecord,
)
from artifex.models.emerging_role import (
    EmergingRoleCandidate,
    EmergingRoleDiscoveryRun,
    EmergingRoleMember,
    EmergingRoleSkill,
)
from artifex.models.enums import ReviewStatus
from artifex.models.job import Job, JobVersion, JobVersionSkill
from artifex.models.skill import Skill

CURATED_JOB_STATUSES = (
    ReviewStatus.PUBLISHED.value,
    ReviewStatus.APPROVED.value,
)


class EmergingRoleDiscoveryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_listings(self) -> tuple[JobListing, ...]:
        """读取参与发现的岗位概念技能画像（工作区作用域由会话自动施加）。"""
        rows = (
            await self._session.execute(
                select(
                    Job.job_id,
                    Job.normalized_name,
                    Job.field,
                    JobVersion.job_version_id,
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
                    Job.status.in_(CURATED_JOB_STATUSES),
                    JobVersion.review_status.in_(CURATED_JOB_STATUSES),
                )
                .order_by(Job.job_id, JobVersion.job_version_id, Skill.skill_id)
            )
        ).all()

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
                        weight=float(
                            row.weight if row.weight is not None else 1.0
                        ),
                        requirement_type=row.requirement_type,
                    )
                )
            listings.append(
                JobListing(
                    job_id=job_id,
                    job_version_id=job_version_id,
                    name=str(first.normalized_name),
                    field=str(first.field),
                    skills=tuple(skills),
                )
            )
        return tuple(listings)

    async def add_run(
        self,
        record: DiscoveryRunRecord,
    ) -> None:
        run = EmergingRoleDiscoveryRun(
            discovery_run_id=record.discovery_run_id,
            workspace_id=record.workspace_id,
            analysis_version=record.analysis_version,
            novelty_threshold=record.novelty_threshold,
            min_cluster_members=record.min_cluster_members,
            listed_count=record.listed_count,
            novel_count=record.novel_count,
            cluster_count=record.cluster_count,
            candidate_count=record.candidate_count,
        )
        for candidate in record.candidates:
            orm_candidate = EmergingRoleCandidate(
                candidate_id=candidate.candidate_id,
                workspace_id=record.workspace_id,
                discovery_run_id=record.discovery_run_id,
                name=candidate.name,
                field_hint=candidate.field_hint,
                summary=candidate.summary,
                novelty_score=candidate.novelty,
                coherence_score=candidate.coherence,
                member_count=candidate.member_count,
                status=candidate.status,
            )
            for member in candidate.members:
                orm_candidate.members.append(
                    EmergingRoleMember(
                        candidate_id=candidate.candidate_id,
                        workspace_id=record.workspace_id,
                        job_id=member.job_id,
                        job_version_id=member.job_version_id,
                        member_name=member.name,
                        field=member.field,
                        novelty_score=member.novelty,
                        weight=member.weight,
                        sort_order=member.sort_order,
                    )
                )
            for skill in candidate.skills:
                orm_candidate.skills.append(
                    EmergingRoleSkill(
                        candidate_id=candidate.candidate_id,
                        workspace_id=record.workspace_id,
                        skill_id=skill.skill_id,
                        skill_name=skill.name,
                        requirement_type=skill.requirement_type,
                        weight=skill.weight,
                        member_count=skill.member_count,
                    )
                )
            run.candidates.append(orm_candidate)
        self._session.add(run)

    async def flush(self) -> None:
        await self._session.flush()

    async def list_candidates(
        self,
        *,
        page: int,
        page_size: int,
    ) -> tuple[tuple[CandidateRecord, ...], int]:
        filters = []
        total = await self._session.scalar(
            select(func.count())
            .select_from(EmergingRoleCandidate)
            .where(*filters)
        )
        result = await self._session.scalars(
            select(EmergingRoleCandidate)
            .where(*filters)
            .order_by(
                EmergingRoleCandidate.novelty_score.desc(),
                EmergingRoleCandidate.created_at.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        records = tuple(_candidate_record(item, include_relations=False) for item in result.all())
        return records, int(total or 0)

    async def get_candidate(
        self,
        candidate_id: str,
    ) -> CandidateRecord | None:
        item = await self._session.scalar(
            select(EmergingRoleCandidate)
            .where(EmergingRoleCandidate.candidate_id == candidate_id)
            .options(
                selectinload(EmergingRoleCandidate.members),
                selectinload(EmergingRoleCandidate.skills),
            )
        )
        if item is None:
            return None
        return _candidate_record(item)


def _candidate_record(
    candidate: EmergingRoleCandidate,
    *,
    include_relations: bool = True,
) -> CandidateRecord:
    if include_relations:
        members = tuple(
            MemberRecord(
                job_id=member.job_id,
                job_version_id=member.job_version_id,
                name=member.member_name,
                field=member.field,
                novelty=float(member.novelty_score or 0),
                weight=float(member.weight or 0),
                sort_order=member.sort_order,
            )
            for member in candidate.members
        )
        skills = tuple(
            SkillRecord(
                skill_id=skill.skill_id,
                name=skill.skill_name,
                requirement_type=skill.requirement_type,
                weight=float(skill.weight or 0),
                member_count=skill.member_count,
            )
            for skill in candidate.skills
        )
    else:
        members = ()
        skills = ()
    return CandidateRecord(
        candidate_id=candidate.candidate_id,
        workspace_id=candidate.workspace_id,
        discovery_run_id=candidate.discovery_run_id,
        name=candidate.name,
        field_hint=candidate.field_hint,
        summary=candidate.summary,
        novelty=float(candidate.novelty_score or 0),
        coherence=float(candidate.coherence_score or 0),
        member_count=candidate.member_count,
        status=candidate.status,
        created_at=candidate.created_at,
        members=members,
        skills=skills,
    )


__all__ = ["EmergingRoleDiscoveryRepository"]