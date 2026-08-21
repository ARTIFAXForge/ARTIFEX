from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from time import perf_counter
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationInfo,
    field_validator,
    model_validator,
)

from artifex.cleaning import JobCleaningResult
from artifex.core.settings import Settings
from artifex.extraction import JobExtractionOutcome
from artifex.llm import StructuredLLMRuntime
from artifex.llm.model import build_llm_model_settings
from artifex.llm.prompts.job_quality_evaluation import (
    JOB_QUALITY_EVALUATION_INSTRUCTIONS,
    JOB_QUALITY_EVALUATION_PROMPT_VERSION,
    render_job_quality_evaluation_prompt,
)


SCHEMA_VERSION = "1.0.0"
RUBRIC_VERSION = "jd_offline_rubric_v2.0"
EVALUATOR_VERSION = "jd-quality-evaluator/1.0.0"

Score = Annotated[float, Field(ge=0, le=100)]
EvidenceSegmentId = Annotated[
    str,
    StringConstraints(pattern=r"^seg_[A-Za-z0-9_-]+$"),
]
FindingSeverity = Literal["info", "minor", "major", "critical"]
FindingSource = Literal["rule", "llm"]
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
]
LLMFindingDimension = Literal[
    "B1_core_content_completeness",
    "B2_responsibility_specificity",
    "B3_requirement_specificity",
    "B4_internal_consistency",
    "B5_information_density",
    "B6_extractability",
    "B7_evidence_friendliness",
    "C2_semantic_support",
    "C3_relation_strength",
    "C4_entity_normalization",
]

_CLEANING_RESULT_ADAPTER = TypeAdapter(JobCleaningResult)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LLMContentDimensionScores(_StrictModel):
    b1_core_content_completeness: Score
    b2_responsibility_specificity: Score
    b3_requirement_specificity: Score
    b4_internal_consistency: Score
    b5_information_density: Score
    b6_extractability: Score
    b7_evidence_friendliness: Score


class LLMExtractionDimensionScores(_StrictModel):
    c2_semantic_support: Score
    c3_relation_strength: Score
    c4_entity_normalization: Score


class LLMQualityFinding(_StrictModel):
    dimension: LLMFindingDimension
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

    @field_validator("evidence_segment_ids")
    @classmethod
    def _unique_evidence_ids(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("evidence_segment_ids 不能包含重复值")
        return values

    @model_validator(mode="after")
    def _evidence_location_is_explicit(self) -> LLMQualityFinding:
        if bool(self.evidence_segment_ids) == self.evidence_not_available:
            raise ValueError(
                "finding 必须引用 evidence segment，或明确 evidence_not_available"
            )
        return self


class JobQualityLLMAssessment(_StrictModel):
    content: LLMContentDimensionScores
    extraction: LLMExtractionDimensionScores
    findings: list[LLMQualityFinding]

    @model_validator(mode="after")
    def _validate_evidence_references(
        self,
        info: ValidationInfo,
    ) -> JobQualityLLMAssessment:
        context = info.context if isinstance(info.context, dict) else {}
        allowed = context.get("evidence_segment_ids")
        if allowed is None:
            return self
        referenced = {
            segment_id
            for finding in self.findings
            for segment_id in finding.evidence_segment_ids
        }
        unknown = referenced - set(allowed)
        if unknown:
            raise ValueError(
                "评分结果引用了不存在的 evidence segment: "
                + ", ".join(sorted(unknown))
            )
        return self


class DataRecordDimensionScores(_StrictModel):
    a1_raw_content_integrity: Score
    a2_source_metadata: Score
    a3_time_and_version: Score
    a4_reproducibility: Score
    a5_deduplication_and_lineage: Score


class ContentQualityDimensionScores(_StrictModel):
    b1_core_content_completeness: Score
    b2_responsibility_specificity: Score
    b3_requirement_specificity: Score
    b4_internal_consistency: Score
    b5_information_density: Score
    b6_extractability: Score
    b7_evidence_friendliness: Score


class ExtractionEvidenceDimensionScores(_StrictModel):
    c1_evidence_reference_validity: Score
    c2_semantic_support: Score
    c3_relation_strength: Score
    c4_entity_normalization: Score
    c5_schema_and_business_constraints: Score
    c6_reproducibility: Score


class JobQualityDimensionScores(_StrictModel):
    data_record: DataRecordDimensionScores
    content_quality: ContentQualityDimensionScores
    extraction_evidence: ExtractionEvidenceDimensionScores


class JobQualityScores(_StrictModel):
    data_record_score: Score
    content_quality_score: Score
    extraction_evidence_score: Score
    jd_quality_score: Score


class JobObservedStatus(_StrictModel):
    observed_status: Literal["unknown", "active", "inactive", "closed"]
    status_observed_at: datetime | None
    activity_estimate: Annotated[float, Field(ge=0, le=1)] | None
    current_active_count_eligible: bool


class JobDuplicateAssessment(_StrictModel):
    cluster_id: str
    relation: Literal["CANONICAL_CONTENT", "EXACT_CONTENT_DUPLICATE"]
    representative: bool
    lineage_root_id: str
    content_novelty_score: Annotated[float, Field(ge=0, le=1)]
    independent_signal_weight: Annotated[float, Field(ge=0, le=1)]


class JobQualityUsage(_StrictModel):
    allow_extraction: bool
    graph_eligibility: bool
    allow_formal_graph_publish: bool
    allow_ontology_expansion: bool


class JobQualityFinding(_StrictModel):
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
    def _evidence_location_is_explicit(self) -> JobQualityFinding:
        if bool(self.evidence_segment_ids) == self.evidence_not_available:
            raise ValueError(
                "finding 必须引用 evidence segment，或明确 evidence_not_available"
            )
        return self


class JobQualityVersions(_StrictModel):
    cleaning_schema_version: str
    extraction_schema_version: str
    extractor_version: str
    verifier_version: str
    ontology_version: str | None


class JobQualityEvaluationResult(_StrictModel):
    schema_version: Literal["1.0.0"]
    jd_id: str
    snapshot_id: str
    rubric_version: Literal["jd_offline_rubric_v2.0"]
    score_scope: Literal["offline_snapshot"]
    score_status: Literal["scored"]
    scores: JobQualityScores
    dimension_scores: JobQualityDimensionScores
    status: JobObservedStatus
    duplicate: JobDuplicateAssessment
    usage: JobQualityUsage
    findings: list[JobQualityFinding]
    limitations: list[str]
    versions: JobQualityVersions

    @field_validator("limitations")
    @classmethod
    def _unique_limitations(cls, values: list[str]) -> list[str]:
        if not values:
            raise ValueError("limitations 不能为空")
        if len(values) != len(set(values)):
            raise ValueError("limitations 不能包含重复值")
        return values

    @model_validator(mode="after")
    def _scores_match_fixed_weights(self) -> JobQualityEvaluationResult:
        expected_data = _weighted_score(
            self.dimension_scores.data_record,
            {
                "a1_raw_content_integrity": 25,
                "a2_source_metadata": 20,
                "a3_time_and_version": 20,
                "a4_reproducibility": 15,
                "a5_deduplication_and_lineage": 20,
            },
        )
        expected_content = _weighted_score(
            self.dimension_scores.content_quality,
            {
                "b1_core_content_completeness": 20,
                "b2_responsibility_specificity": 15,
                "b3_requirement_specificity": 15,
                "b4_internal_consistency": 15,
                "b5_information_density": 10,
                "b6_extractability": 10,
                "b7_evidence_friendliness": 15,
            },
        )
        expected_extraction = _weighted_score(
            self.dimension_scores.extraction_evidence,
            {
                "c1_evidence_reference_validity": 30,
                "c2_semantic_support": 25,
                "c3_relation_strength": 15,
                "c4_entity_normalization": 15,
                "c5_schema_and_business_constraints": 10,
                "c6_reproducibility": 5,
            },
        )
        expected_total = round(
            0.30 * expected_data
            + 0.45 * expected_content
            + 0.25 * expected_extraction,
            1,
        )
        expected = (
            expected_data,
            expected_content,
            expected_extraction,
            expected_total,
        )
        actual = (
            self.scores.data_record_score,
            self.scores.content_quality_score,
            self.scores.extraction_evidence_score,
            self.scores.jd_quality_score,
        )
        if any(abs(left - right) > 0.001 for left, right in zip(actual, expected)):
            raise ValueError("scores 与固定维度权重不一致")
        return self


@dataclass(frozen=True, slots=True)
class JobQualityEvaluationContext:
    jd_id: str
    raw_posting_id: str
    cleaned_posting_id: str
    source_id: str
    external_id: str
    title: str
    company: str | None
    location: str | None
    raw_text: str
    source_url: str | None
    raw_content_hash: str
    published_at: datetime | None
    collected_at: datetime | None
    source_name: str | None
    source_type: str | None
    cleaned_content_hash: str
    canonical_raw_posting_id: str | None
    dedup_status: str
    cleaning_result: dict[str, Any]


@dataclass(frozen=True, slots=True)
class JobQualityEvaluationOutcome:
    result: JobQualityEvaluationResult
    llm_assessment: JobQualityLLMAssessment
    raw_response: dict[str, Any]
    input_tokens: int
    output_tokens: int
    latency_ms: int


class JobQualityEvaluationError(RuntimeError):
    """Raised when a parsed JD cannot produce a valid quality evaluation."""


class JobQualityEvaluator:
    def __init__(self, runtime: StructuredLLMRuntime, settings: Settings) -> None:
        llm_config = settings.llm_profile("agent")
        self.model_name = runtime.model_name
        self.runtime_provider = runtime.provider
        self.endpoint_hostname = runtime.endpoint_hostname
        self.output_strategy = runtime.output_strategy
        self.prompt_version = JOB_QUALITY_EVALUATION_PROMPT_VERSION
        self.schema_version = SCHEMA_VERSION
        self.rubric_version = RUBRIC_VERSION
        self.evaluator_version = EVALUATOR_VERSION
        self._runtime = runtime
        self._model_settings = build_llm_model_settings(llm_config)
        self._retries = llm_config.max_retries
        self._run_timeout_seconds = llm_config.timeout_seconds * max(
            llm_config.max_retries + 1,
            1,
        )

    async def evaluate(
        self,
        context: JobQualityEvaluationContext,
        extraction: JobExtractionOutcome,
        *,
        extraction_model_name: str,
        extraction_prompt_version: str,
        extractor_version: str,
    ) -> JobQualityEvaluationOutcome:
        try:
            document = _CLEANING_RESULT_ADAPTER.validate_python(
                context.cleaning_result
            )
        except Exception as error:
            raise JobQualityEvaluationError(
                "持久化的岗位清洗结果不符合评分输入契约"
            ) from error

        segment_ids = frozenset(segment.segment_id for segment in document.segments)
        unknown_evidence = extraction.result.evidence_segment_ids() - segment_ids
        if unknown_evidence:
            raise JobQualityEvaluationError(
                "岗位抽取结果引用了当前快照之外的 evidence segment"
            )

        prompt_payload = {
            "rubric_version": RUBRIC_VERSION,
            "record": {
                "source_id": context.source_id,
                "external_id": context.external_id,
                "title": context.title,
                "company": context.company,
                "location": context.location,
                "source_url": context.source_url,
                "published_at": context.published_at,
                "collected_at": context.collected_at,
                "raw_text": context.raw_text,
            },
            "cleaning": {
                "schema_version": document.schema_version,
                "normalized_title": document.normalized_title,
                "normalized_text": document.normalized_text,
                "removed_duplicate_count": document.removed_duplicate_count,
                "warnings": list(document.warnings),
                "segments": [
                    {
                        "segment_id": segment.segment_id,
                        "kind": str(segment.kind),
                        "text": segment.text,
                    }
                    for segment in document.segments
                ],
            },
            "extraction": extraction.result.model_dump(mode="json"),
        }
        started_at = perf_counter()
        try:
            async with asyncio.timeout(self._run_timeout_seconds):
                run_result = await self._runtime.run(
                    output_type=JobQualityLLMAssessment,
                    instructions=JOB_QUALITY_EVALUATION_INSTRUCTIONS,
                    prompt=render_job_quality_evaluation_prompt(prompt_payload),
                    validation_context={"evidence_segment_ids": segment_ids},
                    retries=self._retries,
                    model_settings=self._model_settings,
                )
        except TimeoutError as error:
            raise JobQualityEvaluationError(
                "LLM JD 评分超时：完整调用超过 "
                f"{self._run_timeout_seconds:g} 秒"
            ) from error
        except Exception as error:
            raise JobQualityEvaluationError(
                f"LLM JD 评分失败：{type(error).__name__}: {error}"
            ) from error

        latency_ms = round((perf_counter() - started_at) * 1000)
        result = _build_evaluation_result(
            context=context,
            document=document,
            extraction=extraction,
            assessment=run_result.output,
            extraction_model_name=extraction_model_name,
            extraction_prompt_version=extraction_prompt_version,
            extractor_version=extractor_version,
        )
        return JobQualityEvaluationOutcome(
            result=result,
            llm_assessment=run_result.output,
            raw_response=run_result.raw_response,
            input_tokens=run_result.usage.input_tokens,
            output_tokens=run_result.usage.output_tokens,
            latency_ms=latency_ms,
        )


def _build_evaluation_result(
    *,
    context: JobQualityEvaluationContext,
    document: JobCleaningResult,
    extraction: JobExtractionOutcome,
    assessment: JobQualityLLMAssessment,
    extraction_model_name: str,
    extraction_prompt_version: str,
    extractor_version: str,
) -> JobQualityEvaluationResult:
    data_dimensions, rule_findings = _score_data_record(
        context,
        document=document,
        extraction=extraction,
        extraction_model_name=extraction_model_name,
        extraction_prompt_version=extraction_prompt_version,
        extractor_version=extractor_version,
    )
    content_dimensions = ContentQualityDimensionScores.model_validate(
        assessment.content.model_dump()
    )
    extraction_dimensions = ExtractionEvidenceDimensionScores(
        c1_evidence_reference_validity=(
            100 if _raw_content_hash_is_valid(context) else 0
        ),
        c2_semantic_support=assessment.extraction.c2_semantic_support,
        c3_relation_strength=assessment.extraction.c3_relation_strength,
        c4_entity_normalization=assessment.extraction.c4_entity_normalization,
        c5_schema_and_business_constraints=100,
        c6_reproducibility=80,
    )
    data_score = _weighted_score(
        data_dimensions,
        {
            "a1_raw_content_integrity": 25,
            "a2_source_metadata": 20,
            "a3_time_and_version": 20,
            "a4_reproducibility": 15,
            "a5_deduplication_and_lineage": 20,
        },
    )
    content_score = _weighted_score(
        content_dimensions,
        {
            "b1_core_content_completeness": 20,
            "b2_responsibility_specificity": 15,
            "b3_requirement_specificity": 15,
            "b4_internal_consistency": 15,
            "b5_information_density": 10,
            "b6_extractability": 10,
            "b7_evidence_friendliness": 15,
        },
    )
    extraction_score = _weighted_score(
        extraction_dimensions,
        {
            "c1_evidence_reference_validity": 30,
            "c2_semantic_support": 25,
            "c3_relation_strength": 15,
            "c4_entity_normalization": 15,
            "c5_schema_and_business_constraints": 10,
            "c6_reproducibility": 5,
        },
    )
    overall_score = round(
        0.30 * data_score + 0.45 * content_score + 0.25 * extraction_score,
        1,
    )
    llm_findings = [
        JobQualityFinding(
            **finding.model_dump(),
            source="llm",
        )
        for finding in assessment.findings
    ]
    findings = _deduplicate_findings([*rule_findings, *llm_findings])
    critical_finding = any(finding.severity == "critical" for finding in findings)
    graph_eligibility = bool(context.raw_text.strip()) and not critical_finding
    allow_formal_graph_publish = (
        graph_eligibility and extraction_score >= 85 and not critical_finding
    )
    is_duplicate = context.dedup_status == "duplicate_content"
    lineage_root_id = context.canonical_raw_posting_id or context.raw_posting_id

    return JobQualityEvaluationResult(
        schema_version=SCHEMA_VERSION,
        jd_id=context.jd_id,
        snapshot_id=context.raw_posting_id,
        rubric_version=RUBRIC_VERSION,
        score_scope="offline_snapshot",
        score_status="scored",
        scores=JobQualityScores(
            data_record_score=data_score,
            content_quality_score=content_score,
            extraction_evidence_score=extraction_score,
            jd_quality_score=overall_score,
        ),
        dimension_scores=JobQualityDimensionScores(
            data_record=data_dimensions,
            content_quality=content_dimensions,
            extraction_evidence=extraction_dimensions,
        ),
        status=JobObservedStatus(
            observed_status="unknown",
            status_observed_at=None,
            activity_estimate=None,
            current_active_count_eligible=False,
        ),
        duplicate=JobDuplicateAssessment(
            cluster_id=f"content_sha256:{context.cleaned_content_hash}",
            relation=(
                "EXACT_CONTENT_DUPLICATE" if is_duplicate else "CANONICAL_CONTENT"
            ),
            representative=not is_duplicate,
            lineage_root_id=lineage_root_id,
            content_novelty_score=0 if is_duplicate else 1,
            independent_signal_weight=0 if is_duplicate else 1,
        ),
        usage=JobQualityUsage(
            allow_extraction=bool(context.raw_text.strip()),
            graph_eligibility=graph_eligibility,
            allow_formal_graph_publish=allow_formal_graph_publish,
            allow_ontology_expansion=False,
        ),
        findings=findings,
        limitations=[
            "未执行外部网站访问",
            "未验证当前投递状态",
            "未从外部数据源核实企业身份",
            "实体归一化分数尚未使用 Gold 标注集校准",
        ],
        versions=JobQualityVersions(
            cleaning_schema_version=document.schema_version,
            extraction_schema_version=extraction.result.schema_version,
            extractor_version=extractor_version,
            verifier_version=EVALUATOR_VERSION,
            ontology_version=None,
        ),
    )


def _score_data_record(
    context: JobQualityEvaluationContext,
    *,
    document: JobCleaningResult,
    extraction: JobExtractionOutcome,
    extraction_model_name: str,
    extraction_prompt_version: str,
    extractor_version: str,
) -> tuple[DataRecordDimensionScores, list[JobQualityFinding]]:
    raw_hash_valid = _raw_content_hash_is_valid(context)
    segment_mapping_valid = bool(document.segments) and all(
        segment.source_text.strip() and segment.source_order >= 0
        for segment in document.segments
    )
    a1 = sum(
        (
            32 if context.raw_text.strip() else 0,
            24 if context.raw_posting_id and context.raw_text.strip() else 0,
            16 if raw_hash_valid else 0,
            12 if document.normalized_text.strip() else 0,
            16 if segment_mapping_valid else 0,
        )
    )
    a2 = sum(
        (
            20 if context.source_name else 0,
            20 if context.source_url or context.external_id else 0,
            20 if context.external_id else 0,
            15 if context.company else 0,
            15 if context.title else 0,
            10 if context.source_type else 0,
        )
    )
    a3 = sum(
        (
            20 if context.collected_at is not None else 0,
            15 if context.published_at is not None else 0,
            15 if context.cleaned_content_hash else 0,
            10,
        )
    )
    a4 = sum(
        (
            34
            if document.schema_version
            and extraction.result.schema_version
            and EVALUATOR_VERSION
            else 0,
            26 if extraction_model_name and extraction_prompt_version else 0,
            20 if context.raw_content_hash and context.cleaned_content_hash else 0,
            20 if extraction.raw_response and extractor_version else 0,
        )
    )
    dedup_tracked = context.dedup_status in {"canonical", "duplicate_content"}
    lineage_tracked = bool(
        context.canonical_raw_posting_id
        or context.dedup_status == "canonical"
    )
    a5 = (35 if dedup_tracked else 0) + (20 if lineage_tracked else 0)

    findings = [
        JobQualityFinding(
            dimension="A3_time_and_version",
            severity="info",
            message="当前快照未单独保存 first_seen_at 与 last_seen_at。",
            evidence_segment_ids=[],
            evidence_not_available=True,
            machine_reason_code="FIRST_LAST_SEEN_NOT_TRACKED",
            remediation="采集侧补充首次和最近观测时间，并保留刷新记录。",
            source="rule",
        ),
        JobQualityFinding(
            dimension="A5_deduplication_and_lineage",
            severity="info",
            message="当前流程只完成精确内容去重，未评测近重复岗位事件关系。",
            evidence_segment_ids=[],
            evidence_not_available=True,
            machine_reason_code="NEAR_DUPLICATE_NOT_ASSESSED",
            remediation="在岗位事件归并阶段补充近重复候选和来源谱系判断。",
            source="rule",
        ),
        JobQualityFinding(
            dimension="C6_reproducibility",
            severity="info",
            message="当前岗位本体目录没有独立版本号。",
            evidence_segment_ids=[],
            evidence_not_available=True,
            machine_reason_code="ONTOLOGY_VERSION_UNAVAILABLE",
            remediation="为岗位领域和技能本体发布不可变版本标识。",
            source="rule",
        ),
    ]
    if not context.company:
        findings.append(
            JobQualityFinding(
                dimension="A2_source_metadata",
                severity="minor",
                message="来源记录缺少企业原始名称。",
                evidence_segment_ids=[],
                evidence_not_available=True,
                machine_reason_code="SOURCE_COMPANY_MISSING",
                remediation="采集或导入时保存来源中的企业原始名称。",
                source="rule",
            )
        )
    if not raw_hash_valid:
        findings.append(
            JobQualityFinding(
                dimension="A1_raw_content_integrity",
                severity="critical",
                message="原始正文哈希缺失或不能由当前 raw_text 重算。",
                evidence_segment_ids=[],
                evidence_not_available=True,
                machine_reason_code="RAW_CONTENT_HASH_INVALID",
                remediation="阻止发布并重新读取不可变原始快照。",
                source="rule",
            )
        )
    return (
        DataRecordDimensionScores(
            a1_raw_content_integrity=a1,
            a2_source_metadata=a2,
            a3_time_and_version=a3,
            a4_reproducibility=a4,
            a5_deduplication_and_lineage=a5,
        ),
        findings,
    )


def _raw_content_hash_is_valid(context: JobQualityEvaluationContext) -> bool:
    return (
        len(context.raw_content_hash) == 64
        and sha256(context.raw_text.encode("utf-8")).hexdigest()
        == context.raw_content_hash
    )


def _weighted_score(model: BaseModel, weights: dict[str, int]) -> float:
    values = model.model_dump()
    if set(values) != set(weights) or sum(weights.values()) != 100:
        raise ValueError("评分维度与权重配置不一致")
    return round(
        sum(float(values[name]) * weight for name, weight in weights.items()) / 100,
        1,
    )


def _deduplicate_findings(
    findings: list[JobQualityFinding],
) -> list[JobQualityFinding]:
    seen: set[tuple[str, str, tuple[str, ...]]] = set()
    result: list[JobQualityFinding] = []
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


__all__ = [
    "EVALUATOR_VERSION",
    "JobQualityEvaluationContext",
    "JobQualityEvaluationError",
    "JobQualityEvaluationOutcome",
    "JobQualityEvaluationResult",
    "JobQualityEvaluator",
    "JobQualityLLMAssessment",
    "RUBRIC_VERSION",
    "SCHEMA_VERSION",
]
