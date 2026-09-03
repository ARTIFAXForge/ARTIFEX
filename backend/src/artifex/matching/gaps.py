"""人岗匹配结果的差距分区：已具备 / 待提升 / 缺失 / 额外优势。

三个差距列只在岗位的要求集合（必备 + 加分技能）上划分，额外优势——岗位没要求、
候选人却具备的技能——单列，四者互不重叠。已具备 / 待提升按证据引擎的裁定强度
归类，用的是 :mod:`artifex.matching.service` 评分时的同一张强度表
（DIRECT 1.0 / EQUIVALENT 0.85 / TRANSFERABLE 0.65），而不是模型自报置信度的
另一套阈值：直接胜任、等价胜任 → 已具备；可迁移 → 待提升。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from artifex.matching.service import (
    REQUIREMENT_EVIDENCE_STRENGTHS,
    AdvantageSkillDetail,
    MatchDetailResult,
    MatchedSkillDetail,
    MissingSkillDetail,
)
from artifex.models.matching import SkillMatchType
from artifex.models.matching_evidence import RequirementVerdict


OWNED_VERDICTS = frozenset({RequirementVerdict.DIRECT, RequirementVerdict.EQUIVALENT})
IMPROVE_VERDICTS = frozenset({RequirementVerdict.TRANSFERABLE})
# 证据报告缺席（历史记录）时，用评分模块写入 match_type 时的同一套投影反推裁定：
# TRANSFERABLE → related、EQUIVALENT → equivalent，其余为 DIRECT。
_VERDICT_BY_MATCH_TYPE = {
    SkillMatchType.RELATED.value: RequirementVerdict.TRANSFERABLE,
    SkillMatchType.EQUIVALENT.value: RequirementVerdict.EQUIVALENT,
}


@dataclass(frozen=True, slots=True)
class AssessedMatchedSkill:
    """一条已匹配的岗位要求技能，连同证据引擎对它的裁定与裁定强度。"""

    detail: MatchedSkillDetail
    verdict: RequirementVerdict
    strength: float


@dataclass(frozen=True, slots=True)
class RequirementGapPartition:
    owned: tuple[AssessedMatchedSkill, ...]
    improve: tuple[AssessedMatchedSkill, ...]
    missing: tuple[MissingSkillDetail, ...]
    advantage: tuple[AdvantageSkillDetail, ...]


def _value(value: Any) -> Any:
    return value.value if isinstance(value, Enum) else value


def _as_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        dumped = model_dump(mode="json")
        return dumped if isinstance(dumped, dict) else {}
    return {}


def matched_skill_verdicts(result: MatchDetailResult) -> dict[str, RequirementVerdict]:
    """从证据报告里按 canonical_skill_id 取出每条岗位要求的裁定。"""

    report = _as_mapping(result.evidence_report)
    job_profile = _as_mapping(report.get("job_profile"))
    requirements = job_profile.get("requirements")
    skill_by_requirement: dict[str, str] = {}
    if isinstance(requirements, list):
        for raw_requirement in requirements:
            requirement = _as_mapping(raw_requirement)
            requirement_id = requirement.get("requirement_id")
            skill_id = requirement.get("canonical_skill_id")
            if isinstance(requirement_id, str) and isinstance(skill_id, str):
                skill_by_requirement[requirement_id] = skill_id
    verdicts: dict[str, RequirementVerdict] = {}
    assessments = report.get("assessments")
    if not isinstance(assessments, list):
        return verdicts
    for raw_assessment in assessments:
        assessment = _as_mapping(raw_assessment)
        requirement_id = assessment.get("requirement_id")
        skill_id = (
            skill_by_requirement.get(requirement_id)
            if isinstance(requirement_id, str)
            else None
        )
        if skill_id is None:
            continue
        try:
            verdicts[skill_id] = RequirementVerdict(str(_value(assessment.get("verdict"))))
        except ValueError:
            continue
    return verdicts


def matched_skill_verdict(
    item: MatchedSkillDetail,
    verdicts: dict[str, RequirementVerdict],
) -> RequirementVerdict:
    """已匹配技能的裁定：优先取证据报告，历史记录退回 match_type 的反向投影。"""

    verdict = verdicts.get(item.skill_id)
    if verdict in REQUIREMENT_EVIDENCE_STRENGTHS:
        return verdict
    return _VERDICT_BY_MATCH_TYPE.get(
        str(_value(item.match_type)),
        RequirementVerdict.DIRECT,
    )


def partition_requirement_gaps(result: MatchDetailResult) -> RequirementGapPartition:
    """把一次匹配结果划成四个互不重叠的集合。

    ``matched_skills`` / ``missing_skills`` 本来就只覆盖岗位要求集合；已匹配技能
    按裁定归入已具备或待提升，``advantage_skills`` 原样单列，不再混进已具备。
    """

    verdicts = matched_skill_verdicts(result)
    owned: list[AssessedMatchedSkill] = []
    improve: list[AssessedMatchedSkill] = []
    for item in result.matched_skills:
        verdict = matched_skill_verdict(item, verdicts)
        assessed = AssessedMatchedSkill(
            detail=item,
            verdict=verdict,
            strength=REQUIREMENT_EVIDENCE_STRENGTHS[verdict],
        )
        if verdict in IMPROVE_VERDICTS:
            improve.append(assessed)
        else:
            owned.append(assessed)
    return RequirementGapPartition(
        owned=tuple(owned),
        improve=tuple(improve),
        missing=tuple(result.missing_skills),
        advantage=tuple(result.advantage_skills),
    )


__all__ = [
    "IMPROVE_VERDICTS",
    "OWNED_VERDICTS",
    "AssessedMatchedSkill",
    "RequirementGapPartition",
    "matched_skill_verdict",
    "matched_skill_verdicts",
    "partition_requirement_gaps",
]
