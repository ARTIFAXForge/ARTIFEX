"""既有岗位能力动态更新的领域对象。

这些对象刻意与 ORM/算法解耦：检测算法（detect/pipeline）只依赖本模块的不可变
数据结构，便于离线单测；``service`` 负责把 ORM 数据组装成本模块的对象、调用算法
并把结果持久化。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from typing import Literal


SkillChangeType = Literal["added", "removed", "strengthened", "weakened"]


@dataclass(frozen=True, slots=True)
class SkillShare:
    """一个技能在某一时间窗口内的需求占比统计。"""

    skill_id: str
    name: str
    posting_count: int  # 该窗口内命中该技能的招聘帖数
    window_total: int  # 该窗口内参与统计的招聘帖总数

    @property
    def share(self) -> float:
        if self.window_total <= 0:
            return 0.0
        return self.posting_count / self.window_total


@dataclass(frozen=True, slots=True)
class JobSkillTimeline:
    """一个既有岗位的"早期 vs 近期"技能画像时序。

    - ``early_skills``：早期窗口（基准期）内每个技能的占比；
    - ``recent_skills``：近期窗口（对比期）内每个技能的占比；
    - ``early_total`` / ``recent_total``：对应窗口的招聘帖总数（做分母）。

    两个窗口都只用已发布的岗位概念 + 已发布的岗位版本派生，可离线、确定性复算。
    """

    job_id: str
    job_version_id: str
    name: str
    field: str
    early_skills: tuple[SkillShare, ...]
    recent_skills: tuple[SkillShare, ...]

    @staticmethod
    def _index(skills: tuple[SkillShare, ...]) -> dict[str, SkillShare]:
        return {item.skill_id: item for item in skills}

    def skill_map(self) -> tuple[dict[str, SkillShare], dict[str, SkillShare]]:
        return (
            self._index(self.early_skills),
            self._index(self.recent_skills),
        )

    @property
    def early_total_posting_count(self) -> int:
        """早期窗口招聘帖总数（首个技能条目的 window_total 即窗口大小）。"""
        if not self.early_skills:
            return 0
        return self.early_skills[0].window_total

    @property
    def recent_total_posting_count(self) -> int:
        if not self.recent_skills:
            return 0
        return self.recent_skills[0].window_total


@dataclass(frozen=True, slots=True)
class SkillChange:
    """一个技能需求的变化判定结果（算法输出）。"""

    skill_id: str
    name: str
    change_type: SkillChangeType | None  # None = 无明显变化（可写 stable）
    early_share: float
    recent_share: float
    z_score: float
    early_count: int
    recent_count: int
    note: str = ""


@dataclass(frozen=True, slots=True)
class EvolutionAnalysisResult:
    """一次岗位能力演化分析的整体结果与指标。"""

    analysis_version: str
    presence_share: float
    emergence_share: float
    z_critical: float
    job_id: str
    job_version_id: str
    job_name: str
    field: str
    early_posting_count: int
    recent_posting_count: int
    skills_evaluated: int
    changes: tuple[SkillChange, ...] = field(default_factory=tuple)

    @property
    def change_count(self) -> int:
        return sum(1 for change in self.changes if change.change_type is not None)

    @property
    def change_type_count(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for change in self.changes:
            if change.change_type is not None:
                counts[change.change_type] = counts.get(change.change_type, 0) + 1
        return counts


__all__ = [
    "EvolutionAnalysisResult",
    "JobSkillTimeline",
    "SkillChange",
    "SkillChangeType",
    "SkillShare",
]