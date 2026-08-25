"""Produce evidence-grounded development advice and executable learning plans."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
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

from artifex.core.reasoning import ReasoningEffort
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
    suggested_actions: list[BoundedText] = Field(min_length=1, max_length=4)
    success_criteria: list[BoundedText] = Field(min_length=1, max_length=3)
    estimated_hours: int = Field(ge=1, le=240)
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


class LearningPhaseDraft(_StrictPlanModel):
    phase_type: LearningPhaseType
    title: BoundedText
    objective: BoundedSummary
    target_skills: list[BoundedText] = Field(default_factory=list, max_length=4)
    suggested_weeks: int = Field(ge=1, le=52)
    learning_tasks: list[BoundedText] = Field(min_length=1, max_length=4)
    practice_tasks: list[BoundedText] = Field(min_length=1, max_length=4)
    deliverable: BoundedSummary
    checkpoints: list[BoundedText] = Field(min_length=1, max_length=3)
    evidence_to_collect: list[BoundedText] = Field(min_length=1, max_length=3)
    resources: list[BoundedText] = Field(default_factory=list, max_length=3)
    requirement_ids: list[str] = Field(default_factory=list, max_length=3)

    @field_validator("target_skills")
    @classmethod
    def validate_target_skills(
        cls, values: list[str], info: ValidationInfo
    ) -> list[str]:
        if not isinstance(info.context, Mapping):
            return values
        allowed = info.context.get("allowed_skills")
        if isinstance(allowed, set) and not set(values) <= allowed:
            raise ValueError("学习阶段不能虚构岗位未要求的目标技能")
        return values

    @field_validator("requirement_ids")
    @classmethod
    def validate_requirement_ids(
        cls, values: list[str], info: ValidationInfo
    ) -> list[str]:
        if not isinstance(info.context, Mapping):
            return values
        allowed = info.context.get("requirement_ids")
        if isinstance(allowed, set) and not set(values) <= allowed:
            raise ValueError("学习阶段不能引用不存在的岗位要求")
        return values


class LearningPlanDraft(_StrictPlanModel):
    summary: BoundedSummary
    starting_point: BoundedSummary
    target_outcome: BoundedSummary
    strengths_to_leverage: list[BoundedText] = Field(default_factory=list, max_length=4)
    risk_flags: list[BoundedText] = Field(default_factory=list, max_length=5)
    phases: list[LearningPhaseDraft] = Field(min_length=1, max_length=5)


class GeneratedRecommendation(_StrictPlanModel):
    draft: RecommendationDraft
    generator: Literal["structured_llm", "evidence_fallback"]
    model_name: str | None = None
    warning: str | None = None
    prompt_version: str = CAREER_GROWTH_PROMPT_VERSION


class GeneratedLearningPlan(_StrictPlanModel):
    draft: LearningPlanDraft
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
    return sorted(
        [
            item
            for item in match.missing_skills
            if item.skill_name not in _GENERIC_COMPETENCIES
        ],
        key=lambda item: item.importance,
        reverse=True,
    )


def _planning_context(
    match: MatchDetailResult,
    *,
    task: Literal["recommendations", "learning_path"],
    max_items: int | None = None,
    time_budget_weeks: int | None = None,
    weekly_hours: int | None = None,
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
    for gap in _technical_gaps(match)[:8]:
        selected_requirements.update(_skill_requirement_ids(match, gap.skill_id))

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
        "task": task,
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
                for item in _technical_gaps(match)[:8]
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
    }
    if task == "recommendations":
        payload["max_items"] = min(max_items or 5, 8)
        payload["dimensions"] = [item.value for item in GrowthDimension]
    else:
        payload["time_budget_weeks"] = time_budget_weeks
        payload["weekly_hours"] = weekly_hours or 10
        payload["max_phases"] = min(time_budget_weeks or 4, 4)
        payload["phase_types"] = [item.value for item in LearningPhaseType]

    referenced_requirements = {
        item["id"] for item in payload["requirements"] if isinstance(item, Mapping)
    }
    context = {
        "allowed_skills": allowed_skills,
        "requirement_ids": referenced_requirements,
        "max_items": min(max_items or 5, 8),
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
                suggested_actions=[
                    f"拆解岗位对{gap.skill_name}的具体输入、操作与验收要求",
                    f"实现一个可运行的{gap.skill_name}最小练习并记录关键决策",
                    "保留代码、运行截图、测试结果和已知限制",
                ],
                success_criteria=[
                    f"能够现场复现{gap.skill_name}练习并解释实现取舍",
                    "练习结果可以对应至少一项真实岗位要求",
                ],
                estimated_hours=12,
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
                suggested_actions=[
                    "选取最接近的既有项目经历，列出已完成部分与目标环境差异",
                    "针对缺失环节补做最小闭环，并记录设计、调试与测试过程",
                    "把项目成果整理为可演示的仓库、说明文档和验收记录",
                ],
                success_criteria=[
                    "作品覆盖真实职责中的输入、处理与输出",
                    "可以区分已完成内容与仍待验证内容",
                ],
                estimated_hours=18,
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
                suggested_actions=[
                    "整理岗位场景涉及的设备、数据流、性能约束和失败模式",
                    "选择一个最小场景完成模拟、联调或故障复盘",
                    "明确真实工作经验与自建练习之间的差异",
                ],
                success_criteria=[
                    "能够解释三个关键业务约束及其验证方式",
                    "不把练习描述成已经拥有真实行业经验",
                ],
                estimated_hours=10,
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
                suggested_actions=[
                    "将项目经历改写为个人负责内容、实现过程、结果和限制四部分",
                    "仅保留可以通过代码、测试记录或项目材料核对的事实",
                    "对无法证明的生产规模、业务场景和技术经验明确标注待验证",
                ],
                success_criteria=[
                    "每条经历至少对应一个可核验证据",
                    "未证明事项没有被包装为已掌握能力",
                ],
                estimated_hours=4,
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
                suggested_actions=[
                    "为每个高优先级追问准备一个真实项目案例和可展示证据",
                    "分别说明自己的具体动作、失败排查、实现取舍与验证方式",
                    "对尚未接触的工具或行业协议直接说明补齐计划",
                ],
                success_criteria=[
                    "回答能够追溯到真实项目动作",
                    "能清楚区分直接经验和可迁移经验",
                ],
                estimated_hours=3,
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
                suggested_actions=[
                    f"围绕岗位场景实现一个{gap.skill_name}最小练习",
                    "记录关键实现、测试结果与剩余风险",
                ],
                success_criteria=[f"能够演示{gap.skill_name}的真实操作和结果"],
                estimated_hours=8,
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


def _fallback_learning_plan(match: MatchDetailResult) -> LearningPlanDraft:
    gaps = _technical_gaps(match)
    strengths = _candidate_strengths(match)
    profile = _job_profile(match)
    role = str(profile.get("job_title", "目标岗位"))
    if not gaps:
        return LearningPlanDraft(
            summary="用现有经历完成岗位对齐、成果整理和针对性验证。",
            starting_point=strengths[0]
            if strengths
            else "当前匹配没有列出具体技术缺口。",
            target_outcome="整理一份能够支撑岗位沟通的可核验证据与演示材料。",
            strengths_to_leverage=strengths,
            risk_flags=_risk_flags(match),
            phases=[
                LearningPhaseDraft(
                    phase_type=LearningPhaseType.VALIDATION,
                    title="巩固现有技能并验证岗位适配",
                    objective="梳理现有项目成果并逐项对齐岗位要求。",
                    target_skills=[],
                    suggested_weeks=2,
                    learning_tasks=["梳理目标岗位的核心职责、限制和验收方式"],
                    practice_tasks=["整理一个可演示的既有项目并补充必要测试"],
                    deliverable="岗位职责与项目证据对照说明",
                    checkpoints=["每项核心经历能够解释个人责任与验证结果"],
                    evidence_to_collect=["代码片段、测试记录和项目说明"],
                    resources=["目标岗位职责与个人项目材料"],
                )
            ],
        )

    first_skills = [item.skill_name for item in gaps[:2]]
    next_skills = [item.skill_name for item in gaps[2:4]] or first_skills[:1]
    combined_skills = _unique(first_skills + next_skills, limit=4)
    requirement_ids = _skill_requirement_ids(match, gaps[0].skill_id)
    scenario = next(
        (str(item) for item in profile.get("application_scenarios", []) if item),
        str(profile.get("mission", "目标岗位的真实交付场景")),
    )[:160]
    phases = [
        LearningPhaseDraft(
            phase_type=LearningPhaseType.FOUNDATION,
            title=f"建立{'、'.join(first_skills)}的岗位实操基础",
            objective="明确最重要技术缺口对应的输入、关键概念和基本操作。",
            target_skills=first_skills,
            suggested_weeks=2,
            learning_tasks=[f"整理{'、'.join(first_skills)}在目标岗位中的具体使用方式"],
            practice_tasks=["搭建最小可运行环境并完成一个能够复现的基础练习"],
            deliverable="可运行的基础练习、环境说明和自测记录",
            checkpoints=["能够从空环境复现运行过程并解释关键配置"],
            evidence_to_collect=["练习代码、运行截图和失败排查记录"],
            resources=["目标技术的权威参考资料与设备或平台手册"],
            requirement_ids=requirement_ids,
        ),
        LearningPhaseDraft(
            phase_type=LearningPhaseType.PRACTICE,
            title=f"把{'、'.join(next_skills)}落到真实练习",
            objective="将基础练习扩展为可以验证职责要求的具体操作。",
            target_skills=next_skills,
            suggested_weeks=3,
            learning_tasks=["拆解核心职责中的模块边界、接口和常见故障"],
            practice_tasks=["完成模块实现、联调和至少一轮异常场景测试"],
            deliverable="岗位相关功能模块及测试、调试记录",
            checkpoints=["正常流程和至少一个失败场景均可复现"],
            evidence_to_collect=["提交记录、联调日志和测试结果"],
            resources=["岗位所涉接口规范、芯片资料或行业技术手册"],
        ),
        LearningPhaseDraft(
            phase_type=LearningPhaseType.INTEGRATION,
            title="完成与岗位场景对应的综合作品",
            objective=f"围绕“{scenario}”完成一个诚实标注边界的最小交付。",
            target_skills=combined_skills,
            suggested_weeks=3,
            learning_tasks=["梳理场景输入、处理流程、验收标准与剩余限制"],
            practice_tasks=["串联核心模块完成端到端演示，并执行针对性测试"],
            deliverable="完整演示作品、设计说明、测试报告和限制清单",
            checkpoints=["作品可从输入运行到结果，并能解释核心技术取舍"],
            evidence_to_collect=["演示录屏、项目仓库、测试报告和架构说明"],
            resources=["目标岗位职责、真实场景约束与个人已有项目材料"],
            requirement_ids=requirement_ids,
        ),
        LearningPhaseDraft(
            phase_type=LearningPhaseType.PRESENTATION,
            title="整理证据并准备岗位定向面试",
            objective="将新增实践与原有经历分别说明，不夸大行业或生产经验。",
            target_skills=first_skills[:1],
            suggested_weeks=1,
            learning_tasks=["按岗位职责整理个人负责内容、项目动作和未验证部分"],
            practice_tasks=["针对真实面试追问进行一次作品演示和故障复盘"],
            deliverable="岗位定制项目说明、作品演示和面试问答清单",
            checkpoints=["每个能力判断都有项目事实或明确的待验证说明"],
            evidence_to_collect=["项目说明、演示材料与面试复盘笔记"],
            resources=["当前匹配报告中的职责证据、风险和面试追问"],
        ),
    ]
    return LearningPlanDraft(
        summary=f"围绕{role}按基础、实操、岗位作品和证据表达逐步推进。",
        starting_point=strengths[0]
        if strengths
        else "现有材料提供有限相关经历，需要从可验证练习开始。",
        target_outcome=f"完成一份对齐{role}核心职责的可运行作品与证据包。",
        strengths_to_leverage=strengths,
        risk_flags=_risk_flags(match),
        phases=phases,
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
        self._retries = 0
        self._timeout_seconds = 90.0
        if runtime is not None and settings is not None:
            profile = resolve_llm_profile(settings, "skill_pair_review")
            if (
                profile.reasoning_effort in {ReasoningEffort.XHIGH, ReasoningEffort.MAX}
                and profile.supported_reasoning_efforts is not None
                and ReasoningEffort.LOW in profile.supported_reasoning_efforts
            ):
                self._model_settings = build_llm_model_settings(
                    profile, reasoning_effort=ReasoningEffort.LOW
                )
            else:
                self._model_settings = build_llm_model_settings(profile)
            self._retries = min(profile.max_retries, 1)
            self._timeout_seconds = profile.timeout_seconds * max(self._retries + 1, 1)

    async def create_recommendation(
        self, match: MatchDetailResult, *, max_items: int
    ) -> GeneratedRecommendation:
        fallback = _fallback_recommendation(match, max_items)
        if self._runtime is None or not match.evidence_report:
            return GeneratedRecommendation(
                draft=fallback, generator="evidence_fallback"
            )

        payload, validation = _planning_context(
            match, task="recommendations", max_items=max_items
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
                "Generated evidence-grounded recommendations: match={} model={} items={}",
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
                "Career recommendation model unavailable: match={} error_type={}",
                match.match_id,
                type(error).__name__,
            )
            return GeneratedRecommendation(
                draft=fallback,
                generator="evidence_fallback",
                warning="模型暂时不可用，已根据现有岗位和经历证据生成保守建议。",
            )

    async def create_learning_plan(
        self,
        match: MatchDetailResult,
        *,
        time_budget_weeks: int | None,
        weekly_hours: int,
    ) -> GeneratedLearningPlan:
        fallback = _fallback_learning_plan(match)
        if self._runtime is None or not match.evidence_report:
            return GeneratedLearningPlan(draft=fallback, generator="evidence_fallback")

        payload, validation = _planning_context(
            match,
            task="learning_path",
            time_budget_weeks=time_budget_weeks,
            weekly_hours=weekly_hours,
        )
        try:
            async with asyncio.timeout(self._timeout_seconds):
                result = await self._runtime.run(
                    output_type=LearningPlanDraft,
                    instructions=CAREER_GROWTH_INSTRUCTIONS,
                    prompt=render_career_growth_prompt(payload),
                    validation_context=validation,
                    retries=self._retries,
                    model_settings=self._model_settings,
                )
            draft = LearningPlanDraft.model_validate(
                result.output.model_dump(mode="json"), context=validation
            )
            logger.info(
                "Generated evidence-grounded learning path: match={} model={} phases={}",
                match.match_id,
                result.model_name,
                len(draft.phases),
            )
            return GeneratedLearningPlan(
                draft=draft,
                generator="structured_llm",
                model_name=result.model_name,
            )
        except Exception as error:
            logger.warning(
                "Career learning-plan model unavailable: match={} error_type={}",
                match.match_id,
                type(error).__name__,
            )
            return GeneratedLearningPlan(
                draft=fallback,
                generator="evidence_fallback",
                warning="模型暂时不可用，已根据现有岗位和经历证据生成保守学习规划。",
            )


__all__ = [
    "CareerGrowthPlanningEngine",
    "GeneratedLearningPlan",
    "GeneratedRecommendation",
    "GrowthDimension",
    "LearningPhaseDraft",
    "LearningPhaseType",
    "LearningPlanDraft",
    "RecommendationDraft",
    "RecommendationDraftItem",
]
