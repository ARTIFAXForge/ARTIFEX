"""Evidence-bounded reconstruction of candidate work and project experience."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from enum import StrEnum
from hashlib import sha256
import re
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)


CANDIDATE_EVIDENCE_SCHEMA_VERSION = "1.0.0"
CANDIDATE_EVIDENCE_BUILDER_VERSION = "candidate-evidence/1.0.0"

EvidenceSegmentId = Annotated[str, StringConstraints(pattern=r"^seg_[a-f0-9]{16}$")]
BoundedText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
]
BoundedName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)
]


class ExperienceEpisodeType(StrEnum):
    WORK = "work"
    INTERNSHIP = "internship"
    PROJECT = "project"
    RESEARCH = "research"
    COMPETITION = "competition"
    OPEN_SOURCE = "open_source"
    FREELANCE = "freelance"
    ACADEMIC_COURSE = "academic_course"


class ExperienceOwnership(StrEnum):
    UNKNOWN = "unknown"
    OBSERVER = "observer"
    CONTRIBUTOR = "contributor"
    INDEPENDENT_CONTRIBUTOR = "independent_contributor"
    MODULE_OWNER = "module_owner"
    SYSTEM_OWNER = "system_owner"
    TECHNICAL_LEAD = "technical_lead"


class TechnologyUsageMode(StrEnum):
    MENTIONED = "mentioned"
    LEARNED = "learned"
    USED = "used"
    CONFIGURED = "configured"
    IMPLEMENTED_WITH = "implemented_with"
    INTEGRATED = "integrated"
    DESIGNED = "designed"
    OPTIMIZED = "optimized"
    OPERATED = "operated"
    TROUBLESHOT = "troubleshot"
    LED = "led"


class CapabilityInferenceState(StrEnum):
    STRONGLY_SUPPORTED = "strongly_supported"
    SUPPORTED = "supported"
    PLAUSIBLE = "plausible"
    UNKNOWN = "unknown"


class _EvidenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _validate_evidence(
    values: list[str],
    info: ValidationInfo,
) -> list[str]:
    if len(values) != len(set(values)):
        raise ValueError("证据片段编号不能重复")
    context = info.context if isinstance(info.context, dict) else {}
    allowed = context.get("evidence_segment_ids")
    if allowed is not None and not set(values) <= set(allowed):
        raise ValueError("经历或能力声明引用了简历之外的证据片段")
    return values


class TechnologyUsage(_EvidenceModel):
    technology: BoundedName
    usage_action: BoundedText | None = None
    usage_object: BoundedText | None = None
    usage_purpose: BoundedText | None = None
    usage_mode: TechnologyUsageMode = TechnologyUsageMode.MENTIONED
    evidence_segment_ids: Annotated[list[EvidenceSegmentId], Field(min_length=1)]

    @field_validator("evidence_segment_ids")
    @classmethod
    def validate_evidence(cls, values: list[str], info: ValidationInfo) -> list[str]:
        return _validate_evidence(values, info)


class EvidenceBackedFact(_EvidenceModel):
    statement: BoundedText
    evidence_segment_ids: Annotated[list[EvidenceSegmentId], Field(min_length=1)]

    @field_validator("evidence_segment_ids")
    @classmethod
    def validate_evidence(cls, values: list[str], info: ValidationInfo) -> list[str]:
        return _validate_evidence(values, info)


class ExperienceEpisodeDraft(_EvidenceModel):
    """A model-local key is not a persistent business identifier."""

    episode_key: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=80,
            pattern=r"^[A-Za-z0-9_-]+$",
        ),
    ]
    episode_type: ExperienceEpisodeType
    title: BoundedName
    organization: BoundedName | None = None
    role: BoundedName | None = None
    start_date: BoundedName | None = None
    end_date: BoundedName | None = None
    background: BoundedText | None = None
    candidate_role_summary: BoundedText | None = None
    actions: list[BoundedText] = Field(default_factory=list, max_length=30)
    objects: list[BoundedText] = Field(default_factory=list, max_length=30)
    technology_usage: list[TechnologyUsage] = Field(default_factory=list, max_length=30)
    contexts: list[BoundedText] = Field(default_factory=list, max_length=30)
    constraints: list[BoundedText] = Field(default_factory=list, max_length=30)
    outcomes: list[EvidenceBackedFact] = Field(default_factory=list, max_length=30)
    scale_facts: list[EvidenceBackedFact] = Field(default_factory=list, max_length=30)
    ownership: ExperienceOwnership = ExperienceOwnership.UNKNOWN
    verification_state: Literal[
        "self_reported", "document_supported", "externally_verified"
    ] = "document_supported"
    evidence_segment_ids: Annotated[list[EvidenceSegmentId], Field(min_length=1)]
    unknowns: list[BoundedText] = Field(default_factory=list, max_length=30)

    @field_validator("evidence_segment_ids")
    @classmethod
    def validate_evidence(cls, values: list[str], info: ValidationInfo) -> list[str]:
        return _validate_evidence(values, info)

    @model_validator(mode="after")
    def validate_child_evidence(self) -> ExperienceEpisodeDraft:
        allowed = set(self.evidence_segment_ids)
        for item in [*self.technology_usage, *self.outcomes, *self.scale_facts]:
            if not set(item.evidence_segment_ids) <= allowed:
                raise ValueError("经历的技术、结果和规模必须引用该经历自身的证据")
        if (
            self.ownership
            in {
                ExperienceOwnership.MODULE_OWNER,
                ExperienceOwnership.SYSTEM_OWNER,
                ExperienceOwnership.TECHNICAL_LEAD,
            }
            and not self.actions
        ):
            raise ValueError("高级责任判断必须有候选人实际动作证据")
        return self


class CapabilityClaimDraft(_EvidenceModel):
    episode_key: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    capability: BoundedName
    actions: list[BoundedText] = Field(default_factory=list, max_length=20)
    objects: list[BoundedText] = Field(default_factory=list, max_length=20)
    methods: list[BoundedText] = Field(default_factory=list, max_length=20)
    contexts: list[BoundedText] = Field(default_factory=list, max_length=20)
    outcomes: list[BoundedText] = Field(default_factory=list, max_length=20)
    ownership: ExperienceOwnership = ExperienceOwnership.UNKNOWN
    depth: Annotated[int, Field(ge=0, le=5)] = 0
    inference_state: CapabilityInferenceState = CapabilityInferenceState.UNKNOWN
    evidence_segment_ids: Annotated[list[EvidenceSegmentId], Field(min_length=1)]

    @field_validator("evidence_segment_ids")
    @classmethod
    def validate_evidence(cls, values: list[str], info: ValidationInfo) -> list[str]:
        return _validate_evidence(values, info)

    @model_validator(mode="after")
    def prevent_unsupported_seniority(self) -> CapabilityClaimDraft:
        if (
            self.inference_state
            in {
                CapabilityInferenceState.STRONGLY_SUPPORTED,
                CapabilityInferenceState.SUPPORTED,
            }
            and not self.actions
        ):
            raise ValueError("已支持的能力声明必须包含候选人实际动作")
        if self.depth >= 4 and self.ownership not in {
            ExperienceOwnership.MODULE_OWNER,
            ExperienceOwnership.SYSTEM_OWNER,
            ExperienceOwnership.TECHNICAL_LEAD,
        }:
            raise ValueError("高级能力深度不能由参与或仅提及推断")
        if self.ownership == ExperienceOwnership.OBSERVER and self.depth > 1:
            raise ValueError("观察或学习经历不能证明实际交付深度")
        return self


class ExperienceEpisode(ExperienceEpisodeDraft):
    episode_id: Annotated[str, StringConstraints(pattern=r"^episode_[a-f0-9]{24}$")]


class CapabilityClaim(CapabilityClaimDraft):
    claim_id: Annotated[str, StringConstraints(pattern=r"^claim_[a-f0-9]{24}$")]
    episode_id: Annotated[str, StringConstraints(pattern=r"^episode_[a-f0-9]{24}$")]


class CandidateEvidenceProfile(_EvidenceModel):
    schema_version: Literal["1.0.0"] = CANDIDATE_EVIDENCE_SCHEMA_VERSION
    builder_version: Literal["candidate-evidence/1.0.0"] = (
        CANDIDATE_EVIDENCE_BUILDER_VERSION
    )
    episodes: list[ExperienceEpisode] = Field(default_factory=list)
    capability_claims: list[CapabilityClaim] = Field(default_factory=list)
    warnings: list[BoundedText] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_episode_links(self) -> CandidateEvidenceProfile:
        keys = {episode.episode_key for episode in self.episodes}
        episode_ids = {episode.episode_id for episode in self.episodes}
        if len(keys) != len(self.episodes) or len(episode_ids) != len(self.episodes):
            raise ValueError("经历标识不能重复")
        claim_ids = {claim.claim_id for claim in self.capability_claims}
        if len(claim_ids) != len(self.capability_claims):
            raise ValueError("能力声明标识不能重复")
        evidence_by_episode = {
            episode.episode_id: set(episode.evidence_segment_ids)
            for episode in self.episodes
        }
        for claim in self.capability_claims:
            if claim.episode_key not in keys or claim.episode_id not in episode_ids:
                raise ValueError("能力声明必须绑定实际存在的候选经历")
            if (
                not set(claim.evidence_segment_ids)
                <= evidence_by_episode[claim.episode_id]
            ):
                raise ValueError("能力声明只能引用所属经历证据")
        return self


_ACTION_PATTERN = re.compile(
    r"主导|设计|架构|实现|开发|构建|搭建|部署|维护|优化|排查|修复|"
    r"集成|监控|测试|交付|负责|协助|参与|研究|分析|协调|推进|"
    r"implement(?:ed)?|design(?:ed)?|develop(?:ed)?|deploy(?:ed)?|"
    r"optimi[sz](?:e|ed)|operat(?:e|ed)|integrat(?:e|ed)",
    flags=re.IGNORECASE,
)
_TEAM_ATTRIBUTION_PATTERN = re.compile(
    r"(?:团队|项目组|部门|公司|我们)(?:共同|整体|已经|负责|采用|使用|实现|完成|交付|建设)"
)
_PERSONAL_ATTRIBUTION_PATTERN = re.compile(
    r"(?:本人|个人|我(?:负责|主导|实现|开发)|独立|自己)"
)
_PARTICIPATION_ONLY_ACTIONS = frozenset({"参与", "协助", "配合"})
_METRIC_PATTERN = re.compile(
    r"(?:\d+(?:\.\d+)?\s*(?:%|QPS|TPS|ms|毫秒|秒|分钟|小时|天|万|亿|"
    r"GB|TB|用户|请求|任务|节点|实例|人))",
    flags=re.IGNORECASE,
)
_CONTEXT_SIGNALS = (
    "生产环境",
    "高并发",
    "异步",
    "多租户",
    "分布式",
    "可靠性",
    "容灾",
    "监控",
    "金融",
    "医疗",
    "教育",
    "电商",
    "大模型",
    "GPU",
    "CI/CD",
)
_CAPABILITY_FAMILIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "可靠异步任务处理",
        (
            "异步",
            "worker",
            "任务队列",
            "消息队列",
            "celery",
            "skip locked",
            "lease",
            "租约",
            "重试",
            "故障恢复",
        ),
    ),
    (
        "服务部署与可观测性",
        ("部署", "监控", "告警", "docker", "kubernetes", "prometheus", "运维"),
    ),
    (
        "后端服务与接口交付",
        ("后端", "api", "fastapi", "django", "spring", "接口", "服务"),
    ),
    (
        "数据处理与数据库工程",
        ("postgresql", "mysql", "sql", "数据", "事务", "索引", "etl"),
    ),
    (
        "大模型应用与推理编排",
        ("llm", "大模型", "rag", "langgraph", "推理", "embedding", "模型"),
    ),
)


def _deduplicate(values: Iterable[str], *, limit: int = 30) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        normalized = value.strip()
        if not normalized or normalized in seen:
            continue
        result.append(normalized[:1000])
        seen.add(normalized)
        if len(result) >= limit:
            break
    return result


def _stable_id(prefix: str, *parts: str) -> str:
    digest = sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:24]
    return f"{prefix}_{digest}"


def _text(value: object, *, maximum: int = 1000) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    return normalized[:maximum] if normalized else None


def _experience_text(experience: Mapping[str, Any]) -> str:
    fields: list[str] = []
    for key in (
        "name",
        "title",
        "project_name",
        "role",
        "description",
        "summary",
        "responsibilities",
        "achievements",
        "content",
    ):
        value = experience.get(key)
        if isinstance(value, str):
            fields.append(value)
        elif isinstance(value, list):
            fields.extend(item for item in value if isinstance(item, str))
    return " ".join(fields)


def _candidate_actions(text: str) -> list[str]:
    """Keep team-only accomplishments from becoming personal delivery actions."""

    actions: list[str] = []
    for clause in re.split(r"[，。；;\n]", text):
        if _TEAM_ATTRIBUTION_PATTERN.search(
            clause
        ) and not _PERSONAL_ATTRIBUTION_PATTERN.search(clause):
            continue
        actions.extend(match.group(0) for match in _ACTION_PATTERN.finditer(clause))
    return _deduplicate(actions)


def _technology_is_team_attributed(text: str, technology: str) -> bool:
    matching_clauses = [
        clause
        for clause in re.split(r"[，。；;\n]", text)
        if technology.casefold() in clause.casefold()
    ]
    return bool(matching_clauses) and all(
        _TEAM_ATTRIBUTION_PATTERN.search(clause)
        and not _PERSONAL_ATTRIBUTION_PATTERN.search(clause)
        for clause in matching_clauses
    )


def _ownership(text: str, actions: list[str]) -> ExperienceOwnership:
    if not actions:
        return ExperienceOwnership.UNKNOWN
    if re.search(r"(?:技术负责人|带领团队|主导整体|技术决策)", text):
        return ExperienceOwnership.TECHNICAL_LEAD
    if re.search(r"(?:负责整体架构|主导系统设计|系统负责人)", text):
        return ExperienceOwnership.SYSTEM_OWNER
    if re.search(
        r"(?:独立负责|负责[^，。；\n]{0,20}模块|主导[^，。；\n]{0,20}模块)", text
    ):
        return ExperienceOwnership.MODULE_OWNER
    if re.search(r"(?:独立完成|独立设计|独立实现|独立开发)", text):
        return ExperienceOwnership.INDEPENDENT_CONTRIBUTOR
    if re.search(r"(?:参与|协助|配合)", text):
        return ExperienceOwnership.CONTRIBUTOR
    if re.search(r"(?:学习|了解|接触)", text) and not re.search(
        r"(?:实现|开发|设计|部署|交付)", text
    ):
        return ExperienceOwnership.OBSERVER
    return ExperienceOwnership.INDEPENDENT_CONTRIBUTOR


def _usage_mode(text: str, technology: str) -> TechnologyUsageMode:
    pattern = re.compile(
        rf".{{0,45}}{re.escape(technology)}.{{0,60}}", flags=re.IGNORECASE
    )
    match = pattern.search(text)
    context = match.group(0) if match is not None else text
    if re.search(r"主导|架构决策", context):
        return TechnologyUsageMode.LED
    if re.search(r"优化|调优|性能", context):
        return TechnologyUsageMode.OPTIMIZED
    if re.search(r"排查|修复|故障", context):
        return TechnologyUsageMode.TROUBLESHOT
    if re.search(r"设计|架构", context):
        return TechnologyUsageMode.DESIGNED
    if re.search(r"部署|运维|监控", context):
        return TechnologyUsageMode.OPERATED
    if re.search(r"集成|对接", context):
        return TechnologyUsageMode.INTEGRATED
    if re.search(r"实现|开发|构建|搭建", context):
        return TechnologyUsageMode.IMPLEMENTED_WITH
    if re.search(r"配置", context):
        return TechnologyUsageMode.CONFIGURED
    if re.search(r"使用|应用", context):
        return TechnologyUsageMode.USED
    if re.search(r"学习|了解", context):
        return TechnologyUsageMode.LEARNED
    return TechnologyUsageMode.MENTIONED


def _segments_mentioning_experience(
    experience_text: str,
    segments: list[Mapping[str, Any]],
) -> list[str]:
    if not experience_text:
        return []
    tokens = re.findall(
        r"[A-Za-z][A-Za-z0-9+#.-]{2,}|[\u4e00-\u9fff]{2,}", experience_text
    )
    return [
        str(segment["segment_id"])
        for segment in segments
        if any(
            token.casefold() in str(segment.get("text", "")).casefold()
            for token in tokens
        )
    ]


def _build_fallback_episode(
    *,
    index: int,
    episode_type: ExperienceEpisodeType,
    experience: Mapping[str, Any],
    segments: list[Mapping[str, Any]],
    skills: list[Mapping[str, Any]],
    reserved_segment_ids: frozenset[str] = frozenset(),
) -> ExperienceEpisodeDraft | None:
    explicit_ids = experience.get("evidence_segment_ids")
    valid_by_id = {
        str(segment["segment_id"]): segment
        for segment in segments
        if isinstance(segment.get("segment_id"), str)
        and isinstance(segment.get("text"), str)
    }
    evidence_ids = [
        item
        for item in explicit_ids or []
        if isinstance(item, str) and item in valid_by_id
    ]
    expected_section = (
        "project_experience"
        if episode_type == ExperienceEpisodeType.PROJECT
        else "work_experience"
    )
    # 已被其他经历（携带的原始 episode）占用的段落不能再绑定给新经历。
    available = [
        segment
        for segment in segments
        if str(segment.get("segment_id")) not in reserved_segment_ids
    ]
    experience_text = _experience_text(experience)
    if not evidence_ids:
        section_segments = [
            segment
            for segment in available
            if segment.get("section") == expected_section
        ]
        evidence_ids = _segments_mentioning_experience(
            experience_text, section_segments
        )
        if not evidence_ids and len(section_segments) == 1:
            evidence_ids = [str(section_segments[0]["segment_id"])]
        if not evidence_ids:
            # 清洗结果可能把段落标错 section（例如项目段落在 education 下），
            # 全段落兜底检索仍好于丢弃这条经历。
            evidence_ids = _segments_mentioning_experience(experience_text, available)
    evidence_ids = list(dict.fromkeys(evidence_ids))
    if not evidence_ids:
        return None

    text = " ".join(str(valid_by_id[item]["text"]) for item in evidence_ids)
    combined = "，".join(item for item in (experience_text, text) if item)
    actions = _candidate_actions(combined)
    inferred_type = episode_type
    if episode_type == ExperienceEpisodeType.WORK and "实习" in combined:
        inferred_type = ExperienceEpisodeType.INTERNSHIP
    title = (
        _text(experience.get("name"), maximum=300)
        or _text(experience.get("title"), maximum=300)
        or _text(experience.get("project_name"), maximum=300)
        or _text(experience.get("role"), maximum=300)
        or text[:100]
    )
    ownership = _ownership(combined, actions)
    usages: list[TechnologyUsage] = []
    for skill in skills:
        name = _text(skill.get("name") or skill.get("extracted_name"), maximum=300)
        skill_ids = {
            value
            for value in skill.get("evidence_segment_ids", [])
            if isinstance(value, str)
        }
        relevant = [item for item in evidence_ids if item in skill_ids]
        if not name or not relevant:
            continue
        team_attributed = _technology_is_team_attributed(combined, name)
        usages.append(
            TechnologyUsage(
                technology=name,
                usage_action=actions[0] if actions and not team_attributed else None,
                usage_object=title,
                usage_mode=(
                    TechnologyUsageMode.MENTIONED
                    if team_attributed
                    else _usage_mode(combined, name)
                ),
                evidence_segment_ids=relevant,
            )
        )

    scale_facts: list[EvidenceBackedFact] = []
    for evidence_id in evidence_ids:
        evidence_text = str(valid_by_id[evidence_id]["text"])
        for metric in _METRIC_PATTERN.findall(evidence_text):
            scale_facts.append(
                EvidenceBackedFact(
                    statement=metric.strip(), evidence_segment_ids=[evidence_id]
                )
            )
    outcomes: list[EvidenceBackedFact] = []
    for evidence_id in evidence_ids:
        evidence_text = str(valid_by_id[evidence_id]["text"])
        if re.search(
            r"(?:提升|降低|减少|节省|上线|交付|恢复|解决|支持)", evidence_text
        ):
            outcomes.append(
                EvidenceBackedFact(
                    statement=evidence_text[:500], evidence_segment_ids=[evidence_id]
                )
            )
    unknowns = []
    if not scale_facts:
        unknowns.append("实际生产规模未在原文中说明")
    if ownership == ExperienceOwnership.UNKNOWN:
        unknowns.append("候选人的实际责任范围未说明")
    if any(
        _technology_is_team_attributed(combined, item.technology) for item in usages
    ):
        unknowns.append("团队成果与候选人个人实际贡献尚未区分")

    return ExperienceEpisodeDraft(
        episode_key=f"{inferred_type.value}_{index}",
        episode_type=inferred_type,
        title=title,
        organization=_text(
            experience.get("organization") or experience.get("company"), maximum=300
        ),
        role=_text(experience.get("role") or experience.get("position"), maximum=300),
        start_date=_text(
            experience.get("start_date") or experience.get("start"), maximum=300
        ),
        end_date=_text(
            experience.get("end_date") or experience.get("end"), maximum=300
        ),
        background=_text(experience.get("background") or experience.get("description")),
        candidate_role_summary=_text(
            experience.get("candidate_role_summary") or experience.get("responsibility")
        ),
        actions=actions,
        objects=[title],
        technology_usage=usages,
        contexts=[
            signal
            for signal in _CONTEXT_SIGNALS
            if signal.casefold() in combined.casefold()
        ],
        outcomes=outcomes,
        scale_facts=scale_facts,
        ownership=ownership,
        evidence_segment_ids=evidence_ids,
        unknowns=unknowns,
    )


def _derive_claims(
    episodes: list[ExperienceEpisodeDraft],
) -> list[CapabilityClaimDraft]:
    claims: list[CapabilityClaimDraft] = []
    for episode in episodes:
        delivery_actions = [
            action
            for action in episode.actions
            if action not in _PARTICIPATION_ONLY_ACTIONS
        ]
        if not delivery_actions:
            continue
        text = " ".join(
            [
                episode.title,
                episode.background or "",
                episode.candidate_role_summary or "",
                *episode.actions,
                *episode.objects,
                *episode.contexts,
                *(item.technology for item in episode.technology_usage),
                *(item.statement for item in episode.outcomes),
            ]
        ).casefold()
        depth = {
            ExperienceOwnership.UNKNOWN: 2,
            ExperienceOwnership.OBSERVER: 1,
            ExperienceOwnership.CONTRIBUTOR: 2,
            ExperienceOwnership.INDEPENDENT_CONTRIBUTOR: 3,
            ExperienceOwnership.MODULE_OWNER: 4,
            ExperienceOwnership.SYSTEM_OWNER: 5,
            ExperienceOwnership.TECHNICAL_LEAD: 5,
        }[episode.ownership]
        for capability, signals in _CAPABILITY_FAMILIES:
            hits = [signal for signal in signals if signal.casefold() in text]
            if len(hits) < 2:
                continue
            claims.append(
                CapabilityClaimDraft(
                    episode_key=episode.episode_key,
                    capability=capability,
                    actions=delivery_actions[:5],
                    objects=episode.objects[:5],
                    methods=_deduplicate(
                        [
                            *hits,
                            *(item.technology for item in episode.technology_usage),
                        ],
                        limit=10,
                    ),
                    contexts=episode.contexts[:10],
                    outcomes=[item.statement for item in episode.outcomes[:5]],
                    ownership=episode.ownership,
                    depth=depth,
                    inference_state=(
                        CapabilityInferenceState.STRONGLY_SUPPORTED
                        if len(hits) >= 3
                        and episode.ownership
                        not in {
                            ExperienceOwnership.UNKNOWN,
                            ExperienceOwnership.OBSERVER,
                        }
                        else CapabilityInferenceState.SUPPORTED
                    ),
                    evidence_segment_ids=list(episode.evidence_segment_ids),
                )
            )
    return claims


_TITLE_SEPARATOR = re.compile(r"[\s_\-—–·、，,。.（）()【】\[\]:：；;]+")
_EXPERIENCE_NAME_KEYS = ("project_name", "name", "title")


def _title_key(value: str) -> str:
    return _TITLE_SEPARATOR.sub("", value).casefold()


def _experience_title_keys(experience: Mapping[str, Any]) -> list[str]:
    keys = []
    for key in _EXPERIENCE_NAME_KEYS:
        value = _text(experience.get(key), maximum=300)
        if value:
            keys.append(_title_key(value))
    return keys


def _carry_reviewed_evidence(
    previous_profile: CandidateEvidenceProfile,
    work_experiences: list[Mapping[str, Any]],
    project_experiences: list[Mapping[str, Any]],
) -> tuple[
    list[ExperienceEpisodeDraft], list[tuple[ExperienceEpisodeType, Mapping[str, Any]]]
]:
    """Keep reviewed experiences bound to their original episodes and claims.

    复核可能只改了名称或删除条目；重新猜证据会丢掉已成功构建的证据绑定，
    所以按标题把复核后的经历对回原始 episode，沿用其 evidence_segment_ids。
    """

    remaining: list[tuple[ExperienceEpisodeType, Mapping[str, Any]]] = [
        *(
            (ExperienceEpisodeType.WORK, item)
            for item in work_experiences
            if isinstance(item, Mapping)
        ),
        *(
            (ExperienceEpisodeType.PROJECT, item)
            for item in project_experiences
            if isinstance(item, Mapping)
        ),
    ]
    carried: list[ExperienceEpisodeDraft] = []
    matched: set[int] = set()
    for episode in previous_profile.episodes:
        episode_key = _title_key(episode.title)
        if not episode_key:
            continue
        exact = next(
            (
                index
                for index, (_, experience) in enumerate(remaining)
                if episode_key in _experience_title_keys(experience)
            ),
            None,
        )
        partial = (
            next(
                (
                    index
                    for index, (_, experience) in enumerate(remaining)
                    if any(
                        len(episode_key) >= 4
                        and len(key) >= 4
                        and (episode_key in key or key in episode_key)
                        for key in _experience_title_keys(experience)
                    )
                ),
                None,
            )
            if exact is None
            else None
        )
        match_index = exact if exact is not None else partial
        if match_index is None:
            continue
        matched.add(match_index)
        draft = ExperienceEpisodeDraft.model_validate(
            episode.model_dump(mode="json", exclude={"episode_id"})
        )
        _, experience = remaining[match_index]
        for key in _EXPERIENCE_NAME_KEYS:
            refreshed = _text(experience.get(key), maximum=300)
            if refreshed:
                if refreshed != episode.title:
                    draft = draft.model_copy(update={"title": refreshed})
                break
        carried.append(draft)
    leftover = [item for index, item in enumerate(remaining) if index not in matched]
    return carried, leftover


def build_candidate_evidence_profile(
    *,
    parse_run_id: str,
    cleaning_result: Mapping[str, Any] | None,
    work_experiences: list[Mapping[str, Any]],
    project_experiences: list[Mapping[str, Any]],
    skills: list[Mapping[str, Any]],
    episode_drafts: list[ExperienceEpisodeDraft] | None = None,
    claim_drafts: list[CapabilityClaimDraft] | None = None,
    previous_profile: CandidateEvidenceProfile | None = None,
) -> CandidateEvidenceProfile:
    """Bind every persisted fact to source segments without inventing facts.

    ``previous_profile`` 是复核前的成功证据档案：复核只改名称/删除条目时，
    按标题对回原始 episode，保留其与 claim 的 evidence_segment_ids，
    而不是仅凭标题重新猜证据。没有对上的经历走兜底重建。
    """

    raw_segments = (cleaning_result or {}).get("segments", [])
    segments = [item for item in raw_segments if isinstance(item, Mapping)]
    valid_ids = {
        item["segment_id"]
        for item in segments
        if isinstance(item.get("segment_id"), str)
    }
    drafts: list[ExperienceEpisodeDraft] = []
    heuristic_drafts: list[ExperienceEpisodeDraft] = []
    reserved: frozenset[str] = frozenset()
    if previous_profile is not None:
        carried, leftover = _carry_reviewed_evidence(
            previous_profile, work_experiences, project_experiences
        )
        drafts.extend(carried)
        reserved = frozenset(
            segment_id for draft in carried for segment_id in draft.evidence_segment_ids
        )
        sources: list[tuple[ExperienceEpisodeType, Mapping[str, Any]]] = leftover
    elif episode_drafts:
        drafts.extend(episode_drafts)
        sources = []
    else:
        sources = [
            *(
                (ExperienceEpisodeType.WORK, item)
                for item in work_experiences
                if isinstance(item, Mapping)
            ),
            *(
                (ExperienceEpisodeType.PROJECT, item)
                for item in project_experiences
                if isinstance(item, Mapping)
            ),
        ]
    unmatched_experiences = 0
    for index, (episode_type, experience) in enumerate(sources):
        draft = _build_fallback_episode(
            index=index,
            episode_type=episode_type,
            experience=experience,
            segments=segments,
            skills=skills,
            reserved_segment_ids=reserved,
        )
        if draft is None:
            unmatched_experiences += 1
            continue
        if previous_profile is not None:
            # 兜底重建的 key 与携带的原始 episode key 可能撞名。
            draft = draft.model_copy(
                update={"episode_key": f"{draft.episode_key}_r{index}"}
            )
        drafts.append(draft)
        heuristic_drafts.append(draft)
    usable_drafts = [
        draft for draft in drafts if set(draft.evidence_segment_ids) <= valid_ids
    ]
    episodes: list[ExperienceEpisode] = []
    episode_by_key: dict[str, ExperienceEpisode] = {}
    for draft in usable_drafts:
        episode_id = _stable_id(
            "episode",
            parse_run_id,
            draft.episode_key,
            *sorted(draft.evidence_segment_ids),
        )
        episode = ExperienceEpisode.model_validate(
            {**draft.model_dump(mode="json"), "episode_id": episode_id},
            context={"evidence_segment_ids": valid_ids},
        )
        episodes.append(episode)
        episode_by_key[episode.episode_key] = episode

    selected_claims = list(claim_drafts or [])
    if previous_profile is not None:
        selected_claims = [
            CapabilityClaimDraft.model_validate(
                claim.model_dump(mode="json", exclude={"claim_id", "episode_id"})
            )
            for claim in previous_profile.capability_claims
        ]
        if heuristic_drafts:
            selected_claims.extend(_derive_claims(heuristic_drafts))
    if not selected_claims:
        selected_claims = _derive_claims(usable_drafts)
    claims: list[CapabilityClaim] = []
    seen: set[str] = set()
    for draft in selected_claims:
        episode = episode_by_key.get(draft.episode_key)
        if episode is None:
            continue
        if not set(draft.evidence_segment_ids) <= set(episode.evidence_segment_ids):
            continue
        claim_id = _stable_id(
            "claim", parse_run_id, episode.episode_id, draft.capability.casefold()
        )
        if claim_id in seen:
            continue
        claims.append(
            CapabilityClaim.model_validate(
                {
                    **draft.model_dump(mode="json"),
                    "claim_id": claim_id,
                    "episode_id": episode.episode_id,
                },
                context={"evidence_segment_ids": valid_ids},
            )
        )
        seen.add(claim_id)

    warnings = []
    if unmatched_experiences:
        warnings.append("部分经历没有可绑定的原文证据，已跳过对应能力声明")
    if not episodes and (work_experiences or project_experiences):
        warnings.append("现有经历没有可绑定的原文证据，不能生成正式能力声明")
    return CandidateEvidenceProfile(
        episodes=episodes,
        capability_claims=claims,
        warnings=warnings,
    )


__all__ = [
    "CANDIDATE_EVIDENCE_BUILDER_VERSION",
    "CANDIDATE_EVIDENCE_SCHEMA_VERSION",
    "BoundedText",
    "CandidateEvidenceProfile",
    "CapabilityClaim",
    "CapabilityClaimDraft",
    "CapabilityInferenceState",
    "EvidenceBackedFact",
    "EvidenceSegmentId",
    "ExperienceEpisode",
    "ExperienceEpisodeDraft",
    "ExperienceEpisodeType",
    "ExperienceOwnership",
    "TechnologyUsage",
    "TechnologyUsageMode",
    "build_candidate_evidence_profile",
]
