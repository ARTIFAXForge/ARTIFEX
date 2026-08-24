"""既有岗位能力动态更新的服务编排。

流程：按其给定时间窗口读取岗位技能时序 -> 运行确定性算法
(:func:`artifex.evolution.pipeline.diff_skill_profile`) -> 把算法输出映射为契约
``EvolutionChange``(含置信度/更新说明/数据来源) -> 持久化演化运行与逐技能变化。
人工确认(``approve``)时把通过的变化应用为一份新的岗位版本。
"""

from __future__ import annotations

from decimal import Decimal
from hashlib import sha256
import json
import logging
from math import erfc, sqrt
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.schemas.evolution import TimeWindow
from artifex.evolution.errors import (
    JobEvolutionJobNotFoundError,
    JobEvolutionNotReadyError,
    JobEvolutionRunNotFoundError,
)
from artifex.evolution.pipeline import ANALYSIS_VERSION, diff_skill_profile
from artifex.evolution.schema import SkillChange
from artifex.evolution.service_types import (
    EvolutionApprovalResult,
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
logger = logging.getLogger(__name__)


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
    """返回能复核变化的 Evidence 主键，而不是把 raw posting ID 伪装成证据。"""
    if change.change_type == "added":
        values = window.current_evidence_ids.get(change.skill_id, ())
    elif change.change_type == "removed":
        values = window.baseline_evidence_ids.get(change.skill_id, ())
    elif change.change_type in {"strengthened", "weakened"}:
        values = (
            *window.baseline_evidence_ids.get(change.skill_id, ()),
            *window.current_evidence_ids.get(change.skill_id, ()),
        )
    else:
        return ()
    return tuple(sorted(set(values)))


def _source_postings_for(
    change: SkillChange,
    window: JobSkillWindowRecord,
) -> tuple[str, ...]:
    if change.change_type == "added":
        values = window.current_source_posting_ids.get(change.skill_id, ())
    elif change.change_type == "removed":
        values = window.baseline_source_posting_ids.get(change.skill_id, ())
    elif change.change_type in {"strengthened", "weakened"}:
        values = (
            *window.baseline_source_posting_ids.get(change.skill_id, ()),
            *window.current_source_posting_ids.get(change.skill_id, ()),
        )
    else:
        return ()
    return tuple(sorted(set(values)))


def _analysis_input_digest(
    *,
    job_id: str,
    base_job_version: int,
    baseline_window: TimeWindow,
    current_window: TimeWindow,
    source_ids: list[str],
    min_confidence: float,
    window: JobSkillWindowRecord,
) -> str:
    payload = {
        "analysis_version": ANALYSIS_VERSION,
        "job_id": job_id,
        "base_job_version": base_job_version,
        "baseline_window": baseline_window.model_dump(mode="json"),
        "current_window": current_window.model_dump(mode="json"),
        "source_ids": sorted(set(source_ids)),
        "min_confidence": round(min_confidence, 4),
        "snapshot_digest": window.snapshot_digest(),
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def _summary(
    change: SkillChange,
    window: JobSkillWindowRecord,
) -> str:
    label = _CHANGE_LABEL.get(change.change_type, "技能变化")
    source_postings = _source_postings_for(change, window)
    return (
        f"{label}「{change.name}」：需求占比由 "
        f"{change.early_share:.0%} 变化至 {change.recent_share:.0%}"
        f"（基准 {change.early_count} 条、近期 {change.recent_count} 条命中），"
        f"置信度 {_confidence(change.z_score):.2f}，"
        f"数据来源 {len(source_postings)} 条去重招聘帖。"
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
    ) -> EvolutionRunRecord:
        """同步分析并落库；数据未就绪时不制造空的成功运行。"""
        workspace_id = get_workspace_scope(self._session)
        base_job_version = await self._repository.lock_job(job_id)
        if base_job_version is None:
            raise JobEvolutionJobNotFoundError(job_id)
        window = await self._repository.read_windows(
            job_id=job_id,
            baseline_start=baseline_window.start,
            baseline_end=baseline_window.end,
            current_start=current_window.start,
            current_end=current_window.end,
            source_ids=source_ids or None,
        )
        if window is None:
            raise JobEvolutionJobNotFoundError(job_id)
        if window.readiness is None or not window.readiness.ready:
            readiness = window.readiness
            if readiness is None:
                raise RuntimeError("仓储未返回岗位演化就绪度")
            logger.warning(
                "job evolution rejected by readiness gate",
                extra={
                    "job_id": job_id,
                    "reason_codes": readiness.reason_codes,
                    "baseline_postings": readiness.baseline.selected_posting_count,
                    "current_postings": readiness.current.selected_posting_count,
                },
            )
            raise JobEvolutionNotReadyError(readiness)

        input_digest = _analysis_input_digest(
            job_id=job_id,
            base_job_version=base_job_version,
            baseline_window=baseline_window,
            current_window=current_window,
            source_ids=source_ids,
            min_confidence=min_confidence,
            window=window,
        )
        existing = await self._repository.get_run_by_input_digest(
            job_id=job_id,
            input_digest=input_digest,
        )
        if existing is not None:
            return existing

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
                    source_posting_ids=_source_postings_for(change, window),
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
            base_job_version=base_job_version,
            source_ids=tuple(source_ids),
            baseline_start=baseline_window.start,
            baseline_end=baseline_window.end,
            current_start=current_window.start,
            current_end=current_window.end,
            confidence_min=_to_decimal(min_confidence),
            status="needs_review" if changes else "no_change",
            analysis_version=result.analysis_version,
            input_digest=input_digest,
            readiness=window.readiness.to_dict(),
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
        logger.info(
            "job evolution analysis completed",
            extra={
                "job_id": job_id,
                "evolution_id": run_id,
                "analysis_version": result.analysis_version,
                "baseline_postings": result.early_posting_count,
                "current_postings": result.recent_posting_count,
                "change_count": len(changes),
            },
        )
        return record

    async def get_latest(
        self,
        *,
        job_id: str,
    ) -> EvolutionRunRecord:
        run = await self._repository.get_latest_run(job_id)
        if run is not None:
            return run
        if await self._repository.get_job_info(job_id) is None:
            raise JobEvolutionJobNotFoundError(job_id)
        raise JobEvolutionRunNotFoundError(job_id)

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
        """确认演化结果并原子应用新岗位版本。"""
        return await self._repository.approve(
            job_id=job_id,
            evolution_id=evolution_id,
            reviewer=reviewer,
            approved_change_ids=approved_change_ids,
            rejected_change_ids=rejected_change_ids,
            review_note=review_note,
        )


__all__ = ["JobEvolutionService"]
