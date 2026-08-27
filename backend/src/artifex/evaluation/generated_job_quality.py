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
GENERATED_JOB_QUALITY_EVALUATOR_VERSION = "generated-role-quality/1.0.0"

MIN_GENERATED_JOB_OVERALL_SCORE = 82.0
MIN_GENERATED_JOB_CONTENT_DETAIL_SCORE = 80.0
MIN_GENERATED_JOB_SKILL_PROFILE_SCORE = 78.0
MIN_GENERATED_JOB_DIRECTION_ALIGNMENT_SCORE = 70.0
MIN_GENERATED_JOB_DIRECTION_ALIGNED_SKILL_RATIO = 0.25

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
    }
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


class GeneratedJobQualityAssessment(BaseModel):
    """Immutable score persisted with one generated JobVersion."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    rubric_version: Literal["generated_role_quality_v1.0"] = (
        GENERATED_JOB_QUALITY_RUBRIC_VERSION
    )
    schema_version: Literal["1.0.0"] = GENERATED_JOB_QUALITY_SCHEMA_VERSION
    evaluator_version: Literal["generated-role-quality/1.0.0"] = (
        GENERATED_JOB_QUALITY_EVALUATOR_VERSION
    )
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

    direction_terms = _semantic_terms(direction)
    title_terms = _semantic_terms(job_name)
    content_terms = _semantic_terms(
        " ".join((job_name, definition, *responsibilities, *application_scenarios))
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
    title_aligned = not direction_terms or bool(title_terms & direction_terms)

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
        + 0.55 * _target_score(direction_coverage, 0.55)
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

    return bool(_semantic_terms(skill_name) & _semantic_terms(direction))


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
        (metrics.direction_term_coverage < 0.55, "岗位正文对用户方向的覆盖不足。"),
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
    return frozenset(item for item in tokens if item not in _GENERIC_TERMS)


__all__ = [
    "GENERATED_JOB_QUALITY_EVALUATOR_VERSION",
    "GENERATED_JOB_QUALITY_RUBRIC_VERSION",
    "GENERATED_JOB_QUALITY_SCHEMA_VERSION",
    "GeneratedJobQualityAssessment",
    "GeneratedJobQualityMetrics",
    "GeneratedJobQualitySkillInput",
    "GeneratedJobQualitySummary",
    "MIN_GENERATED_JOB_DIRECTION_ALIGNED_SKILL_RATIO",
    "generated_job_quality_gate_failures",
    "generated_job_skill_is_direction_aligned",
    "evaluate_generated_job_quality",
    "summarize_generated_job_quality",
]
