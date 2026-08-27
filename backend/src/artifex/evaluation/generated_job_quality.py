"""Deterministic quality rubric for generated occupation concepts.

Generated Jobs are occupation concepts, not scraped recruiting snapshots.  Their
quality therefore depends on content detail, skill-profile completeness, and
alignment with the requested direction.  Recruiting freshness and raw-JD
extraction evidence are explicitly out of scope and never enter the score.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


GENERATED_JOB_QUALITY_RUBRIC_VERSION = "generated_role_quality_v1.0"
GENERATED_JOB_QUALITY_SCHEMA_VERSION = "1.0.0"
GENERATED_JOB_QUALITY_EVALUATOR_VERSION = "generated-role-quality/1.0.1"

MIN_GENERATED_JOB_OVERALL_SCORE = 82.0
MIN_GENERATED_JOB_CONTENT_DETAIL_SCORE = 80.0
MIN_GENERATED_JOB_SKILL_PROFILE_SCORE = 78.0
MIN_GENERATED_JOB_DIRECTION_ALIGNMENT_SCORE = 70.0
MIN_GENERATED_JOB_DIRECTION_ALIGNED_SKILL_RATIO = 0.25
TARGET_GENERATED_JOB_DIRECTION_TERM_COVERAGE = 0.55

_LATIN_TOKEN = re.compile(r"[a-zA-Z][a-zA-Z0-9+#./-]{1,}")
_CHINESE_RUN = re.compile(r"[\u4e00-\u9fff]+")
_SPACE = re.compile(r"\s+")
_GENERIC_TERMS = frozenset(
    {
        "一个",
        "一种",
        "创建",
        "生成",
        "岗位",
        "职业",
        "面向",
        "负责",
        "方向",
        "能力",
        "相关",
        "结合",
        "进行",
        "可以",
        "能够",
        "需要",
        "要求",
        "以及",
        "包括",
        "工作",
        "工程",
        "开发",
        "技术",
        "系统",
        "应用",
        "平台",
        "设计",
        "实现",
        "业务",
        "建设",
        "高级",
        "资深",
        "初级",
        "专家",
        "工程师",
        "架构师",
        "科学家",
        "设计师",
        "研究员",
        "分析师",
        "产品经理",
    }
)
_DIRECTION_CONCEPT_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("agent", ("智能体", "agent")),
    ("product_manager", ("产品经理", "product manager")),
    ("creator", ("创作者", "creator")),
    ("multimodal", ("多模态", "multimodal")),
    ("knowledge_base", ("知识库", "knowledge base")),
    ("robotics", ("机器人", "robotics", "robot")),
    ("vision", ("视觉", "感知", "vision", "perception")),
    ("motion_control", ("运动控制", "motion control")),
    ("frontend", ("前端", "frontend", "front-end")),
    ("backend", ("后端", "服务端", "backend", "back-end")),
    ("ecommerce", ("电商", "e-commerce", "ecommerce")),
    ("livestream", ("直播", "live stream", "livestream")),
    ("risk_control", ("风控", "反作弊", "risk control")),
    ("commercialization", ("商业化", "变现", "monetization")),
)
_NON_TECHNOLOGY_LATIN_TERMS = frozenset(
    {
        "ai",
        "engineer",
        "engineering",
        "expert",
        "intern",
        "junior",
        "manager",
        "platform",
        "principal",
        "product",
        "senior",
    }
)
_CONCEPT_LATIN_TERMS = frozenset(
    part
    for _, aliases in _DIRECTION_CONCEPT_ALIASES
    for alias in aliases
    if alias.isascii()
    for part in (alias, *re.split(r"[\s./-]", alias))
    if part
)


@dataclass(frozen=True, slots=True)
class GeneratedJobQualitySkillInput:
    """Only score occupation structure; provenance is deliberately absent."""

    name: str
    category: str
    requirement_type: Literal["required", "preferred"]


class GeneratedJobQualityWeights(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    content_detail: float = 0.45
    skill_profile: float = 0.35
    direction_alignment: float = 0.20


class GeneratedJobQualityMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    definition_char_count: int = Field(ge=0)
    responsibility_count: int = Field(ge=0)
    responsibility_average_char_count: float = Field(ge=0)
    scenario_count: int = Field(ge=0)
    scenario_average_char_count: float = Field(ge=0)
    skill_count: int = Field(ge=0)
    required_skill_count: int = Field(ge=0)
    preferred_skill_count: int = Field(ge=0)
    skill_category_count: int = Field(ge=0)
    direction_term_count: int = Field(ge=0)
    covered_direction_term_count: int = Field(ge=0)
    direction_term_coverage: float = Field(ge=0, le=1)
    title_direction_aligned: bool
    direction_aligned_skill_ratio: float = Field(ge=0, le=1)


class GeneratedJobSkillRationale(BaseModel):
    """User-facing explanation for one selected skill."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1, max_length=300)
    requirement_type: Literal["required", "preferred"]
    reason: str = Field(min_length=1, max_length=300)


class GeneratedJobGenerationBasis(BaseModel):
    """Concise, user-facing reasons persisted with a generated role."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    direction: str = Field(min_length=1, max_length=1000)
    summary: str = Field(min_length=1, max_length=1600)
    reference_job_names: tuple[str, ...] = Field(
        default=(),
        max_length=4,
    )
    skill_rationales: tuple[GeneratedJobSkillRationale, ...] = Field(
        default=(),
        max_length=14,
    )


class GeneratedJobQualityAssessment(BaseModel):
    """Immutable score persisted with one generated JobVersion."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    rubric_version: Literal["generated_role_quality_v1.0"] = (
        GENERATED_JOB_QUALITY_RUBRIC_VERSION
    )
    schema_version: Literal["1.0.0"] = GENERATED_JOB_QUALITY_SCHEMA_VERSION
    evaluator_version: Literal[
        "generated-role-quality/1.0.0",
        "generated-role-quality/1.0.1",
    ] = GENERATED_JOB_QUALITY_EVALUATOR_VERSION
    score_scope: Literal["generated_role"] = "generated_role"
    score_status: Literal["scored"] = "scored"
    overall_score: float = Field(ge=0, le=100)
    content_detail_score: float = Field(ge=0, le=100)
    skill_profile_score: float = Field(ge=0, le=100)
    direction_alignment_score: float = Field(ge=0, le=100)
    scored_at: datetime
    excluded_dimensions: tuple[
        Literal["temporal"],
        Literal["extraction_evidence"],
    ] = ("temporal", "extraction_evidence")
    weights: GeneratedJobQualityWeights = Field(
        default_factory=GeneratedJobQualityWeights
    )
    metrics: GeneratedJobQualityMetrics
    findings: tuple[str, ...] = ()
    generation_basis: GeneratedJobGenerationBasis | None = None
    limitations: tuple[str, ...] = (
        "生成岗位是职业概念，不是招聘快照；招聘时效不适用且不参与评分。",
        "生成岗位没有原始 JD 抽取过程；抽取证据分不适用且不参与评分。",
        "参考岗位与技能来源继续作为发布前真实性门禁，但不作为质量加分项。",
    )

    @field_validator("scored_at")
    @classmethod
    def _aware_scored_at(cls, value: datetime) -> datetime:
        if value.utcoffset() is None:
            raise ValueError("scored_at 必须包含时区")
        return value

    @model_validator(mode="after")
    def _validate_formula(self) -> GeneratedJobQualityAssessment:
        if self.excluded_dimensions != ("temporal", "extraction_evidence"):
            raise ValueError("生成岗位必须明确排除时效与抽取证据维度")
        expected = round(
            self.weights.content_detail * self.content_detail_score
            + self.weights.skill_profile * self.skill_profile_score
            + self.weights.direction_alignment * self.direction_alignment_score,
            1,
        )
        if abs(self.overall_score - expected) > 0.001:
            raise ValueError("overall_score 与生成岗位固定权重不一致")
        return self


class GeneratedJobQualitySummary(GeneratedJobQualityAssessment):
    """API-facing score identity plus the immutable assessment payload."""

    evaluation_id: str = Field(min_length=1)


def evaluate_generated_job_quality(
    *,
    direction: str,
    job_name: str,
    definition: str,
    responsibilities: Sequence[str],
    application_scenarios: Sequence[str],
    skills: Sequence[GeneratedJobQualitySkillInput],
    scored_at: datetime | None = None,
) -> GeneratedJobQualityAssessment:
    """Score only generated-role qualities that are actually applicable."""

    definition_length = _content_length(definition)
    responsibility_lengths = tuple(_content_length(item) for item in responsibilities)
    scenario_lengths = tuple(_content_length(item) for item in application_scenarios)
    required_count = sum(item.requirement_type == "required" for item in skills)
    preferred_count = sum(item.requirement_type == "preferred" for item in skills)
    category_count = len({item.category for item in skills if item.category})

    content = " ".join(
        (job_name, definition, *responsibilities, *application_scenarios)
    )
    canonical_direction_terms = _canonical_direction_anchors(direction)
    if canonical_direction_terms:
        direction_terms = canonical_direction_terms
        content_terms = _canonical_direction_anchors(content)
    else:
        direction_terms = frozenset(
            f"lexical:{item}" for item in _semantic_terms(direction)
        )
        content_terms = frozenset(
            f"lexical:{item}" for item in _semantic_terms(content)
        )
    covered_terms = direction_terms & content_terms
    direction_coverage = (
        len(covered_terms) / len(direction_terms) if direction_terms else 1.0
    )
    aligned_skills = sum(
        generated_job_skill_is_direction_aligned(
            direction=direction,
            skill_name=item.name,
        )
        for item in skills
    )
    aligned_skill_ratio = aligned_skills / len(skills) if skills else 0.0
    title_aligned = not direction_terms or generated_job_text_is_direction_aligned(
        direction=direction,
        text=job_name,
    )

    metrics = GeneratedJobQualityMetrics(
        definition_char_count=definition_length,
        responsibility_count=len(responsibilities),
        responsibility_average_char_count=_average(responsibility_lengths),
        scenario_count=len(application_scenarios),
        scenario_average_char_count=_average(scenario_lengths),
        skill_count=len(skills),
        required_skill_count=required_count,
        preferred_skill_count=preferred_count,
        skill_category_count=category_count,
        direction_term_count=len(direction_terms),
        covered_direction_term_count=len(covered_terms),
        direction_term_coverage=round(direction_coverage, 4),
        title_direction_aligned=title_aligned,
        direction_aligned_skill_ratio=round(aligned_skill_ratio, 4),
    )

    content_detail_score = round(
        0.30 * _target_score(definition_length, 200)
        + 0.25 * _target_score(len(responsibilities), 5)
        + 0.20 * _target_score(metrics.responsibility_average_char_count, 40)
        + 0.10 * _target_score(len(application_scenarios), 3)
        + 0.15 * _target_score(metrics.scenario_average_char_count, 32),
        1,
    )
    skill_profile_score = round(
        0.55 * _target_score(len(skills), 10)
        + 0.20 * _target_score(required_count, 6)
        + 0.10 * _target_score(preferred_count, 2)
        + 0.15 * _target_score(category_count, 3),
        1,
    )
    direction_alignment_score = round(
        0.25 * (100.0 if title_aligned else 0.0)
        + 0.55
        * _target_score(
            direction_coverage,
            TARGET_GENERATED_JOB_DIRECTION_TERM_COVERAGE,
        )
        + 0.20 * _target_score(aligned_skill_ratio, 0.30),
        1,
    )
    overall_score = round(
        0.45 * content_detail_score
        + 0.35 * skill_profile_score
        + 0.20 * direction_alignment_score,
        1,
    )

    findings = _findings(metrics)
    return GeneratedJobQualityAssessment(
        overall_score=overall_score,
        content_detail_score=content_detail_score,
        skill_profile_score=skill_profile_score,
        direction_alignment_score=direction_alignment_score,
        scored_at=scored_at or datetime.now(UTC),
        metrics=metrics,
        findings=findings,
    )


def generated_job_quality_gate_failures(
    assessment: GeneratedJobQualityAssessment,
) -> tuple[str, ...]:
    """Return stable publication-gate failures for a generated proposal."""

    failures: list[str] = []
    for label, value, minimum in (
        ("综合质量", assessment.overall_score, MIN_GENERATED_JOB_OVERALL_SCORE),
        (
            "内容细节",
            assessment.content_detail_score,
            MIN_GENERATED_JOB_CONTENT_DETAIL_SCORE,
        ),
        (
            "技能画像",
            assessment.skill_profile_score,
            MIN_GENERATED_JOB_SKILL_PROFILE_SCORE,
        ),
        (
            "方向一致性",
            assessment.direction_alignment_score,
            MIN_GENERATED_JOB_DIRECTION_ALIGNMENT_SCORE,
        ),
    ):
        if value < minimum:
            failures.append(f"{label} {value:.1f} 低于发布门槛 {minimum:.1f}")
    if (
        assessment.metrics.direction_aligned_skill_ratio
        < MIN_GENERATED_JOB_DIRECTION_ALIGNED_SKILL_RATIO
    ):
        failures.append(
            "方向相关技能占比 "
            f"{assessment.metrics.direction_aligned_skill_ratio:.1%} 低于发布门槛 "
            f"{MIN_GENERATED_JOB_DIRECTION_ALIGNED_SKILL_RATIO:.1%}"
        )
    return tuple(failures)


def summarize_generated_job_quality(
    *,
    evaluation_id: str,
    assessment: GeneratedJobQualityAssessment,
) -> GeneratedJobQualitySummary:
    return GeneratedJobQualitySummary(
        evaluation_id=evaluation_id,
        **assessment.model_dump(),
    )


def generated_job_skill_is_direction_aligned(
    *,
    direction: str,
    skill_name: str,
) -> bool:
    """Use the persisted quality rubric's exact semantics for prompt guidance."""

    return generated_job_text_is_direction_aligned(
        direction=direction,
        text=skill_name,
    )


def generated_job_text_is_direction_aligned(*, direction: str, text: str) -> bool:
    """Match one direction consistently across ranking, prompts and scoring."""

    direction_concepts = generated_job_direction_concepts(direction)
    text_concepts = generated_job_direction_concepts(text)
    if direction_concepts & text_concepts:
        return True
    direction_technologies = generated_job_direction_technology_terms(direction)
    text_technologies = generated_job_direction_technology_terms(text)
    if direction_technologies & text_technologies:
        return True
    return bool(_semantic_terms(direction) & _semantic_terms(text))


def generated_job_direction_concepts(value: str) -> frozenset[str]:
    """Return canonical bilingual intent concepts without inventing skills."""

    lowered = _normalize(value)
    tokens = _technology_terms(lowered)
    return frozenset(
        concept
        for concept, aliases in _DIRECTION_CONCEPT_ALIASES
        if any(
            alias in tokens
            if alias.isascii() and " " not in alias
            else alias in lowered
            for alias in aliases
        )
    )


def generated_job_direction_technology_terms(value: str) -> frozenset[str]:
    """Extract explicit technologies while excluding roles and concept aliases."""

    return frozenset(
        term
        for term in _technology_terms(value)
        if len(term) >= 3
        and term not in _NON_TECHNOLOGY_LATIN_TERMS
        and term not in _CONCEPT_LATIN_TERMS
    )


def generated_job_direction_anchors(value: str) -> frozenset[str]:
    """Build stable anchors for coverage, falling back to lexical Chinese terms."""

    anchors = _canonical_direction_anchors(value)
    if anchors:
        return anchors
    return frozenset(f"lexical:{item}" for item in _semantic_terms(value))


def _canonical_direction_anchors(value: str) -> frozenset[str]:
    return frozenset(
        {
            *(f"concept:{item}" for item in generated_job_direction_concepts(value)),
            *(
                f"technology:{item}"
                for item in generated_job_direction_technology_terms(value)
            ),
        }
    )


def _findings(metrics: GeneratedJobQualityMetrics) -> tuple[str, ...]:
    findings: list[str] = []
    for condition, message in (
        (metrics.definition_char_count < 200, "岗位定义尚未达到 200 字的细节目标。"),
        (metrics.responsibility_count < 5, "核心职责少于 5 条。"),
        (metrics.scenario_count < 3, "应用场景少于 3 条。"),
        (metrics.skill_count < 10, "技能画像少于 10 项的目标值。"),
        (metrics.required_skill_count < 6, "必备技能少于 6 项的目标值。"),
        (metrics.preferred_skill_count < 2, "加分技能少于 2 项。"),
        (metrics.skill_category_count < 3, "技能类别少于 3 类。"),
        (
            metrics.direction_term_coverage
            < TARGET_GENERATED_JOB_DIRECTION_TERM_COVERAGE,
            "岗位正文对用户方向的覆盖不足。",
        ),
        (
            metrics.direction_aligned_skill_ratio < 0.30,
            "直接体现用户方向的技能比例不足。",
        ),
    ):
        if condition:
            findings.append(message)
    return tuple(findings)


def _content_length(value: str) -> int:
    return len(_SPACE.sub("", value))


def _average(values: Sequence[int]) -> float:
    return round(sum(values) / len(values), 1) if values else 0.0


def _target_score(value: float | int, target: float | int) -> float:
    return min(max(float(value) / float(target) * 100.0, 0.0), 100.0)


def _normalize(value: str) -> str:
    return " ".join(value.casefold().split())


def _technology_terms(value: str) -> frozenset[str]:
    tokens: set[str] = set()
    for match in _LATIN_TOKEN.finditer(_normalize(value)):
        token = match.group(0)
        tokens.add(token)
        tokens.update(part for part in re.split(r"[./-]", token) if len(part) >= 2)
    return frozenset(tokens)


def _semantic_terms(value: str) -> frozenset[str]:
    lowered = " ".join(value.casefold().split())
    tokens = {match.group(0) for match in _LATIN_TOKEN.finditer(lowered)}
    for match in _CHINESE_RUN.finditer(lowered):
        text_value = match.group(0)
        tokens.update(
            text_value[index : index + length]
            for length in (2, 3)
            for index in range(max(len(text_value) - length + 1, 0))
        )
    return frozenset(
        item
        for item in tokens
        if item not in _GENERIC_TERMS
        and item not in _NON_TECHNOLOGY_LATIN_TERMS
    )


__all__ = [
    "GENERATED_JOB_QUALITY_EVALUATOR_VERSION",
    "GENERATED_JOB_QUALITY_RUBRIC_VERSION",
    "GENERATED_JOB_QUALITY_SCHEMA_VERSION",
    "GeneratedJobQualityAssessment",
    "GeneratedJobGenerationBasis",
    "GeneratedJobQualityMetrics",
    "GeneratedJobQualitySkillInput",
    "GeneratedJobSkillRationale",
    "GeneratedJobQualitySummary",
    "MIN_GENERATED_JOB_DIRECTION_ALIGNMENT_SCORE",
    "MIN_GENERATED_JOB_DIRECTION_ALIGNED_SKILL_RATIO",
    "TARGET_GENERATED_JOB_DIRECTION_TERM_COVERAGE",
    "generated_job_direction_anchors",
    "generated_job_direction_concepts",
    "generated_job_direction_technology_terms",
    "generated_job_quality_gate_failures",
    "generated_job_skill_is_direction_aligned",
    "generated_job_text_is_direction_aligned",
    "evaluate_generated_job_quality",
    "summarize_generated_job_quality",
]
