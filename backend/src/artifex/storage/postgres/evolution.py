"""岗位能力动态更新的数据读写仓储。

读取侧：把一个既定岗位关联的已发布招聘帖按请求给定的基准/当前两个时间窗口读取，
把样本交给纯窗口策略完成 cohort 锁定、内容去重、证据归因与就绪度判定；写入侧持久化
演化运行和逐技能变化。该仓储仅保留主线历史读取兼容能力；旧的审批写入入口已永久禁用，
审批只能通过 ``RoleCapabilityRepository.publish_profile`` 发布独立的能力画像。
工作区作用域由会话自动施加。
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Iterable

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from artifex.evolution.schema import JobSkillTimeline, SkillShare
from artifex.evolution.service_types import (
    EvolutionApprovalResult,
    EvolutionChangeRecord,
    EvolutionRunRecord,
    ExtractionCohort,
    JobSkillWindowRecord,
    WindowPosting,
)
from artifex.evolution.windowing import (
    aggregate_window as _aggregate_window,
    enrich_skill_aliases,
    evaluate_readiness as _readiness,
    select_common_cohort as _select_common_cohort,
    window_diagnostics as _window_diagnostics,
)
from artifex.models.enums import ReviewStatus
from artifex.models.evolution import (
    JobEvolutionChange,
    JobEvolutionRun,
)
from artifex.models.extraction import Evidence, ExtractionRun
from artifex.models.job import (
    Job,
    JobSkillEvidence,
    JobVersion,
    JobVersionSkill,
    JobVersionSource,
)
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.skill import Skill, SkillAlias
from artifex.storage.postgres.sql_dialect import is_mysql, mysql_null_ordering

CURATED_STATUSES = (
    ReviewStatus.PUBLISHED.value,
    ReviewStatus.APPROVED.value,
)


class JobEvolutionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_job_info(self, job_id: str) -> tuple[str, str] | None:
        """返回 ``(name, field)``；岗位不存在返回 None。"""
        row = await self._session.scalar(select(Job).where(Job.job_id == job_id))
        if row is None:
            return None
        return row.normalized_name, row.field

    async def lock_job(self, job_id: str) -> int | None:
        """串行化同一岗位的分析与版本应用，并返回被分析的头版本。"""
        return await self._session.scalar(
            select(Job.current_version).where(Job.job_id == job_id).with_for_update()
        )

    async def _window_postings(
        self,
        *,
        job_id: str,
        start: date,
        end: date,
        source_ids: Iterable[str] | None,
    ) -> tuple[WindowPosting, ...]:
        """读取窗口内的候选 JD，并绑定产生该岗位版本的最新成功抽取。"""
        start_at = datetime.combine(start, time.min, tzinfo=UTC)
        end_at = datetime.combine(end + timedelta(days=1), time.min, tzinfo=UTC)
        statement = (
            select(
                RawJobPosting.raw_posting_id,
                JobVersionSource.job_version_id,
                RawJobPosting.content_hash,
                RawJobPosting.source_id,
                RawJobPosting.published_at,
                RawJobPosting.collected_at,
                ExtractionRun.model_name,
                ExtractionRun.prompt_version,
                ExtractionRun.schema_version,
                ExtractionRun.normalizer_version,
                ExtractionRun.finished_at,
                ExtractionRun.created_at,
                ExtractionRun.extraction_id,
            )
            .select_from(JobVersionSource)
            .join(
                JobVersion,
                JobVersion.job_version_id == JobVersionSource.job_version_id,
            )
            .join(
                RawJobPosting,
                RawJobPosting.raw_posting_id == JobVersionSource.raw_posting_id,
            )
            .outerjoin(
                ExtractionRun,
                and_(
                    ExtractionRun.raw_posting_id == JobVersionSource.raw_posting_id,
                    ExtractionRun.job_version_id == JobVersionSource.job_version_id,
                    ExtractionRun.status == "succeeded",
                ),
            )
            .where(
                JobVersion.job_id == job_id,
                JobVersion.review_status.in_(CURATED_STATUSES),
                RawJobPosting.published_at >= start_at,
                RawJobPosting.published_at < end_at,
            )
            .order_by(
                RawJobPosting.raw_posting_id,
                JobVersionSource.job_version_id,
                *(
                    (
                        *mysql_null_ordering(
                            ExtractionRun.finished_at,
                            descending=True,
                        ),
                        *mysql_null_ordering(
                            ExtractionRun.created_at,
                            descending=True,
                        ),
                        *mysql_null_ordering(
                            ExtractionRun.extraction_id,
                            descending=True,
                        ),
                    )
                    if is_mysql(self._session)
                    else (
                        ExtractionRun.finished_at.desc().nullslast(),
                        ExtractionRun.created_at.desc().nullslast(),
                        ExtractionRun.extraction_id.desc().nullslast(),
                    )
                ),
            )
        )
        if source_ids:
            statement = statement.where(RawJobPosting.source_id.in_([*source_ids]))
        result = await self._session.execute(statement)
        latest_by_source: dict[tuple[str, str], WindowPosting] = {}
        for row in result.all():
            key = (str(row.raw_posting_id), str(row.job_version_id))
            if key in latest_by_source:
                continue
            cohort = None
            if row.model_name is not None:
                cohort = ExtractionCohort(
                    model_name=str(row.model_name),
                    prompt_version=str(row.prompt_version),
                    schema_version=str(row.schema_version),
                    normalizer_version=(
                        str(row.normalizer_version)
                        if row.normalizer_version is not None
                        else None
                    ),
                )
            latest_by_source[key] = WindowPosting(
                raw_posting_id=key[0],
                job_version_id=key[1],
                content_hash=str(row.content_hash),
                source_id=str(row.source_id),
                published_at=row.published_at,
                collected_at=row.collected_at,
                cohort=cohort,
            )
        return tuple(latest_by_source.values())

    async def _linked_posting_availability(
        self,
        *,
        job_id: str,
        source_ids: Iterable[str] | None,
    ) -> tuple[int, int]:
        statement = (
            select(
                RawJobPosting.raw_posting_id,
                RawJobPosting.published_at,
            )
            .select_from(JobVersionSource)
            .join(
                JobVersion,
                JobVersion.job_version_id == JobVersionSource.job_version_id,
            )
            .join(
                RawJobPosting,
                RawJobPosting.raw_posting_id == JobVersionSource.raw_posting_id,
            )
            .where(
                JobVersion.job_id == job_id,
                JobVersion.review_status.in_(CURATED_STATUSES),
            )
        )
        if source_ids:
            statement = statement.where(RawJobPosting.source_id.in_([*source_ids]))
        rows = (await self._session.execute(statement)).all()
        posting_dates: dict[str, datetime | None] = {}
        for row in rows:
            posting_dates[str(row.raw_posting_id)] = row.published_at
        return (
            len(posting_dates),
            sum(value is None for value in posting_dates.values()),
        )

    async def _skill_catalog(
        self,
    ) -> tuple[
        dict[str, tuple[str, str, str | None]],
        dict[str, str],
    ]:
        skill_rows = (
            await self._session.execute(
                select(
                    Skill.skill_id,
                    Skill.name,
                    Skill.normalized_name,
                    Skill.merged_into_skill_id,
                )
            )
        ).all()
        skills = {
            str(row.skill_id): (
                str(row.name),
                str(row.normalized_name),
                (
                    str(row.merged_into_skill_id)
                    if row.merged_into_skill_id is not None
                    else None
                ),
            )
            for row in skill_rows
        }
        aliases = {
            str(row.normalized_alias): str(row.skill_id)
            for row in (
                await self._session.execute(
                    select(SkillAlias.normalized_alias, SkillAlias.skill_id)
                )
            ).all()
        }
        # Only create a deterministic wrapper alias when the unwrapped concept
        # already exists in the workspace catalog.  This prevents fabricated
        # identities while making reviewed historical pairs such as
        # ``Python编程``/``Python`` comparable before a background merge runs.
        return skills, enrich_skill_aliases(skills, aliases)

    async def _evidence_rows(
        self,
        *,
        job_id: str,
        selected: tuple[WindowPosting, ...],
    ) -> list[tuple[str, str, str, str]]:
        if not selected:
            return []
        version_ids = {posting.job_version_id for posting in selected}
        posting_ids = {posting.raw_posting_id for posting in selected}
        selected_pairs = {
            (posting.job_version_id, posting.raw_posting_id) for posting in selected
        }
        rows = (
            await self._session.execute(
                select(
                    JobVersionSkill.skill_id,
                    Evidence.evidence_id,
                    Evidence.raw_posting_id,
                    JobVersionSkill.job_version_id,
                )
                .select_from(JobVersionSkill)
                .join(
                    JobVersion,
                    JobVersion.job_version_id == JobVersionSkill.job_version_id,
                )
                .join(
                    JobSkillEvidence,
                    JobSkillEvidence.job_version_skill_id
                    == JobVersionSkill.job_version_skill_id,
                )
                .join(
                    Evidence,
                    Evidence.evidence_id == JobSkillEvidence.evidence_id,
                )
                .where(
                    JobVersion.job_id == job_id,
                    JobVersionSkill.job_version_id.in_(version_ids),
                    Evidence.raw_posting_id.in_(posting_ids),
                )
            )
        ).all()
        return [
            (
                str(row.skill_id),
                str(row.evidence_id),
                str(row.raw_posting_id),
                str(row.job_version_id),
            )
            for row in rows
            if (str(row.job_version_id), str(row.raw_posting_id)) in selected_pairs
        ]

    async def read_windows(
        self,
        *,
        job_id: str,
        baseline_start: date,
        baseline_end: date,
        current_start: date,
        current_end: date,
        source_ids: list[str] | None = None,
    ) -> JobSkillWindowRecord | None:
        """读取某岗位在基准/当前窗口内的技能需求时序与数据来源。"""
        info = await self.get_job_info(job_id)
        if info is None:
            return None
        name, field = info

        baseline_postings = await self._window_postings(
            job_id=job_id,
            start=baseline_start,
            end=baseline_end,
            source_ids=source_ids,
        )
        current_postings = await self._window_postings(
            job_id=job_id,
            start=current_start,
            end=current_end,
            source_ids=source_ids,
        )

        selected_cohort, baseline_selected, current_selected = _select_common_cohort(
            baseline_postings, current_postings
        )
        skills, aliases = await self._skill_catalog()
        baseline_evidence_rows = await self._evidence_rows(
            job_id=job_id,
            selected=baseline_selected,
        )
        current_evidence_rows = await self._evidence_rows(
            job_id=job_id,
            selected=current_selected,
        )
        baseline_aggregate = _aggregate_window(
            baseline_selected,
            baseline_evidence_rows,
            skills=skills,
            aliases=aliases,
        )
        current_aggregate = _aggregate_window(
            current_selected,
            current_evidence_rows,
            skills=skills,
            aliases=aliases,
        )
        linked_count, missing_published = await self._linked_posting_availability(
            job_id=job_id,
            source_ids=source_ids,
        )
        baseline_diagnostics = _window_diagnostics(
            baseline_postings,
            baseline_selected,
            baseline_aggregate.grounded_content_hashes,
        )
        current_diagnostics = _window_diagnostics(
            current_postings,
            current_selected,
            current_aggregate.grounded_content_hashes,
        )
        readiness = _readiness(
            selected_cohort=selected_cohort,
            baseline=baseline_diagnostics,
            current=current_diagnostics,
            linked_posting_count=linked_count,
            missing_published_at_count=missing_published,
        )
        skill_names = {
            **baseline_aggregate.skill_names,
            **current_aggregate.skill_names,
        }

        return JobSkillWindowRecord(
            job_id=job_id,
            name=name,
            field=field,
            baseline_counts=baseline_aggregate.counts,
            baseline_total=len(baseline_selected),
            current_counts=current_aggregate.counts,
            current_total=len(current_selected),
            skill_names=skill_names,
            baseline_evidence_ids=baseline_aggregate.evidence_ids,
            current_evidence_ids=current_aggregate.evidence_ids,
            baseline_source_posting_ids=(baseline_aggregate.source_posting_ids),
            current_source_posting_ids=current_aggregate.source_posting_ids,
            readiness=readiness,
            selected_content_hashes=tuple(
                sorted(
                    {
                        posting.content_hash
                        for posting in (*baseline_selected, *current_selected)
                    }
                )
            ),
        )

    def to_timeline(self, window: JobSkillWindowRecord) -> JobSkillTimeline:
        """把窗口记录组装为算法输入（early=基准，recent=当前）。"""
        return JobSkillTimeline(
            job_id=window.job_id,
            job_version_id=window.job_id,
            name=window.name,
            field=window.field,
            early_skills=tuple(
                SkillShare(
                    skill_id=skill_id,
                    name=window.skill_names.get(skill_id, skill_id),
                    posting_count=count,
                    window_total=window.baseline_total,
                )
                for skill_id, count in sorted(window.baseline_counts.items())
            ),
            recent_skills=tuple(
                SkillShare(
                    skill_id=skill_id,
                    name=window.skill_names.get(skill_id, skill_id),
                    posting_count=count,
                    window_total=window.current_total,
                )
                for skill_id, count in sorted(window.current_counts.items())
            ),
        )

    async def add_run(self, record: EvolutionRunRecord) -> None:
        run = JobEvolutionRun(
            evolution_id=record.evolution_id,
            workspace_id=record.workspace_id,
            job_id=record.job_id,
            job_name=record.job_name,
            base_job_version=record.base_job_version,
            source_ids=list(record.source_ids),
            baseline_start=record.baseline_start,
            baseline_end=record.baseline_end,
            current_start=record.current_start,
            current_end=record.current_end,
            confidence_min=record.confidence_min,
            status=record.status,
            analysis_version=record.analysis_version,
            input_digest=record.input_digest,
            readiness=record.readiness,
            baseline_posting_count=record.baseline_posting_count,
            current_posting_count=record.current_posting_count,
            skills_evaluated=record.skills_evaluated,
            change_count=record.change_count,
            applied_job_version=record.applied_job_version,
            reviewer=record.reviewer,
            review_note=record.review_note,
            approval_digest=record.approval_digest,
        )
        for change in record.changes:
            run.changes.append(
                JobEvolutionChange(
                    change_id=change.change_id,
                    workspace_id=record.workspace_id,
                    evolution_id=record.evolution_id,
                    skill_id=change.skill_id,
                    skill_name=change.skill_name,
                    change_type=change.change_type,
                    confidence=change.confidence,
                    summary=change.summary,
                    evidence_ids=list(change.evidence_ids),
                    evidence_raw_posting_ids=list(change.source_posting_ids),
                    early_count=change.early_count,
                    recent_count=change.recent_count,
                    early_share=change.early_share,
                    recent_share=change.recent_share,
                    z_score=change.z_score,
                    decision=change.decision,
                )
            )
        self._session.add(run)

    async def get_run_by_input_digest(
        self,
        *,
        job_id: str,
        input_digest: str,
    ) -> EvolutionRunRecord | None:
        run = await self._session.scalar(
            select(JobEvolutionRun)
            .where(
                JobEvolutionRun.job_id == job_id,
                JobEvolutionRun.input_digest == input_digest,
            )
            .options(selectinload(JobEvolutionRun.changes))
        )
        return _run_record(run) if run is not None else None

    async def flush(self) -> None:
        await self._session.flush()

    async def get_latest_run(
        self,
        job_id: str,
    ) -> EvolutionRunRecord | None:
        run = await self._session.scalar(
            select(JobEvolutionRun)
            .where(JobEvolutionRun.job_id == job_id)
            .order_by(JobEvolutionRun.created_at.desc())
            .limit(1)
            .options(selectinload(JobEvolutionRun.changes))
        )
        if run is None:
            return None
        return _run_record(run)

    async def get_run(
        self,
        evolution_id: str,
        job_id: str,
    ) -> EvolutionRunRecord | None:
        run = await self._session.scalar(
            select(JobEvolutionRun)
            .where(
                JobEvolutionRun.evolution_id == evolution_id,
                JobEvolutionRun.job_id == job_id,
            )
            .options(selectinload(JobEvolutionRun.changes))
        )
        if run is None:
            return None
        return _run_record(run)

    async def approve(
        self,
        *,
        job_id: str,
        evolution_id: str,
        reviewer: str,
        approved_change_ids: list[str],
        rejected_change_ids: list[str],
        review_note: str | None,
    ) -> EvolutionApprovalResult:
        """永久禁用旧的“演化审批即改写岗位版本”路径。"""
        raise RuntimeError(
            "legacy evolution approval is disabled; use "
            "RoleCapabilityRepository.publish_profile()"
        )


def _run_record(run: JobEvolutionRun) -> EvolutionRunRecord:
    return EvolutionRunRecord(
        evolution_id=run.evolution_id,
        workspace_id=run.workspace_id,
        job_id=run.job_id,
        job_name=run.job_name,
        base_job_version=run.base_job_version,
        source_ids=tuple(run.source_ids or ()),
        baseline_start=run.baseline_start,
        baseline_end=run.baseline_end,
        current_start=run.current_start,
        current_end=run.current_end,
        confidence_min=run.confidence_min,
        status=run.status,
        analysis_version=run.analysis_version,
        input_digest=run.input_digest,
        readiness=dict(run.readiness or {}),
        baseline_posting_count=run.baseline_posting_count,
        current_posting_count=run.current_posting_count,
        skills_evaluated=run.skills_evaluated,
        change_count=run.change_count,
        applied_job_version=run.applied_job_version,
        reviewer=run.reviewer,
        review_note=run.review_note,
        created_at=run.created_at,
        approved_at=run.approved_at,
        approval_digest=run.approval_digest,
        changes=tuple(
            EvolutionChangeRecord(
                change_id=change.change_id,
                skill_id=change.skill_id,
                skill_name=change.skill_name,
                change_type=change.change_type,
                confidence=change.confidence,
                summary=change.summary,
                evidence_ids=tuple(change.evidence_ids or ()),
                source_posting_ids=tuple(change.evidence_raw_posting_ids or ()),
                early_count=change.early_count,
                recent_count=change.recent_count,
                early_share=change.early_share,
                recent_share=change.recent_share,
                z_score=change.z_score,
                decision=change.decision,
            )
            for change in run.changes
        ),
    )


__all__ = ["JobEvolutionRepository"]
