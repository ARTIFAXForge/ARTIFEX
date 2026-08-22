"""既有岗位能力动态更新的纯编排：时序分窗 -> 逐技能变化判定 -> 汇总结果。

所有步骤均无 I/O、可复现，便于离线单测与评测；DB 读写由
:class:`artifex.evolution.service.JobEvolutionService` 承担。
"""

from __future__ import annotations

from artifex.evolution.detect import detect_skill_change
from artifex.evolution.schema import (
    EvolutionAnalysisResult,
    JobSkillTimeline,
    SkillChange,
    SkillShare,
)


ANALYSIS_VERSION = "job-evolution/1.0"
DEFAULT_PRESENCE_SHARE = 0.15  # 某窗口内占比 >= 此值 => 该窗口"显著出现"
DEFAULT_EMERGENCE_SHARE = 0.05  # 占比 <= 此值 => 该窗口"几乎不存在/刚涌现"
DEFAULT_Z_CRITICAL = 1.96  # 双尾 95% 显著性（Kleinberg/OECD 增长显著性的统计门槛）


def diff_skill_profile(
    timeline: JobSkillTimeline,
    *,
    presence_share: float = DEFAULT_PRESENCE_SHARE,
    emergence_share: float = DEFAULT_EMERGENCE_SHARE,
    z_critical: float = DEFAULT_Z_CRITICAL,
) -> EvolutionAnalysisResult:
    """对单个既有岗位执行一轮能力演化分析，返回分析结果与指标。"""
    early_map, recent_map = timeline.skill_map()
    union_skill_ids = set(early_map) | set(recent_map)

    changes: list[SkillChange] = []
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
        changes.append(
            detect_skill_change(
                early_share,
                recent_share,
                presence_share=presence_share,
                emergence_share=emergence_share,
                z_critical=z_critical,
            )
        )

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
    "DEFAULT_PRESENCE_SHARE",
    "DEFAULT_Z_CRITICAL",
    "diff_skill_profile",
]