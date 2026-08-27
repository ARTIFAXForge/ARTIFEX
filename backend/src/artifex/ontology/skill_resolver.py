"""Open-world skill resolution with deterministic sparse graph repair.

The core resolver is deterministic.  A separate, bounded LLM reviewer may
propose overrides for a small allowlist of ``ABSTAIN`` decisions; every
override is fingerprinted and still has to pass the same complete-link repair.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from difflib import SequenceMatcher
from enum import StrEnum
from functools import lru_cache
from hashlib import sha256
import heapq
import json
import math
import re
import unicodedata
from typing import AbstractSet

from artifex.ontology.skill import normalize_ontology_name


_PAREN_BLOCK = re.compile(r"[\(（]([^\)）]*)[\)）]")
_COMPOSITE = re.compile(r"[/、,，]|(?:\band\b)|(?:\bor\b)", re.IGNORECASE)
_VENDOR_PREFIX = re.compile(r"^(?:microsoft|ms)[\s._-]+", re.IGNORECASE)

_STABLE_ENTITY_CATEGORIES = {
    "software_development",
    "digital_tools",
    "infrastructure_network",
    "cybersecurity_privacy",
    "hardware_automation",
}
_SCOPE_TERMS = {
    "数据分析",
    "统计分析",
    "开发",
    "运维",
    "测试",
    "安全",
    "设计",
    "管理",
    "建模",
    "制作",
    "配置",
    "优化",
    "原理",
    "流程",
    "工程",
    "调优",
    "挖掘",
    "查询",
    "控制",
    "运营",
    "推广",
    "营销",
    "报告",
    "写作",
    "基础",
    "多语言",
    "商务",
    "宏",
    "函数",
    "透视",
    "应用",
    "操作",
}
_SAFE_RESIDUALS = {"能力", "microsoft", "ms"}
_SAFE_MICROSOFT_PRODUCTS = {
    "access",
    "excel",
    "office",
    "onenote",
    "powerpoint",
    "teams",
    "visio",
    "word",
}
_NEVER_STRIP_VENDOR_PRODUCTS = {"project", "sql"}
_ABILITY_TRAIT_SUFFIXES = (
    "学习",
    "沟通",
    "协作",
    "交往",
    "分析",
    "解决",
    "表达",
    "协调",
    "谈判",
    "手绘",
    "英语",
    "逻辑",
    "思维",
    "创新",
    "适应",
    "领导",
    "组织",
    "规划",
    "决策",
    "执行",
    "抗压",
)
_CONTEXTUAL_ABILITY_SUFFIXES = (
    "分析",
    "建模",
    "服务",
    "调试",
    "关注",
    "开拓",
    "排查",
    "设计",
    "推广",
)
_SAFE_ALIAS_RULES = {
    "compact_exact",
    "alias_exact",
    "vendor_exact",
    "component_set_exact",
    "parenthetical_alias",
    "curated_semantic_alias",
}
_STRONG_CANDIDATE_RULES = _SAFE_ALIAS_RULES | {
    "vendor_ambiguous",
    "ability_exact",
    "conjunction_exact",
    "acronym_exact",
    "function_word_exact",
    "contextual_wrapper_exact",
}
_STATUS_PRIORITY = {
    "published": 4,
    "approved": 3,
    "needs_review": 2,
    "draft": 1,
}
_POLICY_LIMITS = {
    "candidate_window": 64,
    "top_k": 64,
    "bucket_window": 64,
    "max_senses": 8,
    "max_cluster_size": 16,
    "repeated_cooccurrence_threshold": 100,
}
_LLM_REVIEWABLE_ABSTAIN_REASONS = frozenset(
    {
        "low_support_ability",
        "wording_variant_without_context",
        "ambiguous_acronym",
        "plausible_but_not_equivalent",
    }
)
_MIN_UNSTRUCTURED_REVIEW_LEXICAL_SCORE = 0.65
_WRITING_ALIAS_CATEGORIES = frozenset({"language_communication"})
_TECHNICAL_OPTIMIZATION_CATEGORIES = frozenset(
    {
        "data_ai",
        "hardware_automation",
        "infrastructure_network",
        "software_development",
    }
)
_TOOL_USAGE_ALIAS_CATEGORIES = frozenset(
    {"data_ai", "digital_tools", "infrastructure_network", "software_development"}
)
_LANGUAGE_ENTITY_FAMILIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("chinese", ("中文", "汉语", "普通话", "国语")),
    ("english", ("英语", "英文")),
    ("japanese", ("日语", "日文")),
    ("korean", ("韩语", "韩文")),
    ("french", ("法语", "法文")),
    ("german", ("德语", "德文")),
    ("spanish", ("西班牙语", "西语")),
    ("russian", ("俄语", "俄文")),
    ("arabic", ("阿拉伯语", "阿语")),
)
_TEACHING_SUBJECT = re.compile(
    r"^(数学|物理|化学|生物|语文|英语|历史|地理|政治)(教学|教育|教师|辅导)"
)
_ENGINEERING_DISCIPLINE = re.compile(
    r"^(土木|岩土|结构|桥梁|建筑|电气|机械|化学|生物|材料|软件)工程$"
)
_MODALITY_ENTITY = re.compile(r"音频|视频|图像|文本|语音|视觉")
_DISTINCT_CONCEPT_TERMS = (
    "动力学",
    "运动学",
    "供应链",
    "供应商",
    "普通话",
    "市场",
    "电商",
    "社群",
    "社区",
    "数学",
    "数据",
    "读写",
    "阅读",
    "图纸",
    "系统",
    "架构",
    "模型",
    "建模",
    "软件",
    "硬件",
    "文件",
    "操作",
    "框架",
    "构建",
    "后台",
    "脚本",
    "驱动",
    "制定",
    "实施",
    "监控",
    "体考",
    "注册",
    "战略",
    "策略",
    "情报",
    "洞察",
    "文化",
    "生态",
    "沟通",
    "协调",
    "协作",
    "设计",
    "研发",
    "开发",
    "管理",
)
_ROLE_ENTITY_SUFFIXES = (
    "工程师",
    "产品经理",
    "项目经理",
    "经理",
    "专员",
    "主管",
    "总监",
    "实习生",
)
_SPECIALIZING_INSERTIONS = frozenset(
    {
        "agent",
        "仓库",
        "内核",
        "功能",
        "健康",
        "动画",
        "后台",
        "商务",
        "图像",
        "大",
        "开发",
        "多模态",
        "安全",
        "应用",
        "战略",
        "策略",
        "架构",
        "模型",
        "电商",
        "算法",
        "编程",
        "录像",
        "脚本",
        "沟通",
        "表达",
        "论文",
        "语言",
        "语音",
        "读写",
        "进度",
        "路线图",
        "跨",
        "阅读",
        "需求",
        "音频",
        "驱动",
    }
)
_SOFT_SKILL_DIMENSIONS = (
    ("沟通", "communication"),
    ("表达", "expression"),
    ("协调", "coordination"),
    ("协作", "collaboration"),
    ("合作", "collaboration"),
    ("协同", "collaboration"),
    ("分析", "analysis"),
    ("解决", "resolution"),
)
_COMPOSITE_ACTION_DIMENSIONS = (
    ("分析", "analysis"),
    ("优化", "optimization"),
    ("调优", "optimization"),
    ("解决", "resolution"),
    ("处理", "processing"),
    ("设计", "design"),
    ("开发", "development"),
    ("测试", "testing"),
    ("发表", "publication"),
    ("编辑", "editing"),
    ("撰写", "writing"),
    ("编写", "writing"),
    ("写作", "writing"),
)
SKILL_PAIR_REVIEW_STRATEGY_VERSION = "1.1.0"


class SkillRelation(StrEnum):
    EXACT = "EXACT"
    RELATED = "RELATED"
    DIFFERENT = "DIFFERENT"
    ABSTAIN = "ABSTAIN"


@dataclass(frozen=True, slots=True)
class SkillObservation:
    """One current job-version occurrence of a persisted skill."""

    job_version_id: str
    field_name: str
    title: str
    evidence_ids: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class SkillProfile:
    skill_id: str
    name: str
    normalized_name: str
    category: str
    status: str
    aliases: tuple[str, ...] = ()
    observations: tuple[SkillObservation, ...] = ()

    @property
    def support(self) -> int:
        return len(self.observations)


@dataclass(frozen=True, slots=True)
class ResolutionPolicy:
    """Fixed bounds keep candidate generation and graph repair subquadratic."""

    candidate_window: int = 48
    top_k: int = 24
    bucket_window: int = 64
    max_senses: int = 6
    max_cluster_size: int = 12
    repeated_cooccurrence_threshold: int = 3
    lexical_candidate_threshold: float = 0.52

    def __post_init__(self) -> None:
        for value, name in (
            (self.candidate_window, "candidate_window"),
            (self.top_k, "top_k"),
            (self.bucket_window, "bucket_window"),
            (self.max_senses, "max_senses"),
            (self.max_cluster_size, "max_cluster_size"),
            (
                self.repeated_cooccurrence_threshold,
                "repeated_cooccurrence_threshold",
            ),
        ):
            if value < 1:
                raise ValueError(f"{name} must be positive")
            if value > _POLICY_LIMITS[name]:
                raise ValueError(
                    f"{name} must not exceed {_POLICY_LIMITS[name]}"
                )
        if not 0 <= self.lexical_candidate_threshold <= 1:
            raise ValueError("lexical_candidate_threshold must be between 0 and 1")


@dataclass(frozen=True, slots=True)
class PairFeatures:
    left_skill_id: str
    right_skill_id: str
    lexical_score: float
    category_score: float
    field_score: float
    title_score: float
    context_score: float
    sense_score: float
    left_sense_coverage: float
    right_sense_coverage: float
    score: float
    rules: tuple[str, ...]
    blockers: tuple[str, ...]
    repeated_distinct_cooccurrence: int


@dataclass(frozen=True, slots=True)
class PairDecision:
    left_skill_id: str
    right_skill_id: str
    relation: SkillRelation
    confidence: float
    reason: str
    features: PairFeatures


@dataclass(frozen=True, slots=True)
class MergeCluster:
    target_skill_id: str
    target_name: str
    source_skill_ids: tuple[str, ...]
    source_names: tuple[str, ...]
    confidence: float
    rules: tuple[str, ...]
    reasons: tuple[str, ...]

    @property
    def member_skill_ids(self) -> frozenset[str]:
        return frozenset((self.target_skill_id, *self.source_skill_ids))


@dataclass(frozen=True, slots=True)
class ResolutionMetrics:
    skill_count: int
    full_pair_count: int
    candidate_pair_count: int
    exact_pair_count: int
    applied_edge_count: int
    rejected_by_constraint: int
    rejected_as_bridge: int
    merged_cluster_count: int
    merged_skill_count: int
    declared_complexity: str = (
        "O(P*N*logN + P*N*(W+B) + M*D + N*D*C^2), "
        "D<=K+P*(W+B); optional LLM A<=L and context are hard-bounded"
    )
    llm_calls: int = 0
    llm_eligible_pair_count: int = 0
    llm_cached_pair_count: int = 0
    llm_selected_pair_count: int = 0
    llm_budget_skipped_pair_count: int = 0
    llm_reviewed_pair_count: int = 0
    llm_promoted_exact_pair_count: int = 0
    llm_batch_count: int = 0
    llm_failed_batch_count: int = 0
    llm_input_tokens: int = 0
    llm_output_tokens: int = 0
    focus_skill_count: int | None = None
    evaluated_pair_count: int | None = None


@dataclass(frozen=True, slots=True)
class SkillPairReview:
    """A replayable, fingerprint-bound review of one deterministic ABSTAIN."""

    left_skill_id: str
    right_skill_id: str
    input_fingerprint: str
    reported_relation: SkillRelation
    relation: SkillRelation
    confidence: float
    reason_code: str
    rationale: str
    model_name: str
    prompt_version: str
    policy_fingerprint: str = ""


@dataclass(frozen=True, slots=True)
class SkillResolutionPlan:
    clusters: tuple[MergeCluster, ...]
    decisions: tuple[PairDecision, ...]
    metrics: ResolutionMetrics
    reviews: tuple[SkillPairReview, ...] = ()


class InvalidSkillPairReviewError(ValueError):
    """A stored LLM review no longer matches its deterministic input."""


@dataclass(frozen=True, slots=True)
class _Candidate:
    left_skill_id: str
    right_skill_id: str
    cheap_score: float
    rules: tuple[str, ...]


@dataclass(slots=True)
class _SenseCluster:
    fields: Counter[str] = field(default_factory=Counter)
    titles: Counter[str] = field(default_factory=Counter)
    weight: float = 0.0

    def add(self, observation: SkillObservation) -> None:
        self.fields[observation.field_name] += 1
        self.titles.update(_char_ngrams(observation.title))
        self.weight += 1


@dataclass(frozen=True, slots=True)
class _ProfileStats:
    fields: Counter[str]
    titles: Counter[str]
    observations_by_job: Mapping[str, SkillObservation]
    senses: tuple[_SenseCluster, ...]


class _UnionFind:
    def __init__(self, values: Iterable[str]) -> None:
        self.parent = {value: value for value in values}

    def find(self, value: str) -> str:
        root = value
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[value] != value:
            parent = self.parent[value]
            self.parent[value] = root
            value = parent
        return root

    def union(self, left: str, right: str, preferred: str) -> str:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root == right_root:
            return left_root
        root = preferred if preferred in {left_root, right_root} else left_root
        other = right_root if root == left_root else left_root
        self.parent[other] = root
        return root


class JointOpenWorldSkillResolver:
    """Plan conservative automatic merges from a bounded in-memory snapshot."""

    def __init__(self, policy: ResolutionPolicy | None = None) -> None:
        self._policy = policy or ResolutionPolicy()

    def resolve(
        self,
        profiles: Sequence[SkillProfile],
        *,
        focus_skill_ids: AbstractSet[str] | None = None,
        semantic_candidate_pairs: Sequence[tuple[str, str]] = (),
    ) -> SkillResolutionPlan:
        profile_by_id = _validated_profiles(profiles)
        normalized_focus = _validated_focus_skill_ids(
            profile_by_id,
            focus_skill_ids,
        )
        candidates = _generate_candidates(
            profile_by_id,
            self._policy,
            focus_skill_ids=normalized_focus,
            semantic_candidate_pairs=semantic_candidate_pairs,
        )
        overflow_skill_ids = _overlarge_alias_nodes(
            candidates,
            self._policy.max_cluster_size,
        )
        candidate_skill_ids = {
            skill_id
            for candidate in candidates
            for skill_id in (
                candidate.left_skill_id,
                candidate.right_skill_id,
            )
        }
        stats = {
            skill_id: _profile_stats(profile_by_id[skill_id], self._policy)
            for skill_id in sorted(candidate_skill_ids)
        }
        decisions = tuple(
            _decide_pair(
                candidate,
                profile_by_id,
                stats,
                self._policy,
                overflow_skill_ids,
            )
            for candidate in candidates
        )
        clusters, repair = _repair_clusters(
            profile_by_id,
            decisions,
            self._policy,
        )
        skill_count = len(profile_by_id)
        full_pair_count = skill_count * (skill_count - 1) // 2
        focus_skill_count = (
            None if normalized_focus is None else len(normalized_focus)
        )
        evaluated_pair_count = _evaluated_pair_count(
            skill_count,
            focus_skill_count,
        )
        metrics = ResolutionMetrics(
            skill_count=skill_count,
            full_pair_count=full_pair_count,
            candidate_pair_count=len(candidates),
            exact_pair_count=sum(
                decision.relation == SkillRelation.EXACT for decision in decisions
            ),
            applied_edge_count=repair["applied_edge_count"],
            rejected_by_constraint=repair["rejected_by_constraint"],
            rejected_as_bridge=repair["rejected_as_bridge"],
            merged_cluster_count=len(clusters),
            merged_skill_count=sum(len(cluster.source_skill_ids) for cluster in clusters),
            focus_skill_count=focus_skill_count,
            evaluated_pair_count=evaluated_pair_count,
        )
        return SkillResolutionPlan(
            clusters=clusters,
            decisions=decisions,
            metrics=metrics,
        )

    def apply_reviews(
        self,
        profiles: Sequence[SkillProfile],
        base_plan: SkillResolutionPlan,
        reviews: Sequence[SkillPairReview],
    ) -> SkillResolutionPlan:
        """Replay valid LLM decisions, then run deterministic graph repair again."""
        profile_by_id = _validated_profiles(profiles)
        decision_by_pair = {
            _pair_key(decision.left_skill_id, decision.right_skill_id): decision
            for decision in base_plan.decisions
        }
        review_by_pair: dict[tuple[str, str], SkillPairReview] = {}
        for review in reviews:
            pair = _pair_key(review.left_skill_id, review.right_skill_id)
            if pair in review_by_pair:
                raise InvalidSkillPairReviewError(
                    f"duplicate reviewed pair: {pair[0]} / {pair[1]}"
                )
            decision = decision_by_pair.get(pair)
            if decision is None or not is_llm_review_eligible(decision):
                raise InvalidSkillPairReviewError(
                    f"pair is not an eligible ABSTAIN: {pair[0]} / {pair[1]}"
                )
            expected_fingerprint = skill_pair_review_fingerprint(
                profile_by_id[pair[0]],
                profile_by_id[pair[1]],
                decision,
            )
            if review.input_fingerprint != expected_fingerprint:
                raise InvalidSkillPairReviewError(
                    f"review fingerprint mismatch: {pair[0]} / {pair[1]}"
                )
            if not 0 <= review.confidence <= 1:
                raise InvalidSkillPairReviewError(
                    f"review confidence out of range: {pair[0]} / {pair[1]}"
                )
            if review.relation == SkillRelation.EXACT and decision.features.blockers:
                raise InvalidSkillPairReviewError(
                    f"review cannot override deterministic blockers: {pair[0]} / {pair[1]}"
                )
            review_by_pair[pair] = review

        decisions = tuple(
            _apply_review_to_decision(
                decision,
                review_by_pair.get(
                    _pair_key(decision.left_skill_id, decision.right_skill_id)
                ),
            )
            for decision in base_plan.decisions
        )
        clusters, repair = _repair_clusters(profile_by_id, decisions, self._policy)
        metrics = replace(
            base_plan.metrics,
            exact_pair_count=sum(
                decision.relation == SkillRelation.EXACT for decision in decisions
            ),
            applied_edge_count=repair["applied_edge_count"],
            rejected_by_constraint=repair["rejected_by_constraint"],
            rejected_as_bridge=repair["rejected_as_bridge"],
            merged_cluster_count=len(clusters),
            merged_skill_count=sum(len(cluster.source_skill_ids) for cluster in clusters),
            llm_reviewed_pair_count=len(reviews),
            llm_promoted_exact_pair_count=sum(
                review.relation == SkillRelation.EXACT for review in reviews
            ),
        )
        return SkillResolutionPlan(
            clusters=clusters,
            decisions=decisions,
            metrics=metrics,
            reviews=tuple(sorted(reviews, key=_review_sort_key)),
        )


def _pair_key(left_skill_id: str, right_skill_id: str) -> tuple[str, str]:
    left, right = sorted((left_skill_id, right_skill_id))
    return left, right


def _review_sort_key(review: SkillPairReview) -> tuple[str, str]:
    return _pair_key(review.left_skill_id, review.right_skill_id)


def is_llm_review_eligible(decision: PairDecision) -> bool:
    """Return whether policy permits an LLM to clarify this ABSTAIN."""
    return (
        decision.relation == SkillRelation.ABSTAIN
        and decision.reason in _LLM_REVIEWABLE_ABSTAIN_REASONS
        and decision.features.category_score == 1.0
        and not decision.features.blockers
        and (
            decision.reason != "plausible_but_not_equivalent"
            or decision.features.lexical_score
            >= _MIN_UNSTRUCTURED_REVIEW_LEXICAL_SCORE
            or bool(set(decision.features.rules) & _STRONG_CANDIDATE_RULES)
        )
    )


def skill_pair_review_fingerprint(
    left: SkillProfile,
    right: SkillProfile,
    decision: PairDecision,
) -> str:
    """Bind a review to complete profile context and deterministic features."""
    pair = _pair_key(left.skill_id, right.skill_id)
    if pair != _pair_key(decision.left_skill_id, decision.right_skill_id):
        raise ValueError("decision pair does not match review profiles")
    profiles = sorted((left, right), key=lambda profile: profile.skill_id)
    payload = {
        "schema_version": "1",
        "profiles": [_profile_fingerprint_payload(profile) for profile in profiles],
        "decision": {
            "left_skill_id": decision.left_skill_id,
            "right_skill_id": decision.right_skill_id,
            "relation": str(decision.relation),
            "confidence": decision.confidence,
            "reason": decision.reason,
            "features": asdict(decision.features),
        },
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def _profile_fingerprint_payload(profile: SkillProfile) -> dict[str, object]:
    observations = sorted(
        (
            {
                "job_version_id": observation.job_version_id,
                "field_name": observation.field_name,
                "title": observation.title,
                "evidence_ids": sorted(observation.evidence_ids),
            }
            for observation in profile.observations
        ),
        key=lambda value: (
            str(value["job_version_id"]),
            str(value["field_name"]),
            str(value["title"]),
            tuple(value["evidence_ids"]),
        ),
    )
    return {
        "skill_id": profile.skill_id,
        "name": profile.name,
        "normalized_name": profile.normalized_name,
        "category": profile.category,
        "status": profile.status,
        "aliases": sorted(profile.aliases),
        "observations": observations,
    }


def _apply_review_to_decision(
    decision: PairDecision,
    review: SkillPairReview | None,
) -> PairDecision:
    if review is None:
        return decision
    reason = (
        f"llm_review:{review.reason_code}"
        if review.relation != SkillRelation.ABSTAIN
        else f"llm_review_abstain:{review.reason_code}"
    )
    return replace(
        decision,
        relation=review.relation,
        confidence=review.confidence,
        reason=reason,
    )


def _validated_profiles(
    profiles: Sequence[SkillProfile],
) -> dict[str, SkillProfile]:
    profile_by_id: dict[str, SkillProfile] = {}
    normalized_names: set[str] = set()
    for profile in profiles:
        if not profile.skill_id:
            raise ValueError("skill_id must not be empty")
        if profile.skill_id in profile_by_id:
            raise ValueError(f"duplicate skill_id: {profile.skill_id}")
        expected = normalize_ontology_name(profile.name)
        if profile.normalized_name != expected:
            raise ValueError(
                f"normalized_name mismatch for {profile.skill_id}: "
                f"expected {expected!r}"
            )
        if profile.normalized_name in normalized_names:
            raise ValueError(f"duplicate normalized_name: {profile.normalized_name}")
        if profile.status not in _STATUS_PRIORITY:
            raise ValueError(f"unsupported active skill status: {profile.status}")
        normalized_names.add(profile.normalized_name)
        profile_by_id[profile.skill_id] = profile
    return dict(sorted(profile_by_id.items()))


def _validated_focus_skill_ids(
    profiles: Mapping[str, SkillProfile],
    focus_skill_ids: AbstractSet[str] | None,
) -> frozenset[str] | None:
    if focus_skill_ids is None:
        return None
    normalized = frozenset(focus_skill_ids)
    unknown = normalized - profiles.keys()
    if unknown:
        raise ValueError(
            "focus_skill_ids contain unknown active skills: "
            + ", ".join(sorted(unknown))
        )
    return normalized


def _evaluated_pair_count(
    skill_count: int,
    focus_skill_count: int | None,
) -> int:
    if focus_skill_count is None:
        return skill_count * (skill_count - 1) // 2
    non_focus_count = skill_count - focus_skill_count
    return (
        skill_count * (skill_count - 1) // 2
        - non_focus_count * (non_focus_count - 1) // 2
    )


@lru_cache(maxsize=32768)
def _compact_name(value: str) -> str:
    normalized = normalize_ontology_name(value)
    return "".join(
        character
        for character in normalized
        if character.isalnum() or character in "+#."
    )


@lru_cache(maxsize=32768)
def _char_ngrams(value: str, size: int = 2) -> frozenset[str]:
    compact = _compact_name(value)
    if not compact:
        return frozenset()
    if len(compact) <= size:
        return frozenset({compact})
    return frozenset(
        compact[index : index + size]
        for index in range(len(compact) - size + 1)
    )


def _set_jaccard(left: AbstractSet[str], right: AbstractSet[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def _counter_cosine(left: Counter[str], right: Counter[str]) -> float:
    if not left or not right:
        return 0.0
    numerator = sum(left[key] * right[key] for key in left.keys() & right.keys())
    left_norm = math.sqrt(sum(value**2 for value in left.values()))
    right_norm = math.sqrt(sum(value**2 for value in right.values()))
    if not left_norm or not right_norm:
        return 0.0
    return numerator / (left_norm * right_norm)


@lru_cache(maxsize=32768)
def _strip_vendor(value: str) -> str:
    return _compact_name(_VENDOR_PREFIX.sub("", normalize_ontology_name(value)))


@lru_cache(maxsize=32768)
def _strip_ability(value: str) -> str:
    compact = _compact_name(value)
    return compact[:-2] if compact.endswith("能力") and len(compact) > 2 else compact


@lru_cache(maxsize=32768)
def _strip_contextual_wrapper(value: str) -> str:
    """Return a narrow wrapper-free key that still requires JD context.

    These forms are not unconditional aliases.  They only create a strong
    candidate; ``_decide_pair`` still requires matching category, field and
    sense evidence before allowing an automatic merge.
    """
    compact = _compact_name(value)
    if compact.endswith("能力") and len(compact) > 2:
        base = compact[:-2]
        if base.endswith(_CONTEXTUAL_ABILITY_SUFFIXES):
            return base
    for suffix, replacement in (
        ("问题解决法", ""),
        ("仿真分析", "仿真"),
        ("文件处理", "文件"),
    ):
        if not compact.endswith(suffix):
            continue
        base = compact[: -len(suffix)] + replacement
        if len(base) >= 2:
            return base
    return compact


@lru_cache(maxsize=32768)
def _outer_parenthetical(value: str) -> str:
    return _compact_name(_PAREN_BLOCK.sub("", normalize_ontology_name(value)))


def _parenthetical_values(value: str) -> set[str]:
    values: set[str] = set()
    for block in _PAREN_BLOCK.findall(normalize_ontology_name(value)):
        values.update(
            compact
            for item in re.split(r"[/、,，\s]+", block)
            if (compact := _compact_name(item))
        )
    return values


def _english_tokens(value: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", value)
    return re.findall(r"[A-Za-z][A-Za-z0-9+#.]*", normalized)


@lru_cache(maxsize=32768)
def _acronym(value: str) -> str:
    tokens = _english_tokens(value)
    if len(tokens) < 2:
        return ""
    return "".join(token[0] for token in tokens).casefold()


def _ordered_subsequence(value: str, candidate: str) -> bool:
    """Return whether every character in ``value`` occurs in order."""
    if not value or not candidate:
        return False
    iterator = iter(candidate)
    return all(character in iterator for character in value)


def _explicit_parenthetical_alias(left: str, right: str) -> bool:
    forbidden_outer_substrings = {
        "能力",
        "证书",
        "方法",
        "系统",
        "软件",
        "工具",
        "办公",
        "建造师",
        "专业",
    }
    forbidden_outer_values = {
        "语言",
        "框架",
        "数据库",
        "平台",
        "技术",
        "编程语言",
        "程序设计语言",
    }
    for container, other in ((left, right), (right, left)):
        normalized_container = unicodedata.normalize("NFKC", container)
        if not re.search(r"\)\s*$", normalized_container):
            continue
        blocks = _PAREN_BLOCK.findall(normalized_container)
        if len(blocks) != 1:
            continue
        inner = blocks[0].strip()
        if not inner or re.search(r"[/、,，;；]", inner):
            continue
        if _compact_name(inner) != _compact_name(other):
            continue
        outer_text = _PAREN_BLOCK.sub("", container).strip()
        outer_compact = _compact_name(outer_text)
        if (
            not outer_compact
            or outer_compact in forbidden_outer_values
            or outer_compact in _SCOPE_TERMS
            or any(term in outer_text for term in forbidden_outer_substrings)
        ):
            continue
        outer_ascii = bool(re.fullmatch(r"[A-Za-z0-9+#. _-]{1,80}", outer_text))
        inner_ascii = bool(re.fullmatch(r"[A-Za-z0-9+#. _-]{1,40}", inner))
        inner_acronym = bool(re.fullmatch(r"[A-Z0-9+#.-]{2,10}", inner))
        outer_acronym = bool(re.fullmatch(r"[A-Z]{2,6}", outer_text.strip()))
        outer_has_chinese = bool(re.search(r"[\u4e00-\u9fff]", outer_text))
        if outer_acronym and inner_ascii:
            if _acronym(inner) == outer_compact:
                return True
            if _ordered_subsequence(outer_compact, _compact_name(inner)):
                return True
        if outer_has_chinese and inner_acronym:
            return True
        if (
            outer_ascii
            and inner_acronym
            and _acronym(outer_text) == _compact_name(inner)
        ):
            return True
    return False


@lru_cache(maxsize=32768)
def _function_word_key(value: str) -> str:
    normalized = normalize_ontology_name(value)
    return _compact_name(
        re.sub(r"(?<=[\u4e00-\u9fff])[的与和及](?=[\u4e00-\u9fff])", "", normalized)
    )


@lru_cache(maxsize=32768)
def _conjunction_signature(value: str) -> tuple[str, ...]:
    normalized = normalize_ontology_name(value)
    if _COMPOSITE.search(normalized):
        return ()
    parts = [_compact_name(item) for item in re.split(r"与|和|及", normalized)]
    parts = [part for part in parts if part]
    return tuple(sorted(parts)) if len(parts) == 2 else ()


def _name_rules(
    left: str,
    right: str,
    left_aliases: Sequence[str] = (),
    right_aliases: Sequence[str] = (),
) -> set[str]:
    rules: set[str] = set()
    left_normalized = normalize_ontology_name(left)
    right_normalized = normalize_ontology_name(right)
    left_terms = {
        left_normalized,
        *(normalize_ontology_name(value) for value in left_aliases),
    }
    right_terms = {
        right_normalized,
        *(normalize_ontology_name(value) for value in right_aliases),
    }
    if (
        left_normalized in right_terms - {right_normalized}
        or right_normalized in left_terms - {left_normalized}
    ):
        rules.add("alias_exact")
    left_compact = _compact_name(left)
    right_compact = _compact_name(right)
    if left_compact and left_compact == right_compact:
        rules.add("compact_exact")

    left_vendor = bool(_VENDOR_PREFIX.match(normalize_ontology_name(left)))
    right_vendor = bool(_VENDOR_PREFIX.match(normalize_ontology_name(right)))
    vendor_residual = _strip_vendor(left)
    if (
        (left_vendor or right_vendor)
        and vendor_residual
        and vendor_residual == _strip_vendor(right)
        and normalize_ontology_name(left) != normalize_ontology_name(right)
    ):
        if (
            vendor_residual in _SAFE_MICROSOFT_PRODUCTS
            or (left_vendor and right_vendor)
        ):
            rules.add("vendor_exact")
        else:
            rules.add("vendor_ambiguous")

    if (
        _strip_ability(left)
        and _strip_ability(left) == _strip_ability(right)
        and left_compact != right_compact
    ):
        rules.add("ability_exact")
    if (
        _strip_contextual_wrapper(left)
        and _strip_contextual_wrapper(left) == _strip_contextual_wrapper(right)
        and left_compact != right_compact
    ):
        rules.add("contextual_wrapper_exact")

    left_inner = _parenthetical_values(left)
    right_inner = _parenthetical_values(right)
    if (
        _outer_parenthetical(left)
        and _outer_parenthetical(left) == _outer_parenthetical(right)
        and left_inner
        and left_inner == right_inner
    ):
        rules.add("component_set_exact")
    if _explicit_parenthetical_alias(left, right):
        rules.add("parenthetical_alias")

    left_conjunction = _conjunction_signature(left)
    right_conjunction = _conjunction_signature(right)
    if left_conjunction and left_conjunction == right_conjunction:
        rules.add("conjunction_exact")

    left_acronym = _acronym(left)
    right_acronym = _acronym(right)
    if left_acronym and left_acronym == right_compact:
        rules.add("acronym_exact")
    if right_acronym and right_acronym == left_compact:
        rules.add("acronym_exact")

    left_function = _function_word_key(left)
    right_function = _function_word_key(right)
    if left_function and left_function == right_function and left_compact != right_compact:
        rules.add("function_word_exact")
    return rules


def _lexical_score(left: str, right: str) -> float:
    left_compact = _compact_name(left)
    right_compact = _compact_name(right)
    if not left_compact or not right_compact:
        return 0.0
    sequence = SequenceMatcher(None, left_compact, right_compact).ratio()
    bigram = _set_jaccard(_char_ngrams(left), _char_ngrams(right))
    containment = 0.0
    if left_compact and right_compact:
        shorter, longer = sorted((left_compact, right_compact), key=len)
        if shorter in longer:
            containment = len(shorter) / len(longer)
    return max(sequence, bigram, containment)


def _profile_lexical_score(left: SkillProfile, right: SkillProfile) -> float:
    return max(
        _lexical_score(left_term, right_term)
        for left_term in (left.name, *left.aliases)
        for right_term in (right.name, *right.aliases)
    )


@lru_cache(maxsize=32768)
def _curated_semantic_alias_key(value: str, category: str) -> str:
    """Normalize narrowly reviewed synonyms without removing skill scope."""
    compact = _compact_name(value)
    if category == "interpersonal":
        if compact in {
            "自驱力",
            "自主驱动力",
            "自我驱动力",
            "自我驱动能力",
            "自主驱动能力",
        }:
            return "自我驱动"
        compact = compact.replace("合作", "协作").replace("协同", "协作")
        if compact.startswith("团队") and compact.endswith("协作精神"):
            compact = compact[:-2]
        if compact.endswith("能力") and compact[:-2].endswith(
            _ABILITY_TRAIT_SUFFIXES
        ):
            compact = compact[:-2]
    if category in _WRITING_ALIAS_CATEGORIES:
        compact = compact.replace("撰写", "写作").replace("编写", "写作")
    if category in _TECHNICAL_OPTIMIZATION_CATEGORIES:
        compact = compact.replace("调优", "优化")
    if category in {"data_ai", "digital_tools"}:
        if compact.startswith("aiagent"):
            compact = compact[2:]
        if re.fullmatch(r"agent(?:工具)?(?:使用|应用)(?:能力|经验)?", compact):
            return "agent使用"
        if compact in {"agent开发", "agent构建"}:
            return "agent开发"
    if category == "software_development" and compact in {
        "开源贡献",
        "开源项目贡献",
    }:
        return "开源贡献"
    if category in _TOOL_USAGE_ALIAS_CATEGORIES and compact.endswith(
        ("使用", "应用")
    ):
        compact = compact[:-2] + "使用"
    if category == "sales_marketing":
        if compact in {"市场调研", "市场研究"}:
            return "市场研究"
        if compact in {"达人营销", "红人营销"}:
            return "达人营销"
    if category == "design_creative":
        compact = compact.replace("色彩光影", "光影色彩")
    return compact


def _candidate_keys(profile: SkillProfile) -> dict[str, str]:
    value = profile.name
    grams = sorted(_char_ngrams(value))
    tokens = sorted(_english_tokens(value), key=str.casefold)
    compact = _compact_name(value)
    parenthetical_values = _parenthetical_values(value)
    parenthetical_inner = (
        next(iter(parenthetical_values))
        if len(parenthetical_values) == 1
        else compact
    )
    return {
        "compact": compact,
        "reverse": compact[::-1],
        "vendor": _strip_vendor(value),
        "ability": _strip_ability(value),
        "semantic_alias": _curated_semantic_alias_key(value, profile.category),
        "contextual_wrapper": _strip_contextual_wrapper(value),
        "outer": _outer_parenthetical(value),
        "parenthetical_inner": parenthetical_inner,
        "acronym": _acronym(value) or compact,
        "gram": "|".join(grams[:3]) if grams else compact,
        "token_order": "|".join(token.casefold() for token in tokens) or compact,
    }


def _generate_candidates(
    profiles: Mapping[str, SkillProfile],
    policy: ResolutionPolicy,
    *,
    focus_skill_ids: AbstractSet[str] | None = None,
    semantic_candidate_pairs: Sequence[tuple[str, str]] = (),
) -> tuple[_Candidate, ...]:
    ids = sorted(profiles)
    if len(ids) < 2:
        return ()
    keys_by_id = {skill_id: _candidate_keys(profiles[skill_id]) for skill_id in ids}
    candidate_by_pair: dict[tuple[str, str], _Candidate] = {}
    considered_pairs: set[tuple[str, str]] = set()

    def consider(left: str, right: str, *, semantic: bool = False) -> None:
        if left not in profiles or right not in profiles or left == right:
            return
        if (
            focus_skill_ids is not None
            and left not in focus_skill_ids
            and right not in focus_skill_ids
        ):
            return
        pair = tuple(sorted((left, right)))
        if pair in considered_pairs:
            return
        considered_pairs.add(pair)
        pair_left, pair_right = pair
        left_profile = profiles[pair_left]
        right_profile = profiles[pair_right]
        rules = _name_rules(
            left_profile.name,
            right_profile.name,
            left_profile.aliases,
            right_profile.aliases,
        )
        if (
            left_profile.category == right_profile.category
            and keys_by_id[pair_left]["semantic_alias"]
            == keys_by_id[pair_right]["semantic_alias"]
            and _compact_name(left_profile.name)
            != _compact_name(right_profile.name)
        ):
            rules.add("curated_semantic_alias")
        lexical = _profile_lexical_score(left_profile, right_profile)
        if semantic:
            rules.add("semantic_recall")
        if rules or lexical >= policy.lexical_candidate_threshold:
            candidate_by_pair[pair] = _Candidate(
                left_skill_id=pair_left,
                right_skill_id=pair_right,
                cheap_score=lexical,
                rules=tuple(sorted(rules)),
            )

    for left, right in semantic_candidate_pairs:
        consider(left, right, semantic=True)

    canonical_by_alias = {
        profile.normalized_name: skill_id
        for skill_id, profile in profiles.items()
    }
    for skill_id, profile in profiles.items():
        for alias in profile.aliases:
            other = canonical_by_alias.get(normalize_ontology_name(alias))
            if other is not None and other != skill_id:
                consider(skill_id, other)

    for pass_name in next(iter(keys_by_id.values())):
        ordered = sorted(
            ids,
            key=lambda skill_id: (keys_by_id[skill_id][pass_name], skill_id),
        )
        for index, left in enumerate(ordered):
            for right in ordered[index + 1 : index + 1 + policy.candidate_window]:
                consider(left, right)

    buckets: dict[tuple[str, str], list[str]] = defaultdict(list)
    for skill_id in ids:
        keys = keys_by_id[skill_id]
        for key_name in (
            "compact",
            "vendor",
            "ability",
            "semantic_alias",
            "contextual_wrapper",
            "outer",
            "parenthetical_inner",
            "acronym",
            "token_order",
        ):
            if value := keys[key_name]:
                buckets[(key_name, value)].append(skill_id)
    for (key_name, _), members in buckets.items():
        ordered = sorted(members)
        for index, left in enumerate(ordered):
            for right in ordered[index + 1 : index + 1 + policy.bucket_window]:
                consider(left, right)

    per_node: dict[str, list[_Candidate]] = defaultdict(list)
    for candidate in candidate_by_pair.values():
        per_node[candidate.left_skill_id].append(candidate)
        per_node[candidate.right_skill_id].append(candidate)

    retained: set[tuple[str, str]] = set()

    def rank(candidate: _Candidate) -> tuple[int, float, str, str]:
        return (
            -int(bool(set(candidate.rules) & _STRONG_CANDIDATE_RULES)),
            -candidate.cheap_score,
            candidate.left_skill_id,
            candidate.right_skill_id,
        )

    top_k_nodes = (
        sorted(per_node)
        if focus_skill_ids is None
        else sorted(focus_skill_ids)
    )
    for skill_id in top_k_nodes:
        node_candidates = per_node.get(skill_id, ())
        for candidate in heapq.nsmallest(policy.top_k, node_candidates, key=rank):
            retained.add((candidate.left_skill_id, candidate.right_skill_id))
    for candidate in candidate_by_pair.values():
        if set(candidate.rules) & _STRONG_CANDIDATE_RULES:
            retained.add((candidate.left_skill_id, candidate.right_skill_id))

    return tuple(candidate_by_pair[pair] for pair in sorted(retained))


def _overlarge_alias_nodes(
    candidates: Sequence[_Candidate],
    max_cluster_size: int,
) -> frozenset[str]:
    adjacency: dict[str, set[str]] = defaultdict(set)
    for candidate in candidates:
        if not (set(candidate.rules) & _STRONG_CANDIDATE_RULES):
            continue
        adjacency[candidate.left_skill_id].add(candidate.right_skill_id)
        adjacency[candidate.right_skill_id].add(candidate.left_skill_id)

    overflow: set[str] = set()
    visited: set[str] = set()
    for start in sorted(adjacency):
        if start in visited:
            continue
        component: set[str] = set()
        pending = [start]
        while pending:
            current = pending.pop()
            if current in component:
                continue
            component.add(current)
            pending.extend(adjacency[current] - component)
        visited.update(component)
        if len(component) > max_cluster_size:
            overflow.update(component)
    return frozenset(overflow)


def _observation_similarity(
    observation: SkillObservation,
    cluster: _SenseCluster,
) -> float:
    field_score = 1.0 if observation.field_name in cluster.fields else 0.0
    title_score = _set_jaccard(_char_ngrams(observation.title), set(cluster.titles))
    return 0.65 * field_score + 0.35 * title_score


def _sense_similarity(left: _SenseCluster, right: _SenseCluster) -> float:
    return 0.65 * _counter_cosine(left.fields, right.fields) + 0.35 * _counter_cosine(
        left.titles,
        right.titles,
    )


def _induce_senses(
    profile: SkillProfile,
    policy: ResolutionPolicy,
) -> tuple[_SenseCluster, ...]:
    if not profile.observations:
        return ()
    if profile.category in _STABLE_ENTITY_CATEGORIES:
        cluster = _SenseCluster()
        for observation in sorted(
            profile.observations,
            key=lambda value: value.job_version_id,
        ):
            cluster.add(observation)
        return (cluster,)

    clusters: list[_SenseCluster] = []
    for observation in sorted(
        profile.observations,
        key=lambda value: value.job_version_id,
    ):
        if not clusters:
            cluster = _SenseCluster()
            cluster.add(observation)
            clusters.append(cluster)
            continue
        scores = [_observation_similarity(observation, cluster) for cluster in clusters]
        best_index = max(range(len(scores)), key=scores.__getitem__)
        if scores[best_index] >= 0.50 or len(clusters) >= policy.max_senses:
            clusters[best_index].add(observation)
        else:
            cluster = _SenseCluster()
            cluster.add(observation)
            clusters.append(cluster)
    return tuple(clusters)


def _profile_stats(
    profile: SkillProfile,
    policy: ResolutionPolicy,
) -> _ProfileStats:
    fields: Counter[str] = Counter()
    titles: Counter[str] = Counter()
    observations_by_job: dict[str, SkillObservation] = {}
    for observation in profile.observations:
        fields[observation.field_name] += 1
        titles.update(_char_ngrams(observation.title))
        observations_by_job[observation.job_version_id] = observation
    return _ProfileStats(
        fields=fields,
        titles=titles,
        observations_by_job=observations_by_job,
        senses=_induce_senses(profile, policy),
    )


def _sense_alignment(
    left: tuple[_SenseCluster, ...],
    right: tuple[_SenseCluster, ...],
) -> tuple[float, float, float]:
    if not left or not right:
        return 0.0, 0.0, 0.0
    scores = [[_sense_similarity(a, b) for b in right] for a in left]
    maximum = max(max(row) for row in scores)
    left_total = sum(cluster.weight for cluster in left)
    right_total = sum(cluster.weight for cluster in right)
    left_covered = sum(
        cluster.weight
        for cluster, row in zip(left, scores, strict=True)
        if max(row) >= 0.50
    )
    right_covered = sum(
        cluster.weight
        for index, cluster in enumerate(right)
        if max(row[index] for row in scores) >= 0.50
    )
    return (
        maximum,
        left_covered / left_total if left_total else 0.0,
        right_covered / right_total if right_total else 0.0,
    )


def _punctuation_conflict(left: str, right: str) -> bool:
    semantic_symbols = set("+#./-")
    left_symbols = {
        value
        for value in unicodedata.normalize("NFKC", left)
        if value in semantic_symbols
    }
    right_symbols = {
        value
        for value in unicodedata.normalize("NFKC", right)
        if value in semantic_symbols
    }
    left_letters = re.sub(r"[^0-9a-z]", "", normalize_ontology_name(left))
    right_letters = re.sub(r"[^0-9a-z]", "", normalize_ontology_name(right))
    return bool(
        left_letters
        and left_letters == right_letters
        and left_symbols != right_symbols
        and min(len(left_letters), len(right_letters)) <= 4
    )


def _residual_scope(left: str, right: str) -> tuple[str, ...]:
    left_value = _compact_name(left)
    right_value = _compact_name(right)
    if not left_value or not right_value or left_value == right_value:
        return ()
    shorter, longer = sorted((left_value, right_value), key=len)
    if shorter not in longer:
        return ()
    residual = longer.replace(shorter, "", 1)
    if not residual or residual in _SAFE_RESIDUALS:
        return ()
    found = sorted(term for term in _SCOPE_TERMS if term in residual)
    if found:
        return tuple(found)
    if len(residual) >= 2:
        return (f"meaningful_residual:{residual}",)
    return ()


def _numeric_modifier_conflict(left: str, right: str) -> bool:
    left_numbers = tuple(re.findall(r"\d+(?:\.\d+)*", normalize_ontology_name(left)))
    right_numbers = tuple(
        re.findall(r"\d+(?:\.\d+)*", normalize_ontology_name(right))
    )
    return left_numbers != right_numbers and bool(left_numbers or right_numbers)


def _language_entity_conflict(left: str, right: str) -> bool:
    def families(value: str) -> frozenset[str]:
        normalized = normalize_ontology_name(value)
        return frozenset(
            family
            for family, terms in _LANGUAGE_ENTITY_FAMILIES
            if any(term in normalized for term in terms)
        )

    left_families = families(left)
    right_families = families(right)
    return bool(
        left_families
        and right_families
        and left_families.isdisjoint(right_families)
    )


def _subject_entity_conflict(left: str, right: str) -> bool:
    for expression in (_TEACHING_SUBJECT, _ENGINEERING_DISCIPLINE):
        left_match = expression.match(_compact_name(left))
        right_match = expression.match(_compact_name(right))
        if (
            left_match is not None
            and right_match is not None
            and left_match.group(1) != right_match.group(1)
        ):
            return True
    return False


def _modality_entity_conflict(left: str, right: str) -> bool:
    left_compact = _compact_name(left)
    right_compact = _compact_name(right)
    left_match = _MODALITY_ENTITY.search(left_compact)
    right_match = _MODALITY_ENTITY.search(right_compact)
    if left_match is None or right_match is None:
        return False
    return bool(
        left_match.group() != right_match.group()
        and _MODALITY_ENTITY.sub("", left_compact, count=1)
        == _MODALITY_ENTITY.sub("", right_compact, count=1)
    )


def _technical_entity_conflict(left: str, right: str) -> bool:
    left_tokens = tuple(token.casefold() for token in _english_tokens(left))
    right_tokens = tuple(token.casefold() for token in _english_tokens(right))
    if len(left_tokens) != 1 or len(right_tokens) != 1:
        return False
    left_token, right_token = left_tokens[0], right_tokens[0]
    if left_token == right_token or min(len(left_token), len(right_token)) < 3:
        return False
    left_scaffold = re.sub(
        r"[a-z][a-z0-9+#.]*",
        "",
        _compact_name(left),
        flags=re.IGNORECASE,
    )
    right_scaffold = re.sub(
        r"[a-z][a-z0-9+#.]*",
        "",
        _compact_name(right),
        flags=re.IGNORECASE,
    )
    return bool(
        left_scaffold == right_scaffold
        and (left_scaffold or max(len(left_token), len(right_token)) <= 6)
    )


def _role_entity_conflict(left: str, right: str) -> bool:
    left_is_role = _compact_name(left).endswith(_ROLE_ENTITY_SUFFIXES)
    right_is_role = _compact_name(right).endswith(_ROLE_ENTITY_SUFFIXES)
    return left_is_role != right_is_role


def _language_model_scope_conflict(left: str, right: str) -> bool:
    left_compact = _compact_name(left)
    right_compact = _compact_name(right)
    left_is_language_model = "大语言模型" in left_compact
    right_is_language_model = "大语言模型" in right_compact
    if left_is_language_model == right_is_language_model:
        return False
    general_model = right_compact if left_is_language_model else left_compact
    return "大模型" in general_model


def _training_phase_conflict(left: str, right: str) -> bool:
    def phase(value: str) -> str | None:
        compact = _compact_name(value)
        if "预训练" in compact or "pretraining" in compact:
            return "pre"
        if "后训练" in compact or "posttraining" in compact:
            return "post"
        return None

    left_phase = phase(left)
    right_phase = phase(right)
    return bool(left_phase and right_phase and left_phase != right_phase)


def _specializing_insertion(left: str, right: str) -> str | None:
    left_compact = _compact_name(left)
    right_compact = _compact_name(right)
    if left_compact == right_compact or min(len(left_compact), len(right_compact)) < 3:
        return None
    differences = [
        (tag, left_start, left_end, right_start, right_end)
        for tag, left_start, left_end, right_start, right_end in SequenceMatcher(
            None,
            left_compact,
            right_compact,
        ).get_opcodes()
        if tag != "equal"
    ]
    if len(differences) != 1 or differences[0][0] not in {"insert", "delete"}:
        return None
    tag, left_start, left_end, right_start, right_end = differences[0]
    insertion = (
        right_compact[right_start:right_end]
        if tag == "insert"
        else left_compact[left_start:left_end]
    )
    return insertion if insertion in _SPECIALIZING_INSERTIONS else None


def _distinct_concept_scope(left: str, right: str) -> bool:
    left_compact = _compact_name(left)
    right_compact = _compact_name(right)
    for left_term in _DISTINCT_CONCEPT_TERMS:
        if left_term not in left_compact:
            continue
        left_scaffold = left_compact.replace(left_term, "", 1)
        if len(left_scaffold) < 2:
            continue
        for right_term in _DISTINCT_CONCEPT_TERMS:
            if right_term == left_term or right_term not in right_compact:
                continue
            if left_scaffold == right_compact.replace(right_term, "", 1):
                return True
    return False


def _skill_component_conflict(
    left: str,
    right: str,
    *,
    category: str,
) -> bool:
    dimensions = (
        _SOFT_SKILL_DIMENSIONS
        if category == "interpersonal"
        else _COMPOSITE_ACTION_DIMENSIONS
    )
    if category != "interpersonal" and not re.search(r"[与和及]", left + right):
        return False
    left_compact = _compact_name(left)
    right_compact = _compact_name(right)
    left_dimensions = {
        dimension
        for token, dimension in dimensions
        if token in left_compact
    }
    right_dimensions = {
        dimension
        for token, dimension in dimensions
        if token in right_compact
    }
    return bool(
        left_dimensions
        and right_dimensions
        and left_dimensions != right_dimensions
        and left_dimensions & right_dimensions
    )


def _ability_auto_merge_allowed(left: str, right: str) -> bool:
    base = left if not _compact_name(left).endswith("能力") else right
    compact = _compact_name(base)
    return compact.endswith(_ABILITY_TRAIT_SUFFIXES)


def _build_features(
    candidate: _Candidate,
    profiles: Mapping[str, SkillProfile],
    stats: Mapping[str, _ProfileStats],
    overflow_skill_ids: frozenset[str],
) -> PairFeatures:
    left = profiles[candidate.left_skill_id]
    right = profiles[candidate.right_skill_id]
    left_stats = stats[left.skill_id]
    right_stats = stats[right.skill_id]
    category_score = 1.0 if left.category == right.category else 0.0
    field_score = _counter_cosine(left_stats.fields, right_stats.fields)
    title_score = _counter_cosine(left_stats.titles, right_stats.titles)
    context_score = 0.50 * category_score + 0.30 * field_score + 0.20 * title_score
    sense_score, left_coverage, right_coverage = _sense_alignment(
        left_stats.senses,
        right_stats.senses,
    )
    prior = candidate.cheap_score
    rules = set(candidate.rules)
    for rule, value in (
        ("compact_exact", 1.0),
        ("vendor_exact", 0.99),
        ("parenthetical_alias", 0.98),
        ("component_set_exact", 0.97),
        ("curated_semantic_alias", 0.97),
        ("conjunction_exact", 0.94),
        ("acronym_exact", 0.92),
        ("function_word_exact", 0.90),
        ("ability_exact", 0.88),
        ("contextual_wrapper_exact", 0.93),
    ):
        if rule in rules:
            prior = max(prior, value)

    blockers: list[str] = []
    if _punctuation_conflict(left.name, right.name):
        blockers.append("semantic_punctuation_conflict")
    if _numeric_modifier_conflict(left.name, right.name):
        blockers.append("numeric_modifier_conflict")
    if _language_entity_conflict(left.name, right.name):
        blockers.append("language_entity_conflict")
    if _subject_entity_conflict(left.name, right.name):
        blockers.append("subject_entity_conflict")
    if _modality_entity_conflict(left.name, right.name):
        blockers.append("modality_entity_conflict")
    if _role_entity_conflict(left.name, right.name):
        blockers.append("role_entity_conflict")
    if not rules & (_SAFE_ALIAS_RULES | {"acronym_exact"}) and (
        _technical_entity_conflict(left.name, right.name)
    ):
        blockers.append("technical_entity_conflict")
    if left.skill_id in overflow_skill_ids or right.skill_id in overflow_skill_ids:
        blockers.append("overlarge_alias_component")
    blockers.extend(f"scope:{value}" for value in _residual_scope(left.name, right.name))
    if _language_model_scope_conflict(left.name, right.name):
        blockers.append("scope:language_model_specialization")
    if _training_phase_conflict(left.name, right.name):
        blockers.append("scope:distinct_training_phase")
    if insertion := _specializing_insertion(left.name, right.name):
        blockers.append(f"scope:specialization:{insertion}")
    if left.category == right.category:
        left_semantic = _curated_semantic_alias_key(left.name, left.category)
        right_semantic = _curated_semantic_alias_key(right.name, right.category)
        if insertion := _specializing_insertion(left_semantic, right_semantic):
            blockers.append(f"scope:specialization:{insertion}")
        if _distinct_concept_scope(left_semantic, right_semantic):
            blockers.append("scope:distinct_skill_concept")
    if left.category == right.category and _skill_component_conflict(
        left.name,
        right.name,
        category=left.category,
    ):
        blockers.append("scope:distinct_skill_component")
    if bool(_COMPOSITE.search(normalize_ontology_name(left.name))) != bool(
        _COMPOSITE.search(normalize_ontology_name(right.name))
    ):
        blockers.append("atomic_composite_conflict")

    repeated_distinct = 0
    for job_version_id in (
        left_stats.observations_by_job.keys()
        & right_stats.observations_by_job.keys()
    ):
        left_evidence = left_stats.observations_by_job[job_version_id].evidence_ids
        right_evidence = right_stats.observations_by_job[job_version_id].evidence_ids
        if left_evidence and right_evidence and left_evidence.isdisjoint(right_evidence):
            repeated_distinct += 1

    return PairFeatures(
        left_skill_id=left.skill_id,
        right_skill_id=right.skill_id,
        lexical_score=candidate.cheap_score,
        category_score=category_score,
        field_score=field_score,
        title_score=title_score,
        context_score=context_score,
        sense_score=sense_score,
        left_sense_coverage=left_coverage,
        right_sense_coverage=right_coverage,
        score=0.58 * prior + 0.27 * context_score + 0.15 * sense_score,
        rules=candidate.rules,
        blockers=tuple(sorted(set(blockers))),
        repeated_distinct_cooccurrence=repeated_distinct,
    )


def _decide_pair(
    candidate: _Candidate,
    profiles: Mapping[str, SkillProfile],
    stats: Mapping[str, _ProfileStats],
    policy: ResolutionPolicy,
    overflow_skill_ids: frozenset[str],
) -> PairDecision:
    features = _build_features(
        candidate,
        profiles,
        stats,
        overflow_skill_ids,
    )
    left = profiles[candidate.left_skill_id]
    right = profiles[candidate.right_skill_id]
    rules = set(features.rules)
    blockers = set(features.blockers)

    relation: SkillRelation
    confidence: float
    reason: str
    if (
        features.repeated_distinct_cooccurrence
        >= policy.repeated_cooccurrence_threshold
    ):
        relation, confidence, reason = (
            SkillRelation.DIFFERENT,
            0.97,
            "repeated_distinct_cooccurrence",
        )
    elif "semantic_punctuation_conflict" in blockers:
        relation, confidence, reason = (
            SkillRelation.DIFFERENT,
            0.999,
            "semantic_punctuation",
        )
    elif blockers & {
        "language_entity_conflict",
        "subject_entity_conflict",
        "modality_entity_conflict",
        "role_entity_conflict",
        "technical_entity_conflict",
    }:
        relation, confidence, reason = (
            SkillRelation.DIFFERENT,
            0.99,
            "distinct_skill_entity",
        )
    elif "numeric_modifier_conflict" in blockers:
        relation, confidence, reason = (
            SkillRelation.RELATED,
            0.98,
            "numeric_or_version_modifier",
        )
    elif "atomic_composite_conflict" in blockers:
        relation, confidence, reason = (
            SkillRelation.RELATED,
            0.95,
            "atomic_composite",
        )
    elif "overlarge_alias_component" in blockers:
        relation, confidence, reason = (
            SkillRelation.ABSTAIN,
            0.99,
            "overlarge_alias_component",
        )
    elif rules & _SAFE_ALIAS_RULES:
        relation, confidence, reason = (
            SkillRelation.EXACT,
            max(features.score, 0.96),
            "explicit_alias_form",
        )
    elif "contextual_wrapper_exact" in rules:
        if features.category_score == 0.0:
            relation, confidence, reason = (
                SkillRelation.DIFFERENT,
                0.95,
                "typed_contextual_wrapper_conflict",
            )
        elif (
            features.field_score >= 0.99
            and features.context_score >= 0.90
            and features.sense_score >= 0.85
            and min(
                features.left_sense_coverage,
                features.right_sense_coverage,
            )
            >= 0.80
        ):
            relation, confidence, reason = (
                SkillRelation.EXACT,
                max(features.score, 0.93),
                "contextual_wrapper_with_aligned_sense",
            )
        elif any(value.startswith("scope:") for value in blockers):
            relation, confidence, reason = (
                SkillRelation.RELATED,
                0.92,
                "contextual_wrapper_without_aligned_sense",
            )
        else:
            relation, confidence, reason = (
                SkillRelation.ABSTAIN,
                0.84,
                "contextual_wrapper_without_aligned_sense",
            )
    elif any(value.startswith("scope:") for value in blockers):
        relation, confidence, reason = SkillRelation.RELATED, 0.95, "scope_modifier"
    elif "vendor_ambiguous" in rules:
        vendor_residual = _strip_vendor(left.name)
        if vendor_residual in _NEVER_STRIP_VENDOR_PRODUCTS:
            relation, confidence, reason = (
                SkillRelation.ABSTAIN,
                0.92,
                "ambiguous_vendor_residual",
            )
        elif (
            features.category_score == 1.0
            and features.field_score > 0.0
            and features.sense_score >= 0.65
            and min(left.support, right.support) >= 2
        ):
            relation, confidence, reason = (
                SkillRelation.EXACT,
                max(features.score, 0.91),
                "ambiguous_vendor_with_context",
            )
        else:
            relation, confidence, reason = (
                SkillRelation.ABSTAIN,
                0.88,
                "ambiguous_vendor_residual",
            )
    elif "ability_exact" in rules:
        if not _ability_auto_merge_allowed(left.name, right.name):
            relation, confidence, reason = (
                SkillRelation.RELATED,
                0.92,
                "ability_changes_skill_scope",
            )
        elif features.category_score == 0.0:
            relation, confidence, reason = (
                SkillRelation.DIFFERENT,
                0.95,
                "typed_ability_conflict",
            )
        elif (
            min(left.support, right.support) >= 2
            and features.field_score > 0.0
            and features.sense_score >= 0.60
            and max(
                features.left_sense_coverage,
                features.right_sense_coverage,
            )
            >= 0.40
        ):
            relation, confidence, reason = (
                SkillRelation.EXACT,
                max(features.score, 0.90),
                "ability_with_dense_context",
            )
        elif min(left.support, right.support) <= 2:
            relation, confidence, reason = (
                SkillRelation.ABSTAIN,
                0.85,
                "low_support_ability",
            )
        else:
            relation, confidence, reason = (
                SkillRelation.RELATED,
                0.84,
                "ability_without_shared_sense",
            )
    elif rules & {"conjunction_exact", "function_word_exact"}:
        if (
            features.category_score == 1.0
            and features.field_score > 0.0
            and features.context_score >= 0.72
            and features.sense_score >= 0.62
            and min(left.support, right.support) >= 2
        ):
            relation, confidence, reason = (
                SkillRelation.EXACT,
                max(features.score, 0.91),
                "wording_variant_with_dense_context",
            )
        else:
            relation, confidence, reason = (
                SkillRelation.ABSTAIN,
                0.84,
                "wording_variant_without_context",
            )
    elif "acronym_exact" in rules:
        if (
            features.category_score == 1.0
            and features.field_score > 0.0
            and features.context_score >= 0.72
            and features.sense_score >= 0.65
            and min(left.support, right.support) >= 2
        ):
            relation, confidence, reason = (
                SkillRelation.EXACT,
                max(features.score, 0.91),
                "acronym_with_dense_context",
            )
        else:
            relation, confidence, reason = (
                SkillRelation.ABSTAIN,
                0.85,
                "ambiguous_acronym",
            )
    elif features.category_score == 0.0:
        relation, confidence, reason = (
            SkillRelation.DIFFERENT,
            0.93,
            "category_conflict",
        )
    elif (
        features.lexical_score >= 0.95
        and features.field_score > 0.0
        and features.context_score >= 0.75
        and features.sense_score >= 0.68
        and min(left.support, right.support) >= 3
    ):
        relation, confidence, reason = (
            SkillRelation.EXACT,
            max(features.score, 0.90),
            "lexical_context_agreement",
        )
    elif features.lexical_score >= 0.70 or features.context_score >= 0.65:
        relation, confidence, reason = (
            SkillRelation.ABSTAIN,
            0.75,
            "plausible_but_not_equivalent",
        )
    else:
        relation, confidence, reason = (
            SkillRelation.DIFFERENT,
            0.80,
            "context_mismatch",
        )

    return PairDecision(
        left_skill_id=left.skill_id,
        right_skill_id=right.skill_id,
        relation=relation,
        confidence=confidence,
        reason=reason,
        features=features,
    )


def _canonical_key(profile: SkillProfile) -> tuple[int, int, int, str, str]:
    return (
        -_STATUS_PRIORITY[profile.status],
        -profile.support,
        len(profile.name),
        profile.name.casefold(),
        profile.skill_id,
    )


def _repair_clusters(
    profiles: Mapping[str, SkillProfile],
    decisions: Sequence[PairDecision],
    policy: ResolutionPolicy,
) -> tuple[tuple[MergeCluster, ...], dict[str, int]]:
    union = _UnionFind(profiles)
    members: dict[str, set[str]] = {
        skill_id: {skill_id} for skill_id in profiles
    }
    decision_by_pair = {
        tuple(sorted((decision.left_skill_id, decision.right_skill_id))): decision
        for decision in decisions
    }
    exact_decisions = sorted(
        (
            decision
            for decision in decisions
            if decision.relation == SkillRelation.EXACT
        ),
        key=lambda value: (
            -value.confidence,
            -value.features.score,
            value.left_skill_id,
            value.right_skill_id,
        ),
    )
    applied_edge_count = 0
    rejected_by_constraint = 0
    rejected_as_bridge = 0

    for decision in exact_decisions:
        left_root = union.find(decision.left_skill_id)
        right_root = union.find(decision.right_skill_id)
        if left_root == right_root:
            continue
        left_members = members[left_root]
        right_members = members[right_root]
        if len(left_members) + len(right_members) > policy.max_cluster_size:
            rejected_as_bridge += 1
            continue

        constraint_found = False
        complete = True
        for left in left_members:
            for right in right_members:
                cross_decision = decision_by_pair.get(tuple(sorted((left, right))))
                if cross_decision is None:
                    complete = False
                    continue
                if cross_decision.relation != SkillRelation.EXACT:
                    complete = False
                    if cross_decision.relation in {
                        SkillRelation.DIFFERENT,
                        SkillRelation.RELATED,
                    }:
                        constraint_found = True
        if constraint_found:
            rejected_by_constraint += 1
            continue
        if not complete:
            rejected_as_bridge += 1
            continue

        preferred = min(
            (left_root, right_root),
            key=lambda value: _canonical_key(profiles[value]),
        )
        new_root = union.union(left_root, right_root, preferred)
        old_root = right_root if new_root == left_root else left_root
        members[new_root] = left_members | right_members
        members.pop(old_root, None)
        applied_edge_count += 1

    clusters: list[MergeCluster] = []
    for cluster_members in members.values():
        if len(cluster_members) < 2:
            continue
        target_id = min(
            cluster_members,
            key=lambda value: _canonical_key(profiles[value]),
        )
        source_ids = tuple(
            sorted(
                cluster_members - {target_id},
                key=lambda value: _canonical_key(profiles[value]),
            )
        )
        cross_decisions = [
            decision_by_pair[tuple(sorted((left, right)))]
            for index, left in enumerate(sorted(cluster_members))
            for right in sorted(cluster_members)[index + 1 :]
        ]
        clusters.append(
            MergeCluster(
                target_skill_id=target_id,
                target_name=profiles[target_id].name,
                source_skill_ids=source_ids,
                source_names=tuple(profiles[value].name for value in source_ids),
                confidence=min(value.confidence for value in cross_decisions),
                rules=tuple(
                    sorted(
                        {
                            rule
                            for value in cross_decisions
                            for rule in value.features.rules
                        }
                    )
                ),
                reasons=tuple(sorted({value.reason for value in cross_decisions})),
            )
        )
    clusters.sort(key=lambda value: (value.target_name.casefold(), value.target_skill_id))
    return tuple(clusters), {
        "applied_edge_count": applied_edge_count,
        "rejected_by_constraint": rejected_by_constraint,
        "rejected_as_bridge": rejected_as_bridge,
    }


__all__ = [
    "InvalidSkillPairReviewError",
    "JointOpenWorldSkillResolver",
    "MergeCluster",
    "PairDecision",
    "PairFeatures",
    "ResolutionMetrics",
    "ResolutionPolicy",
    "SKILL_PAIR_REVIEW_STRATEGY_VERSION",
    "SkillObservation",
    "SkillPairReview",
    "SkillProfile",
    "SkillRelation",
    "SkillResolutionPlan",
    "is_llm_review_eligible",
    "skill_pair_review_fingerprint",
]
