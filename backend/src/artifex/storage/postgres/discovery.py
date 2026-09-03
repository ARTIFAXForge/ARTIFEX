"""新兴岗位发现的数据读写仓储。

读取侧：把已发布/已批准岗位概念的技能画像组装为不可变的
:class:`artifex.discovery.schema.JobListing`，交给算法；写入侧：持久化分析运行、
候选、成员与技能画像。
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from artifex.discovery.schema import JobListing, ListingSkill
from artifex.discovery.dynamic import SkillTrend, build_growth_map
from artifex.discovery.service_types import (
    CandidateRecord,
    DiscoveryRunRecord,
    GenerationReferenceJob,
    GenerationReferenceSkill,
    GenerationReplayRecord,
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
from artifex.models.extraction import ExtractionRevision, ExtractionRevisionIdempotency
from artifex.models.job import (
    Job,
    JobResponsibility,
    JobScenario,
    JobVersion,
    JobVersionSkill,
    JobVersionSource,
)
from artifex.models.job_quality import GeneratedJobQualityEvaluation
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.skill import Skill

PUBLISHED_JOB_STATUS = ReviewStatus.PUBLISHED.value


def _build_skill_growth(
    rows: Iterable[tuple[str, datetime, str]],
) -> dict[str, SkillTrend] | None:
    """Split distinct market dates into two non-empty chronological windows."""

    materialized = list(rows)
    dates = sorted({published_at for _, published_at, _ in materialized})
    if len(dates) < 2:
        return None
    recent_boundary = dates[len(dates) // 2]

    early_posts: set[str] = set()
    recent_posts: set[str] = set()
    early_by_skill: dict[str, set[str]] = {}
    recent_by_skill: dict[str, set[str]] = {}
    for posting_id, published_at, skill_id in materialized:
        target = (
            (early_posts, early_by_skill)
            if published_at < recent_boundary
            else (recent_posts, recent_by_skill)
        )
        target[0].add(posting_id)
        target[1].setdefault(skill_id, set()).add(posting_id)
    if not early_posts or not recent_posts:
        return None
    growth = build_growth_map(
        {skill_id: len(posts) for skill_id, posts in early_by_skill.items()},
        {skill_id: len(posts) for skill_id, posts in recent_by_skill.items()},
        early_total=len(early_posts),
        recent_total=len(recent_posts),
    )
    return growth or None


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

    async def list_skill_demand_trends(
        self,
    ) -> dict[str, SkillTrend] | None:
        """语料级"动态能力"信号：按帖子发布时间的中位数切分早/晚窗口，统计每个技能
        的需求占比变化，返回 ``skill_id -> SkillTrend``。

        与 evolution 同口径（两比例 z 检验），但作用于**整个语料**（不限单岗位）。基于
        ``raw_job_postings.published_at``（真正的市场时序）；无任何带时间的技能帖子时
        返回 None（动态信号中性）。工作区作用域由会话自动施加。
        """
        rows = (
            await self._session.execute(
                select(
                    RawJobPosting.raw_posting_id,
                    RawJobPosting.published_at,
                    Skill.skill_id,
                )
                .select_from(RawJobPosting)
                .join(
                    JobVersionSource,
                    JobVersionSource.raw_posting_id == RawJobPosting.raw_posting_id,
                )
                .join(
                    JobVersion,
                    JobVersion.job_version_id == JobVersionSource.job_version_id,
                )
                .join(Job, Job.job_id == JobVersion.job_id)
                .join(
                    JobVersionSkill,
                    JobVersionSkill.job_version_id == JobVersion.job_version_id,
                )
                .join(Skill, Skill.skill_id == JobVersionSkill.skill_id)
                .where(
                    RawJobPosting.published_at.is_not(None),
                    Job.status == PUBLISHED_JOB_STATUS,
                    Job.published_version.is_not(None),
                    JobVersion.version == Job.published_version,
                    JobVersion.review_status == PUBLISHED_JOB_STATUS,
                    Skill.status == PUBLISHED_JOB_STATUS,
                    Skill.merged_into_skill_id.is_(None),
                )
                .order_by(RawJobPosting.published_at)
            )
        ).all()
        return _build_skill_growth(rows)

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
                growing_share=candidate.growing_share
                if candidate.growing_share is not None
                else 0.0,
                dynamic_evaluated_skills=candidate.dynamic_evaluated_skills,
                dynamic_sample_available=candidate.dynamic_sample_available,
                status=candidate.status,
                core_responsibilities=list(candidate.core_responsibilities),
                application_scenarios=list(candidate.application_scenarios),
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
        name_query: str | None = None,
    ) -> tuple[tuple[CandidateRecord, ...], int]:
        filters = []
        ordering = []
        if name_query is not None:
            query = " ".join(name_query.split())

            def matches(term: str):
                escaped = (
                    term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                )
                pattern = f"%{escaped}%"
                return or_(
                    EmergingRoleCandidate.name.ilike(pattern, escape="\\"),
                    EmergingRoleCandidate.field_hint.ilike(pattern, escape="\\"),
                    EmergingRoleCandidate.summary.ilike(pattern, escape="\\"),
                )

            terms = tuple(dict.fromkeys(query.split()))[:6]
            predicate = matches(query)
            if len(terms) > 1:
                predicate = or_(predicate, and_(*(matches(term) for term in terms)))
            filters.append(predicate)
            escaped_query = (
                query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            ordering.append(
                case(
                    (func.lower(EmergingRoleCandidate.name) == query.casefold(), 0),
                    (
                        EmergingRoleCandidate.name.ilike(
                            f"{escaped_query}%",
                            escape="\\",
                        ),
                        1,
                    ),
                    (
                        EmergingRoleCandidate.name.ilike(
                            f"%{escaped_query}%",
                            escape="\\",
                        ),
                        2,
                    ),
                    else_=3,
                )
            )
        total = await self._session.scalar(
            select(func.count()).select_from(EmergingRoleCandidate).where(*filters)
        )
        result = await self._session.scalars(
            select(EmergingRoleCandidate)
            .where(*filters)
            .order_by(
                *ordering,
                EmergingRoleCandidate.novelty_score.desc(),
                # 动态能力优先：有动态成长证据（需求随时间上升）的新兴角色排在同类
                # 新颖度之前；动态退化/无样本时该列为 0，退化为按新颖度排序（无副作用）。
                EmergingRoleCandidate.growing_share.desc(),
                EmergingRoleCandidate.created_at.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        records = tuple(
            _candidate_record(item, include_relations=False) for item in result.all()
        )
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

    async def update_candidate(
        self,
        candidate_id: str,
        *,
        name: str | None = None,
        summary: str | None = None,
        status: str | None = None,
    ) -> CandidateRecord | None:
        """编辑既有候选（可部分更新名称/摘要/状态；返回更新后的完整候选）。"""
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
        if name is not None:
            item.name = name
        if summary is not None:
            item.summary = summary
        if status is not None:
            item.status = status
        await self._session.flush()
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
        growing_share=float(candidate.growing_share or 0),
        dynamic_evaluated_skills=int(candidate.dynamic_evaluated_skills or 0),
        dynamic_sample_available=bool(candidate.dynamic_sample_available),
        members=members,
        skills=skills,
        core_responsibilities=_string_items(candidate.core_responsibilities),
        application_scenarios=_string_items(candidate.application_scenarios),
    )


def _string_items(value: object) -> tuple[str, ...]:
    """JSONB 数组回读为字符串元组；非列表或非字符串条目一律丢弃，不猜。"""
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str) and item.strip())


__all__ = ["EmergingRoleDiscoveryRepository"]
