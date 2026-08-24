"""既有岗位能力动态更新的纯编排：时序分窗 -> 逐技能变化判定 -> 汇总结果。

所有步骤均无 I/O、可复现，便于离线单测与评测；DB 读写由
:class:`artifex.evolution.service.JobEvolutionService` 承担。
"""

from __future__ import annotations

from dataclasses import replace

from artifex.evolution.detect import (
    detect_skill_change,
    two_proportion_z,
    two_sided_p_value,
)
from artifex.evolution.schema import (
    EvolutionAnalysisResult,
    JobSkillTimeline,
    SkillChange,
    SkillShare,
)


ANALYSIS_VERSION = "job-evolution/1.2"
DEFAULT_PRESENCE_SHARE = 0.15  # 某窗口内占比 >= 此值 => 该窗口"显著出现"
DEFAULT_EMERGENCE_SHARE = 0.05  # 占比 <= 此值 => 该窗口"几乎不存在/刚涌现"
DEFAULT_Z_CRITICAL = 1.96  # 双尾 95% 显著性（Kleinberg/OECD 增长显著性的统计门槛）
DEFAULT_MIN_WINDOW_POSTINGS = 30  # 正态近似与运营判断的最低窗口样本量
DEFAULT_MIN_SHARE_CHANGE = 0.10  # 过滤大样本下统计显著但业务微小的占比变化
DEFAULT_FALSE_DISCOVERY_RATE = 0.05  # 同一岗位多技能检验的 BH-FDR 上限


def benjamini_hochberg_rejections(
    p_values: dict[str, float],
    *,
    false_discovery_rate: float,
) -> frozenset[str]:
    """Return hypothesis ids accepted by Benjamini-Hochberg FDR control."""
    if not p_values or false_discovery_rate <= 0:
        return frozenset()
    ordered = sorted(p_values.items(), key=lambda item: (item[1], item[0]))
    hypothesis_count = len(ordered)
    cutoff: float | None = None
    for rank, (_hypothesis_id, p_value) in enumerate(ordered, start=1):
        if p_value <= false_discovery_rate * rank / hypothesis_count:
            cutoff = p_value
    if cutoff is None:
        return frozenset()
    return frozenset(
        hypothesis_id for hypothesis_id, p_value in ordered if p_value <= cutoff
    )


def diff_skill_profile(
    timeline: JobSkillTimeline,
    *,
    presence_share: float = DEFAULT_PRESENCE_SHARE,
    emergence_share: float = DEFAULT_EMERGENCE_SHARE,
    z_critical: float = DEFAULT_Z_CRITICAL,
    min_window_postings: int = DEFAULT_MIN_WINDOW_POSTINGS,
    min_share_change: float = DEFAULT_MIN_SHARE_CHANGE,
    false_discovery_rate: float | None = DEFAULT_FALSE_DISCOVERY_RATE,
    require_material_presence: bool = True,
) -> EvolutionAnalysisResult:
    """对单个既有岗位执行一轮能力演化分析，返回分析结果与指标。"""
    early_map, recent_map = timeline.skill_map()
    union_skill_ids = set(early_map) | set(recent_map)

    changes: list[SkillChange] = []
    p_values: dict[str, float] = {}
    has_enough_samples = (
        timeline.early_total_posting_count >= min_window_postings
        and timeline.recent_total_posting_count >= min_window_postings
    )
    for skill_id in sorted(union_skill_ids):
        early_share = early_map.get(skill_id) or SkillShare(
            skill_id=skill_id,
            name=recent_map[skill_id].name if skill_id in recent_map else skill_id,
            posting_count=0,
            window_total=timeline.early_total_posting_count,
        )
        recent_share = recent_map.get(skill_id) or SkillShare(
            skill_id=skill_id,
            name=early_map[skill_id].name,
            posting_count=0,
            window_total=timeline.recent_total_posting_count,
        )
        raw_z = two_proportion_z(
            early_share.posting_count,
            early_share.window_total,
            recent_share.posting_count,
            recent_share.window_total,
        )
        p_values[skill_id] = two_sided_p_value(raw_z)
        change = detect_skill_change(
            early_share,
            recent_share,
            presence_share=presence_share,
            emergence_share=emergence_share,
            z_critical=z_critical,
            min_share_change=min_share_change,
            require_material_presence=require_material_presence,
        )
        if not has_enough_samples and change.change_type is not None:
            change = replace(
                change,
                change_type=None,
                note=(
                    "窗口样本不足，未报告变化："
                    f"基准 {timeline.early_total_posting_count} 条，"
                    f"近期 {timeline.recent_total_posting_count} 条，"
                    f"最低要求 {min_window_postings} 条。"
                ),
            )
        changes.append(change)

    if false_discovery_rate is not None and has_enough_samples:
        accepted = benjamini_hochberg_rejections(
            p_values,
            false_discovery_rate=false_discovery_rate,
        )
        changes = [
            replace(
                change,
                change_type=None,
                note="多技能检验经 BH-FDR 校正后未达到报告阈值。",
            )
            if change.change_type is not None and change.skill_id not in accepted
            else change
            for change in changes
        ]

    return EvolutionAnalysisResult(
        analysis_version=ANALYSIS_VERSION,
        presence_share=presence_share,
        emergence_share=emergence_share,
        z_critical=z_critical,
        job_id=timeline.job_id,
        job_version_id=timeline.job_version_id,
        job_name=timeline.name,
        field=timeline.field,
        early_posting_count=timeline.early_total_posting_count,
        recent_posting_count=timeline.recent_total_posting_count,
        skills_evaluated=len(union_skill_ids),
        changes=tuple(changes),
    )


__all__ = [
    "ANALYSIS_VERSION",
    "DEFAULT_EMERGENCE_SHARE",
    "DEFAULT_FALSE_DISCOVERY_RATE",
    "DEFAULT_MIN_SHARE_CHANGE",
    "DEFAULT_MIN_WINDOW_POSTINGS",
    "DEFAULT_PRESENCE_SHARE",
    "DEFAULT_Z_CRITICAL",
    "benjamini_hochberg_rejections",
    "diff_skill_profile",
]
