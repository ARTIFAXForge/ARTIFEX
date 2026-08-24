"""新兴岗位发现领域对象。

这些对象刻意与 ORM/算法解耦：算法（novelty/cluster/define）只依赖本模块的
不可变数据结构，便于离线单测；``service`` 负责把 ORM 数据组装成这里的对象、
调用算法并把结果持久化。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class ListingSkill:
    """岗位概念中的一个技能（含需求类型与权重）。"""

    skill_id: str
    name: str
    weight: float = 1.0
    requirement_type: str = "required"


@dataclass(frozen=True, slots=True)
class JobListing:
    """一个已发布的岗位概念（作为新兴岗位发现的最小单元）。"""

    job_id: str
    job_version_id: str
    name: str
    field: str
    skills: tuple[ListingSkill, ...] = ()

    def required_skill_ids(self) -> frozenset[str]:
        return frozenset(
            skill.skill_id
            for skill in self.skills
            if skill.requirement_type == "required"
        )

    def all_skill_ids(self) -> frozenset[str]:
        return frozenset(skill.skill_id for skill in self.skills)

    def required_weight(self, skill_id: str) -> float:
        for skill in self.skills:
            if skill.skill_id == skill_id and skill.requirement_type == "required":
                return skill.weight
        return 0.0


@dataclass(frozen=True, slots=True)
class MemberEvidence:
    """新兴候选中的单个成员岗位。"""

    job_id: str
    job_version_id: str | None
    name: str
    field: str
    novelty: float
    weight: float
    sort_order: int


@dataclass(frozen=True, slots=True)
class CandidateSkill:
    """新兴候选聚合出的一个技能画像项。"""

    skill_id: str
    name: str
    requirement_type: str
    weight: float
    member_count: int


@dataclass(frozen=True, slots=True)
class EmergingRoleCandidateResult:
    """一个新兴岗位候选（算法输出，尚未落库）。

    ``growing_share``/``dynamic_sample_available`` 承载"动态能力"信号：核心技能中
    需求随时间上升的占比（0~1）与是否有时间趋势数据。无时间数据时 sample 为 False
    且 growing_share=0，信号中性，不破坏既有静态判定。
    """

    name: str
    field_hint: str | None
    summary: str
    novelty: float
    coherence: float
    members: tuple[MemberEvidence, ...] = ()
    skills: tuple[CandidateSkill, ...] = ()
    growing_share: float = 0.0
    dynamic_evaluated_skills: int = 0
    dynamic_sample_available: bool = False


@dataclass(frozen=True, slots=True)
class DiscoveryAnalysisResult:
    """一次分析的整体结果与指标。"""

    analysis_version: str
    novelty_threshold: float
    min_cluster_members: int
    listed_count: int
    novel_count: int
    cluster_count: int
    candidates: tuple[EmergingRoleCandidateResult, ...] = field(default_factory=tuple)

    @property
    def candidate_count(self) -> int:
        return len(self.candidates)


__all__ = [
    "CandidateSkill",
    "DiscoveryAnalysisResult",
    "EmergingRoleCandidateResult",
    "JobListing",
    "ListingSkill",
    "MemberEvidence",
]