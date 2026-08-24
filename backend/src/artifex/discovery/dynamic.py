"""新兴岗位发现的「动态能力」信号（时间维度需求增长，纯函数、无 I/O）。

现有新兴判定是**静态快照**：比较岗位技能与"当前领域典型画像"的覆盖差异（覆盖新颖）
与合作新颖度（技能对共现）。它在真实数据上的一大弱点是：一个技能组合"合法但角色
已被市场熟知"（如通用 LLM/自动驾驶算法栈）也会被判为高新颖——聚类几何无法区分
"主流岗位"与"真新兴岗位"。

本模块引入队友已落地的**动态能力**口径（复制自 ``evolution.detect`` 的两比例 z 检验）：
比较一个技能在**早期/近期**两个时间窗口的需求占比，把技能分化为
``added/strengthened/removed/weakened``；一个**真新兴角色**的显著特征是核心技能需求
占比随时间**上升**（added/strengthened）。据此为每个新兴候选计算
``growing_share``（核心技能中需求上升的占比），作为**动态成长信号**。

要点：
- 全部为确定性纯函数，可离线单测与复现；
- 无时间数据（``growth`` 为空）时信号中性，不破坏既有静态判定；
- 方法论出处与 evolution 一致：OECD《Assessing and Anticipating Skills for the
  Green Transition》(2023)、IMF《Bridging Skill Gaps for the Future》、Kleinberg(2003)
  burst 检测、经典双样本比例 z 检验。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from artifex.evolution.detect import two_proportion_z

# 与 evolution 对齐的判定阈值（复用队友口径）：
#   某窗口占比 >= PRESENCE_SHARE => 该窗口"显著出现"；占比 <= EMERGENCE_SHARE => "几乎不存在/刚涌现"。
PRESENCE_SHARE = 0.15
EMERGENCE_SHARE = 0.05
Z_CRITICAL = 1.96  # 双尾 95% 显著性（Kleinberg/OECD 增长显著性门槛）
# 动态信号的最小有效样本：候选核心技能中至少有该数量拥有时间趋势数据，才认为
# "动态能力"有足够依据可作表述（见 :func:`cluster_dynamism`）。少于该值即视为
# 无有效样本（信号中性），避免把 1 个技能的趋势噪音当成"该角色动态稳定/萎缩"。
MIN_DYNAMIC_SAMPLE = 2


@dataclass(frozen=True, slots=True)
class SkillTrend:
    """单个技能在早期/近期窗口间的需求变化。"""

    skill_id: str
    change_type: str | None  # added/strengthened/removed/weakened/None
    early_count: int
    recent_count: int
    early_share: float
    recent_share: float
    z_score: float

    @property
    def growing(self) -> bool:
        """需求上升（新增/强化）即视为成长信号。"""
        return self.change_type in {"added", "strengthened"}


def classify_skill_growth(
    skill_id: str,
    *,
    early_count: int,
    recent_count: int,
    early_total: int,
    recent_total: int,
    presence_share: float = PRESENCE_SHARE,
    emergence_share: float = EMERGENCE_SHARE,
    z_critical: float = Z_CRITICAL,
) -> SkillTrend:
    """判定单个技能的需求是否随时间上升（确定性）。

    复用两比例 z 检验：p_recent - p_early 的显著性；再按占比阈值区分四类变化。
    分母缺失（任一窗口无样本）或合并比例退化时 z=0，返回 ``change_type=None``。
    """
    early_share = early_count / early_total if early_total > 0 else 0.0
    recent_share = recent_count / recent_total if recent_total > 0 else 0.0
    z = two_proportion_z(
        early_count, early_total, recent_count, recent_total
    )

    early_absent = early_share <= emergence_share
    recent_absent = recent_share <= emergence_share

    if early_absent and not recent_absent and z >= z_critical:
        change_type = "added"
    elif not early_absent and recent_absent and z <= -z_critical:
        change_type = "removed"
    elif (
        early_share >= presence_share
        and recent_share >= presence_share
        and z >= z_critical
    ):
        change_type = "strengthened"
    elif (
        early_share >= presence_share
        and recent_share >= presence_share
        and z <= -z_critical
    ):
        change_type = "weakened"
    else:
        change_type = None

    return SkillTrend(
        skill_id=skill_id,
        change_type=change_type,
        early_count=early_count,
        recent_count=recent_count,
        early_share=round(early_share, 4),
        recent_share=round(recent_share, 4),
        z_score=round(z, 4),
    )


def build_growth_map(
    early_counts: Mapping[str, int],
    recent_counts: Mapping[str, int],
    *,
    early_total: int,
    recent_total: int,
) -> dict[str, SkillTrend]:
    """把早期/近期窗口的每技能计数聚合成 ``skill_id -> SkillTrend``。

    只对在任一窗口出现的技能判定；其余技能不在相同性地图中。
    """
    growth: dict[str, SkillTrend] = {}
    for skill_id in set(early_counts) | set(recent_counts):
        growth[skill_id] = classify_skill_growth(
            skill_id,
            early_count=early_counts.get(skill_id, 0),
            recent_count=recent_counts.get(skill_id, 0),
            early_total=early_total,
            recent_total=recent_total,
        )
    return growth


@dataclass(frozen=True, slots=True)
class ClusterDynamism:
    """一个候选簇的动态成长信号。"""

    growing_share: float  # 有趋势数据的核心技能中，需求上升的占比
    rising_skills: tuple[str, ...]  # 上升技能 id
    evaluated_skills: int  # 有趋势数据的核心技能数
    sample_is_available: bool  # 是否有时间趋势数据可用


def cluster_dynamism(
    core_skill_ids: frozenset[str],
    growth: Mapping[str, SkillTrend],
) -> ClusterDynamism:
    """对候选簇的核心技能聚合动态成长信号（无 I/O）。

    只统计在 ``growth`` 中有趋势数据的技能（评估样本）。无效样本（少于
    :data:`MIN_DYNAMIC_SAMPLE` 个核心技能有趋势数据）时返回中性信号
    （``sample_is_available=False``、``growing_share=0``），**不参与判定**——
    避免在没有足够时间序列依据时，把数据集构成的抽样噪音误读为"该角色动态
    稳定/萎缩"。真实小语料（几十条岗位）常因近期窗口覆盖面偏移而让各技能
    呈"下降"，此类退化信号不构成可操作证据。
    """
    evaluated = [growth[sid] for sid in core_skill_ids if sid in growth]
    if len(evaluated) < MIN_DYNAMIC_SAMPLE:
        return ClusterDynamism(
            growing_share=0.0,
            rising_skills=(),
            evaluated_skills=len(evaluated),
            sample_is_available=False,
        )
    rising = tuple(t.skill_id for t in evaluated if t.growing)
    actual = [t for t in evaluated if t.change_type is not None]
    if not actual:
        # 有样本但都判为"稳定"（无显著变化）
        return ClusterDynamism(
            growing_share=0.0,
            rising_skills=rising,
            evaluated_skills=len(evaluated),
            sample_is_available=True,
        )
    growing_count = sum(1 for t in actual if t.growing)
    return ClusterDynamism(
        growing_share=growing_count / len(actual),
        rising_skills=rising,
        evaluated_skills=len(evaluated),
        sample_is_available=True,
    )


__all__ = [
    "ClusterDynamism",
    "EMERGENCE_SHARE",
    "MIN_DYNAMIC_SAMPLE",
    "PRESENCE_SHARE",
    "SkillTrend",
    "Z_CRITICAL",
    "build_growth_map",
    "classify_skill_growth",
    "cluster_dynamism",
]