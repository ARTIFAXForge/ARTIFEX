"""Produce one evidence-grounded, pain-point-first candidate growth plan."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Annotated, Any, Literal

from loguru import logger
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)

from artifex.core.settings import LLMProfileSettings, Settings
from artifex.llm import StructuredLLMRuntime
from artifex.llm.model import build_llm_model_settings, resolve_llm_profile
from artifex.llm.prompts.career_growth import (
    CAREER_GROWTH_INSTRUCTIONS,
    CAREER_GROWTH_PROMPT_VERSION,
    render_career_growth_prompt,
)
from artifex.matching.service import MatchDetailResult, MissingSkillDetail


BoundedText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=320)
]
BoundedSummary = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=800)
]


class GrowthDimension(StrEnum):
    TECHNICAL_FOUNDATION = "technical_foundation"
    HANDS_ON_DELIVERY = "hands_on_delivery"
    DOMAIN_CONTEXT = "domain_context"
    EVIDENCE_STRENGTH = "evidence_strength"
    INTERVIEW_READINESS = "interview_readiness"
    CAREER_POSITIONING = "career_positioning"


class LearningPhaseType(StrEnum):
    FOUNDATION = "foundation"
    PRACTICE = "practice"
    INTEGRATION = "integration"
    VALIDATION = "validation"
    PRESENTATION = "presentation"


class _StrictPlanModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RecommendationDraftItem(_StrictPlanModel):
    dimension: GrowthDimension
    title: BoundedText
    priority: Literal["high", "medium", "low"]
    skill_name: BoundedText | None = None
    reason: BoundedSummary
    current_state: BoundedSummary
    target_state: BoundedSummary
    learning_topics: list[BoundedText] = Field(min_length=1, max_length=5)
    practice_tasks: list[BoundedText] = Field(min_length=1, max_length=4)
    deliverable: BoundedSummary
    success_criteria: list[BoundedText] = Field(min_length=1, max_length=3)
    evidence_to_collect: list[BoundedText] = Field(min_length=1, max_length=3)
    requirement_ids: list[str] = Field(default_factory=list, max_length=3)

    @field_validator("skill_name")
    @classmethod
    def validate_skill_name(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None or not isinstance(info.context, Mapping):
            return value
        allowed_skills = info.context.get("allowed_skills")
        if isinstance(allowed_skills, set) and value not in allowed_skills:
            raise ValueError("建议不能引用岗位与候选材料中不存在的技能")
        return value

    @field_validator("requirement_ids")
    @classmethod
    def validate_requirement_ids(
        cls, values: list[str], info: ValidationInfo
    ) -> list[str]:
        if not isinstance(info.context, Mapping):
            return values
        allowed = info.context.get("requirement_ids")
        if isinstance(allowed, set) and not set(values) <= allowed:
            raise ValueError("建议不能引用不存在的岗位要求")
        return values


class RecommendationDraft(_StrictPlanModel):
    summary: BoundedSummary
    positioning_summary: BoundedSummary
    strengths: list[BoundedText] = Field(default_factory=list, max_length=4)
    risk_flags: list[BoundedText] = Field(default_factory=list, max_length=5)
    interview_focus: list[BoundedText] = Field(default_factory=list, max_length=4)
    items: list[RecommendationDraftItem] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def validate_requested_count(self, info: ValidationInfo) -> RecommendationDraft:
        maximum = (
            info.context.get("max_items") if isinstance(info.context, Mapping) else None
        )
        if isinstance(maximum, int) and len(self.items) > maximum:
            raise ValueError("建议数量不能超过用户请求上限")
        return self


class GeneratedRecommendation(_StrictPlanModel):
    draft: RecommendationDraft
    generator: Literal["structured_llm", "evidence_fallback"]
    model_name: str | None = None
    warning: str | None = None
    prompt_version: str = CAREER_GROWTH_PROMPT_VERSION


_GENERIC_COMPETENCIES = frozenset(
    {
        "团队合作",
        "团队协作",
        "沟通能力",
        "学习能力",
        "执行力",
        "责任心",
        "统筹规划能力",
        "组织能力",
        "协调能力",
        "抗压能力",
        "项目整合",
        "问题解决",
    }
)


def _unique(values: list[str], *, limit: int) -> list[str]:
    selected: list[str] = []
    for value in values:
        normalized = value.strip()
        if normalized and normalized not in selected:
            selected.append(normalized[:320])
        if len(selected) >= limit:
            break
    return selected


def _assessment_dicts(match: MatchDetailResult) -> list[dict[str, Any]]:
    report = match.evidence_report or {}
    assessments = report.get("assessments", [])
    if not isinstance(assessments, list):
        return []
    return [dict(item) for item in assessments if isinstance(item, Mapping)]


def _job_profile(match: MatchDetailResult) -> dict[str, Any]:
    report = match.evidence_report or {}
    profile = report.get("job_profile")
    return dict(profile) if isinstance(profile, Mapping) else {}


def _job_skill_groups(match: MatchDetailResult) -> list[dict[str, Any]]:
    groups = _job_profile(match).get("skill_groups", [])
    if not isinstance(groups, list):
        return []
    return [dict(item) for item in groups if isinstance(item, Mapping)]


def _skill_group_assessments(
    match: MatchDetailResult,
) -> dict[str, dict[str, Any]]:
    report = match.evidence_report or {}
    values = report.get("skill_group_assessments", [])
    if not isinstance(values, list):
        return {}
    return {
        str(item["skill_group_id"]): dict(item)
        for item in values
        if isinstance(item, Mapping) and isinstance(item.get("skill_group_id"), str)
    }


def _job_requirements(match: MatchDetailResult) -> dict[str, dict[str, Any]]:
    requirements = _job_profile(match).get("requirements", [])
    if not isinstance(requirements, list):
        return {}
    return {
        str(item["requirement_id"]): dict(item)
        for item in requirements
        if isinstance(item, Mapping) and isinstance(item.get("requirement_id"), str)
    }


def _candidate_strengths(match: MatchDetailResult) -> list[str]:
    skill_facts = [
        item.candidate_evidence
        for item in match.matched_skills
        if item.candidate_evidence
    ]
    assessment_facts = [
        fact
        for item in _assessment_dicts(match)
        if item.get("verdict") in {"direct", "equivalent", "transferable"}
        for fact in item.get("proven_facts", [])[:1]
        if isinstance(fact, str)
    ]
    return _unique(skill_facts + assessment_facts, limit=4)


def _risk_flags(match: MatchDetailResult) -> list[str]:
    report = match.evidence_report or {}
    unknowns = report.get("unknowns", [])
    gaps = report.get("critical_gaps", [])
    values = [
        item
        for item in [
            *(unknowns if isinstance(unknowns, list) else []),
            *(gaps if isinstance(gaps, list) else []),
        ]
        if isinstance(item, str)
    ]
    return _unique(values, limit=5)


def _skill_requirement_ids(match: MatchDetailResult, skill_id: str | None) -> list[str]:
    if skill_id is None:
        return []
    return [
        requirement_id
        for requirement_id, item in _job_requirements(match).items()
        if item.get("canonical_skill_id") == skill_id
    ][:3]


def _priority(importance: float) -> Literal["high", "medium", "low"]:
    return "high" if importance >= 0.7 else "medium" if importance >= 0.4 else "low"


def _technical_gaps(match: MatchDetailResult) -> list[MissingSkillDetail]:
    gaps = sorted(
        (
            item
            for item in match.missing_skills
            if item.skill_name not in _GENERIC_COMPETENCIES
        ),
        key=lambda item: item.importance,
        reverse=True,
    )
    groups = _job_skill_groups(match)
    group_by_skill_id = {
        str(skill_id): group
        for group in groups
        for skill_id in group.get("member_skill_ids", [])
        if isinstance(skill_id, str)
    }
    assessments = _skill_group_assessments(match)
    selected: list[MissingSkillDetail] = []
    handled_groups: set[str] = set()
    for gap in gaps:
        group = group_by_skill_id.get(gap.skill_id)
        if group is None:
            selected.append(gap)
            continue
        group_id = group.get("skill_group_id")
        if not isinstance(group_id, str) or group_id in handled_groups:
            continue
        handled_groups.add(group_id)
        assessment = assessments.get(group_id, {})
        minimum_required = int(group.get("minimum_required", 1))
        matched_count = int(assessment.get("matched_skill_count", 0))
        shortage = max(minimum_required - matched_count, 0)
        member_ids = {
            item for item in group.get("member_skill_ids", []) if isinstance(item, str)
        }
        group_gaps = [item for item in gaps if item.skill_id in member_ids]
        selected.extend(group_gaps[:shortage])
    return selected


def _planning_context(
    match: MatchDetailResult,
    *,
    max_items: int,
    market_grounding: Sequence[Mapping[str, Any]] = (),
) -> tuple[dict[str, Any], dict[str, Any]]:
    profile = _job_profile(match)
    requirements = _job_requirements(match)
    assessments = _assessment_dicts(match)
    ranked_assessments = sorted(
        assessments,
        key=lambda item: (
            0 if item.get("necessity") in {"hard_gate", "core", "required"} else 1,
            int(
                requirements.get(str(item.get("requirement_id")), {}).get("priority", 5)
            ),
        ),
    )
    relevant = ranked_assessments[:12]
    selected_requirements = {
        str(item.get("requirement_id"))
        for item in relevant
        if isinstance(item.get("requirement_id"), str)
    }
    technical_gaps = _technical_gaps(match)
    skill_groups = _job_skill_groups(match)
    group_assessments = _skill_group_assessments(match)
    skill_group_by_skill_id = {
        str(skill_id): group
        for group in skill_groups
        for skill_id in group.get("member_skill_ids", [])
        if isinstance(skill_id, str)
    }
    for gap in technical_gaps[:8]:
        selected_requirements.update(_skill_requirement_ids(match, gap.skill_id))
        group = skill_group_by_skill_id.get(gap.skill_id)
        if group is not None:
            selected_requirements.update(
                requirement_id
                for requirement_id in group.get("member_requirement_ids", [])
                if isinstance(requirement_id, str)
            )

    allowed_skills = {
        item.skill_name for item in [*match.missing_skills, *match.matched_skills]
    }
    allowed_skills.update(
        item["canonical_skill_name"]
        for item in requirements.values()
        if isinstance(item.get("canonical_skill_name"), str)
    )
    allowed_skills.difference_update(_GENERIC_COMPETENCIES)
    payload: dict[str, Any] = {
        "task": "development_plan",
        "job": {
            "title": profile.get("job_title", "目标岗位"),
            "mission": str(profile.get("mission", ""))[:280],
            "responsibilities": list(profile.get("core_responsibilities", []))[:4],
            "scenarios": list(profile.get("application_scenarios", []))[:3],
        },
        "match": {
            "overall_percent": round(match.overall_score * 100),
            "dimensions_percent": {
                key: round(value * 100) for key, value in match.dimension_scores.items()
            },
            "verified_strengths": _candidate_strengths(match),
            "matched_skills": [
                {
                    "name": item.skill_name,
                    "type": item.match_type,
                    "evidence": item.candidate_evidence[:180],
                }
                for item in match.matched_skills[:6]
            ],
            "technical_gaps": [
                {
                    "name": item.skill_name,
                    "importance_percent": round(item.importance * 100),
                    "reason": item.reason[:180],
                }
                for item in technical_gaps[:8]
            ],
            "skill_groups": [
                {
                    "members": list(group.get("member_skill_names", []))[:10],
                    "minimum_required": group.get("minimum_required", 1),
                    "matched_skill_count": group_assessments.get(
                        str(group.get("skill_group_id")), {}
                    ).get("matched_skill_count", 0),
                    "satisfied": group_assessments.get(
                        str(group.get("skill_group_id")), {}
                    ).get("satisfied", False),
                    "source_logic": str(group.get("source_logic", ""))[:180],
                }
                for group in skill_groups[:8]
            ],
            "risks": _risk_flags(match),
            "interview_questions": list(
                (match.evidence_report or {}).get("interview_questions", [])
            )[:4],
        },
        "allowed_skills": sorted(allowed_skills),
        "requirements": [
            {
                "id": requirement_id,
                "category": requirement.get("category"),
                "necessity": requirement.get("necessity"),
                "statement": str(requirement.get("statement", ""))[:180],
                "skill": requirement.get("canonical_skill_name"),
                "verdict": next(
                    (
                        assessment.get("verdict")
                        for assessment in assessments
                        if assessment.get("requirement_id") == requirement_id
                    ),
                    None,
                ),
            }
            for requirement_id, requirement in requirements.items()
            if requirement_id in selected_requirements
        ][:16],
        "max_items": min(max_items, 8),
        "dimensions": [item.value for item in GrowthDimension],
        "required_item_sections": [
            "learning_topics",
            "practice_tasks",
            "deliverable",
            "success_criteria",
            "evidence_to_collect",
        ],
        "market_knowledge": [
            {
                "hit_id": str(item.get("hit_id", ""))[:200],
                "title": str(item.get("title", ""))[:240],
                "content": str(item.get("content", ""))[:700],
                "source_url": (
                    str(item.get("source_url"))[:1000]
                    if item.get("source_url")
                    else None
                ),
                "retriever": str(item.get("retriever", "evidence"))[:32],
                "evidence_ids": [
                    str(value)[:200]
                    for value in item.get("evidence_ids", ())
                    if isinstance(value, str)
                ][:20],
            }
            for item in market_grounding[:8]
            if item.get("hit_id") and item.get("content")
        ],
    }

    referenced_requirements = {
        item["id"] for item in payload["requirements"] if isinstance(item, Mapping)
    }
    context = {
        "allowed_skills": allowed_skills,
        "requirement_ids": referenced_requirements,
        "max_items": min(max_items, 8),
    }
    return payload, context


def _fallback_recommendation(
    match: MatchDetailResult, max_items: int
) -> RecommendationDraft:
    gaps = _technical_gaps(match)
    profile = _job_profile(match)
    report = match.evidence_report or {}
    strengths = _candidate_strengths(match)
    risks = _risk_flags(match)
    interview_questions = _unique(
        [
            question
            for question in report.get("interview_questions", [])
            if isinstance(question, str)
        ],
        limit=4,
    )
    items: list[RecommendationDraftItem] = []

    if gaps:
        gap = gaps[0]
        source = strengths[0] if strengths else "现有材料尚未证明相关交付"
        items.append(
            RecommendationDraftItem(
                dimension=GrowthDimension.TECHNICAL_FOUNDATION,
                title=f"优先补齐{gap.skill_name}的可验证实操",
                priority=_priority(gap.importance),
                skill_name=gap.skill_name,
                reason=gap.reason,
                current_state=f"当前可复用的起点：{source}",
                target_state=f"能够独立完成与岗位相关的{gap.skill_name}最小交付",
                learning_topics=[
                    f"{gap.skill_name}在目标岗位中的输入、核心机制与输出",
                    f"{gap.skill_name}常见失败模式、诊断信号与验证方法",
                ],
                practice_tasks=[
                    f"实现一个覆盖正常流程与失败场景的{gap.skill_name}最小闭环",
                    "记录关键配置、实现取舍、故障定位过程和测试结果",
                ],
                deliverable=f"可复现的{gap.skill_name}练习、说明文档和测试记录",
                success_criteria=[
                    f"能够现场复现{gap.skill_name}练习并解释实现取舍",
                    "练习结果可以对应至少一项真实岗位要求",
                ],
                evidence_to_collect=["代码提交、运行结果、失败案例和修复记录"],
                requirement_ids=_skill_requirement_ids(match, gap.skill_id),
            )
        )

    responsibilities = [
        item
        for item in _assessment_dicts(match)
        if item.get("category") in {"mission", "responsibility"}
        and item.get("verdict") not in {"direct", "equivalent"}
    ]
    if responsibilities:
        item = responsibilities[0]
        statement = str(item.get("statement", "目标岗位核心职责"))[:180]
        items.append(
            RecommendationDraftItem(
                dimension=GrowthDimension.HANDS_ON_DELIVERY,
                title="把现有项目经验迁移到岗位核心交付",
                priority="high",
                reason=f"岗位要求“{statement}”，现有材料尚不能证明同环境交付",
                current_state=strengths[0] if strengths else "目前缺少对应项目证据",
                target_state=f"用一个可运行作品演示：{statement}",
                learning_topics=[
                    f"“{statement}”涉及的模块边界、输入输出和验收口径",
                    "现有项目与目标环境之间的接口、约束和失败模式差异",
                ],
                practice_tasks=[
                    "选取最接近的既有项目，补齐目标职责缺失的关键环节",
                    "执行端到端验证和异常场景测试，并记录设计与调试决策",
                ],
                deliverable="可运行的岗位职责最小作品、设计说明和验收记录",
                success_criteria=[
                    "作品覆盖真实职责中的输入、处理与输出",
                    "可以区分已完成内容与仍待验证内容",
                ],
                evidence_to_collect=["项目仓库、测试结果、调试记录和边界说明"],
                requirement_ids=[str(item["requirement_id"])]
                if isinstance(item.get("requirement_id"), str)
                else [],
            )
        )

    scenarios = list(profile.get("application_scenarios", []))
    if scenarios or match.dimension_scores.get("domain_experience", 0.0) < 0.6:
        scenario = (
            str(scenarios[0])[:180]
            if scenarios
            else str(profile.get("mission", "目标岗位场景"))[:180]
        )
        scenario_assessment = next(
            (
                item
                for item in _assessment_dicts(match)
                if item.get("category") == "scenario"
            ),
            None,
        )
        items.append(
            RecommendationDraftItem(
                dimension=GrowthDimension.DOMAIN_CONTEXT,
                title="补齐真实业务场景与边界条件",
                priority="high"
                if match.dimension_scores.get("domain_experience", 0.0) < 0.4
                else "medium",
                reason=f"需要把已有经历放到“{scenario}”场景下重新验证",
                current_state="已有经历可以提供部分技术基础，但目标业务约束尚未被证实",
                target_state="能说明目标场景的关键输入、限制、风险与验收口径",
                learning_topics=[
                    f"“{scenario}”中的数据流、外部依赖、性能约束和失败模式",
                    "该场景的观测指标、故障定位路径与验收边界",
                ],
                practice_tasks=[
                    "构造一个覆盖关键约束的最小场景并完成联调",
                    "注入至少一个失败条件，完成定位、修复和复盘",
                ],
                deliverable="场景化演示、故障复盘和验收边界说明",
                success_criteria=[
                    "能够解释三个关键业务约束及其验证方式",
                    "不把练习描述成已经拥有真实行业经验",
                ],
                evidence_to_collect=["联调日志、故障复盘、测试结果和限制清单"],
                requirement_ids=[str(scenario_assessment["requirement_id"])]
                if isinstance(scenario_assessment, Mapping)
                and isinstance(scenario_assessment.get("requirement_id"), str)
                else [],
            )
        )

    if risks:
        items.append(
            RecommendationDraftItem(
                dimension=GrowthDimension.EVIDENCE_STRENGTH,
                title="补强个人贡献和未验证事实",
                priority="medium",
                reason=risks[0],
                current_state="当前材料没有完整说明责任范围、目标环境或验收结果",
                target_state="让每项核心经历都有责任、动作、结果与限制说明",
                learning_topics=[
                    "技术成果的证据链：个人责任、关键动作、验证结果与适用边界",
                    "直接经验、可迁移经验和未验证能力的区分方法",
                ],
                practice_tasks=[
                    "为核心经历补齐个人动作、实现取舍、结果和限制",
                    "删除无法通过代码、测试记录或项目材料核对的表述",
                ],
                deliverable="与岗位要求逐项对应的项目证据清单",
                success_criteria=[
                    "每条经历至少对应一个可核验证据",
                    "未证明事项没有被包装为已掌握能力",
                ],
                evidence_to_collect=["提交记录、测试报告、项目文档和责任边界说明"],
            )
        )

    if interview_questions:
        items.append(
            RecommendationDraftItem(
                dimension=GrowthDimension.INTERVIEW_READINESS,
                title="围绕证据差距准备定向面试",
                priority="medium",
                reason="需要把可迁移能力与仍未验证的目标技术分开说明",
                current_state=interview_questions[0],
                target_state="可以用真实项目回答追问，并主动说明未覆盖部分",
                learning_topics=[
                    "围绕真实项目解释问题、个人动作、实现取舍和验证结果",
                    "回答中区分直接经验、迁移依据和仍待验证部分",
                ],
                practice_tasks=[
                    "为高优先级追问准备一个真实案例和可展示证据",
                    "进行一次带故障追问的作品演示并记录回答缺口",
                ],
                deliverable="岗位定向问答清单和可演示的项目证据包",
                success_criteria=[
                    "回答能够追溯到真实项目动作",
                    "能清楚区分直接经验和可迁移经验",
                ],
                evidence_to_collect=["演示材料、问答复盘和对应项目证据"],
            )
        )

    for gap in gaps[1:]:
        if len(items) >= max_items:
            break
        items.append(
            RecommendationDraftItem(
                dimension=GrowthDimension.TECHNICAL_FOUNDATION,
                title=f"补齐{gap.skill_name}并保留实操证据",
                priority=_priority(gap.importance),
                skill_name=gap.skill_name,
                reason=gap.reason,
                current_state="当前材料没有对应技术的可核验项目动作",
                target_state=f"完成可以复现和解释的{gap.skill_name}练习",
                learning_topics=[
                    f"{gap.skill_name}在岗位场景中的核心机制、接口与边界",
                    f"{gap.skill_name}的验证指标、故障现象与定位方法",
                ],
                practice_tasks=[
                    f"围绕岗位场景实现一个{gap.skill_name}最小闭环",
                    "覆盖正常流程和一个失败场景，并记录修复过程",
                ],
                deliverable=f"可复现的{gap.skill_name}实现与验证说明",
                success_criteria=[f"能够演示{gap.skill_name}的真实操作和结果"],
                evidence_to_collect=["实现代码、测试结果和故障定位记录"],
                requirement_ids=_skill_requirement_ids(match, gap.skill_id),
            )
        )

    selected = items[:max_items]
    role = str(profile.get("job_title", "目标岗位"))
    return RecommendationDraft(
        summary=f"围绕{role}的真实职责、技术缺口和现有经历，优先完成可验证的岗位交付。",
        positioning_summary=(
            f"当前岗位证据覆盖为{match.overall_score:.0%}；已有经历可作为迁移起点，"
            "未验证技术和目标场景仍需通过实践或面试确认。"
        ),
        strengths=strengths,
        risk_flags=risks,
        interview_focus=interview_questions,
        items=selected,
    )


class CareerGrowthPlanningEngine:
    """Use validated structured generation with an honest evidence-only fallback."""

    def __init__(
        self,
        runtime: StructuredLLMRuntime | None = None,
        settings: Settings | LLMProfileSettings | None = None,
    ) -> None:
        self._runtime = runtime
        self._model_settings: dict[str, Any] = {}
        runtime_retries = getattr(runtime, "max_retries", 0)
        self._retries = (
            runtime_retries
            if isinstance(runtime_retries, int) and not isinstance(runtime_retries, bool)
            else 0
        )
        runtime_timeout_value = getattr(runtime, "timeout_seconds", 90.0)
        runtime_timeout = (
            runtime_timeout_value
            if isinstance(runtime_timeout_value, (int, float))
            and not isinstance(runtime_timeout_value, bool)
            else 90.0
        )
        self._timeout_seconds = runtime_timeout * max(self._retries + 1, 1)
        if runtime is not None and settings is not None:
            profile = resolve_llm_profile(settings, "skill_pair_review")
            self._model_settings = build_llm_model_settings(profile)
            self._retries = profile.max_retries
            self._timeout_seconds = profile.timeout_seconds * max(
                self._retries + 1,
                1,
            )

    async def create_development_plan(
        self,
        match: MatchDetailResult,
        *,
        max_items: int,
        market_grounding: Sequence[Mapping[str, Any]] = (),
    ) -> GeneratedRecommendation:
        fallback = _fallback_recommendation(match, max_items)
        if self._runtime is None or not match.evidence_report:
            return GeneratedRecommendation(
                draft=fallback, generator="evidence_fallback"
            )

        payload, validation = _planning_context(
            match,
            max_items=max_items,
            market_grounding=market_grounding,
        )
        try:
            async with asyncio.timeout(self._timeout_seconds):
                result = await self._runtime.run(
                    output_type=RecommendationDraft,
                    instructions=CAREER_GROWTH_INSTRUCTIONS,
                    prompt=render_career_growth_prompt(payload),
                    validation_context=validation,
                    retries=self._retries,
                    model_settings=self._model_settings,
                )
            draft = RecommendationDraft.model_validate(
                result.output.model_dump(mode="json"), context=validation
            )
            logger.info(
                "Generated evidence-grounded development plan: match={} model={} items={}",
                match.match_id,
                result.model_name,
                len(draft.items),
            )
            return GeneratedRecommendation(
                draft=draft,
                generator="structured_llm",
                model_name=result.model_name,
            )
        except Exception as error:
            logger.warning(
                "Career development-plan model unavailable: match={} error_type={}",
                match.match_id,
                type(error).__name__,
            )
            return GeneratedRecommendation(
                draft=fallback,
                generator="evidence_fallback",
                warning="模型暂时不可用，已根据现有岗位和经历证据生成保守成长方案。",
            )


__all__ = [
    "CareerGrowthPlanningEngine",
    "GeneratedRecommendation",
    "GrowthDimension",
    "LearningPhaseType",
    "RecommendationDraft",
    "RecommendationDraftItem",
]
