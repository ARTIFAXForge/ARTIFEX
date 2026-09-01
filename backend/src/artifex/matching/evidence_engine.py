"""Evaluate actual candidate delivery evidence against versioned job requirements."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Mapping, Sequence
from hashlib import sha256
import re
from typing import Annotated, Any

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
from artifex.extraction.candidate_evidence import (
    CandidateEvidenceProfile,
    ExperienceEpisode,
    TechnologyUsageMode,
)
from artifex.llm import (
    EmbeddingProvider,
    StructuredLLMRuntime,
    embed_documents,
    embed_queries,
)
from artifex.llm.model import build_llm_model_settings, resolve_llm_profile
from artifex.llm.prompts.evidence_matching import (
    EVIDENCE_MATCHING_INSTRUCTIONS,
    EVIDENCE_MATCHING_PROMPT_VERSION,
    SKILL_GROUP_DISCOVERY_INSTRUCTIONS,
    SKILL_GROUP_DISCOVERY_PROMPT_VERSION,
    render_evidence_matching_prompt,
    render_skill_group_discovery_prompt,
)
from artifex.models.enums import RequirementType
from artifex.models.matching_evidence import (
    EligibilityVerdict,
    InterviewRecommendation,
    RequirementCategory,
    RequirementNecessity,
    RequirementVerdict,
)
from artifex.storage.postgres.jobs import JobDetailRow
from artifex.ontology.job_limits import MAX_JOB_EVIDENCE_TEXT_CHARS


MATCHING_ALGORITHM_VERSION = "evidence-grounded/2.3.0"
JOB_PROFILE_BUILDER_VERSION = "job-success-profile/1.1.0"

RequirementId = Annotated[str, StringConstraints(pattern=r"^requirement_[a-f0-9]{24}$")]
SkillGroupId = Annotated[str, StringConstraints(pattern=r"^skill_group_[a-f0-9]{24}$")]
EpisodeId = Annotated[str, StringConstraints(pattern=r"^episode_[a-f0-9]{24}$")]
ClaimId = Annotated[str, StringConstraints(pattern=r"^claim_[a-f0-9]{24}$")]
SegmentId = Annotated[str, StringConstraints(pattern=r"^seg_[a-f0-9]{16}$")]
BoundedIdentifier = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
BoundedStatement = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
]

_SUPPORTED_VERDICTS = {
    RequirementVerdict.DIRECT,
    RequirementVerdict.EQUIVALENT,
    RequirementVerdict.TRANSFERABLE,
}
_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_PATTERN = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")
_TOKEN_PATTERN = re.compile(r"[a-z][a-z0-9+#./-]*|[\u4e00-\u9fff]{2,}", re.I)
_SKILL_ALTERNATIVE_PATTERN = re.compile(r"[/／、|,，;；]")
_SKILL_GROUP_CUE_PATTERN = re.compile(
    r"(?:任意(?:一|[一二两三四五六七八九十\d]+)?(?:种|项|门|个)?|"
    r"任选(?:其)?(?:一|[一二两三四五六七八九十\d]+)?(?:种|项|门|个)?|"
    r"任一|之一|"
    r"其中(?:任选)?(?:一|二|两|三|四|五|六|七|八|九|十|\d+)(?:种|项|门|个)|"
    r"中(?:的)?(?:至少)?(?:一|二|两|三|四|五|六|七|八|九|十|\d+)(?:种|项|门|个)|"
    r"至少(?:一|二|两|三|四|五|六|七|八|九|十|\d+)(?:种|项|门|个)|"
    r"(?:一|两|二|三|\d+)(?:种|项|门|个)或多(?:种|项|门|个)|"
    r"以上.{0,16}其中(?:一|二|两|三|\d+)(?:种|项|门|个))"
)
_CLAUSE_BOUNDARY_PATTERN = re.compile(r"[\n\r。；;！？!?]")
_GENERIC_SKILL_TERMS = {
    "开发",
    "设计",
    "软件",
    "系统",
    "能力",
    "相关",
    "应用",
    "技术",
    "工程",
    "项目",
    "经验",
    "模块",
    "实现",
    "编写",
    "基础",
    "工作",
    "计算",
    "管理",
    "方案",
    "优化",
    "实时",
}
_GENERAL_COMPETENCY_NAMES = {
    "团队合作",
    "团队协作",
    "沟通能力",
    "沟通表达",
    "学习能力",
    "执行力",
    "责任心",
    "统筹规划能力",
    "组织协调能力",
    "抗压能力",
    "自驱力",
}
_HARD_GATE_PATTERN = re.compile(r"必须(?:持有|具备).{0,20}(?:证书|资质|执照|资格)")
_MECHANISMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "可靠异步任务处理",
        (
            "异步",
            "任务队列",
            "消息队列",
            "worker",
            "celery",
            "rq",
            "skip locked",
            "lease",
            "租约",
            "重试",
            "幂等",
            "故障恢复",
        ),
    ),
    (
        "服务交付与接口开发",
        ("后端", "接口", "api", "fastapi", "django", "spring", "服务"),
    ),
    (
        "部署运维与可观测性",
        ("部署", "运维", "监控", "告警", "docker", "kubernetes", "prometheus"),
    ),
    (
        "数据存储与事务处理",
        ("数据库", "数据", "postgresql", "mysql", "sql", "事务", "索引"),
    ),
    (
        "大模型应用与推理编排",
        ("大模型", "llm", "rag", "langgraph", "embedding", "模型", "推理"),
    ),
)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class JobMatchRequirementDraft(_StrictModel):
    requirement_id: RequirementId
    category: RequirementCategory
    necessity: RequirementNecessity
    priority: Annotated[int, Field(ge=1, le=5)]
    statement: BoundedStatement
    canonical_skill_id: str | None = None
    canonical_skill_name: str | None = None
    job_evidence_ids: list[str] = Field(default_factory=list)
    mechanisms: list[str] = Field(default_factory=list)


class JobEvidenceExcerpt(_StrictModel):
    evidence_id: BoundedIdentifier
    text: BoundedStatement


class JobSkillGroup(_StrictModel):
    skill_group_id: SkillGroupId
    necessity: RequirementNecessity
    minimum_required: Annotated[int, Field(ge=1)]
    member_requirement_ids: Annotated[list[RequirementId], Field(min_length=2)]
    member_skill_ids: Annotated[list[BoundedIdentifier], Field(min_length=2)]
    member_skill_names: Annotated[list[BoundedStatement], Field(min_length=2)]
    statement: BoundedStatement
    source_logic: BoundedStatement
    job_evidence_ids: Annotated[list[BoundedIdentifier], Field(min_length=1)]

    @model_validator(mode="after")
    def validate_members(self) -> JobSkillGroup:
        member_count = len(self.member_requirement_ids)
        if len(set(self.member_requirement_ids)) != member_count:
            raise ValueError("技能组成员要求不能重复")
        if (
            len(self.member_skill_ids) != member_count
            or len(self.member_skill_names) != member_count
        ):
            raise ValueError("技能组的要求、技能 ID 和技能名称必须一一对应")
        if len(set(self.member_skill_ids)) != member_count:
            raise ValueError("技能组成员技能不能重复")
        if self.minimum_required > member_count:
            raise ValueError("技能组最低满足数不能超过成员数")
        if len(self.job_evidence_ids) != len(set(self.job_evidence_ids)):
            raise ValueError("技能组岗位证据不能重复")
        return self


class JobSuccessProfile(_StrictModel):
    builder_version: str = JOB_PROFILE_BUILDER_VERSION
    job_profile_run_id: str
    job_id: str
    job_version_id: str
    job_title: str
    mission: str | None = None
    core_responsibilities: list[str] = Field(default_factory=list)
    application_scenarios: list[str] = Field(default_factory=list)
    requirements: list[JobMatchRequirementDraft] = Field(default_factory=list)
    job_evidence_catalog: list[JobEvidenceExcerpt] = Field(default_factory=list)
    skill_groups: list[JobSkillGroup] = Field(default_factory=list)
    skill_group_prompt_version: str | None = None
    skill_group_model_name: str | None = None


class SkillGroupAssessment(_StrictModel):
    skill_group_id: SkillGroupId
    necessity: RequirementNecessity
    minimum_required: Annotated[int, Field(ge=1)]
    matched_skill_count: Annotated[int, Field(ge=0)]
    satisfied: bool
    supported_requirement_ids: list[RequirementId] = Field(default_factory=list)
    direct_requirement_ids: list[RequirementId] = Field(default_factory=list)
    supported_skill_ids: list[BoundedIdentifier] = Field(default_factory=list)
    job_evidence_ids: list[BoundedIdentifier] = Field(default_factory=list)

    @field_validator(
        "supported_requirement_ids",
        "direct_requirement_ids",
        "supported_skill_ids",
        "job_evidence_ids",
    )
    @classmethod
    def unique_group_values(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("技能组裁决中的标识不能重复")
        return values


class SkillCoverageSummary(_StrictModel):
    required_skill_count: Annotated[int, Field(ge=0)] = 0
    required_skill_target_count: Annotated[int, Field(ge=0)] = 0
    required_skill_matched_count: Annotated[int, Field(ge=0)] = 0
    required_skill_effective_matched_count: Annotated[int, Field(ge=0)] = 0
    preferred_skill_count: Annotated[int, Field(ge=0)] = 0
    preferred_skill_target_count: Annotated[int, Field(ge=0)] = 0
    preferred_skill_matched_count: Annotated[int, Field(ge=0)] = 0
    preferred_skill_effective_matched_count: Annotated[int, Field(ge=0)] = 0


class RequirementAssessment(_StrictModel):
    requirement_id: RequirementId
    category: RequirementCategory
    necessity: RequirementNecessity
    statement: BoundedStatement
    verdict: RequirementVerdict
    confidence: Annotated[float, Field(ge=0, le=1)]
    evidence_segment_ids: list[SegmentId] = Field(default_factory=list)
    episode_ids: list[EpisodeId] = Field(default_factory=list)
    claim_ids: list[ClaimId] = Field(default_factory=list)
    proven_facts: list[BoundedStatement] = Field(default_factory=list)
    transfer_reason: BoundedStatement | None = None
    unknowns: list[BoundedStatement] = Field(default_factory=list)
    missing_aspects: list[BoundedStatement] = Field(default_factory=list)
    interview_questions: list[BoundedStatement] = Field(default_factory=list)
    advocate_findings: list[BoundedStatement] = Field(default_factory=list)
    skeptic_concerns: list[BoundedStatement] = Field(default_factory=list)

    @field_validator("evidence_segment_ids", "episode_ids", "claim_ids")
    @classmethod
    def unique_identifiers(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("要求裁决中的证据标识不能重复")
        return values

    @model_validator(mode="after")
    def validate_evidence(self, info: ValidationInfo) -> RequirementAssessment:
        if self.verdict in _SUPPORTED_VERDICTS and (
            not self.episode_ids or not self.evidence_segment_ids
        ):
            raise ValueError("直接胜任、等价或迁移结论必须引用实际经历证据")
        if (
            self.verdict
            in {RequirementVerdict.EQUIVALENT, RequirementVerdict.TRANSFERABLE}
            and not self.transfer_reason
        ):
            raise ValueError("等价或可迁移结论必须说明来源机制和目标差异")
        if self.verdict is RequirementVerdict.CONTRADICTED and (
            not self.episode_ids
            or not self.evidence_segment_ids
            or not self.proven_facts
        ):
            raise ValueError("明确不符合结论必须引用实际经历、原文反证和已证明事实")
        if self.verdict is RequirementVerdict.NO_EVIDENCE and (
            self.proven_facts
            or self.episode_ids
            or self.claim_ids
            or self.evidence_segment_ids
        ):
            raise ValueError("无证据裁决不能同时声称存在已证明事实")
        context = info.context if isinstance(info.context, dict) else {}
        allowed_by_requirement = context.get("requirement_evidence")
        if not isinstance(allowed_by_requirement, Mapping):
            return self
        allowed = allowed_by_requirement.get(self.requirement_id)
        if not isinstance(allowed, Mapping):
            raise ValueError("裁决引用了不存在的岗位要求")
        for key, selected in (
            ("episode_ids", self.episode_ids),
            ("claim_ids", self.claim_ids),
            ("evidence_segment_ids", self.evidence_segment_ids),
        ):
            if not set(selected) <= set(allowed.get(key, [])):
                raise ValueError(f"裁决中的 {key} 引用了本项召回之外的证据")
        segment_by_episode = allowed.get("segments_by_episode", {})
        if self.episode_ids and isinstance(segment_by_episode, Mapping):
            episode_segments = set().union(
                *(set(segment_by_episode.get(item, [])) for item in self.episode_ids)
            )
            if not set(self.evidence_segment_ids) <= episode_segments:
                raise ValueError("裁决证据片段必须属于被引用的候选经历")
        claims_by_episode = allowed.get("claims_by_episode", {})
        if self.claim_ids and isinstance(claims_by_episode, Mapping):
            episode_claims = set().union(
                *(set(claims_by_episode.get(item, [])) for item in self.episode_ids)
            )
            if not set(self.claim_ids) <= episode_claims:
                raise ValueError("裁决能力声明必须属于被引用的候选经历")
        return self


class EvidenceRequirementJudgments(_StrictModel):
    assessments: list[RequirementAssessment]

    @model_validator(mode="after")
    def require_complete_coverage(
        self, info: ValidationInfo
    ) -> EvidenceRequirementJudgments:
        actual = [item.requirement_id for item in self.assessments]
        if len(actual) != len(set(actual)):
            raise ValueError("同一岗位要求不能重复裁决")
        context = info.context if isinstance(info.context, dict) else {}
        expected = context.get("requirement_ids")
        if expected is not None and set(actual) != set(expected):
            raise ValueError("AI 必须逐项覆盖全部岗位要求")
        return self


class _CompactRequirementJudgment(_StrictModel):
    """Small model-only output expanded into the stable public evidence contract."""

    requirement_id: RequirementId
    verdict: RequirementVerdict
    confidence: Annotated[float, Field(ge=0, le=1)]
    episode_id: EpisodeId | None = None
    evidence_segment_id: SegmentId | None = None
    proven_fact: BoundedStatement | None = None
    transfer_reason: BoundedStatement | None = None
    unknown: BoundedStatement | None = None
    interview_question: BoundedStatement | None = None

    @model_validator(mode="after")
    def validate_evidence(self, info: ValidationInfo) -> _CompactRequirementJudgment:
        if self.verdict in _SUPPORTED_VERDICTS and (
            self.episode_id is None
            or self.evidence_segment_id is None
            or self.proven_fact is None
        ):
            raise ValueError("已支持结论必须包含实际经历、证据片段和已证明事实")
        if (
            self.verdict
            in {RequirementVerdict.EQUIVALENT, RequirementVerdict.TRANSFERABLE}
            and self.transfer_reason is None
        ):
            raise ValueError("等价或可迁移结论必须说明来源机制和目标差异")
        if self.verdict is RequirementVerdict.CONTRADICTED and (
            self.episode_id is None
            or self.evidence_segment_id is None
            or self.proven_fact is None
        ):
            raise ValueError("明确不符合必须提供实际经历、原文反证和事实")
        if self.verdict is RequirementVerdict.NO_EVIDENCE and (
            self.episode_id is not None
            or self.evidence_segment_id is not None
            or self.proven_fact is not None
        ):
            raise ValueError("无证据结论不能同时引用经历或声称事实")
        if (self.episode_id is None) != (self.evidence_segment_id is None):
            raise ValueError("经历和证据片段必须成对引用")

        context = info.context if isinstance(info.context, dict) else {}
        allowed_by_requirement = context.get("requirement_evidence")
        if not isinstance(allowed_by_requirement, Mapping):
            return self
        allowed = allowed_by_requirement.get(self.requirement_id)
        if not isinstance(allowed, Mapping):
            raise ValueError("裁决引用了不存在的岗位要求")
        if self.episode_id is not None:
            if self.episode_id not in allowed.get("episode_ids", []):
                raise ValueError("裁决引用了本项召回之外的经历")
            episode_segments = allowed.get("segments_by_episode", {}).get(
                self.episode_id, []
            )
            if self.evidence_segment_id not in episode_segments:
                raise ValueError("证据片段必须属于被引用的候选经历")
        return self


class _CompactRequirementJudgments(_StrictModel):
    assessments: list[_CompactRequirementJudgment]

    @model_validator(mode="after")
    def require_complete_coverage(
        self, info: ValidationInfo
    ) -> _CompactRequirementJudgments:
        actual = [item.requirement_id for item in self.assessments]
        if len(actual) != len(set(actual)):
            raise ValueError("同一岗位要求不能重复裁决")
        context = info.context if isinstance(info.context, dict) else {}
        expected = context.get("requirement_ids")
        if expected is not None and set(actual) != set(expected):
            raise ValueError("AI 必须逐项覆盖提交给模型的岗位要求")
        return self


class _SkillGroupProposal(_StrictModel):
    candidate_id: BoundedIdentifier
    job_evidence_id: BoundedIdentifier
    member_requirement_ids: Annotated[list[RequirementId], Field(min_length=2)]
    minimum_required: Annotated[int, Field(ge=1)]
    rationale: BoundedStatement

    @model_validator(mode="after")
    def validate_candidate_scope(self, info: ValidationInfo) -> _SkillGroupProposal:
        if len(self.member_requirement_ids) != len(set(self.member_requirement_ids)):
            raise ValueError("技能组候选成员不能重复")
        if self.minimum_required > len(self.member_requirement_ids):
            raise ValueError("技能组最低满足数不能超过成员数")
        context = info.context if isinstance(info.context, dict) else {}
        candidates = context.get("skill_group_candidates")
        if not isinstance(candidates, Mapping):
            return self
        candidate = candidates.get(self.candidate_id)
        if not isinstance(candidate, Mapping):
            raise ValueError("技能组引用了不存在的候选子句")
        if candidate.get("job_evidence_id") != self.job_evidence_id:
            raise ValueError("技能组岗位证据与候选子句不一致")
        allowed = candidate.get("allowed_requirement_ids", [])
        if not set(self.member_requirement_ids) <= set(allowed):
            raise ValueError("技能组包含候选子句之外的岗位要求")
        return self


class _SkillGroupProposals(_StrictModel):
    groups: list[_SkillGroupProposal] = Field(default_factory=list)

    @model_validator(mode="after")
    def prevent_overlapping_members(self, info: ValidationInfo) -> _SkillGroupProposals:
        seen: set[str] = set()
        for group in self.groups:
            overlap = seen & set(group.member_requirement_ids)
            if overlap:
                raise ValueError("不同技能组不能重复使用同一岗位要求")
            seen.update(group.member_requirement_ids)
        return self


class EvidenceMatchReport(_StrictModel):
    algorithm_version: str = MATCHING_ALGORITHM_VERSION
    prompt_version: str | None = None
    evaluator: str
    model_name: str | None = None
    job_profile: JobSuccessProfile
    recommendation: InterviewRecommendation
    eligibility: EligibilityVerdict
    assessments: list[RequirementAssessment]
    skill_group_assessments: list[SkillGroupAssessment] = Field(default_factory=list)
    skill_coverage: SkillCoverageSummary | None = None
    strongest_episode_ids: list[EpisodeId] = Field(default_factory=list)
    critical_gaps: list[BoundedStatement] = Field(default_factory=list)
    unknowns: list[BoundedStatement] = Field(default_factory=list)
    interview_questions: list[BoundedStatement] = Field(default_factory=list)
    decision_reasons: list[BoundedStatement] = Field(default_factory=list)
    warnings: list[BoundedStatement] = Field(default_factory=list)
    retrieval_metadata: dict[str, Any] = Field(default_factory=dict)


def _identifier(prefix: str, *parts: str) -> str:
    digest = sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:24]
    return f"{prefix}_{digest}"


def _mechanisms(text: str) -> list[str]:
    value = text.casefold()
    return [
        family
        for family, signals in _MECHANISMS
        if any(signal.casefold() in value for signal in signals)
    ]


def _deduplicate(values: list[str], *, limit: int = 12) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for item in values:
        value = item.strip()[:1000]
        if value and value not in seen:
            result.append(value)
            seen.add(value)
        if len(result) >= limit:
            break
    return result


def _redact(text: str) -> str:
    return _PHONE_PATTERN.sub(
        "[联系方式已脱敏]", _EMAIL_PATTERN.sub("[邮箱已脱敏]", text)
    )


def _redact_structure(value: Any) -> Any:
    if isinstance(value, str):
        return _redact(value)
    if isinstance(value, list):
        return [_redact_structure(item) for item in value]
    if isinstance(value, dict):
        return {key: _redact_structure(item) for key, item in value.items()}
    return value


def _safe_relationship(value: object) -> list[Any]:
    return list(value) if isinstance(value, (list, tuple)) else []


def _skill_requirement_priority(
    *, skill_name: str, weight: float, required: bool
) -> int:
    """Keep role-critical capabilities above generic workplace descriptors."""

    if skill_name.strip() in _GENERAL_COMPETENCY_NAMES:
        return 5
    if required:
        if weight >= 0.85:
            return 1
        if weight >= 0.65:
            return 2
        return 3
    return 3 if weight >= 0.75 else 4


def _skill_name_in_text(skill_name: str, text: str) -> bool:
    name = skill_name.strip()
    if not name:
        return False
    if re.fullmatch(r"[A-Za-z0-9.+#_-]+", name):
        return (
            re.search(
                rf"(?<![A-Za-z0-9+#]){re.escape(name)}(?![A-Za-z0-9+#])",
                text,
                flags=re.I,
            )
            is not None
        )
    return name.casefold() in text.casefold()


def _bounded_job_evidence_excerpt(text: str, skill_names: Sequence[str]) -> str:
    value = text.strip()
    if len(value) <= MAX_JOB_EVIDENCE_TEXT_CHARS:
        return value
    cue_clauses: list[str] = []
    for cue in _SKILL_GROUP_CUE_PATTERN.finditer(value):
        previous = list(_CLAUSE_BOUNDARY_PATTERN.finditer(value, 0, cue.start()))
        start = previous[-1].end() if previous else 0
        following = _CLAUSE_BOUNDARY_PATTERN.search(value, cue.end())
        end = following.start() if following is not None else len(value)
        clause = value[start:end].strip()
        if clause and clause not in cue_clauses:
            cue_clauses.append(clause)
    if cue_clauses:
        return "\n".join(cue_clauses)[:MAX_JOB_EVIDENCE_TEXT_CHARS]
    anchors: list[int] = []
    anchors.extend(
        match.start()
        for name in skill_names
        if name.strip()
        for match in [
            re.search(
                re.escape(name.strip()),
                value,
                flags=re.I,
            )
        ]
        if match is not None
    )
    anchor = min(anchors) if anchors else 0
    start = max(anchor - 400, 0)
    end = min(start + MAX_JOB_EVIDENCE_TEXT_CHARS, len(value))
    start = max(end - MAX_JOB_EVIDENCE_TEXT_CHARS, 0)
    return value[start:end]


def build_job_success_profile(
    job_detail: JobDetailRow,
    *,
    job_evidence_texts: Mapping[str, str] | None = None,
) -> JobSuccessProfile:
    version = job_detail.version
    job_id = str(getattr(job_detail.job, "job_id", version.job_id))
    job_version_id = str(version.job_version_id)
    profile_run_id = _identifier(
        "jprofile", job_version_id, JOB_PROFILE_BUILDER_VERSION
    )
    requirements: list[JobMatchRequirementDraft] = []
    skill_names_by_evidence: dict[str, list[str]] = defaultdict(list)
    definition = getattr(version, "definition", None)
    mission = definition.strip() if isinstance(definition, str) else None
    responsibility_items = _safe_relationship(getattr(version, "responsibilities", []))
    scenario_items = _safe_relationship(getattr(version, "scenarios", []))
    responsibilities = [
        item.content.strip()
        for item in responsibility_items
        if isinstance(getattr(item, "content", None), str) and item.content.strip()
    ]
    scenarios = [
        item.content.strip()
        for item in scenario_items
        if isinstance(getattr(item, "content", None), str) and item.content.strip()
    ]

    def add_requirement(
        *,
        category: RequirementCategory,
        necessity: RequirementNecessity,
        statement: str,
        priority: int,
        skill_id: str | None = None,
        skill_name: str | None = None,
        job_evidence_ids: list[str] | None = None,
        source_key: str | None = None,
    ) -> None:
        bounded = statement.strip()[:1000]
        if not bounded:
            return
        requirements.append(
            JobMatchRequirementDraft(
                requirement_id=_identifier(
                    "requirement",
                    job_version_id,
                    category.value,
                    source_key or bounded,
                ),
                category=category,
                necessity=necessity,
                priority=priority,
                statement=bounded,
                canonical_skill_id=skill_id,
                canonical_skill_name=skill_name,
                job_evidence_ids=job_evidence_ids or [],
                mechanisms=_mechanisms(bounded),
            )
        )

    if mission:
        add_requirement(
            category=RequirementCategory.MISSION,
            necessity=RequirementNecessity.CORE,
            statement=mission,
            priority=1,
            source_key="mission",
        )
    for index, statement in enumerate(responsibilities):
        hard_gate = bool(_HARD_GATE_PATTERN.search(statement))
        add_requirement(
            category=(
                RequirementCategory.ELIGIBILITY
                if hard_gate
                else RequirementCategory.RESPONSIBILITY
            ),
            necessity=(
                RequirementNecessity.HARD_GATE
                if hard_gate
                else RequirementNecessity.CORE
            ),
            statement=statement,
            priority=1 if hard_gate else min(index + 1, 5),
            source_key=str(index),
        )
    for index, statement in enumerate(scenarios):
        add_requirement(
            category=RequirementCategory.SCENARIO,
            necessity=RequirementNecessity.REQUIRED,
            statement=statement,
            priority=min(index + 2, 5),
            source_key=str(index),
        )
    for item in _safe_relationship(getattr(version, "skills", [])):
        skill = getattr(item, "skill", None)
        name = getattr(skill, "name", None)
        skill_name = (
            name if isinstance(name, str) and name.strip() else str(item.skill_id)
        )
        is_required = item.requirement_type == RequirementType.REQUIRED.value
        evidence_ids = [
            evidence.evidence_id
            for evidence in _safe_relationship(getattr(item, "evidences", []))
            if isinstance(getattr(evidence, "evidence_id", None), str)
        ]
        for evidence_id in evidence_ids:
            skill_names_by_evidence[evidence_id].append(skill_name)
        add_requirement(
            category=RequirementCategory.SKILL,
            necessity=(
                RequirementNecessity.REQUIRED
                if is_required
                else RequirementNecessity.PREFERRED
            ),
            statement=f"{'必需' if is_required else '优先'}能力：{skill_name}",
            priority=_skill_requirement_priority(
                skill_name=skill_name,
                weight=float(getattr(item, "weight", 1.0)),
                required=is_required,
            ),
            skill_id=str(item.skill_id),
            skill_name=skill_name,
            job_evidence_ids=evidence_ids,
            source_key=str(item.skill_id),
        )
    evidence_catalog = [
        JobEvidenceExcerpt(
            evidence_id=evidence_id,
            text=_bounded_job_evidence_excerpt(
                evidence_text,
                skill_names_by_evidence.get(evidence_id, []),
            ),
        )
        for evidence_id in sorted(skill_names_by_evidence)
        if isinstance(evidence_text := (job_evidence_texts or {}).get(evidence_id), str)
        and evidence_text.strip()
    ]
    return JobSuccessProfile(
        job_profile_run_id=profile_run_id,
        job_id=job_id,
        job_version_id=job_version_id,
        job_title=str(version.job_name),
        mission=mission,
        core_responsibilities=responsibilities,
        application_scenarios=scenarios,
        requirements=requirements,
        job_evidence_catalog=evidence_catalog,
    )


def _skill_group_candidate_clauses(
    job_profile: JobSuccessProfile,
) -> list[dict[str, Any]]:
    evidence_by_id = {
        item.evidence_id: item.text for item in job_profile.job_evidence_catalog
    }
    skill_requirements = [
        requirement
        for requirement in job_profile.requirements
        if requirement.category is RequirementCategory.SKILL
        and requirement.canonical_skill_id
        and requirement.canonical_skill_name
    ]
    requirements_by_evidence: dict[str, list[JobMatchRequirementDraft]] = defaultdict(
        list
    )
    for requirement in skill_requirements:
        for evidence_id in requirement.job_evidence_ids:
            if evidence_id in evidence_by_id:
                requirements_by_evidence[evidence_id].append(requirement)

    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, tuple[str, ...], str]] = set()
    for evidence_id, requirements in sorted(requirements_by_evidence.items()):
        text = evidence_by_id[evidence_id]
        for cue in _SKILL_GROUP_CUE_PATTERN.finditer(text):
            previous = list(_CLAUSE_BOUNDARY_PATTERN.finditer(text, 0, cue.start()))
            start = previous[-1].end() if previous else 0
            following = _CLAUSE_BOUNDARY_PATTERN.search(text, cue.end())
            end = following.start() if following is not None else len(text)
            clause = text[start:end].strip()
            allowed = [
                requirement
                for requirement in requirements
                if requirement.canonical_skill_name
                and _skill_name_in_text(requirement.canonical_skill_name, clause)
            ]
            if len(allowed) < 2:
                continue
            allowed.sort(key=lambda item: item.requirement_id)
            allowed_ids = tuple(item.requirement_id for item in allowed)
            dedupe_key = (evidence_id, allowed_ids, clause)
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            candidate_id = _identifier(
                "group_candidate",
                evidence_id,
                clause,
                *allowed_ids,
            )
            candidates.append(
                {
                    "candidate_id": candidate_id,
                    "job_evidence_id": evidence_id,
                    "clause": clause,
                    "allowed_requirement_ids": list(allowed_ids),
                    "allowed_skills": [
                        {
                            "requirement_id": requirement.requirement_id,
                            "skill_id": requirement.canonical_skill_id,
                            "skill_name": requirement.canonical_skill_name,
                            "necessity": requirement.necessity.value,
                        }
                        for requirement in allowed
                    ],
                    "necessity_by_requirement": {
                        requirement.requirement_id: requirement.necessity.value
                        for requirement in allowed
                    },
                }
            )
    return candidates


def _build_skill_groups(
    job_profile: JobSuccessProfile,
    proposals: Sequence[_SkillGroupProposal],
) -> list[JobSkillGroup]:
    requirements_by_id = {
        requirement.requirement_id: requirement
        for requirement in job_profile.requirements
    }
    groups: list[JobSkillGroup] = []
    for proposal in proposals:
        members = sorted(
            (
                requirements_by_id[requirement_id]
                for requirement_id in proposal.member_requirement_ids
            ),
            key=lambda item: (
                item.priority,
                item.canonical_skill_name or "",
                item.requirement_id,
            ),
        )
        names = [item.canonical_skill_name or item.statement for item in members]
        skill_ids = [item.canonical_skill_id or item.requirement_id for item in members]
        necessity_rank = {
            RequirementNecessity.HARD_GATE: 0,
            RequirementNecessity.CORE: 1,
            RequirementNecessity.REQUIRED: 2,
            RequirementNecessity.PREFERRED: 3,
            RequirementNecessity.INFORMATIONAL: 4,
        }
        group_necessity = min(
            (item.necessity for item in members),
            key=lambda item: necessity_rank[item],
        )
        groups.append(
            JobSkillGroup(
                skill_group_id=_identifier(
                    "skill_group",
                    job_profile.job_version_id,
                    str(proposal.minimum_required),
                    *sorted(item.requirement_id for item in members),
                ),
                necessity=group_necessity,
                minimum_required=proposal.minimum_required,
                member_requirement_ids=[item.requirement_id for item in members],
                member_skill_ids=skill_ids,
                member_skill_names=names,
                statement=(
                    f"{'、'.join(names)} 中至少满足 {proposal.minimum_required} 项"
                ),
                source_logic=proposal.rationale,
                job_evidence_ids=[proposal.job_evidence_id],
            )
        )
    groups.sort(key=lambda item: item.skill_group_id)
    return groups


def _episode_text(episode: ExperienceEpisode) -> str:
    return " ".join(
        [
            episode.title,
            episode.background or "",
            episode.candidate_role_summary or "",
            *episode.actions,
            *episode.objects,
            *episode.contexts,
            *(item.technology for item in episode.technology_usage),
        ]
    )


def _tokens(value: str) -> set[str]:
    tokens: set[str] = set()
    for item in _TOKEN_PATTERN.findall(value.casefold()):
        tokens.add(item)
        if re.fullmatch(r"[\u4e00-\u9fff]{3,}", item):
            tokens.update(item[index : index + 2] for index in range(len(item) - 1))
    return tokens


def _technology_matches(candidate_technology: str, required_technology: str) -> bool:
    candidate = re.sub(r"\s+", "", candidate_technology).casefold()
    required = re.sub(
        r"\s*([/／、|,，;；])\s*", r"\1", required_technology.strip()
    ).casefold()
    if candidate == re.sub(r"\s+", "", required):
        return True
    terms = re.split(r"\s+", required)
    alternatives = _SKILL_ALTERNATIVE_PATTERN.split(terms[-1])
    if len(alternatives) == 1:
        return False
    qualifier = "".join(terms[:-1])
    return candidate in {f"{qualifier}{alternative}" for alternative in alternatives}


def _episode_relevance(
    requirement: JobMatchRequirementDraft,
    episode: ExperienceEpisode,
) -> int:
    text = _episode_text(episode)
    overlap = len(_tokens(requirement.statement) & _tokens(text))
    shared_mechanisms = len(set(requirement.mechanisms) & set(_mechanisms(text)))
    exact_skill = bool(
        requirement.canonical_skill_name
        and any(
            _technology_matches(item.technology, requirement.canonical_skill_name)
            for item in episode.technology_usage
        )
    )
    quantified_delivery = min(len(episode.scale_facts), 3) if exact_skill else 0
    return (
        overlap
        + shared_mechanisms * 5
        + (10 if exact_skill else 0)
        + quantified_delivery
    )


def _retrieve_requirement_evidence(
    requirement: JobMatchRequirementDraft,
    candidate_profile: CandidateEvidenceProfile,
    source_segments: Mapping[str, str],
    semantic_scores: Mapping[str, float] | None = None,
    semantic_min_score: float = 0.45,
) -> tuple[dict[str, Any], dict[str, Any]]:
    ranked = sorted(
        (
            (
                _episode_relevance(requirement, episode),
                float((semantic_scores or {}).get(episode.episode_id, -1.0)),
                episode,
            )
            for episode in candidate_profile.episodes
        ),
        key=lambda item: (-int(item[0] > 0), -item[0], -item[1], item[2].episode_id),
    )
    maximum_episodes = 1 if requirement.category is RequirementCategory.SKILL else 2
    selected = [
        episode
        for lexical, semantic, episode in ranked
        if lexical > 0 or semantic >= semantic_min_score
    ][:maximum_episodes]
    if not selected and requirement.category is RequirementCategory.MISSION:
        selected = [episode for _, _, episode in ranked[:2]]
    episode_ids = {episode.episode_id for episode in selected}
    requirement_terms = _tokens(requirement.statement)
    claims = []
    for episode in selected:
        candidates = [
            claim
            for claim in candidate_profile.capability_claims
            if claim.episode_id == episode.episode_id
        ]
        candidates.sort(
            key=lambda claim: (
                -len(requirement_terms & _tokens(claim.capability)),
                -claim.depth,
                claim.claim_id,
            )
        )
        claims.extend(candidates[:1])
    evidence_ids = {
        evidence_id
        for episode in selected
        for evidence_id in episode.evidence_segment_ids
    }
    payload = {
        "requirement": requirement.model_dump(mode="json"),
        "episodes": [_compact_episode(requirement, episode) for episode in selected],
        "capability_claims": [_compact_claim(claim) for claim in claims],
        "source_segments": [
            {
                "segment_id": segment_id,
                "text": _redact(source_segments.get(segment_id, ""))[:280],
            }
            for segment_id in sorted(evidence_ids)
        ],
    }
    allowed = {
        "episode_ids": sorted(episode_ids),
        "claim_ids": sorted(claim.claim_id for claim in claims),
        "evidence_segment_ids": sorted(evidence_ids),
        "segments_by_episode": {
            episode.episode_id: list(episode.evidence_segment_ids)
            for episode in selected
        },
        "claims_by_episode": {
            episode.episode_id: [
                claim.claim_id
                for claim in claims
                if claim.episode_id == episode.episode_id
            ]
            for episode in selected
        },
    }
    return payload, allowed


def _compact_episode(
    requirement: JobMatchRequirementDraft, episode: ExperienceEpisode
) -> dict[str, Any]:
    """Keep auditable evidence while bounding repeated per-requirement context."""

    terms = _tokens(requirement.statement)
    ranked_actions = sorted(
        enumerate(episode.actions),
        key=lambda pair: (
            -len(terms & _tokens(pair[1])),
            -bool(re.search(r"\d", pair[1])),
            pair[0],
        ),
    )
    action_indexes = sorted(index for index, _ in ranked_actions[:4])
    expected = requirement.canonical_skill_name
    technologies = list(episode.technology_usage)
    technologies.sort(
        key=lambda item: (
            not bool(expected and _technology_matches(item.technology, expected))
        )
    )
    payload = {
        "episode_id": episode.episode_id,
        "episode_type": episode.episode_type.value,
        "title": episode.title,
        "ownership": episode.ownership.value,
        "evidence_segment_ids": list(episode.evidence_segment_ids),
        "actions": [episode.actions[index][:160] for index in action_indexes],
        "objects": [item[:100] for item in episode.objects[:3]],
        "contexts": [item[:100] for item in episode.contexts[:2]],
        "technology_usage": [
            {
                "technology": item.technology,
                "usage_mode": item.usage_mode.value,
                "evidence_segment_ids": list(item.evidence_segment_ids),
                **(
                    {"usage_action": item.usage_action[:120]}
                    if item.usage_action
                    else {}
                ),
            }
            for item in technologies[:4]
        ],
        "outcomes": [
            {
                "statement": item.statement[:140],
                "evidence_segment_ids": list(item.evidence_segment_ids),
            }
            for item in episode.outcomes[:2]
        ],
        "scale_facts": [
            {
                "statement": item.statement[:140],
                "evidence_segment_ids": list(item.evidence_segment_ids),
            }
            for item in episode.scale_facts[:2]
        ],
        "unknowns": [item[:120] for item in episode.unknowns[:2]],
    }
    if episode.candidate_role_summary:
        payload["candidate_role_summary"] = episode.candidate_role_summary[:160]
    return _redact_structure(payload)


def _compact_claim(claim: Any) -> dict[str, Any]:
    return _redact_structure(
        {
            "claim_id": claim.claim_id,
            "episode_id": claim.episode_id,
            "capability": claim.capability,
            "actions": [item[:100] for item in claim.actions[:2]],
            "ownership": claim.ownership.value,
            "depth": claim.depth,
            "inference_state": claim.inference_state.value,
            "evidence_segment_ids": list(claim.evidence_segment_ids),
        }
    )


def _review_prompt_payload(
    job_profile: JobSuccessProfile, retrieval: list[dict[str, Any]]
) -> dict[str, Any]:
    """Reference shared evidence once instead of copying it into every judgment."""

    episodes: dict[str, dict[str, Any]] = {}
    claims: dict[str, dict[str, Any]] = {}
    segments: dict[str, dict[str, Any]] = {}
    requirements: list[dict[str, Any]] = []

    for item in retrieval:
        episode_refs = []
        for episode in item["episodes"]:
            episode_id = episode["episode_id"]
            existing = episodes.get(episode_id)
            if existing is None:
                episodes[episode_id] = dict(episode)
            else:
                for key in ("actions", "objects", "contexts", "unknowns"):
                    existing[key] = list(
                        dict.fromkeys([*existing.get(key, []), *episode.get(key, [])])
                    )[:10]
                technology_by_name = {
                    value["technology"]: value
                    for value in existing.get("technology_usage", [])
                }
                technology_by_name.update(
                    {
                        value["technology"]: value
                        for value in episode.get("technology_usage", [])
                    }
                )
                existing["technology_usage"] = list(technology_by_name.values())[:8]
            episode_refs.append(
                {
                    "episode_id": episode_id,
                    "evidence_segment_ids": episode["evidence_segment_ids"],
                }
            )

        claim_refs = []
        for claim in item["capability_claims"]:
            claims[claim["claim_id"]] = claim
            claim_refs.append(
                {
                    "claim_id": claim["claim_id"],
                    "episode_id": claim["episode_id"],
                }
            )

        segment_refs = []
        for segment in item["source_segments"]:
            segments[segment["segment_id"]] = segment
            segment_refs.append({"segment_id": segment["segment_id"]})

        requirements.append(
            {
                "requirement": item["requirement"],
                "episodes": episode_refs,
                "capability_claims": claim_refs,
                "source_segments": segment_refs,
            }
        )

    return {
        "job_title": job_profile.job_title,
        "job_mission": job_profile.mission,
        "job_evidence_catalog": [
            item.model_dump(mode="json") for item in job_profile.job_evidence_catalog
        ],
        "skill_groups": [
            item.model_dump(mode="json") for item in job_profile.skill_groups
        ],
        "evidence_catalog": {
            "episodes": list(episodes.values()),
            "capability_claims": list(claims.values()),
            "source_segments": list(segments.values()),
        },
        "requirements": requirements,
    }


def _fallback_assessment(
    requirement: JobMatchRequirementDraft,
    payload: Mapping[str, Any],
    skill_map: Mapping[str, Mapping[str, Any]],
) -> RequirementAssessment:
    episodes = payload.get("episodes", [])
    claims = payload.get("capability_claims", [])
    episode = episodes[0] if isinstance(episodes, list) and episodes else None
    skill = (
        skill_map.get(requirement.canonical_skill_id)
        if requirement.canonical_skill_id
        else None
    )
    if not isinstance(episode, Mapping):
        mentioned = isinstance(skill, Mapping)
        return RequirementAssessment(
            requirement_id=requirement.requirement_id,
            category=requirement.category,
            necessity=requirement.necessity,
            statement=requirement.statement,
            verdict=(
                RequirementVerdict.MENTION_ONLY
                if mentioned
                else RequirementVerdict.NO_EVIDENCE
            ),
            confidence=0.8 if mentioned else 1.0,
            proven_facts=(
                [f"简历技能列表提及 {requirement.canonical_skill_name}"]
                if mentioned
                else []
            ),
            unknowns=["缺少可追溯的项目、实习或工作经历证据"],
            missing_aspects=[requirement.statement],
            interview_questions=[f"请举例说明你如何实际完成：{requirement.statement}"],
            skeptic_concerns=(
                ["技能列表只能证明提及，不能证明实际交付"] if mentioned else []
            ),
        )

    actions = [item for item in episode.get("actions", []) if isinstance(item, str)]
    delivery_actions = [
        item for item in actions if item not in {"参与", "协助", "配合"}
    ]
    technology_usage = episode.get("technology_usage", [])
    exact_usage = next(
        (
            item
            for item in technology_usage
            if isinstance(item, Mapping)
            and isinstance(item.get("technology"), str)
            and requirement.canonical_skill_name
            and _technology_matches(
                item["technology"], requirement.canonical_skill_name
            )
        ),
        None,
    )
    episode_text = " ".join(
        [
            str(episode.get("title", "")),
            *actions,
            *[str(item) for item in episode.get("objects", [])],
            *[str(item) for item in episode.get("contexts", [])],
            *[
                str(item.get("technology", ""))
                for item in technology_usage
                if isinstance(item, Mapping)
            ],
        ]
    )
    common_mechanisms = set(requirement.mechanisms) & set(_mechanisms(episode_text))
    meaningful_overlap = (
        _tokens(requirement.canonical_skill_name or "") & _tokens(episode_text)
    ).difference(_GENERIC_SKILL_TERMS)
    if (
        requirement.category is RequirementCategory.SKILL
        and exact_usage is None
        and not common_mechanisms
        and not meaningful_overlap
    ):
        mentioned = isinstance(skill, Mapping)
        return RequirementAssessment(
            requirement_id=requirement.requirement_id,
            category=requirement.category,
            necessity=requirement.necessity,
            statement=requirement.statement,
            verdict=(
                RequirementVerdict.MENTION_ONLY
                if mentioned
                else RequirementVerdict.NO_EVIDENCE
            ),
            confidence=0.85 if mentioned else 0.95,
            proven_facts=(
                [f"技能列表提及 {requirement.canonical_skill_name}"]
                if mentioned
                else []
            ),
            unknowns=["现有项目和科研材料没有证明目标工具或场景的实际使用"],
            missing_aspects=[requirement.statement],
            interview_questions=[
                f"是否实际使用过 {requirement.canonical_skill_name}？请说明具体项目。"
            ],
        )
    usage_mode = (
        exact_usage.get("usage_mode") if isinstance(exact_usage, Mapping) else None
    )
    used_in_delivery = usage_mode not in {
        None,
        TechnologyUsageMode.MENTIONED.value,
        TechnologyUsageMode.LEARNED.value,
    }
    direct = bool(delivery_actions) and (
        used_in_delivery
        or (
            requirement.category is not RequirementCategory.SKILL
            and len(_tokens(requirement.statement) & _tokens(episode_text)) >= 2
        )
    )
    transferable = bool(delivery_actions and common_mechanisms and not direct)
    if direct:
        verdict = RequirementVerdict.DIRECT
    elif transferable:
        verdict = RequirementVerdict.TRANSFERABLE
    elif actions:
        verdict = RequirementVerdict.POTENTIAL
    else:
        verdict = RequirementVerdict.MENTION_ONLY

    episode_ids = [str(episode["episode_id"])] if verdict in _SUPPORTED_VERDICTS else []
    evidence_ids = (
        list(episode.get("evidence_segment_ids", []))[:3]
        if verdict in _SUPPORTED_VERDICTS
        else []
    )
    claim_ids = (
        [
            str(item["claim_id"])
            for item in claims
            if isinstance(item, Mapping)
            and item.get("episode_id") == episode.get("episode_id")
            and isinstance(item.get("claim_id"), str)
        ][:3]
        if verdict in _SUPPORTED_VERDICTS
        else []
    )
    if direct and isinstance(exact_usage, Mapping):
        technology = exact_usage.get("technology", requirement.canonical_skill_name)
        action = exact_usage.get("usage_action") or actions[0]
        facts = [
            f"在{episode.get('title', '实际经历')}中实际使用 {technology}：{action}"
        ]
    elif actions:
        facts = [f"在{episode.get('title', '实际经历')}中完成：{actions[0]}"]
    else:
        facts = [
            f"材料仅提及{requirement.canonical_skill_name or requirement.statement}"
        ]
    transfer_reason = (
        f"经历体现了{'、'.join(sorted(common_mechanisms))}机制，"
        f"可迁移至目标要求，但目标技术或场景尚需面试确认"
        if transferable
        else None
    )
    unknowns = [item for item in episode.get("unknowns", []) if isinstance(item, str)]
    if not episode.get("scale_facts"):
        unknowns.append("生产规模和业务量未在材料中明确说明")
    missing = [] if direct else [requirement.statement]
    return RequirementAssessment(
        requirement_id=requirement.requirement_id,
        category=requirement.category,
        necessity=requirement.necessity,
        statement=requirement.statement,
        verdict=verdict,
        confidence=0.86 if direct else 0.72 if transferable else 0.6,
        evidence_segment_ids=evidence_ids,
        episode_ids=episode_ids,
        claim_ids=claim_ids,
        proven_facts=facts,
        transfer_reason=transfer_reason,
        unknowns=_deduplicate(unknowns),
        missing_aspects=missing,
        interview_questions=(
            []
            if direct
            else [f"请说明该经历如何迁移到岗位要求：{requirement.statement}"]
        ),
        advocate_findings=facts,
        skeptic_concerns=(
            [] if direct else ["尚需确认目标环境、个人责任范围或工具实操"]
        ),
    )


def _assess_skill_groups(
    job_profile: JobSuccessProfile,
    assessments: Sequence[RequirementAssessment],
) -> list[SkillGroupAssessment]:
    assessments_by_id = {item.requirement_id: item for item in assessments}
    requirements_by_id = {
        item.requirement_id: item for item in job_profile.requirements
    }
    result: list[SkillGroupAssessment] = []
    for group in job_profile.skill_groups:
        supported_ids = [
            requirement_id
            for requirement_id in group.member_requirement_ids
            if assessments_by_id[requirement_id].verdict in _SUPPORTED_VERDICTS
        ]
        direct_ids = [
            requirement_id
            for requirement_id in supported_ids
            if assessments_by_id[requirement_id].verdict
            in {RequirementVerdict.DIRECT, RequirementVerdict.EQUIVALENT}
        ]
        result.append(
            SkillGroupAssessment(
                skill_group_id=group.skill_group_id,
                necessity=group.necessity,
                minimum_required=group.minimum_required,
                matched_skill_count=len(supported_ids),
                satisfied=len(supported_ids) >= group.minimum_required,
                supported_requirement_ids=supported_ids,
                direct_requirement_ids=direct_ids,
                supported_skill_ids=[
                    skill_id
                    for requirement_id in supported_ids
                    if (
                        skill_id := requirements_by_id[
                            requirement_id
                        ].canonical_skill_id
                    )
                    is not None
                ],
                job_evidence_ids=group.job_evidence_ids,
            )
        )
    return result


def _skill_coverage_summary(
    job_profile: JobSuccessProfile,
    assessments: Sequence[RequirementAssessment],
    group_assessments: Sequence[SkillGroupAssessment],
) -> SkillCoverageSummary:
    assessments_by_id = {item.requirement_id: item for item in assessments}
    group_assessments_by_id = {item.skill_group_id: item for item in group_assessments}

    def counts(
        necessity: RequirementNecessity,
    ) -> tuple[int, int, int, int]:
        all_skill_requirements = [
            item
            for item in job_profile.requirements
            if item.category is RequirementCategory.SKILL
        ]
        groups = [
            item for item in job_profile.skill_groups if item.necessity is necessity
        ]
        all_grouped_ids = {
            requirement_id
            for group in job_profile.skill_groups
            for requirement_id in group.member_requirement_ids
        }
        independent = [
            item
            for item in all_skill_requirements
            if item.necessity is necessity
            and item.requirement_id not in all_grouped_ids
        ]
        grouped_requirements = [
            item
            for item in all_skill_requirements
            if any(
                item.requirement_id in group.member_requirement_ids for group in groups
            )
        ]
        requirements = [*independent, *grouped_requirements]
        matched_count = sum(
            assessments_by_id[item.requirement_id].verdict in _SUPPORTED_VERDICTS
            for item in requirements
        )
        effective_matched = sum(
            assessments_by_id[item.requirement_id].verdict in _SUPPORTED_VERDICTS
            for item in independent
        ) + sum(
            min(
                group_assessments_by_id[group.skill_group_id].matched_skill_count,
                group.minimum_required,
            )
            for group in groups
        )
        target_count = len(independent) + sum(
            group.minimum_required for group in groups
        )
        return len(requirements), target_count, matched_count, effective_matched

    required = counts(RequirementNecessity.REQUIRED)
    preferred = counts(RequirementNecessity.PREFERRED)
    return SkillCoverageSummary(
        required_skill_count=required[0],
        required_skill_target_count=required[1],
        required_skill_matched_count=required[2],
        required_skill_effective_matched_count=required[3],
        preferred_skill_count=preferred[0],
        preferred_skill_target_count=preferred[1],
        preferred_skill_matched_count=preferred[2],
        preferred_skill_effective_matched_count=preferred[3],
    )


def _recommendation(
    assessments: list[RequirementAssessment],
    skill_groups: Sequence[JobSkillGroup] = (),
    group_assessments: Sequence[SkillGroupAssessment] = (),
) -> tuple[InterviewRecommendation, EligibilityVerdict, list[str]]:
    gates = [
        item for item in assessments if item.necessity is RequirementNecessity.HARD_GATE
    ]
    if any(item.verdict is RequirementVerdict.CONTRADICTED for item in gates):
        return (
            InterviewRecommendation.INELIGIBLE,
            EligibilityVerdict.FAIL,
            ["材料明确反驳岗位硬性准入要求"],
        )
    eligibility = (
        EligibilityVerdict.UNKNOWN
        if any(item.verdict not in _SUPPORTED_VERDICTS for item in gates)
        else EligibilityVerdict.PASS
    )
    grouped_requirement_ids = {
        requirement_id
        for group in skill_groups
        for requirement_id in group.member_requirement_ids
    }
    core = [
        item
        for item in assessments
        if item.necessity in {RequirementNecessity.CORE, RequirementNecessity.REQUIRED}
        and item.requirement_id not in grouped_requirement_ids
    ]
    core_group_assessments = [
        item
        for item in group_assessments
        if item.necessity in {RequirementNecessity.CORE, RequirementNecessity.REQUIRED}
    ]
    if not core and not core_group_assessments:
        core = assessments
    if not core and not core_group_assessments:
        return (
            InterviewRecommendation.INSUFFICIENT_EVIDENCE,
            eligibility,
            ["岗位版本没有可供核验的职责、场景或技能要求"],
        )
    supported = [item for item in core if item.verdict in _SUPPORTED_VERDICTS]
    direct = [
        item
        for item in supported
        if item.verdict in {RequirementVerdict.DIRECT, RequirementVerdict.EQUIVALENT}
    ]
    supported_group_count = sum(item.satisfied for item in core_group_assessments)
    direct_group_count = sum(
        len(item.direct_requirement_ids) >= item.minimum_required
        for item in core_group_assessments
    )
    core_unit_count = len(core) + len(core_group_assessments)
    if any(item.verdict is RequirementVerdict.CONTRADICTED for item in core):
        return (
            InterviewRecommendation.NOT_RECOMMENDED,
            eligibility,
            ["候选材料与核心职责存在明确矛盾"],
        )
    if len(direct) + direct_group_count == core_unit_count:
        recommendation = InterviewRecommendation.STRONG_INTERVIEW_RECOMMENDATION
        reason = "所有核心职责和必要能力均有直接或等价经历证据"
    elif len(supported) + supported_group_count == core_unit_count:
        recommendation = InterviewRecommendation.INTERVIEW_RECOMMENDATION
        reason = "核心要求均有直接或可迁移经历支撑"
    elif supported or supported_group_count:
        recommendation = InterviewRecommendation.CONDITIONAL_REVIEW
        reason = "部分核心职责有经历证据，其余要求需要定向核实"
    else:
        recommendation = InterviewRecommendation.INSUFFICIENT_EVIDENCE
        reason = "现有材料不足以证明任何核心职责或必要能力的实际交付"
    reasons = [reason]
    if eligibility is EligibilityVerdict.UNKNOWN:
        reasons.append("硬性资质尚未核实；未知不等于不符合")
    return recommendation, eligibility, reasons


def evidence_coverage(assessments: list[RequirementAssessment]) -> float:
    if not assessments:
        return 0.0
    verified = [
        item
        for item in assessments
        if item.verdict
        in {
            RequirementVerdict.DIRECT,
            RequirementVerdict.EQUIVALENT,
            RequirementVerdict.TRANSFERABLE,
        }
    ]
    return len(verified) / len(assessments)


def _expand_compact_judgment(
    judgment: _CompactRequirementJudgment,
    requirement: JobMatchRequirementDraft,
    *,
    context: Mapping[str, Any],
) -> RequirementAssessment:
    supported = judgment.verdict in _SUPPORTED_VERDICTS
    facts = [judgment.proven_fact] if judgment.proven_fact else []
    unknowns = [judgment.unknown] if judgment.unknown else []
    return RequirementAssessment.model_validate(
        {
            "requirement_id": judgment.requirement_id,
            "category": requirement.category,
            "necessity": requirement.necessity,
            "statement": requirement.statement,
            "verdict": judgment.verdict,
            "confidence": judgment.confidence,
            "episode_ids": [judgment.episode_id] if judgment.episode_id else [],
            "evidence_segment_ids": (
                [judgment.evidence_segment_id] if judgment.evidence_segment_id else []
            ),
            "proven_facts": facts,
            "transfer_reason": judgment.transfer_reason,
            "unknowns": unknowns,
            "missing_aspects": [] if supported else [requirement.statement],
            "interview_questions": (
                [judgment.interview_question] if judgment.interview_question else []
            ),
            "advocate_findings": facts,
            "skeptic_concerns": unknowns,
        },
        context=context,
    )


class EvidenceMatchingEngine:
    """Use structured AI in production and a conservative offline evidence fallback."""

    def __init__(
        self,
        runtime: StructuredLLMRuntime | None = None,
        settings: Settings | LLMProfileSettings | None = None,
        embedding_provider: EmbeddingProvider | None = None,
    ) -> None:
        self._runtime = runtime
        self._model_settings: dict[str, Any] = {}
        runtime_retries = getattr(runtime, "max_retries", 0)
        self._retries = (
            runtime_retries
            if isinstance(runtime_retries, int)
            and not isinstance(runtime_retries, bool)
            else 0
        )
        runtime_timeout_value = getattr(runtime, "timeout_seconds", 60.0)
        runtime_timeout = (
            runtime_timeout_value
            if isinstance(runtime_timeout_value, (int, float))
            and not isinstance(runtime_timeout_value, bool)
            else 60.0
        )
        self._timeout_seconds = runtime_timeout * max(self._retries + 1, 1)
        self._embedding_provider = embedding_provider
        self._semantic_mode = (
            str(getattr(settings, "matching_semantic_retrieval_mode", "off"))
            if embedding_provider is not None
            else "off"
        )
        self._semantic_min_score = float(
            getattr(settings, "matching_semantic_min_score", 0.45)
        )
        if runtime is not None and settings is not None:
            profile = resolve_llm_profile(settings, "skill_pair_review")
            self._model_settings = build_llm_model_settings(profile)
            self._retries = profile.max_retries
            self._timeout_seconds = profile.timeout_seconds * max(
                profile.max_retries + 1, 1
            )

    async def _discover_skill_groups(
        self,
        job_profile: JobSuccessProfile,
    ) -> tuple[JobSuccessProfile, str | None]:
        if (
            job_profile.skill_group_prompt_version
            == SKILL_GROUP_DISCOVERY_PROMPT_VERSION
        ):
            return job_profile, None
        candidates = _skill_group_candidate_clauses(job_profile)
        if not candidates:
            return (
                job_profile.model_copy(
                    update={
                        "skill_group_prompt_version": (
                            SKILL_GROUP_DISCOVERY_PROMPT_VERSION
                        )
                    }
                ),
                None,
            )
        if self._runtime is None:
            return job_profile, "runtime_unavailable"
        context = {
            "skill_group_candidates": {
                item["candidate_id"]: item for item in candidates
            }
        }
        prompt_candidates = [
            {
                key: value
                for key, value in item.items()
                if key != "necessity_by_requirement"
            }
            for item in candidates
        ]
        logger.info(
            "Skill group discovery: job={} candidate_clauses={}",
            job_profile.job_id,
            len(prompt_candidates),
        )
        async with asyncio.timeout(self._timeout_seconds):
            output = await self._runtime.run(
                output_type=_SkillGroupProposals,
                instructions=SKILL_GROUP_DISCOVERY_INSTRUCTIONS,
                prompt=render_skill_group_discovery_prompt(
                    {
                        "job_title": job_profile.job_title,
                        "candidate_clauses": prompt_candidates,
                    }
                ),
                validation_context=context,
                retries=self._retries,
                model_settings=self._model_settings,
            )
        proposals = _SkillGroupProposals.model_validate(
            output.output.model_dump(mode="json"),
            context=context,
        )
        return (
            job_profile.model_copy(
                update={
                    "skill_groups": _build_skill_groups(job_profile, proposals.groups),
                    "skill_group_prompt_version": (
                        SKILL_GROUP_DISCOVERY_PROMPT_VERSION
                    ),
                    "skill_group_model_name": output.model_name,
                }
            ),
            None,
        )

    async def evaluate(
        self,
        *,
        job_profile: JobSuccessProfile,
        candidate_profile: CandidateEvidenceProfile,
        source_segments: Mapping[str, str],
        skill_map: Mapping[str, Mapping[str, Any]],
    ) -> EvidenceMatchReport:
        grouping_error: str | None = None
        try:
            job_profile, grouping_error = await self._discover_skill_groups(job_profile)
        except Exception as error:
            grouping_error = type(error).__name__
            logger.warning(
                "Skill group discovery unavailable; keeping individual requirements: {}",
                grouping_error,
            )
        semantic_by_requirement: dict[str, dict[str, float]] = {}
        semantic_error: str | None = None
        if self._semantic_mode != "off" and candidate_profile.episodes:
            try:
                semantic_by_requirement = await _semantic_episode_scores(
                    self._embedding_provider,
                    job_profile.requirements,
                    candidate_profile.episodes,
                )
            except Exception as error:
                semantic_error = type(error).__name__
                logger.warning(
                    "Candidate-private semantic retrieval unavailable; using lexical evidence: {}",
                    semantic_error,
                )
        retrieval: list[dict[str, Any]] = []
        allowed_by_requirement: dict[str, dict[str, Any]] = {}
        deterministic_assessments: dict[str, RequirementAssessment] = {}
        ai_retrieval: list[dict[str, Any]] = []
        grouped_requirement_ids = {
            requirement_id
            for group in job_profile.skill_groups
            for requirement_id in group.member_requirement_ids
        }
        if not candidate_profile.episodes:
            # 没有候选 episode 时 LLM 检索列表为空，所有需求都会走保守兜底并
            # 显示"证据不足"；这里必须显式报警，避免静默降级。
            logger.warning(
                "Candidate evidence profile has no episodes; "
                "every requirement degrades to conservative assessment: job={}",
                job_profile.job_id,
            )
        for requirement in job_profile.requirements:
            payload, allowed = _retrieve_requirement_evidence(
                requirement,
                candidate_profile,
                source_segments,
                semantic_scores=(
                    semantic_by_requirement.get(requirement.requirement_id)
                    if self._semantic_mode == "active"
                    else None
                ),
                semantic_min_score=self._semantic_min_score,
            )
            retrieval.append(payload)
            allowed_by_requirement[requirement.requirement_id] = allowed
            deterministic = _fallback_assessment(requirement, payload, skill_map)
            if not payload["episodes"] or (
                requirement.category is RequirementCategory.SKILL
                and requirement.requirement_id not in grouped_requirement_ids
                and (
                    deterministic.verdict
                    in {
                        RequirementVerdict.DIRECT,
                        RequirementVerdict.MENTION_ONLY,
                        RequirementVerdict.NO_EVIDENCE,
                    }
                    or requirement.canonical_skill_name in _GENERAL_COMPETENCY_NAMES
                )
            ):
                deterministic_assessments[requirement.requirement_id] = deterministic
            else:
                ai_retrieval.append(payload)
        context = {
            "requirement_ids": {
                requirement.requirement_id for requirement in job_profile.requirements
            },
            "requirement_evidence": allowed_by_requirement,
        }
        if self._runtime is not None and ai_retrieval:
            ai_context = {
                "requirement_ids": {
                    item["requirement"]["requirement_id"] for item in ai_retrieval
                },
                "requirement_evidence": allowed_by_requirement,
            }
            logger.info(
                "Evidence matching review: job={} requirements={} ai={} deterministic={}",
                job_profile.job_id,
                len(job_profile.requirements),
                len(ai_retrieval),
                len(deterministic_assessments),
            )
            async with asyncio.timeout(self._timeout_seconds):
                output = await self._runtime.run(
                    output_type=_CompactRequirementJudgments,
                    instructions=EVIDENCE_MATCHING_INSTRUCTIONS,
                    prompt=render_evidence_matching_prompt(
                        _review_prompt_payload(job_profile, ai_retrieval)
                    ),
                    validation_context=ai_context,
                    retries=self._retries,
                    model_settings=self._model_settings,
                )
            compact_judgments = _CompactRequirementJudgments.model_validate(
                output.output.model_dump(mode="json"), context=ai_context
            )
            requirements_by_id = {
                item.requirement_id: item for item in job_profile.requirements
            }
            ai_judgments = [
                _expand_compact_judgment(
                    judgment,
                    requirements_by_id[judgment.requirement_id],
                    context=ai_context,
                )
                for judgment in compact_judgments.assessments
            ]
            combined = {
                **deterministic_assessments,
                **{item.requirement_id: item for item in ai_judgments},
            }
            judgments = EvidenceRequirementJudgments.model_validate(
                {
                    "assessments": [
                        combined[item.requirement_id].model_dump(mode="json")
                        for item in job_profile.requirements
                    ]
                },
                context=context,
            )
            evaluator = "structured_llm"
            model_name = output.model_name
            prompt_version = EVIDENCE_MATCHING_PROMPT_VERSION
        else:
            judgments = EvidenceRequirementJudgments.model_validate(
                {
                    "assessments": [
                        _fallback_assessment(
                            requirement, payload, skill_map
                        ).model_dump(mode="json")
                        for requirement, payload in zip(
                            job_profile.requirements, retrieval, strict=True
                        )
                    ]
                },
                context=context,
            )
            evaluator = "conservative_evidence_fallback"
            model_name = None
            prompt_version = None
        skill_group_assessments = _assess_skill_groups(
            job_profile, judgments.assessments
        )
        skill_coverage = _skill_coverage_summary(
            job_profile,
            judgments.assessments,
            skill_group_assessments,
        )
        recommendation, eligibility, reasons = _recommendation(
            judgments.assessments,
            job_profile.skill_groups,
            skill_group_assessments,
        )
        requirements_by_id = {
            requirement.requirement_id: requirement
            for requirement in job_profile.requirements
        }
        category_order = {
            RequirementCategory.ELIGIBILITY: 0,
            RequirementCategory.RESPONSIBILITY: 1,
            RequirementCategory.MISSION: 2,
            RequirementCategory.SCENARIO: 3,
            RequirementCategory.SKILL: 4,
            RequirementCategory.CAPABILITY: 5,
        }
        group_by_requirement = {
            requirement_id: group
            for group in job_profile.skill_groups
            for requirement_id in group.member_requirement_ids
        }
        group_assessments_by_id = {
            item.skill_group_id: item for item in skill_group_assessments
        }
        decision_source = [
            assessment
            for assessment in judgments.assessments
            if assessment.requirement_id not in group_by_requirement
        ]
        for group in job_profile.skill_groups:
            group_assessment = group_assessments_by_id[group.skill_group_id]
            if group_assessment.satisfied:
                decision_source.extend(
                    assessment
                    for assessment in judgments.assessments
                    if assessment.requirement_id
                    in group_assessment.supported_requirement_ids
                )
        decision_assessments = sorted(
            decision_source,
            key=lambda assessment: (
                assessment.necessity is not RequirementNecessity.HARD_GATE,
                requirements_by_id[assessment.requirement_id].priority,
                category_order[assessment.category],
                assessment.statement,
            ),
        )
        episode_strength: dict[str, int] = defaultdict(int)
        for item in judgments.assessments:
            if item.verdict in _SUPPORTED_VERDICTS:
                for episode_id in item.episode_ids:
                    episode_strength[episode_id] += 1
        critical_ranked: list[tuple[int, int, str]] = [
            (
                requirements_by_id[item.requirement_id].priority,
                category_order[item.category],
                item.statement,
            )
            for item in decision_assessments
            if item.necessity
            in {
                RequirementNecessity.HARD_GATE,
                RequirementNecessity.CORE,
                RequirementNecessity.REQUIRED,
            }
            and item.verdict not in _SUPPORTED_VERDICTS
        ]
        group_questions: list[str] = []
        for group in job_profile.skill_groups:
            group_assessment = group_assessments_by_id[group.skill_group_id]
            if group_assessment.satisfied or group.necessity not in {
                RequirementNecessity.HARD_GATE,
                RequirementNecessity.CORE,
                RequirementNecessity.REQUIRED,
            }:
                continue
            priority = min(
                requirements_by_id[requirement_id].priority
                for requirement_id in group.member_requirement_ids
            )
            critical_ranked.append(
                (priority, category_order[RequirementCategory.SKILL], group.statement)
            )
            group_questions.append(
                f"请举例说明你在{'、'.join(group.member_skill_names)}中实际使用过哪些技能；"
                f"该岗位至少要求 {group.minimum_required} 项。"
            )
        critical = [
            statement
            for _, _, statement in sorted(
                critical_ranked,
                key=lambda item: (item[0], item[1], item[2]),
            )
        ]
        return EvidenceMatchReport(
            evaluator=evaluator,
            model_name=model_name,
            prompt_version=prompt_version,
            job_profile=job_profile,
            recommendation=recommendation,
            eligibility=eligibility,
            assessments=judgments.assessments,
            skill_group_assessments=skill_group_assessments,
            skill_coverage=skill_coverage,
            strongest_episode_ids=sorted(
                episode_strength,
                key=lambda item: (-episode_strength[item], item),
            )[:5],
            critical_gaps=_deduplicate(critical),
            unknowns=_deduplicate(
                [unknown for item in decision_assessments for unknown in item.unknowns]
            ),
            interview_questions=_deduplicate(
                [
                    question
                    for item in decision_assessments
                    for question in item.interview_questions
                ]
                + group_questions
            ),
            decision_reasons=reasons,
            warnings=(
                ["未启用结构化 AI 裁决；结果仅包含可直接验证的保守证据"]
                if self._runtime is None
                else []
            )
            + (
                ["技能选择关系识别不可用，已保守地按独立要求处理"]
                if grouping_error is not None
                else []
            )
            + (
                ["候选证据语义召回不可用，已降级为词法召回"]
                if semantic_error is not None
                else []
            ),
            retrieval_metadata={
                "candidate_evidence_scope": "private_in_memory",
                "semantic_mode": self._semantic_mode,
                "semantic_available": bool(semantic_by_requirement),
                "semantic_error": semantic_error,
                "semantic_authority": "candidate_recall_only",
                "skill_group_candidate_count": len(
                    _skill_group_candidate_clauses(job_profile)
                ),
                "skill_group_count": len(job_profile.skill_groups),
                "skill_group_error": grouping_error,
            },
        )


async def _semantic_episode_scores(
    provider: EmbeddingProvider | None,
    requirements: Sequence[JobMatchRequirementDraft],
    episodes: Sequence[ExperienceEpisode],
) -> dict[str, dict[str, float]]:
    if provider is None or not requirements or not episodes:
        return {}
    query_vectors = await embed_queries(
        provider,
        [
            " ".join(
                value
                for value in (
                    requirement.statement,
                    requirement.canonical_skill_name or "",
                    " ".join(requirement.mechanisms),
                )
                if value
            )
            for requirement in requirements
        ],
    )
    document_vectors = await embed_documents(
        provider,
        [_episode_text(episode) for episode in episodes],
    )
    if len(query_vectors) != len(requirements) or len(document_vectors) != len(
        episodes
    ):
        raise ValueError("candidate evidence embedding batch mismatch")
    return {
        requirement.requirement_id: {
            episode.episode_id: sum(
                left * right
                for left, right in zip(query_vector, document_vector, strict=True)
            )
            for episode, document_vector in zip(
                episodes,
                document_vectors,
                strict=True,
            )
        }
        for requirement, query_vector in zip(
            requirements,
            query_vectors,
            strict=True,
        )
    }


__all__ = [
    "EvidenceMatchReport",
    "EvidenceMatchingEngine",
    "EvidenceRequirementJudgments",
    "JOB_PROFILE_BUILDER_VERSION",
    "JobEvidenceExcerpt",
    "JobMatchRequirementDraft",
    "JobSkillGroup",
    "JobSuccessProfile",
    "MATCHING_ALGORITHM_VERSION",
    "RequirementAssessment",
    "SkillCoverageSummary",
    "SkillGroupAssessment",
    "build_job_success_profile",
    "evidence_coverage",
]
