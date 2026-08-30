from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
import math
import re
from typing import Annotated, Any, Literal
import unicodedata

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    field_validator,
    model_validator,
)
from rapidfuzz.distance import LCSseq

from artifex.cleaning import JobCleaningResult, SegmentKind
from artifex.evaluation.job_quality import (
    ContentQualityDimensionScores,
    DataRecordDimensionScores,
    ExtractionEvidenceDimensionScores,
    JobQualityEvaluationResult,
)
from artifex.evaluation.similarity import jaccard_similarity


SCHEMA_VERSION = "2.0.0"
RUBRIC_VERSION = "jd_comprehensive_rubric_v3.0"
LEGACY_SCORE_POLICY_VERSION = "jd-overall-policy-v2"
PREVIOUS_SCORE_POLICY_VERSION = "jd-overall-policy-v3"
SCORE_POLICY_VERSION = "jd-overall-policy-v4"
TEMPORAL_POLICY_VERSION = "temporal-policy-v2"
PROVENANCE_DETECTOR_VERSION = "jd-provenance-detector-v4"
PROJECTION_VERSION = "jd-content-projection-v1"

Score = Annotated[float, Field(ge=0, le=100)]
Probability = Annotated[float, Field(ge=0, le=1)]
EvidenceSegmentId = Annotated[
    str,
    StringConstraints(pattern=r"^seg_[A-Za-z0-9_-]+$"),
]
ScoreStatus = Literal["scored", "partial", "not_assessed", "expired"]
MissingDimension = Literal[
    "data_record",
    "content_quality",
    "extraction_evidence",
    "temporal",
    "content_independence",
]
ObservedStatus = Literal["active", "inactive", "closed", "unknown"]
TemporalBasis = Literal[
    "observed_status",
    "stale_observed_status",
    "published_at_estimate",
    "collected_at_proxy",
    "not_assessed",
]
CandidateRecallMode = Literal["lexical_only", "lexical_and_embedding"]
ContentRelationType = Literal[
    "UNIQUE_WITHIN_CORPUS",
    "EXACT_CONTENT_DUPLICATE",
    "SAME_POSTING_REPOST",
    "REVISION_OF",
    "TEMPLATE_SIMILAR_TO",
    "CONTENT_DERIVED_FROM_CANDIDATE",
    "UNRELATED",
    "INCONCLUSIVE",
]
ContentReviewStatus = Literal[
    "candidate",
    "auto_supported",
]
AutomaticContentDecisionStatus = Literal["candidate", "auto_supported"]
RelationDirection = Literal["left_to_right", "right_to_left", "undirected"]
FindingSeverity = Literal["info", "minor", "major", "critical"]
FindingSource = Literal["rule", "llm", "status_classifier", "human"]
FindingDimension = Literal[
    "A1_raw_content_integrity",
    "A2_source_metadata",
    "A3_time_and_version",
    "A4_reproducibility",
    "A5_deduplication_and_lineage",
    "B1_core_content_completeness",
    "B2_responsibility_specificity",
    "B3_requirement_specificity",
    "B4_internal_consistency",
    "B5_information_density",
    "B6_extractability",
    "B7_evidence_friendliness",
    "C1_evidence_reference_validity",
    "C2_semantic_support",
    "C3_relation_strength",
    "C4_entity_normalization",
    "C5_schema_and_business_constraints",
    "C6_reproducibility",
    "D1_capture_latency",
    "D2_market_freshness",
    "E_content_independence",
]

_SPACE_AND_PUNCTUATION_RE = re.compile(r"[^0-9a-z\u3400-\u9fff]+")
_CONTACT_RE = re.compile(
    r"(?:https?://\S+|www\.\S+|[\w.+-]+@[\w.-]+|(?:电话|手机|微信|邮箱|地址)"
    r"[:：]?\s*\S+)",
    re.IGNORECASE,
)
_TEMPLATE_RE = re.compile(
    r"(?:公司简介|关于我们|企业文化|福利待遇|员工福利|免责声明|申请方式|"
    r"投递方式|联系方式|更多职位|其他岗位|五险一金|节日福利|带薪年假|"
    r"完成领导安排的其他工作|服从公司安排)",
    re.IGNORECASE,
)
_FUZZY_JACCARD_DISCOUNT = 0.30
_MIN_FUZZY_JACCARD = 0.50
_MIN_FUZZY_COPIED_SPAN_RATIO = 0.65
_MIN_AUTO_SUPPORTED_COPIED_SPAN_RATIO = 0.65
_MIN_MATCHING_BLOCK_SIZE = 5
_MIN_SEGMENT_COPIED_RATIO = 0.50
_AUTO_DIRECTION_CONFIDENCE_THRESHOLD = 1.0
_CLEANING_RESULT_ADAPTER = TypeAdapter(JobCleaningResult)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TemporalDimensionScores(_StrictModel):
    d1_capture_latency: Score | None
    d2_market_freshness: Score | None


class ContentIndependenceDimensionScores(_StrictModel):
    e_content_independence: Score | None


class JobComprehensiveDimensionScores(_StrictModel):
    data_record: DataRecordDimensionScores
    content_quality: ContentQualityDimensionScores
    extraction_evidence: ExtractionEvidenceDimensionScores
    temporal: TemporalDimensionScores
    content_independence: ContentIndependenceDimensionScores


class JobComprehensiveScores(_StrictModel):
    data_record_score: Score | None
    content_quality_score: Score | None
    extraction_evidence_score: Score | None
    temporal_score: Score | None
    content_independence_score: Score | None
    jd_snapshot_quality_score: Score | None
    jd_overall_score: Score | None


class TemporalAssessment(_StrictModel):
    score: Score | None
    capture_latency_score: Score | None
    market_freshness_score: Score | None
    capture_lag_hours: float | None
    basis: TemporalBasis
    policy_version: str


class JobStatusAssessment(_StrictModel):
    observed_status: ObservedStatus
    status_observation_id: str | None
    status_observed_at: datetime | None
    confidence: Probability | None
    activity_estimate: Probability | None
    current_active_count_eligible: bool


class ContentProvenanceAssessment(_StrictModel):
    relation: ContentRelationType | None
    lineage_root_id: str | None
    directional_derivation_risk_score: Score | None
    independent_signal_weight: Probability | None
    corpus_scope: str | None
    corpus_snapshot_id: str | None
    corpus_record_count: int = Field(ge=0)
    candidate_recall_mode: CandidateRecallMode
    detector_version: str
    embedding_model: str | None
    embedding_dimension: int | None = Field(default=None, ge=1)
    review_status: ContentReviewStatus | None

    @model_validator(mode="after")
    def _current_detector_is_automatic(self) -> ContentProvenanceAssessment:
        if (
            self.detector_version == PROVENANCE_DETECTOR_VERSION
            and self.review_status not in {None, "candidate", "auto_supported"}
        ):
            raise ValueError("当前 JD 内容复用检测器只允许自动决策状态")
        return self


class JobComprehensiveUsage(_StrictModel):
    allow_extraction: bool
    graph_eligibility: bool
    allow_formal_graph_publish: bool
    allow_ontology_expansion: bool
    current_active_count_eligible: bool


class JobComprehensiveFinding(_StrictModel):
    dimension: FindingDimension
    severity: FindingSeverity
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    evidence_segment_ids: list[EvidenceSegmentId]
    evidence_not_available: bool
    machine_reason_code: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ] | None
    remediation: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1),
    ] | None
    source: FindingSource

    @field_validator("evidence_segment_ids")
    @classmethod
    def _unique_evidence_ids(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("evidence_segment_ids 不能包含重复值")
        return values

    @model_validator(mode="after")
    def _evidence_location_is_explicit(self) -> JobComprehensiveFinding:
        if bool(self.evidence_segment_ids) == self.evidence_not_available:
            raise ValueError(
                "finding 必须引用 evidence segment，或明确 evidence_not_available"
            )
        return self


class JobComprehensiveVersions(_StrictModel):
    score_policy_version: str
    cleaning_schema_version: str
    extraction_schema_version: str
    extractor_version: str
    verifier_version: str
    ontology_version: str | None
    temporal_policy_version: str
    provenance_detector_version: str
    projection_version: str
    embedding_model_version: str | None


class JobComprehensiveEvaluationResult(_StrictModel):
    schema_version: Literal["2.0.0"]
    jd_id: str
    snapshot_id: str
    rubric_version: Literal["jd_comprehensive_rubric_v3.0"]
    score_scope: Literal["as_of_comprehensive"]
    score_status: ScoreStatus
    score_as_of: datetime
    valid_until: datetime | None
    missing_dimensions: list[MissingDimension]
    scores: JobComprehensiveScores
    dimension_scores: JobComprehensiveDimensionScores
    temporal: TemporalAssessment
    status: JobStatusAssessment
    content_provenance: ContentProvenanceAssessment
    usage: JobComprehensiveUsage
    findings: list[JobComprehensiveFinding]
    limitations: list[str]
    versions: JobComprehensiveVersions

    @field_validator("missing_dimensions", "limitations")
    @classmethod
    def _unique_values(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("列表值不能重复")
        return values

    @field_validator("score_as_of", "valid_until")
    @classmethod
    def _aware_datetimes(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.utcoffset() is None:
            raise ValueError("评分时间必须包含时区")
        return value

    @model_validator(mode="after")
    def _validate_score_semantics(self) -> JobComprehensiveEvaluationResult:
        scores = self.scores
        dimensions = {
            "data_record": scores.data_record_score,
            "content_quality": scores.content_quality_score,
            "extraction_evidence": scores.extraction_evidence_score,
            "temporal": scores.temporal_score,
            "content_independence": scores.content_independence_score,
        }
        expected_missing = [
            name for name, value in dimensions.items() if value is None
        ]
        if self.missing_dimensions != expected_missing:
            raise ValueError("missing_dimensions 与实际缺失分项不一致")

        static_values = (
            scores.data_record_score,
            scores.content_quality_score,
            scores.extraction_evidence_score,
        )
        if all(value is not None for value in static_values):
            expected_snapshot = round(
                0.30 * float(scores.data_record_score)
                + 0.45 * float(scores.content_quality_score)
                + 0.25 * float(scores.extraction_evidence_score),
                1,
            )
            if (
                scores.jd_snapshot_quality_score is None
                or abs(scores.jd_snapshot_quality_score - expected_snapshot) > 0.001
            ):
                raise ValueError("jd_snapshot_quality_score 与固定权重不一致")
        elif scores.jd_snapshot_quality_score is not None:
            raise ValueError("静态分项缺失时快照总分必须为 null")

        required_dimensions_present = _required_overall_dimensions_present(
            scores=scores,
            score_policy_version=self.versions.score_policy_version,
        )
        if self.score_status == "scored":
            if not required_dimensions_present or scores.jd_overall_score is None:
                raise ValueError("scored 必须具有当前策略要求的分项和综合分")
        elif self.score_status == "partial":
            if any(value is None for value in static_values):
                raise ValueError("partial 必须先完成三个静态分项")
            if required_dimensions_present or scores.jd_overall_score is not None:
                raise ValueError("partial 必须缺少当前策略要求的动态分项")
        elif self.score_status == "not_assessed":
            if all(value is not None for value in static_values):
                raise ValueError("not_assessed 必须至少缺少一个静态分项")
            if scores.jd_overall_score is not None:
                raise ValueError("not_assessed 的综合分必须为 null")
        elif self.score_status == "expired":
            if not required_dimensions_present or scores.jd_overall_score is not None:
                raise ValueError("expired 保留策略所需分项，但当前综合分必须为 null")

        if required_dimensions_present and self.score_status == "scored":
            expected_overall = _overall_score(
                scores=scores,
                score_policy_version=self.versions.score_policy_version,
            )
            if abs(float(scores.jd_overall_score) - expected_overall) > 0.001:
                raise ValueError("jd_overall_score 与版本化评分策略不一致")

        if (
            self.valid_until is not None
            and self.score_status != "expired"
            and self.valid_until <= self.score_as_of
        ):
            raise ValueError("未过期评测的 valid_until 必须晚于 score_as_of")
        if self.score_status == "expired" and (
            self.valid_until is None or self.valid_until > self.score_as_of
        ):
            raise ValueError("expired 评测必须保留已经到期的 valid_until")
        if self.temporal.score != scores.temporal_score:
            raise ValueError("temporal.score 与一级分数不一致")
        if (
            self.content_provenance.directional_derivation_risk_score is not None
            and scores.content_independence_score is not None
            and abs(
                scores.content_independence_score
                - (
                    100
                    - self.content_provenance.directional_derivation_risk_score
                )
            )
            > 0.11
        ):
            raise ValueError("内容独立性分数与方向性风险不一致")
        return self

    def as_of(self, query_as_of: datetime) -> JobComprehensiveEvaluationResult:
        """Return a non-mutating current view with explicit expiry semantics."""
        _require_aware(query_as_of, "query_as_of")
        if self.valid_until is None or query_as_of <= self.valid_until:
            return self
        if self.score_status not in {"scored", "expired"}:
            return self
        limitations = list(self.limitations)
        expiry_limitation = "综合评测已超过 valid_until，需刷新后才能参与当前排序"
        if expiry_limitation not in limitations:
            limitations.append(expiry_limitation)
        expired = self.model_copy(
            update={
                "score_status": "expired",
                "score_as_of": query_as_of,
                "scores": self.scores.model_copy(
                    update={"jd_overall_score": None}
                ),
                "limitations": limitations,
            }
        )
        return JobComprehensiveEvaluationResult.model_validate(expired.model_dump())


@dataclass(frozen=True, slots=True)
class JobQualityScoreSummary:
    snapshot_evaluation_id: str
    rubric_version: Literal["jd_comprehensive_rubric_v3.0"]
    schema_version: Literal["2.0.0"]
    score_scope: Literal["as_of_comprehensive"]
    score_status: ScoreStatus
    data_record_score: float | None
    content_quality_score: float | None
    extraction_evidence_score: float | None
    temporal_score: float | None
    content_independence_score: float | None
    jd_snapshot_quality_score: float | None
    jd_overall_score: float | None
    score_as_of: datetime
    valid_until: datetime | None
    status_observation_id: str | None
    observed_status: ObservedStatus
    status_observed_at: datetime | None
    status_confidence: float | None
    market_freshness_score: float | None
    temporal_basis: TemporalBasis
    current_active_count_eligible: bool
    missing_dimensions: tuple[MissingDimension, ...]
    corpus_scope: str | None
    corpus_snapshot_id: str | None
    corpus_record_count: int
    candidate_recall_mode: CandidateRecallMode
    embedding_model: str | None
    embedding_dimension: int | None
    score_policy_version: str
    temporal_policy_version: str
    provenance_detector_version: str
    projection_version: str
    embedding_model_version: str | None


@dataclass(frozen=True, slots=True)
class CurrentQualityScoreMetrics:
    """Time-sensitive score fields shared by detail and aggregate views."""

    score_status: ScoreStatus
    missing_dimensions: tuple[MissingDimension, ...]
    temporal_score: float | None
    valid_until: datetime | None
    jd_overall_score: float | None


def summarize_job_quality(
    *,
    snapshot_evaluation_id: str,
    result: JobComprehensiveEvaluationResult,
) -> JobQualityScoreSummary:
    scores = result.scores
    provenance = result.content_provenance
    versions = result.versions
    return JobQualityScoreSummary(
        snapshot_evaluation_id=snapshot_evaluation_id,
        rubric_version=result.rubric_version,
        schema_version=result.schema_version,
        score_scope=result.score_scope,
        score_status=result.score_status,
        data_record_score=scores.data_record_score,
        content_quality_score=scores.content_quality_score,
        extraction_evidence_score=scores.extraction_evidence_score,
        temporal_score=scores.temporal_score,
        content_independence_score=scores.content_independence_score,
        jd_snapshot_quality_score=scores.jd_snapshot_quality_score,
        jd_overall_score=scores.jd_overall_score,
        score_as_of=result.score_as_of,
        valid_until=result.valid_until,
        status_observation_id=result.status.status_observation_id,
        observed_status=result.status.observed_status,
        status_observed_at=result.status.status_observed_at,
        status_confidence=result.status.confidence,
        market_freshness_score=result.temporal.market_freshness_score,
        temporal_basis=result.temporal.basis,
        current_active_count_eligible=(
            result.status.current_active_count_eligible
        ),
        missing_dimensions=tuple(result.missing_dimensions),
        corpus_scope=provenance.corpus_scope,
        corpus_snapshot_id=provenance.corpus_snapshot_id,
        corpus_record_count=provenance.corpus_record_count,
        candidate_recall_mode=provenance.candidate_recall_mode,
        embedding_model=provenance.embedding_model,
        embedding_dimension=provenance.embedding_dimension,
        score_policy_version=versions.score_policy_version,
        temporal_policy_version=versions.temporal_policy_version,
        provenance_detector_version=versions.provenance_detector_version,
        projection_version=versions.projection_version,
        embedding_model_version=versions.embedding_model_version,
    )


@dataclass(frozen=True, slots=True)
class TemporalPolicy:
    version: str = TEMPORAL_POLICY_VERSION
    source_half_life_days: float = 7.0
    published_half_life_days: float = 60.0
    collected_half_life_days: float = 21.0
    published_estimate_max_score: float = 80.0
    collected_proxy_max_score: float = 60.0
    active_observation_sla_days: float = 1.0
    terminal_observation_sla_days: float = 7.0
    valid_for: timedelta = timedelta(hours=24)
    timezone_error_tolerance: timedelta = timedelta(hours=14)
    collected_proxy_source_types: frozenset[str] = frozenset(
        {"job_board", "company_site"}
    )

    def __post_init__(self) -> None:
        if min(
            self.source_half_life_days,
            self.published_half_life_days,
            self.collected_half_life_days,
            self.active_observation_sla_days,
            self.terminal_observation_sla_days,
        ) <= 0:
            raise ValueError("TemporalPolicy 的天数参数必须为正数")
        if any(
            not 0 < score <= 100
            for score in (
                self.published_estimate_max_score,
                self.collected_proxy_max_score,
            )
        ):
            raise ValueError("TemporalPolicy 的回退评分上限必须大于 0 且不超过 100")
        if self.valid_for <= timedelta(0):
            raise ValueError("TemporalPolicy.valid_for 必须为正数")


@dataclass(frozen=True, slots=True)
class StatusObservationInput:
    observation_id: str
    observed_status: ObservedStatus
    observed_at: datetime
    confidence: float | None = None


@dataclass(frozen=True, slots=True)
class TemporalEvaluationOutcome:
    assessment: TemporalAssessment
    status: JobStatusAssessment
    valid_until: datetime | None
    findings: tuple[JobComprehensiveFinding, ...]
    limitations: tuple[str, ...]


def evaluate_temporal_quality(
    *,
    published_at: datetime | None,
    collected_at: datetime | None,
    source_type: str | None,
    latest_observation: StatusObservationInput | None,
    score_as_of: datetime,
    policy: TemporalPolicy | None = None,
) -> TemporalEvaluationOutcome:
    policy = policy or TemporalPolicy()
    _require_aware(score_as_of, "score_as_of")
    for name, value in (
        ("published_at", published_at),
        ("collected_at", collected_at),
    ):
        if value is not None:
            _require_aware(value, name)

    findings: list[JobComprehensiveFinding] = []
    limitations: list[str] = []
    capture_score: float | None = None
    capture_lag_hours: float | None = None
    if published_at is None:
        findings.append(
            _finding(
                dimension="D1_capture_latency",
                severity="minor",
                message="来源没有可靠 published_at，无法评估采集时滞。",
                reason="PUBLISHED_AT_MISSING",
            )
        )
    elif collected_at is None:
        findings.append(
            _finding(
                dimension="D1_capture_latency",
                severity="major",
                message="记录没有可靠 collected_at，无法评估采集时滞。",
                reason="COLLECTED_AT_MISSING",
            )
        )
    else:
        lag = collected_at - published_at
        if lag < -policy.timezone_error_tolerance:
            findings.append(
                _finding(
                    dimension="D1_capture_latency",
                    severity="major",
                    message="采集时间早于发布时间，且超过允许的时区误差。",
                    reason="TEMPORAL_TIMESTAMP_CONFLICT",
                )
            )
        else:
            capture_lag_hours = round(max(lag.total_seconds(), 0) / 3600, 1)
            capture_score = score_capture_latency(capture_lag_hours)
            if lag < timedelta(0):
                findings.append(
                    _finding(
                        dimension="D1_capture_latency",
                        severity="info",
                        message="采集时间略早于发布时间，已按允许的时区误差将时滞截断为 0。",
                        reason="TEMPORAL_TIMEZONE_TOLERANCE_APPLIED",
                    )
                )

    market_score: float | None = None
    basis: TemporalBasis = "not_assessed"
    observed_status: ObservedStatus = "unknown"
    observation_id: str | None = None
    observed_at: datetime | None = None
    activity_estimate: float | None = None
    active_eligible = False

    if latest_observation is not None:
        _require_aware(latest_observation.observed_at, "status_observed_at")
        observed_status = latest_observation.observed_status
        observation_id = latest_observation.observation_id
        observed_at = latest_observation.observed_at
        if observed_at > score_as_of:
            findings.append(
                _finding(
                    dimension="D2_market_freshness",
                    severity="major",
                    message="岗位状态观察时间晚于评分基准时点。",
                    reason="STATUS_OBSERVATION_IN_FUTURE",
                )
            )
        elif observed_status in {"closed", "inactive"}:
            market_score = 0.0
            basis = "observed_status"
        elif observed_status == "active":
            age_days = max((score_as_of - observed_at).total_seconds(), 0) / 86400
            market_score = _half_life_score(
                age_days,
                policy.source_half_life_days,
                cap=100,
            )
            stale = age_days > policy.active_observation_sla_days
            basis = "stale_observed_status" if stale else "observed_status"
            active_eligible = not stale
            if stale:
                findings.append(
                    _finding(
                        dimension="D2_market_freshness",
                        severity="minor",
                        message="active 状态观察已超过来源 SLA，不能计入当前在招存量。",
                        reason="ACTIVE_OBSERVATION_STALE",
                    )
                )

    if market_score is None:
        if published_at is not None and published_at <= score_as_of:
            age_days = (score_as_of - published_at).total_seconds() / 86400
            market_score = _half_life_score(
                age_days,
                policy.published_half_life_days,
                cap=policy.published_estimate_max_score,
            )
            basis = "published_at_estimate"
            activity_estimate = round(market_score / 100, 4)
            limitations.append("市场时效来自发布时间衰减估计，不是岗位状态观察")
        elif (
            collected_at is not None
            and collected_at <= score_as_of
            and source_type in policy.collected_proxy_source_types
        ):
            age_days = (score_as_of - collected_at).total_seconds() / 86400
            market_score = _half_life_score(
                age_days,
                policy.collected_half_life_days,
                cap=policy.collected_proxy_max_score,
            )
            basis = "collected_at_proxy"
            activity_estimate = round(market_score / 100, 4)
            limitations.append("市场时效来自采集时间代理，不是岗位状态观察")
        else:
            findings.append(
                _finding(
                    dimension="D2_market_freshness",
                    severity="minor",
                    message="没有可用于市场时效评测的状态或时间证据。",
                    reason="MARKET_FRESHNESS_NOT_ASSESSED",
                )
            )

    temporal_score = (
        round(0.40 * capture_score + 0.60 * market_score, 1)
        if capture_score is not None and market_score is not None
        else None
    )
    if temporal_score is None:
        valid_until = None
    elif observed_at is not None and basis in {
        "observed_status",
        "stale_observed_status",
    }:
        sla_days = (
            policy.terminal_observation_sla_days
            if observed_status in {"closed", "inactive"}
            else policy.active_observation_sla_days
        )
        valid_until = observed_at + timedelta(days=sla_days)
    else:
        valid_until = score_as_of + policy.valid_for
    return TemporalEvaluationOutcome(
        assessment=TemporalAssessment(
            score=temporal_score,
            capture_latency_score=capture_score,
            market_freshness_score=market_score,
            capture_lag_hours=capture_lag_hours,
            basis=basis,
            policy_version=policy.version,
        ),
        status=JobStatusAssessment(
            observed_status=observed_status,
            status_observation_id=observation_id,
            status_observed_at=observed_at,
            confidence=(
                latest_observation.confidence
                if latest_observation is not None
                else None
            ),
            activity_estimate=activity_estimate,
            current_active_count_eligible=active_eligible,
        ),
        valid_until=valid_until,
        findings=tuple(findings),
        limitations=tuple(limitations),
    )


def score_capture_latency(capture_lag_hours: float) -> float:
    if capture_lag_hours < 0:
        raise ValueError("capture_lag_hours 不能为负数")
    if capture_lag_hours <= 24:
        return 100.0
    if capture_lag_hours <= 72:
        return 85.0
    if capture_lag_hours <= 7 * 24:
        return 80.0
    if capture_lag_hours <= 14 * 24:
        return 70.0
    if capture_lag_hours <= 30 * 24:
        return 60.0
    if capture_lag_hours <= 60 * 24:
        return 45.0
    if capture_lag_hours <= 90 * 24:
        return 30.0
    return 15.0


@dataclass(frozen=True, slots=True)
class ContentProjectionSegment:
    segment_id: str
    normalized_text: str


@dataclass(frozen=True, slots=True)
class ContentProjection:
    projection_text: str
    projection_hash: str
    projection_version: str
    template_segment_ids: tuple[str, ...]
    core_segment_ids: tuple[str, ...]
    core_token_count: int
    template_token_count: int
    core_segments: tuple[ContentProjectionSegment, ...]


@dataclass(frozen=True, slots=True)
class ContentCorpusRecord:
    raw_posting_id: str
    source_id: str
    title: str
    company: str | None
    location: str | None
    published_at: datetime | None
    collected_at: datetime | None
    canonical_raw_posting_id: str | None
    cleaned_content_hash: str
    cleaning_result: dict[str, Any]


@dataclass(frozen=True, slots=True)
class QualityCorpusSnapshot:
    snapshot_id: str
    records: tuple[ContentCorpusRecord, ...]
    projections: dict[str, ContentProjection]
    filter_definition: dict[str, Any]
    filter_digest: str
    record_count: int
    minimum_source_time: datetime | None
    maximum_source_time: datetime | None
    index_revision: int | None


class ContentRelationAssessment(_StrictModel):
    relation_id: str
    left_raw_posting_id: str
    right_raw_posting_id: str
    relation_type: ContentRelationType
    relation_direction: RelationDirection
    candidate_source_raw_posting_id: str | None
    lineage_root_id: str | None
    exact_hash_match: bool
    copied_span_ratio: Probability
    ngram_jaccard: Probability
    semantic_similarity: Probability | None
    template_overlap_ratio: Probability
    metadata_consistency: Probability
    chronology_confidence: Probability
    directional_derivation_risk_score: Score | None
    left_evidence_segment_ids: list[EvidenceSegmentId]
    right_evidence_segment_ids: list[EvidenceSegmentId]
    corpus_snapshot_id: str
    candidate_recall_mode: CandidateRecallMode
    detector_version: str
    embedding_model_version: str | None
    decision_source: Literal["rule"]
    review_status: ContentReviewStatus
    assessed_at: datetime

    @field_validator(
        "left_evidence_segment_ids",
        "right_evidence_segment_ids",
    )
    @classmethod
    def _unique_relation_evidence(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("关系证据 segment 不能重复")
        return values

    @model_validator(mode="after")
    def _current_detector_is_rule_only(self) -> ContentRelationAssessment:
        if self.detector_version == PROVENANCE_DETECTOR_VERSION and (
            self.decision_source != "rule"
            or self.review_status not in {"candidate", "auto_supported"}
        ):
            raise ValueError("当前 JD 内容复用检测器不接受人工决策")
        return self


@dataclass(frozen=True, slots=True)
class ContentIndependenceOutcome:
    assessment: ContentProvenanceAssessment
    dimension_scores: ContentIndependenceDimensionScores
    relations: tuple[ContentRelationAssessment, ...]
    findings: tuple[JobComprehensiveFinding, ...]
    limitations: tuple[str, ...]


def build_content_projection(record: ContentCorpusRecord) -> ContentProjection:
    document = _CLEANING_RESULT_ADAPTER.validate_python(record.cleaning_result)
    core_segments: list[ContentProjectionSegment] = []
    template_ids: list[str] = []
    core_ids: list[str] = []
    core_token_count = 0
    template_token_count = 0
    for segment in document.segments:
        if segment.kind is SegmentKind.TITLE:
            continue
        normalized = _normalize_content(segment.text)
        if not normalized:
            continue
        is_template = bool(_TEMPLATE_RE.search(segment.text)) or bool(
            _CONTACT_RE.search(segment.text)
        )
        if is_template:
            template_ids.append(segment.segment_id)
            template_token_count += len(normalized)
            continue
        core_ids.append(segment.segment_id)
        core_token_count += len(normalized)
        core_segments.append(
            ContentProjectionSegment(
                segment_id=segment.segment_id,
                normalized_text=normalized,
            )
        )
    projection_text = "\n".join(segment.normalized_text for segment in core_segments)
    projection_hash = sha256(projection_text.encode("utf-8")).hexdigest()
    return ContentProjection(
        projection_text=projection_text,
        projection_hash=projection_hash,
        projection_version=PROJECTION_VERSION,
        template_segment_ids=tuple(template_ids),
        core_segment_ids=tuple(core_ids),
        core_token_count=core_token_count,
        template_token_count=template_token_count,
        core_segments=tuple(core_segments),
    )


def build_quality_corpus_snapshot(
    *,
    workspace_id: str,
    records: tuple[ContentCorpusRecord, ...],
    corpus_record_count: int | None = None,
    index_revision: int | None = None,
    minimum_source_time: datetime | None = None,
    maximum_source_time: datetime | None = None,
    candidate_limit: int | None = None,
    trigram_threshold: float | None = None,
) -> QualityCorpusSnapshot:
    ordered_records = tuple(
        sorted(records, key=lambda record: record.raw_posting_id)
    )
    projections = {
        record.raw_posting_id: build_content_projection(record)
        for record in ordered_records
    }
    effective_record_count = (
        len(ordered_records)
        if corpus_record_count is None
        else corpus_record_count
    )
    if effective_record_count < len(ordered_records):
        raise ValueError("corpus_record_count 不能小于已验证候选记录数")
    verified_manifest = [
        {
            "raw_posting_id": record.raw_posting_id,
            "source_id": record.source_id,
            "cleaned_content_hash": record.cleaned_content_hash,
            "projection_hash": projections[record.raw_posting_id].projection_hash,
        }
        for record in ordered_records
    ]
    filter_definition: dict[str, Any] = {
        "corpus_scope": "workspace",
        "workspace_id": workspace_id,
        "detector_policy_version": PROVENANCE_DETECTOR_VERSION,
    }
    if index_revision is None:
        filter_definition["member_manifest"] = verified_manifest
    else:
        filter_definition.update(
            {
                "candidate_recall": "postgres_pg_trgm_gist_knn_v1",
                "projection_version": PROJECTION_VERSION,
                "index_revision": index_revision,
                "corpus_record_count": effective_record_count,
                "candidate_limit": candidate_limit,
                "trigram_threshold": trigram_threshold,
                "verified_candidate_manifest": verified_manifest,
            }
        )
    filter_digest = sha256(
        json.dumps(
            filter_definition,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return QualityCorpusSnapshot(
        snapshot_id=f"jdcorpus_{filter_digest[:24]}",
        records=ordered_records,
        projections=projections,
        filter_definition=filter_definition,
        filter_digest=filter_digest,
        record_count=effective_record_count,
        minimum_source_time=minimum_source_time,
        maximum_source_time=maximum_source_time,
        index_revision=index_revision,
    )


def assess_content_independence(
    target: ContentCorpusRecord,
    corpus: tuple[ContentCorpusRecord, ...],
    *,
    corpus_scope: str,
    corpus_snapshot_id: str,
    assessed_at: datetime,
    lexical_threshold: float = 0.82,
    semantic_candidates: dict[str, float] | None = None,
    embedding_model: str | None = None,
    embedding_dimension: int | None = None,
    corpus_record_count: int | None = None,
) -> ContentIndependenceOutcome:
    _require_aware(assessed_at, "assessed_at")
    if not 0 < lexical_threshold <= 1:
        raise ValueError("lexical_threshold 必须在 (0, 1] 范围内")
    records_by_id = {record.raw_posting_id: record for record in corpus}
    if target.raw_posting_id not in records_by_id:
        raise ValueError("目标 JD 必须属于 corpus snapshot")
    effective_record_count = (
        len(corpus) if corpus_record_count is None else corpus_record_count
    )
    if effective_record_count < len(corpus):
        raise ValueError("corpus_record_count 不能小于候选记录数")
    projections = {
        record_id: build_content_projection(record)
        for record_id, record in records_by_id.items()
    }
    recall_mode: CandidateRecallMode = (
        "lexical_and_embedding" if semantic_candidates is not None else "lexical_only"
    )
    limitations = [
        "内容独立性只在当前 corpus_snapshot_id 指定的授权语料范围内成立"
    ]
    if recall_mode == "lexical_only":
        limitations.append("本次候选召回未使用 Embedding 语义增强")

    target_projection = projections[target.raw_posting_id]
    comparable_ids = sorted(
        record_id
        for record_id in set(records_by_id) - {target.raw_posting_id}
        if (
            projections[record_id].projection_text
            and records_by_id[record_id].source_id != target.source_id
        )
    )
    limitations.append("同一数据源内的重复、重发和版本记录不参与跨源内容复用风险判定")
    if not target_projection.projection_text or (
        not comparable_ids and effective_record_count <= 1
    ):
        target_missing = not target_projection.projection_text
        finding = _finding(
            dimension="E_content_independence",
            severity="minor",
            message=(
                "当前 JD 没有可比较的非模板核心内容，内容独立性未评测。"
                if target_missing
                else "语料快照中没有其他可比较 JD，内容独立性未评测。"
            ),
            reason=(
                "TARGET_CORE_CONTENT_NOT_COMPARABLE"
                if target_missing
                else "CORPUS_NOT_COMPARABLE"
            ),
        )
        assessment = ContentProvenanceAssessment(
            relation=None,
            lineage_root_id=None,
            directional_derivation_risk_score=None,
            independent_signal_weight=None,
            corpus_scope=corpus_scope,
            corpus_snapshot_id=corpus_snapshot_id,
            corpus_record_count=effective_record_count,
            candidate_recall_mode=recall_mode,
            detector_version=PROVENANCE_DETECTOR_VERSION,
            embedding_model=embedding_model,
            embedding_dimension=embedding_dimension,
            review_status=None,
        )
        return ContentIndependenceOutcome(
            assessment=assessment,
            dimension_scores=ContentIndependenceDimensionScores(
                e_content_independence=None
            ),
            relations=(),
            findings=(finding,),
            limitations=tuple(limitations),
        )

    target_shingles = _shingles(target_projection.projection_text)
    shingles_by_id = {
        target.raw_posting_id: target_shingles,
        **{
            candidate_id: _shingles(projections[candidate_id].projection_text)
            for candidate_id in comparable_ids
        },
    }
    # Candidate recall is deliberately outside this verifier. Production passes
    # only the bounded union returned by PostgreSQL pg_trgm and Qdrant; offline
    # callers may pass their already bounded corpus directly.
    candidate_ids = set(comparable_ids)

    relations: list[ContentRelationAssessment] = []
    for candidate_id in sorted(candidate_ids):
        candidate = records_by_id[candidate_id]
        candidate_projection = projections[candidate_id]
        exact = (
            target_projection.projection_hash == candidate_projection.projection_hash
            or target.cleaned_content_hash == candidate.cleaned_content_hash
        )
        candidate_shingles = shingles_by_id[candidate_id]
        jaccard = jaccard_similarity(target_shingles, candidate_shingles)
        semantic_similarity = (
            _bounded(semantic_candidates[candidate_id])
            if semantic_candidates and candidate_id in semantic_candidates
            else None
        )
        target_evidence, candidate_evidence, copied_ratio = _copied_segments(
            target_projection,
            candidate_projection,
        )
        if not exact and not _passes_lexical_verification(
            jaccard=jaccard,
            copied_ratio=copied_ratio,
            lexical_threshold=lexical_threshold,
        ):
            # Database trigram search and embeddings are recall signals only. A
            # pair still needs either strong n-gram overlap or high copied-span
            # coverage before it can support a content-derived relation.
            continue
        metadata = _metadata_consistency(target, candidate)
        source_id, target_id, chronology = _direction(target, candidate)
        if chronology < _AUTO_DIRECTION_CONFIDENCE_THRESHOLD:
            source_id = None
            target_id = None
        relation_type, review_status = _classify_relation(
            target=target,
            candidate=candidate,
            exact=exact,
            jaccard=jaccard,
            copied_ratio=copied_ratio,
            source_id=source_id,
            lexical_threshold=lexical_threshold,
        )
        text_reuse = _bounded(
            0.55 * copied_ratio
            + 0.30 * jaccard
            + 0.15 * (semantic_similarity or 0)
        )
        risk = (
            (100.0 if exact else round(100 * text_reuse, 1))
            if source_id is not None
            and target_id is not None
            and review_status == "auto_supported"
            and relation_type
            in {
                "EXACT_CONTENT_DUPLICATE",
                "SAME_POSTING_REPOST",
                "REVISION_OF",
                "TEMPLATE_SIMILAR_TO",
                "CONTENT_DERIVED_FROM_CANDIDATE",
            }
            else None
        )
        left_id, right_id = sorted((target.raw_posting_id, candidate_id))
        direction: RelationDirection = "undirected"
        if source_id == left_id and target_id == right_id:
            direction = "left_to_right"
        elif source_id == right_id and target_id == left_id:
            direction = "right_to_left"
        left_evidence = (
            target_evidence if left_id == target.raw_posting_id else candidate_evidence
        )
        right_evidence = (
            target_evidence if right_id == target.raw_posting_id else candidate_evidence
        )
        relation_key = "\x1f".join(
            (
                corpus_snapshot_id,
                left_id,
                right_id,
                PROVENANCE_DETECTOR_VERSION,
            )
        )
        relations.append(
            ContentRelationAssessment(
                relation_id=f"jdrel_{sha256(relation_key.encode()).hexdigest()[:24]}",
                left_raw_posting_id=left_id,
                right_raw_posting_id=right_id,
                relation_type=relation_type,
                relation_direction=direction,
                candidate_source_raw_posting_id=source_id,
                lineage_root_id=source_id,
                exact_hash_match=exact,
                copied_span_ratio=round(copied_ratio, 4),
                ngram_jaccard=round(jaccard, 4),
                semantic_similarity=(
                    round(semantic_similarity, 4)
                    if semantic_similarity is not None
                    else None
                ),
                template_overlap_ratio=_template_overlap(
                    target_projection,
                    candidate_projection,
                ),
                metadata_consistency=round(metadata, 4),
                chronology_confidence=round(chronology, 4),
                directional_derivation_risk_score=risk,
                left_evidence_segment_ids=sorted(left_evidence),
                right_evidence_segment_ids=sorted(right_evidence),
                corpus_snapshot_id=corpus_snapshot_id,
                candidate_recall_mode=recall_mode,
                detector_version=PROVENANCE_DETECTOR_VERSION,
                embedding_model_version=embedding_model,
                decision_source="rule",
                review_status=review_status,
                assessed_at=assessed_at,
            )
        )

    incoming = [
        relation
        for relation in relations
        if relation.candidate_source_raw_posting_id is not None
        and relation.candidate_source_raw_posting_id != target.raw_posting_id
    ]
    unresolved = [
        relation
        for relation in relations
        if relation.review_status == "candidate"
        or relation.relation_type == "INCONCLUSIVE"
    ]
    findings: list[JobComprehensiveFinding] = []
    dominant: ContentRelationAssessment | None = None
    score: float | None
    if unresolved and not any(
        relation.review_status == "auto_supported"
        and relation.directional_derivation_risk_score is not None
        for relation in incoming
    ):
        score = None
        dominant = max(
            unresolved,
            key=lambda item: (item.ngram_jaccard, item.copied_span_ratio),
        )
        findings.append(
            _finding(
                dimension="E_content_independence",
                severity="major",
                message=(
                    "检测到高相似候选，但自动规则缺少可靠的来源方向证据，"
                    "本次不确认内容派生关系。"
                ),
                reason="CONTENT_RELATION_INCONCLUSIVE",
                evidence_segment_ids=(
                    dominant.left_evidence_segment_ids
                    if dominant.left_raw_posting_id == target.raw_posting_id
                    else dominant.right_evidence_segment_ids
                ),
            )
        )
    else:
        supported_incoming = [
            relation
            for relation in incoming
            if relation.review_status == "auto_supported"
            and relation.directional_derivation_risk_score is not None
        ]
        if supported_incoming:
            dominant = max(
                supported_incoming,
                key=lambda item: float(item.directional_derivation_risk_score or 0),
            )
            score = round(
                100 - float(dominant.directional_derivation_risk_score),
                1,
            )
            findings.append(
                _finding(
                    dimension="E_content_independence",
                    severity=("major" if score < 50 else "minor"),
                    message="检测到有方向证据支持的非模板内容复用关系。",
                    reason="DIRECTIONAL_CONTENT_REUSE_SUPPORTED",
                    evidence_segment_ids=(
                        dominant.left_evidence_segment_ids
                        if dominant.left_raw_posting_id == target.raw_posting_id
                        else dominant.right_evidence_segment_ids
                    ),
                )
            )
        else:
            score = 100.0

    relation_type: ContentRelationType = (
        dominant.relation_type if dominant is not None else "UNIQUE_WITHIN_CORPUS"
    )
    lineage_root = (
        dominant.lineage_root_id if dominant is not None else target.raw_posting_id
    )
    risk = (
        dominant.directional_derivation_risk_score
        if dominant is not None
        else 0.0
    )
    review_status: AutomaticContentDecisionStatus = (
        dominant.review_status if dominant is not None else "auto_supported"
    )
    independent_weight = (
        None
        if score is None
        else (
            1.0
            if lineage_root == target.raw_posting_id
            else 0.0
        )
    )
    assessment = ContentProvenanceAssessment(
        relation=relation_type,
        lineage_root_id=lineage_root,
        directional_derivation_risk_score=(risk if score is not None else None),
        independent_signal_weight=independent_weight,
        corpus_scope=corpus_scope,
        corpus_snapshot_id=corpus_snapshot_id,
        corpus_record_count=effective_record_count,
        candidate_recall_mode=recall_mode,
        detector_version=PROVENANCE_DETECTOR_VERSION,
        embedding_model=embedding_model,
        embedding_dimension=embedding_dimension,
        review_status=review_status,
    )
    return ContentIndependenceOutcome(
        assessment=assessment,
        dimension_scores=ContentIndependenceDimensionScores(
            e_content_independence=score
        ),
        relations=tuple(relations),
        findings=tuple(findings),
        limitations=tuple(
            (
                *limitations,
                "自动规则证据不足的高相似关系仅标记为无法确认，不进入人工复核流程",
            )
            if unresolved
            else limitations
        ),
    )


def _score_deduplication_process(
    provenance: ContentIndependenceOutcome,
) -> float:
    assessment = provenance.assessment
    if assessment.corpus_snapshot_id is None:
        return 0.0
    score = 20.0
    if assessment.corpus_record_count > 1:
        score += 20.0
    if assessment.relation is not None:
        # A5 measures whether the bounded detection process ran and produced an
        # explicit machine outcome. It must not reward or punish whether the
        # cross-source reuse detector could prove a source direction.
        score += 60.0
    return score


def _score_data_record(dimensions: DataRecordDimensionScores) -> float:
    return round(
        0.25 * dimensions.a1_raw_content_integrity
        + 0.20 * dimensions.a2_source_metadata
        + 0.20 * dimensions.a3_time_and_version
        + 0.15 * dimensions.a4_reproducibility
        + 0.20 * dimensions.a5_deduplication_and_lineage,
        1,
    )


def _required_overall_values_present(
    *,
    values: dict[MissingDimension, float | None],
    score_policy_version: str,
) -> bool:
    required: tuple[MissingDimension, ...]
    if score_policy_version == LEGACY_SCORE_POLICY_VERSION:
        required = (
            "data_record",
            "content_quality",
            "extraction_evidence",
            "temporal",
            "content_independence",
        )
    elif score_policy_version in {
        PREVIOUS_SCORE_POLICY_VERSION,
        SCORE_POLICY_VERSION,
    }:
        required = (
            "data_record",
            "content_quality",
            "extraction_evidence",
            "temporal",
        )
    else:
        raise ValueError(f"不支持的 JD 综合评分策略: {score_policy_version}")
    return all(values[name] is not None for name in required)


def _required_overall_dimensions_present(
    *,
    scores: JobComprehensiveScores,
    score_policy_version: str,
) -> bool:
    return _required_overall_values_present(
        values={
            "data_record": scores.data_record_score,
            "content_quality": scores.content_quality_score,
            "extraction_evidence": scores.extraction_evidence_score,
            "temporal": scores.temporal_score,
            "content_independence": scores.content_independence_score,
        },
        score_policy_version=score_policy_version,
    )


def _overall_score_from_values(
    *,
    values: dict[MissingDimension, float | None],
    score_policy_version: str,
) -> float:
    if not _required_overall_values_present(
        values=values,
        score_policy_version=score_policy_version,
    ):
        raise ValueError("当前评分策略要求的 JD 综合分项不完整")
    weighted = (
        0.20 * float(values["data_record"])
        + 0.30 * float(values["content_quality"])
        + 0.20 * float(values["extraction_evidence"])
        + 0.15 * float(values["temporal"])
    )
    if score_policy_version == LEGACY_SCORE_POLICY_VERSION:
        weighted += 0.15 * float(values["content_independence"])
        return round(weighted, 1)
    # Policies v3-v4 keep the relative A/B/C/D weights from v2 but treat the E
    # content-reuse signal as a standalone diagnostic instead of a global score.
    return round(weighted / 0.85, 1)


def _overall_score(
    *,
    scores: JobComprehensiveScores,
    score_policy_version: str,
) -> float:
    return _overall_score_from_values(
        values={
            "data_record": scores.data_record_score,
            "content_quality": scores.content_quality_score,
            "extraction_evidence": scores.extraction_evidence_score,
            "temporal": scores.temporal_score,
            "content_independence": scores.content_independence_score,
        },
        score_policy_version=score_policy_version,
    )


def compose_comprehensive_evaluation(
    *,
    static_result: JobQualityEvaluationResult,
    temporal: TemporalEvaluationOutcome,
    provenance: ContentIndependenceOutcome,
    score_as_of: datetime,
    embedding_model_version: str | None = None,
) -> JobComprehensiveEvaluationResult:
    _require_aware(score_as_of, "score_as_of")
    static_scores = static_result.scores
    deduplication_score = _score_deduplication_process(provenance)
    data_dimensions = static_result.dimension_scores.data_record.model_copy(
        update={"a5_deduplication_and_lineage": deduplication_score}
    )
    data_record_score = _score_data_record(data_dimensions)
    snapshot_score = round(
        0.30 * data_record_score
        + 0.45 * static_scores.content_quality_score
        + 0.25 * static_scores.extraction_evidence_score,
        1,
    )
    temporal_score = temporal.assessment.score
    independence_score = provenance.dimension_scores.e_content_independence
    missing: list[MissingDimension] = []
    if temporal_score is None:
        missing.append("temporal")
    if independence_score is None:
        missing.append("content_independence")
    required_missing = temporal_score is None
    expired = (
        not required_missing
        and temporal.valid_until is not None
        and temporal.valid_until <= score_as_of
    )
    status: ScoreStatus = (
        "partial" if required_missing else "expired" if expired else "scored"
    )
    overall_score = (
        None
        if status != "scored"
        else _overall_score(
            scores=JobComprehensiveScores(
                data_record_score=data_record_score,
                content_quality_score=static_scores.content_quality_score,
                extraction_evidence_score=static_scores.extraction_evidence_score,
                temporal_score=temporal_score,
                content_independence_score=independence_score,
                jd_snapshot_quality_score=snapshot_score,
                jd_overall_score=None,
            ),
            score_policy_version=SCORE_POLICY_VERSION,
        )
    )
    findings = [
        JobComprehensiveFinding.model_validate(finding.model_dump())
        for finding in static_result.findings
        if finding.machine_reason_code != "NEAR_DUPLICATE_NOT_ASSESSED"
    ]
    if deduplication_score < 100:
        findings.append(
            _finding(
                dimension="A5_deduplication_and_lineage",
                severity="minor",
                message="当前语料缺少可比较的非模板内容，来源谱系未完整评测。",
                reason="DEDUPLICATION_CORPUS_NOT_COMPARABLE",
            )
        )
    findings.extend(temporal.findings)
    findings.extend(provenance.findings)
    limitations = list(
        dict.fromkeys(
            [
                *static_result.limitations,
                *temporal.limitations,
                *provenance.limitations,
            ]
        )
    )
    return JobComprehensiveEvaluationResult(
        schema_version=SCHEMA_VERSION,
        jd_id=static_result.jd_id,
        snapshot_id=static_result.snapshot_id,
        rubric_version=RUBRIC_VERSION,
        score_scope="as_of_comprehensive",
        score_status=status,
        score_as_of=score_as_of,
        valid_until=temporal.valid_until,
        missing_dimensions=missing,
        scores=JobComprehensiveScores(
            data_record_score=data_record_score,
            content_quality_score=static_scores.content_quality_score,
            extraction_evidence_score=static_scores.extraction_evidence_score,
            temporal_score=temporal_score,
            content_independence_score=independence_score,
            jd_snapshot_quality_score=snapshot_score,
            jd_overall_score=overall_score,
        ),
        dimension_scores=JobComprehensiveDimensionScores(
            data_record=data_dimensions,
            content_quality=static_result.dimension_scores.content_quality,
            extraction_evidence=static_result.dimension_scores.extraction_evidence,
            temporal=TemporalDimensionScores(
                d1_capture_latency=temporal.assessment.capture_latency_score,
                d2_market_freshness=temporal.assessment.market_freshness_score,
            ),
            content_independence=provenance.dimension_scores,
        ),
        temporal=temporal.assessment,
        status=temporal.status,
        content_provenance=provenance.assessment,
        usage=JobComprehensiveUsage(
            allow_extraction=static_result.usage.allow_extraction,
            graph_eligibility=static_result.usage.graph_eligibility,
            allow_formal_graph_publish=static_result.usage.allow_formal_graph_publish,
            allow_ontology_expansion=static_result.usage.allow_ontology_expansion,
            current_active_count_eligible=(
                temporal.status.current_active_count_eligible
            ),
        ),
        findings=_deduplicate_findings(findings),
        limitations=limitations,
        versions=JobComprehensiveVersions(
            score_policy_version=SCORE_POLICY_VERSION,
            cleaning_schema_version=(
                static_result.versions.cleaning_schema_version
            ),
            extraction_schema_version=(
                static_result.versions.extraction_schema_version
            ),
            extractor_version=static_result.versions.extractor_version,
            verifier_version=static_result.versions.verifier_version,
            ontology_version=static_result.versions.ontology_version,
            temporal_policy_version=temporal.assessment.policy_version,
            provenance_detector_version=provenance.assessment.detector_version,
            projection_version=PROJECTION_VERSION,
            embedding_model_version=embedding_model_version,
        ),
    )


def recompose_current_quality_metrics(
    *,
    data_record_score: float | None,
    content_quality_score: float | None,
    extraction_evidence_score: float | None,
    content_independence_score: float | None,
    temporal: TemporalEvaluationOutcome,
    score_as_of: datetime,
    score_policy_version: str,
) -> CurrentQualityScoreMetrics:
    """Recompute the current status and overall score from persisted static scores.

    ``score_policy_version`` must be the version the snapshot was **scored
    under**, not the current one: v2 and v3 required fewer dimensions for an
    overall score, so recomposing an old evaluation under v4 would demote it to
    ``partial`` for a dimension that did not exist when it was written.
    """

    _require_aware(score_as_of, "score_as_of")
    values: dict[MissingDimension, float | None] = {
        "data_record": data_record_score,
        "content_quality": content_quality_score,
        "extraction_evidence": extraction_evidence_score,
        "temporal": temporal.assessment.score,
        "content_independence": content_independence_score,
    }
    missing = tuple(name for name, value in values.items() if value is None)
    static_missing = any(
        values[name] is None
        for name in ("data_record", "content_quality", "extraction_evidence")
    )
    required_dimensions_present = _required_overall_values_present(
        values=values,
        score_policy_version=score_policy_version,
    )
    expired = (
        required_dimensions_present
        and temporal.valid_until is not None
        and temporal.valid_until <= score_as_of
    )
    status: ScoreStatus = (
        "not_assessed"
        if static_missing
        else "partial"
        if not required_dimensions_present
        else "expired"
        if expired
        else "scored"
    )
    overall_score = (
        _overall_score_from_values(
            values=values,
            score_policy_version=score_policy_version,
        )
        if status == "scored"
        else None
    )
    return CurrentQualityScoreMetrics(
        score_status=status,
        missing_dimensions=missing,
        temporal_score=temporal.assessment.score,
        valid_until=temporal.valid_until,
        jd_overall_score=overall_score,
    )


def recompose_comprehensive_evaluation(
    *,
    snapshot: JobComprehensiveEvaluationResult,
    temporal: TemporalEvaluationOutcome,
    score_as_of: datetime,
) -> JobComprehensiveEvaluationResult:
    """Compose a current view without changing the persisted score snapshot."""

    scores = snapshot.scores
    metrics = recompose_current_quality_metrics(
        data_record_score=scores.data_record_score,
        content_quality_score=scores.content_quality_score,
        extraction_evidence_score=scores.extraction_evidence_score,
        content_independence_score=scores.content_independence_score,
        temporal=temporal,
        score_as_of=score_as_of,
        score_policy_version=snapshot.versions.score_policy_version,
    )
    findings = [
        finding
        for finding in snapshot.findings
        if finding.dimension not in {"D1_capture_latency", "D2_market_freshness"}
    ]
    findings.extend(temporal.findings)
    temporal_limitations = {
        "市场时效来自发布时间衰减估计，不是岗位状态观察",
        "市场时效来自采集时间代理，不是岗位状态观察",
        "综合评测已超过 valid_until，需刷新后才能参与当前排序",
    }
    limitations = [
        limitation
        for limitation in snapshot.limitations
        if limitation not in temporal_limitations
    ]
    limitations.extend(temporal.limitations)
    if metrics.score_status == "expired":
        limitations.append("状态证据已超过 valid_until，需刷新后才能参与当前排序")

    current = snapshot.model_copy(
        update={
            "score_status": metrics.score_status,
            "score_as_of": score_as_of,
            "valid_until": metrics.valid_until,
            "missing_dimensions": list(metrics.missing_dimensions),
            "scores": snapshot.scores.model_copy(
                update={
                    "temporal_score": metrics.temporal_score,
                    "jd_overall_score": metrics.jd_overall_score,
                }
            ),
            "dimension_scores": snapshot.dimension_scores.model_copy(
                update={
                    "temporal": TemporalDimensionScores(
                        d1_capture_latency=(
                            temporal.assessment.capture_latency_score
                        ),
                        d2_market_freshness=(
                            temporal.assessment.market_freshness_score
                        ),
                    )
                }
            ),
            "temporal": temporal.assessment,
            "status": temporal.status,
            "usage": snapshot.usage.model_copy(
                update={
                    "current_active_count_eligible": (
                        temporal.status.current_active_count_eligible
                    )
                }
            ),
            "findings": _deduplicate_findings(findings),
            "limitations": list(dict.fromkeys(limitations)),
            "versions": snapshot.versions.model_copy(
                update={
                    "temporal_policy_version": temporal.assessment.policy_version
                }
            ),
        }
    )
    return JobComprehensiveEvaluationResult.model_validate(current.model_dump())


def summarize_current_job_quality(
    *,
    snapshot_evaluation_id: str,
    snapshot: JobComprehensiveEvaluationResult,
    published_at: datetime | None,
    collected_at: datetime | None,
    source_type: str | None,
    latest_observation: StatusObservationInput | None,
    query_as_of: datetime,
    policy: TemporalPolicy | None = None,
) -> JobQualityScoreSummary:
    temporal = evaluate_temporal_quality(
        published_at=published_at,
        collected_at=collected_at,
        source_type=source_type,
        latest_observation=latest_observation,
        score_as_of=query_as_of,
        policy=policy,
    )
    current = recompose_comprehensive_evaluation(
        snapshot=snapshot,
        temporal=temporal,
        score_as_of=query_as_of,
    )
    return summarize_job_quality(
        snapshot_evaluation_id=snapshot_evaluation_id,
        result=current,
    )


def _classify_relation(
    *,
    target: ContentCorpusRecord,
    candidate: ContentCorpusRecord,
    exact: bool,
    jaccard: float,
    copied_ratio: float,
    source_id: str | None,
    lexical_threshold: float,
) -> tuple[ContentRelationType, AutomaticContentDecisionStatus]:
    if source_id is None:
        return "INCONCLUSIVE", "candidate"
    same_company = _same_text(target.company, candidate.company)
    same_title = _same_text(target.title, candidate.title)
    if exact:
        if same_company and same_title:
            return "SAME_POSTING_REPOST", "auto_supported"
        return "EXACT_CONTENT_DUPLICATE", "auto_supported"
    high_confidence = (
        copied_ratio >= _MIN_AUTO_SUPPORTED_COPIED_SPAN_RATIO
        and _passes_lexical_verification(
            jaccard=jaccard,
            copied_ratio=copied_ratio,
            lexical_threshold=lexical_threshold,
        )
    )
    if same_company and same_title:
        return (
            "REVISION_OF",
            "auto_supported" if high_confidence else "candidate",
        )
    if same_company:
        return (
            "TEMPLATE_SIMILAR_TO",
            "auto_supported" if high_confidence else "candidate",
        )
    return (
        "CONTENT_DERIVED_FROM_CANDIDATE",
        "auto_supported" if high_confidence else "candidate",
    )


def _direction(
    left: ContentCorpusRecord,
    right: ContentCorpusRecord,
) -> tuple[str | None, str | None, float]:
    if left.canonical_raw_posting_id == right.raw_posting_id:
        return right.raw_posting_id, left.raw_posting_id, 1.0
    if right.canonical_raw_posting_id == left.raw_posting_id:
        return left.raw_posting_id, right.raw_posting_id, 1.0
    for confidence, left_time, right_time in (
        (1.0, left.published_at, right.published_at),
        (0.6, left.collected_at, right.collected_at),
    ):
        if left_time is None or right_time is None or left_time == right_time:
            continue
        _require_aware(left_time, "candidate_time")
        _require_aware(right_time, "candidate_time")
        if left_time < right_time:
            return left.raw_posting_id, right.raw_posting_id, confidence
        return right.raw_posting_id, left.raw_posting_id, confidence
    return None, None, 0.0


def _copied_segments(
    left: ContentProjection,
    right: ContentProjection,
) -> tuple[set[str], set[str], float]:
    left_ids: set[str] = set()
    right_ids: set[str] = set()
    copied_characters = 0
    for left_segment in left.core_segments:
        best: tuple[int, str] | None = None
        for right_segment in right.core_segments:
            matching_characters = sum(
                block.size
                for block in LCSseq.opcodes(
                    left_segment.normalized_text,
                    right_segment.normalized_text,
                ).as_matching_blocks()
                if block.size >= _MIN_MATCHING_BLOCK_SIZE
            )
            if best is None or matching_characters > best[0]:
                best = (matching_characters, right_segment.segment_id)
        if best is None:
            continue
        copied_ratio = best[0] / len(left_segment.normalized_text)
        if copied_ratio >= _MIN_SEGMENT_COPIED_RATIO:
            left_ids.add(left_segment.segment_id)
            right_ids.add(best[1])
            copied_characters += best[0]
    ratio = (
        min(copied_characters / left.core_token_count, 1.0)
        if left.core_token_count
        else 0.0
    )
    return left_ids, right_ids, ratio


def _metadata_consistency(
    left: ContentCorpusRecord,
    right: ContentCorpusRecord,
) -> float:
    fields = (
        (left.title, right.title),
        (left.company, right.company),
        (left.location, right.location),
    )
    known = [(a, b) for a, b in fields if a and b]
    if not known:
        return 0.0
    return sum(1 for a, b in known if _same_text(a, b)) / len(known)


def _template_overlap(left: ContentProjection, right: ContentProjection) -> float:
    left_total = left.core_token_count + left.template_token_count
    right_total = right.core_token_count + right.template_token_count
    if not left_total or not right_total:
        return 0.0
    return round(
        min(
            left.template_token_count / left_total,
            right.template_token_count / right_total,
        ),
        4,
    )


def _normalize_content(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    normalized = _CONTACT_RE.sub(" ", normalized)
    return _SPACE_AND_PUNCTUATION_RE.sub("", normalized)


def _shingles(value: str, size: int = 5) -> set[str]:
    compact = _normalize_content(value)
    if not compact:
        return set()
    if len(compact) <= size:
        return {compact}
    return {compact[index : index + size] for index in range(len(compact) - size + 1)}


def _fuzzy_jaccard_threshold(lexical_threshold: float) -> float:
    return max(
        _MIN_FUZZY_JACCARD,
        lexical_threshold - _FUZZY_JACCARD_DISCOUNT,
    )


def _passes_lexical_verification(
    *,
    jaccard: float,
    copied_ratio: float,
    lexical_threshold: float,
) -> bool:
    if jaccard >= lexical_threshold:
        return True
    return (
        jaccard >= _fuzzy_jaccard_threshold(lexical_threshold)
        and copied_ratio >= _MIN_FUZZY_COPIED_SPAN_RATIO
    )


def _same_text(left: str | None, right: str | None) -> bool:
    return bool(left and right and _normalize_content(left) == _normalize_content(right))


def _half_life_score(age_days: float, half_life_days: float, *, cap: float) -> float:
    return round(min(cap, 100 * math.pow(2, -max(age_days, 0) / half_life_days)), 1)


def _bounded(value: float) -> float:
    return min(max(float(value), 0.0), 1.0)


def _finding(
    *,
    dimension: FindingDimension,
    severity: FindingSeverity,
    message: str,
    reason: str,
    evidence_segment_ids: list[str] | None = None,
) -> JobComprehensiveFinding:
    evidence = evidence_segment_ids or []
    return JobComprehensiveFinding(
        dimension=dimension,
        severity=severity,
        message=message,
        evidence_segment_ids=evidence,
        evidence_not_available=not evidence,
        machine_reason_code=reason,
        remediation=None,
        source="rule",
    )


def _deduplicate_findings(
    findings: list[JobComprehensiveFinding],
) -> list[JobComprehensiveFinding]:
    seen: set[tuple[str, str, tuple[str, ...]]] = set()
    result: list[JobComprehensiveFinding] = []
    for finding in findings:
        key = (
            finding.dimension,
            finding.message,
            tuple(finding.evidence_segment_ids),
        )
        if key not in seen:
            seen.add(key)
            result.append(finding)
    return result


def _require_aware(value: datetime, name: str) -> None:
    if value.utcoffset() is None:
        raise ValueError(f"{name} 必须包含时区")


def utc_now() -> datetime:
    return datetime.now(UTC)


__all__ = [
    "CandidateRecallMode",
    "ContentCorpusRecord",
    "ContentIndependenceOutcome",
    "ContentProjection",
    "ContentProvenanceAssessment",
    "ContentRelationAssessment",
    "CurrentQualityScoreMetrics",
    "JobComprehensiveEvaluationResult",
    "JobQualityScoreSummary",
    "PROJECTION_VERSION",
    "PREVIOUS_SCORE_POLICY_VERSION",
    "PROVENANCE_DETECTOR_VERSION",
    "QualityCorpusSnapshot",
    "RUBRIC_VERSION",
    "SCHEMA_VERSION",
    "SCORE_POLICY_VERSION",
    "StatusObservationInput",
    "TEMPORAL_POLICY_VERSION",
    "TemporalEvaluationOutcome",
    "TemporalPolicy",
    "assess_content_independence",
    "build_content_projection",
    "build_quality_corpus_snapshot",
    "compose_comprehensive_evaluation",
    "evaluate_temporal_quality",
    "recompose_comprehensive_evaluation",
    "recompose_current_quality_metrics",
    "score_capture_latency",
    "summarize_current_job_quality",
    "summarize_job_quality",
]
