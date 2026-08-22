"""既有岗位能力动态更新的服务编排。

流程：按其给定时间窗口读取岗位技能时序 -> 运行确定性算法
(:func:`artifex.evolution.pipeline.diff_skill_profile`) -> 把算法输出映射为契约
``EvolutionChange``(含置信度/更新说明/数据来源) -> 持久化演化运行与逐技能变化。
人工确认(``approve``)时把通过的变化应用为一份新的岗位版本。
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from math import erfc, sqrt
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.schemas.evolution import TimeWindow
from artifex.evolution.pipeline import diff_skill_profile
from artifex.evolution.schema import SkillChange
from artifex.evolution.service_types import (
    EvolutionChangeRecord,
    EvolutionRunRecord,
    JobSkillWindowRecord,
)
from artifex.storage.postgres.evolution import JobEvolutionRepository
from artifex.storage.postgres.workspace_scope import get_workspace_scope

_CHANGE_LABEL = {
    "added": "新增技能",
    "removed": "删除技能",
    "strengthened": "强化技能",
    "weakened": "弱化技能",
}


@dataclass(frozen=True, slots=True)
class AnalyzeTask:
    evolution_id: str


def _to_decimal(value: float) -> Decimal:
    return Decimal(str(round(float(value), 4)))


def _confidence(z_score: float) -> float:
    """把两比例 z 统计量映射为 [0,1] 置信度（1 - 双尾 p 值）。"""
    p_value = erfc(abs(z_score) / sqrt(2))
    return round(max(0.0, min(1.0, 1.0 - p_value)), 4)


def _evidence_for(
    change: SkillChange,
    window: JobSkillWindowRecord,
) -> tuple[str, ...]:
    """按变化方向选取得分窗口内支撑该变化的原始招聘帖 id 作为数据来源。"""
    if change.change_type in {"added", "strengthened"}:
        return tuple(window.current_evidence.get(change.skill_id, ()))
    if change.change_type in {"removed", "weakened"}:
        return tuple(window.baseline_evidence.get(change.skill_id, ()))
    return ()


def _summary(
    change: SkillChange,
    window: JobSkillWindowRecord,
) -> str:
    label = _CHANGE_LABEL.get(change.change_type, "技能变化")
    evidence = _evidence_for(change, window)
    return (
        f"{label}「{change.name}」：需求占比由 "
        f"{change.early_share:.0%} 变化至 {change.recent_share:.0%}"
        f"（基准 {change.early_count} 条、近期 {change.recent_count} 条命中），"
        f"置信度 {_confidence(change.z_score):.2f}，"
        f"数据来源 {len(evidence)} 条招聘帖。"
    )


class JobEvolutionService:
    def __init__(
        self,
        repository: JobEvolutionRepository,
        session: AsyncSession,
    ) -> None:
        self._repository = repository
        self._session = session

    async def analyze(
        self,
        *,
        job_id: str,
        baseline_window: TimeWindow,
        current_window: TimeWindow,
        source_ids: list[str],
        min_confidence: float,
    ) -> AnalyzeTask | None:
        """触发一轮演化分析并立即落库。岗位不存在时返回 None。"""
        workspace_id = get_workspace_scope(self._session)
        window = await self._repository.read_windows(
            job_id=job_id,
            baseline_start=baseline_window.start,
            baseline_end=baseline_window.end,
            current_start=current_window.start,
            current_end=current_window.end,
            source_ids=source_ids or None,
        )
        if window is None:
            return None

        timeline = self._repository.to_timeline(window)
        result = diff_skill_profile(timeline)

        run_id = f"evol_{uuid4().hex[:16]}"
        changes: list[EvolutionChangeRecord] = []
        for change in result.changes:
            if change.change_type is None:
                continue
            confidence = _confidence(change.z_score)
            if confidence < min_confidence:
                continue
            changes.append(
                EvolutionChangeRecord(
                    change_id=f"evc_{uuid4().hex[:16]}",
                    skill_id=change.skill_id,
                    skill_name=change.name,
                    change_type=change.change_type,
                    confidence=_to_decimal(confidence),
                    summary=_summary(change, window),
                    evidence_ids=_evidence_for(change, window),
                    early_count=change.early_count,
                    recent_count=change.recent_count,
                    early_share=_to_decimal(change.early_share),
                    recent_share=_to_decimal(change.recent_share),
                    z_score=_to_decimal(change.z_score),
                    decision="pending",
                )
            )

        record = EvolutionRunRecord(
            evolution_id=run_id,
            workspace_id=workspace_id,
            job_id=result.job_id,
            job_name=result.job_name,
            source_ids=tuple(source_ids),
            baseline_start=baseline_window.start,
            baseline_end=baseline_window.end,
            current_start=current_window.start,
            current_end=current_window.end,
            confidence_min=_to_decimal(min_confidence),
            status="needs_review",
            baseline_posting_count=result.early_posting_count,
            current_posting_count=result.recent_posting_count,
            skills_evaluated=result.skills_evaluated,
            change_count=len(changes),
            applied_job_version=None,
            reviewer=None,
            review_note=None,
            created_at=None,
            changes=tuple(changes),
        )
        await self._repository.add_run(record)
        await self._repository.flush()
        return AnalyzeTask(evolution_id=run_id)

    async def get_latest(
        self,
        *,
        job_id: str,
    ) -> EvolutionRunRecord | None:
        return await self._repository.get_latest_run(job_id)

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
        """确认演化结果并应用为新的岗位版本；返回新版本号（无匹配则 None）。"""
        return await self._repository.approve(
            job_id=job_id,
            evolution_id=evolution_id,
            reviewer=reviewer,
            approved_change_ids=approved_change_ids,
            rejected_change_ids=rejected_change_ids,
            review_note=review_note,
        )


__all__ = [
    "AnalyzeTask",
    "JobEvolutionService",
]