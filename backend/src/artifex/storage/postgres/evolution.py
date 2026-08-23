"""岗位能力动态更新的数据读写仓储。

读取侧：把一个既定岗位关联的"已发布招聘帖"按请求给定的基准/当前两个时间窗口做统计，
输出每个技能在各自窗口的需求占比与数据来源（原始帖子 id）；写入侧：持久化演化运行、
逐技能变化，并在人工确认时把通过的变化应用到一份新的岗位版本上。
工作区作用域由会话自动施加。
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from hashlib import sha256
from typing import Iterable
from uuid import uuid4

from sqlalchemy import Date, cast, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from artifex.evolution.schema import JobSkillTimeline, SkillShare
from artifex.evolution.service_types import (
    EvolutionChangeRecord,
    EvolutionRunRecord,
    JobSkillWindowRecord,
)
from artifex.models.enums import ReviewStatus
from artifex.models.evolution import (
    EvolutionDecision,
    JobEvolutionChange,
    JobEvolutionRun,
)
from artifex.models.job import (
    Job,
    JobResponsibility,
    JobScenario,
    JobVersion,
    JobVersionSkill,
    JobVersionSource,
)
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.skill import Skill

CURATED_STATUSES = (
    ReviewStatus.PUBLISHED.value,
    ReviewStatus.APPROVED.value,
)


def _stable_id(prefix: str, *parts: str) -> str:
    value = "\x1f".join(parts).encode("utf-8")
    return f"{prefix}_{sha256(value).hexdigest()[:32]}"


class JobEvolutionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_job_info(self, job_id: str) -> tuple[str, str] | None:
        """返回 ``(name, field)``；岗位不存在返回 None。"""
        row = await self._session.scalar(
            select(Job).where(Job.job_id == job_id)
        )
        if row is None:
            return None
        return row.normalized_name, row.field

    async def _window_query(
        self,
        *,
        job_id: str,
        start: date,
        end: date,
        source_ids: Iterable[str] | None,
    ) -> list[tuple[str, str]]:
        statement = (
            select(Skill.skill_id, RawJobPosting.raw_posting_id)
            .select_from(JobVersionSource)
            .join(
                JobVersion,
                JobVersion.job_version_id == JobVersionSource.job_version_id,
            )
            .join(
                RawJobPosting,
                RawJobPosting.raw_posting_id == JobVersionSource.raw_posting_id,
            )
            .join(
                JobVersionSkill,
                JobVersionSkill.job_version_id == JobVersionSource.job_version_id,
            )
            .join(Skill, Skill.skill_id == JobVersionSkill.skill_id)
            .where(
                JobVersion.job_id == job_id,
                JobVersion.review_status.in_(CURATED_STATUSES),
                cast(RawJobPosting.published_at, Date) >= start,
                cast(RawJobPosting.published_at, Date) <= end,
            )
        )
        if source_ids:
            statement = statement.where(
                RawJobPosting.source_id.in_([*source_ids])
            )
        result = await self._session.execute(statement)
        return [(row[0], row[1]) for row in result.all()]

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

        skill_name_rows = (
            await self._session.execute(
                select(Skill.skill_id, Skill.name)
                .select_from(JobVersionSkill)
                .join(
                    JobVersion,
                    JobVersion.job_version_id == JobVersionSkill.job_version_id,
                )
                .join(Skill, Skill.skill_id == JobVersionSkill.skill_id)
                .where(
                    JobVersion.job_id == job_id,
                    JobVersion.review_status.in_(CURATED_STATUSES),
                )
            )
        ).all()
        skill_names = {row.skill_id: row.name for row in skill_name_rows}

        baseline_rows = await self._window_query(
            job_id=job_id,
            start=baseline_start,
            end=baseline_end,
            source_ids=source_ids,
        )
        current_rows = await self._window_query(
            job_id=job_id,
            start=current_start,
            end=current_end,
            source_ids=source_ids,
        )

        baseline_counts, baseline_total, baseline_evidence = _aggregate(
            baseline_rows
        )
        current_counts, current_total, current_evidence = _aggregate(
            current_rows
        )

        return JobSkillWindowRecord(
            job_id=job_id,
            name=name,
            field=field,
            baseline_counts=baseline_counts,
            baseline_total=baseline_total,
            current_counts=current_counts,
            current_total=current_total,
            skill_names=skill_names,
            baseline_evidence=baseline_evidence,
            current_evidence=current_evidence,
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
            source_ids=list(record.source_ids),
            baseline_start=record.baseline_start,
            baseline_end=record.baseline_end,
            current_start=record.current_start,
            current_end=record.current_end,
            confidence_min=record.confidence_min,
            status=record.status,
            baseline_posting_count=record.baseline_posting_count,
            current_posting_count=record.current_posting_count,
            skills_evaluated=record.skills_evaluated,
            change_count=record.change_count,
            applied_job_version=record.applied_job_version,
            reviewer=record.reviewer,
            review_note=record.review_note,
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
                    evidence_raw_posting_ids=list(change.evidence_ids),
                    early_count=change.early_count,
                    recent_count=change.recent_count,
                    early_share=change.early_share,
                    recent_share=change.recent_share,
                    z_score=change.z_score,
                    decision=change.decision,
                )
            )
        self._session.add(run)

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
    ) -> int | None:
        """人工确认演化结果：更新单条变化决策并应用一份新岗位版本。

        返回应用后生成的新岗位版本号；运行/岗位不存在返回 None。
        """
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

        approved_set = set(approved_change_ids)
        rejected_set = set(rejected_change_ids)
        approved_records: list[EvolutionChangeRecord] = []
        for change in run.changes:
            if change.change_id in approved_set:
                change.decision = EvolutionDecision.APPROVED.value
                approved_records.append(_change_record(change))
            elif change.change_id in rejected_set:
                change.decision = EvolutionDecision.REJECTED.value
            else:
                change.decision = EvolutionDecision.REJECTED.value

        change_reason = _change_reason(approved_records)
        version_number = await self._apply_new_version(
            job_id=job_id,
            job_name=run.job_name,
            approved=approved_records,
            change_reason=change_reason,
            reviewer=reviewer,
            review_note=review_note,
        )
        if version_number is None:
            for change in run.changes:
                change.decision = EvolutionDecision.PENDING.value
            return None
        run.status = ReviewStatus.APPROVED.value
        run.applied_job_version = version_number
        run.reviewer = reviewer
        run.review_note = review_note
        run.approved_at = datetime.now(UTC)
        await self.flush()
        return version_number

    async def _apply_new_version(
        self,
        *,
        job_id: str,
        job_name: str,
        approved: list[EvolutionChangeRecord],
        change_reason: str,
        reviewer: str,
        review_note: str | None,
    ) -> int | None:
        """把通过的变化应用为一份新的岗位版本，返回新版本号（无岗位则 None）。"""
        job = await self._session.scalar(
            select(Job).where(Job.job_id == job_id).with_for_update()
        )
        if job is None:
            return None
        latest = await self._session.scalar(
            select(JobVersion)
            .where(JobVersion.job_id == job_id)
            .order_by(JobVersion.version.desc())
            .options(
                selectinload(JobVersion.skills),
                selectinload(JobVersion.responsibilities),
                selectinload(JobVersion.scenarios),
                selectinload(JobVersion.sources),
            )
        )
        version_number = job.current_version + 1
        job_version_id = f"jobv_evol_{uuid4().hex[:16]}"
        new_version = JobVersion(
            job_version_id=job_version_id,
            job_id=job_id,
            version=version_number,
            job_name=latest.job_name if latest is not None else job_name,
            definition=latest.definition if latest is not None else "",
            confidence=latest.confidence if latest is not None else 0,
            review_status=ReviewStatus.APPROVED.value,
            change_reason=change_reason,
            reviewer=reviewer,
            review_note=review_note,
            published_at=datetime.now(UTC),
        )
        self._session.add(new_version)

        base_skills = {
            rel.skill_id: rel for rel in (latest.skills if latest is not None else [])
        }
        approved_by_skill = {c.skill_id: c for c in approved}
        for skill_id, rel in base_skills.items():
            if skill_id in approved_by_skill:
                approved_change = approved_by_skill[skill_id]
                if approved_change.change_type == "removed":
                    continue
                weight = _adjusted_weight(
                    rel.weight,
                    approved_change.recent_share,
                    approved_change.change_type,
                )
                confidence = max(
                    float(rel.confidence),
                    float(approved_change.confidence),
                )
            else:
                weight = rel.weight
                confidence = rel.confidence
            self._session.add(
                JobVersionSkill(
                    job_version_skill_id=_stable_id(
                        "jobvs", job_version_id, skill_id
                    ),
                    job_version_id=job_version_id,
                    skill_id=skill_id,
                    requirement_type=rel.requirement_type,
                    weight=weight,
                    confidence=confidence,
                )
            )
        for skill_id, approved_change in approved_by_skill.items():
            if skill_id in base_skills:
                continue
            if approved_change.change_type in {"added", "strengthened"}:
                self._session.add(
                    JobVersionSkill(
                        job_version_skill_id=_stable_id(
                            "jobvs", job_version_id, skill_id
                        ),
                        job_version_id=job_version_id,
                        skill_id=skill_id,
                        requirement_type="preferred",
                        weight=float(approved_change.recent_share),
                        confidence=float(approved_change.confidence),
                    )
                )

        responsibility_rels = latest.responsibilities if latest is not None else []
        for index, rel in enumerate(responsibility_rels):
            self._session.add(
                JobResponsibility(
                    responsibility_id=_stable_id(
                        "jobresp", job_version_id, str(index)
                    ),
                    job_version_id=job_version_id,
                    content=rel.content,
                    sort_order=rel.sort_order,
                    confidence=rel.confidence,
                )
            )
        scenario_rels = latest.scenarios if latest is not None else []
        for index, rel in enumerate(scenario_rels):
            self._session.add(
                JobScenario(
                    scenario_id=_stable_id(
                        "jobscenario", job_version_id, str(index)
                    ),
                    job_version_id=job_version_id,
                    content=rel.content,
                    sort_order=rel.sort_order,
                )
            )
        source_rels = latest.sources if latest is not None else []
        for rel in source_rels:
            self._session.add(
                JobVersionSource(
                    job_version_id=job_version_id,
                    raw_posting_id=rel.raw_posting_id,
                    contribution_weight=rel.contribution_weight,
                )
            )

        job.current_version = version_number
        await self.flush()
        return version_number


def _aggregate(
    rows: list[tuple[str, str]],
) -> tuple[dict[str, int], int, dict[str, list[str]]]:
    """从 ``(skill_id, raw_posting_id)`` 聚合成计数、窗口总数与证据映射。"""
    skill_posting: dict[str, set[str]] = {}
    total: set[str] = set()
    for skill_id, raw_posting_id in rows:
        total.add(raw_posting_id)
        skill_posting.setdefault(skill_id, set()).add(raw_posting_id)
    counts = {skill_id: len(postings) for skill_id, postings in skill_posting.items()}
    evidence = {
        skill_id: sorted(postings) for skill_id, postings in skill_posting.items()
    }
    return counts, len(total), evidence


def _adjusted_weight(
    current: object,
    recent_share: object,
    change_type: str,
) -> object:
    """按变化方向调整技能权重：强化取大、弱化向下收敛（保留 0.05 下限）。"""
    current_value = float(current)
    recent = float(recent_share) if recent_share is not None else 0.0
    if change_type == "weakened":
        return max(0.05, min(current_value, recent))
    return max(current_value, recent)


def _run_record(run: JobEvolutionRun) -> EvolutionRunRecord:
    return EvolutionRunRecord(
        evolution_id=run.evolution_id,
        workspace_id=run.workspace_id,
        job_id=run.job_id,
        job_name=run.job_name,
        source_ids=tuple(run.source_ids or ()),
        baseline_start=run.baseline_start,
        baseline_end=run.baseline_end,
        current_start=run.current_start,
        current_end=run.current_end,
        confidence_min=run.confidence_min,
        status=run.status,
        baseline_posting_count=run.baseline_posting_count,
        current_posting_count=run.current_posting_count,
        skills_evaluated=run.skills_evaluated,
        change_count=run.change_count,
        applied_job_version=run.applied_job_version,
        reviewer=run.reviewer,
        review_note=run.review_note,
        created_at=run.created_at,
        approved_at=run.approved_at,
        changes=tuple(
            EvolutionChangeRecord(
                change_id=change.change_id,
                skill_id=change.skill_id,
                skill_name=change.skill_name,
                change_type=change.change_type,
                confidence=change.confidence,
                summary=change.summary,
                evidence_ids=tuple(change.evidence_raw_posting_ids or ()),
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


def _change_record(change: JobEvolutionChange) -> EvolutionChangeRecord:
    return EvolutionChangeRecord(
        change_id=change.change_id,
        skill_id=change.skill_id,
        skill_name=change.skill_name,
        change_type=change.change_type,
        confidence=change.confidence,
        summary=change.summary,
        evidence_ids=tuple(change.evidence_raw_posting_ids or ()),
        early_count=change.early_count,
        recent_count=change.recent_count,
        early_share=change.early_share,
        recent_share=change.recent_share,
        z_score=change.z_score,
        decision=change.decision,
    )


def _change_reason(approved: list[EvolutionChangeRecord]) -> str:
    """根据通过的变化生成岗位版更说明。"""
    if not approved:
        return "岗位能力演化分析：未通过任何技能变化。"
    groups: dict[str, list[str]] = {}
    for change in approved:
        groups.setdefault(change.change_type, []).append(change.skill_name)
    label = {
        "added": "新增",
        "removed": "删除",
        "strengthened": "强化",
        "weakened": "弱化",
    }
    parts = [
        f"{label.get(change_type, change_type)}:{'、'.join(names)}"
        for change_type, names in groups.items()
    ]
    return "岗位能力动态更新，" + "；".join(parts) + "。"


__all__ = ["JobEvolutionRepository"]