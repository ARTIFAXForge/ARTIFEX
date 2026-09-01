from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.api.routers.jobs import (
    create_job,
    get_job,
    get_job_evidence_quality,
    get_job_quality_reasons,
    list_jobs,
    unarchive_job,
    update_job,
)
from artifex.api.schemas.job import (
    CreateJobRequest,
    JobSkillInput as JobSkillRequest,
    UpdateJobRequest,
)
from artifex.core.query_limits import MAX_QUERY_TEXT_CHARS, QueryInputValidationError
from artifex.evaluation.job_comprehensive_quality import TEMPORAL_POLICY_VERSION
from artifex.main import create_app
from artifex.models.enums import JobLevel, RequirementType, ReviewStatus
from artifex.models.job import Job, JobVersion
from artifex.ontology.job_limits import (
    MAX_JOB_DEFINITION_CHARS,
    MAX_JOB_EVIDENCE_REFERENCES_PER_SKILL,
    MAX_JOB_EVIDENCE_TEXT_CHARS,
    MAX_JOB_NAME_CHARS,
    MAX_JOB_NOTE_CHARS,
    MAX_JOB_RESPONSIBILITIES,
    MAX_JOB_SECTION_TEXT_CHARS,
    MAX_JOB_SKILLS,
)
from artifex.ontology.job_service import (
    EvidenceNotFoundError,
    JobConflictError,
    JobDetailResult,
    JobFieldNotFoundError,
    JobMutationResult,
    JobNoteUpdateResult,
    JobNumberGenerator,
    JobNotFoundError,
    JobPageResult,
    JobQualityReasonEvidenceResult,
    JobQualityReasonsResult,
    JobQualityScoreResult,
    JobService,
    JobSkillInput,
    JobSkillResult,
    JobSourceResult,
    JobSummaryResult,
    JobTransitionError,
    JobValidationError,
    SkillConflictError,
    SkillNotFoundError,
)
from artifex.ontology.extraction_revision import (
    ExtractionNotFoundError,
    ExtractionRevisionService,
)
from artifex.storage.postgres.jobs import (
    JobDetailRow,
    JobRepository,
    JobSkillRow,
    JobSourceRow,
    JobSummaryRow,
)
from artifex.storage.postgres.job_comprehensive_quality import (
    ContentRelationDetailRecord,
    ContentRelationPostingRecord,
    JobComprehensiveQualityRepository,
)
from artifex.storage.postgres.job_quality import JobQualityEvaluationRepository
from artifex.storage.postgres.job_status import (
    JobStatusRepository,
    JobTemporalContext,
)


NOW = datetime(2026, 7, 28, 8, 30, tzinfo=UTC)
SOURCE_PUBLISHED_AT = datetime(2026, 7, 9, 9, tzinfo=UTC)
LEGACY_FIELD = "artificial_intelligence"
DYNAMIC_FIELD = "content_operations"
COMPREHENSIVE_RESULT = json.loads(
    (
        Path(__file__).parents[1] / "fixtures/jd_comprehensive_quality_scored.json"
    ).read_text(encoding="utf-8")
)
COMPREHENSIVE_EVALUATION_ID = "jdeval_static_001"


class FixedJobNumberGenerator:
    async def next(self) -> str:
        return "JOB-000999"


def make_job(
    *,
    status: str = ReviewStatus.DRAFT.value,
    current_version: int = 1,
) -> Job:
    job = Job(
        job_id="job_ai_platform",
        job_number="JOB-000001",
        normalized_name="ai_platform_engineer",
        field=LEGACY_FIELD,
        level=JobLevel.SENIOR.value,
        status=status,
        current_version=current_version,
    )
    job.created_at = NOW
    job.updated_at = NOW
    return job


def make_version(
    *,
    version: int = 1,
    definition: str = "负责 AI 平台建设",
    review_status: str = ReviewStatus.DRAFT.value,
) -> JobVersion:
    job_version = JobVersion(
        job_version_id=f"jv_ai_platform_{version}",
        job_id="job_ai_platform",
        version=version,
        job_name="AI 平台工程师",
        definition=definition,
        confidence=Decimal("0.8"),
        review_status=review_status,
        change_reason="初始创建" if version == 1 else "人工优化",
    )
    job_version.created_at = NOW
    return job_version


def skill_payload(
    skill_id: str,
    *,
    confidence: float = 0.9,
    evidence_id: str | None = None,
) -> dict[str, object]:
    return {
        "skill_id": skill_id,
        "weight": 1.0,
        "confidence": confidence,
        "evidence_ids": [evidence_id or f"evidence_{skill_id}"],
    }


def make_create_request() -> CreateJobRequest:
    return CreateJobRequest(
        job_name="AI 平台工程师",
        field=DYNAMIC_FIELD,
        level=JobLevel.SENIOR,
        definition="负责 AI 平台建设",
        required_skills=[
            JobSkillRequest(
                skill_id="skill_python",
                weight=1.0,
                confidence=0.9,
                evidence_ids=["evidence_python"],
            )
        ],
        preferred_skills=[],
        core_responsibilities=["设计平台架构"],
        application_scenarios=["模型训练平台"],
    )


def make_quality_score_result() -> JobQualityScoreResult:
    scores = COMPREHENSIVE_RESULT["scores"]
    provenance = COMPREHENSIVE_RESULT["content_provenance"]
    versions = COMPREHENSIVE_RESULT["versions"]
    return JobQualityScoreResult(
        snapshot_evaluation_id=COMPREHENSIVE_EVALUATION_ID,
        rubric_version=COMPREHENSIVE_RESULT["rubric_version"],
        schema_version=COMPREHENSIVE_RESULT["schema_version"],
        score_scope=COMPREHENSIVE_RESULT["score_scope"],
        score_status=COMPREHENSIVE_RESULT["score_status"],
        data_record_score=scores["data_record_score"],
        content_quality_score=scores["content_quality_score"],
        extraction_evidence_score=scores["extraction_evidence_score"],
        temporal_score=scores["temporal_score"],
        content_independence_score=scores["content_independence_score"],
        jd_snapshot_quality_score=scores["jd_snapshot_quality_score"],
        jd_overall_score=scores["jd_overall_score"],
        score_as_of=datetime.fromisoformat(
            COMPREHENSIVE_RESULT["score_as_of"].replace("Z", "+00:00")
        ),
        valid_until=datetime.fromisoformat(
            COMPREHENSIVE_RESULT["valid_until"].replace("Z", "+00:00")
        ),
        status_observation_id=COMPREHENSIVE_RESULT["status"][
            "status_observation_id"
        ],
        observed_status=COMPREHENSIVE_RESULT["status"]["observed_status"],
        status_observed_at=datetime.fromisoformat(
            COMPREHENSIVE_RESULT["status"]["status_observed_at"].replace(
                "Z", "+00:00"
            )
        ),
        status_confidence=COMPREHENSIVE_RESULT["status"]["confidence"],
        market_freshness_score=COMPREHENSIVE_RESULT["temporal"][
            "market_freshness_score"
        ],
        temporal_basis=COMPREHENSIVE_RESULT["temporal"]["basis"],
        current_active_count_eligible=COMPREHENSIVE_RESULT["status"][
            "current_active_count_eligible"
        ],
        missing_dimensions=tuple(COMPREHENSIVE_RESULT["missing_dimensions"]),
        corpus_scope=provenance["corpus_scope"],
        corpus_snapshot_id=provenance["corpus_snapshot_id"],
        corpus_record_count=provenance["corpus_record_count"],
        candidate_recall_mode=provenance["candidate_recall_mode"],
        embedding_model=provenance["embedding_model"],
        embedding_dimension=provenance["embedding_dimension"],
        score_policy_version=versions["score_policy_version"],
        temporal_policy_version=versions["temporal_policy_version"],
        provenance_detector_version=versions["provenance_detector_version"],
        projection_version=versions["projection_version"],
        embedding_model_version=versions["embedding_model_version"],
    )


def test_job_number_generator_formats_database_sequence_value() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=123)

    number = asyncio.run(JobNumberGenerator(session).next())

    assert number == "JOB-000123"
    assert "nextval('job_number_seq')" in str(session.scalar.await_args.args[0])


def test_job_number_is_rejected_by_create_and_update_requests() -> None:
    with pytest.raises(ValueError):
        CreateJobRequest(
            job_number="CLIENT-001",
            job_name="AI 平台工程师",
            field=DYNAMIC_FIELD,
            definition="负责 AI 平台建设",
        )
    with pytest.raises(ValueError):
        UpdateJobRequest(
            job_number="CLIENT-001",
            note=None,
        )


def test_update_request_contains_only_note() -> None:
    assert set(UpdateJobRequest.model_fields) == {"note"}
    with pytest.raises(ValueError):
        UpdateJobRequest()


def make_detail_result() -> JobDetailResult:
    return JobDetailResult(
        job_id="job_ai_platform",
        job_version_id="jv_ai_platform_2",
        job_number="JOB-000001",
        note=None,
        job_name="AI 平台工程师",
        normalized_name="ai_platform_engineer",
        field=DYNAMIC_FIELD,
        field_name="内容运营",
        level=JobLevel.SENIOR.value,
        status=ReviewStatus.PUBLISHED.value,
        version=2,
        definition="负责 AI 平台建设",
        confidence=0.85,
        review_status=ReviewStatus.PUBLISHED.value,
        change_reason="补充技能要求",
        core_responsibilities=["设计平台架构"],
        application_scenarios=["模型训练平台"],
        sources=[
            JobSourceResult(
                source_id="source_example_jobs",
                source_name="示例招聘平台",
                source_type="job_board",
            )
        ],
        required_skills=[
            JobSkillResult(
                skill_id="skill_python",
                skill_name="Python",
                category="software_development",
                category_name="软件研发",
                weight=1.0,
                confidence=0.9,
                evidence_ids=["evidence_python"],
            )
        ],
        preferred_skills=[],
        created_at=NOW,
        updated_at=NOW,
        quality_scores=make_quality_score_result(),
    )


def test_service_lists_jobs_and_computes_has_next() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.list = AsyncMock(
        return_value=(
            [
                JobSummaryRow(
                    job_id="job_ai_platform",
                    job_number="JOB-000001",
                    note=None,
                    job_name="AI 平台工程师",
                    normalized_name="ai_platform_engineer",
                    field=DYNAMIC_FIELD,
                    level=JobLevel.SENIOR.value,
                    status=ReviewStatus.PUBLISHED.value,
                    confidence=0.88,
                    updated_at=NOW,
                )
            ],
            3,
        )
    )

    result = asyncio.run(
        JobService(repository, MagicMock()).list(
            page=1,
            page_size=2,
            keyword="平台",
            field=DYNAMIC_FIELD,
            level=JobLevel.SENIOR,
            status=ReviewStatus.PUBLISHED,
        )
    )

    assert result.items[0].job_name == "AI 平台工程师"
    assert result.items[0].job_number == "JOB-000001"
    assert result.items[0].note is None
    assert result.items[0].confidence == 0.88
    assert result.total == 3
    assert result.has_next is True
    repository.list.assert_awaited_once_with(
        page=1,
        page_size=2,
        keyword="平台",
        field=DYNAMIC_FIELD,
        level=JobLevel.SENIOR,
        status=ReviewStatus.PUBLISHED,
    )


def test_job_list_rejects_oversized_keyword_before_repository() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.list = AsyncMock()

    with pytest.raises(QueryInputValidationError, match="keyword"):
        asyncio.run(
            JobService(repository, MagicMock()).list(
                page=1,
                page_size=20,
                keyword="k" * (MAX_QUERY_TEXT_CHARS + 1),
            )
        )

    repository.list.assert_not_awaited()


def test_service_maps_repository_skill_row() -> None:
    result = JobService._skill_result(
        JobSkillRow(
            skill_id="skill_python",
            skill_name="Python",
            category="software_development",
            category_name="软件研发",
            requirement_type=RequirementType.REQUIRED.value,
            weight=Decimal("0.75"),
            confidence=Decimal("0.9"),
            evidence_ids=["evidence_python"],
        )
    )

    assert result == JobSkillResult(
        skill_id="skill_python",
        skill_name="Python",
        category="software_development",
        category_name="软件研发",
        weight=0.75,
        confidence=0.9,
        evidence_ids=["evidence_python"],
    )


def test_service_get_detail_maps_skills_and_child_lists() -> None:
    repository = MagicMock(spec=JobRepository)
    quality_repository = MagicMock(spec=JobQualityEvaluationRepository)
    quality_repository.get_latest_for_job_version = AsyncMock(
        return_value=SimpleNamespace(
            evaluation_id=COMPREHENSIVE_EVALUATION_ID,
            raw_posting_id="raw_job_001",
            evaluation_result=COMPREHENSIVE_RESULT,
        )
    )
    quality_repository.get_latest_generated_for_job_version = AsyncMock(
        return_value=None
    )
    status_repository = MagicMock(spec=JobStatusRepository)
    status_repository.get_temporal_context = AsyncMock(
        return_value=JobTemporalContext(
            raw_posting_id="raw_job_001",
            published_at=datetime(2026, 8, 19, 8, tzinfo=UTC),
            collected_at=datetime(2026, 8, 21, 8, tzinfo=UTC),
            source_type="job_board",
            latest_observation=SimpleNamespace(
                observation_id=COMPREHENSIVE_RESULT["status"][
                    "status_observation_id"
                ],
                observed_status=COMPREHENSIVE_RESULT["status"][
                    "observed_status"
                ],
                observed_at=datetime.fromisoformat(
                    COMPREHENSIVE_RESULT["status"]["status_observed_at"].replace(
                        "Z", "+00:00"
                    )
                ),
                confidence=Decimal(
                    str(COMPREHENSIVE_RESULT["status"]["confidence"])
                ),
            ),
        )
    )
    version = SimpleNamespace(
        job_version_id="jv_ai_platform_2",
        job_name="AI 平台工程师",
        version=2,
        definition="负责 AI 平台建设",
        confidence=Decimal("0.85"),
        review_status=ReviewStatus.PUBLISHED.value,
        change_reason="补充技能要求",
        skills=[
            SimpleNamespace(
                skill_id="skill_python",
                skill=SimpleNamespace(
                    name="Python",
                    category="software_development",
                ),
                requirement_type=RequirementType.REQUIRED.value,
                weight=Decimal("1.0"),
                confidence=Decimal("0.9"),
                evidences=[SimpleNamespace(evidence_id="evidence_python")],
            ),
            SimpleNamespace(
                skill_id="skill_communication",
                skill=None,
                requirement_type=RequirementType.PREFERRED.value,
                weight=Decimal("0.5"),
                confidence=Decimal("0.7"),
                evidences=[SimpleNamespace(evidence_id="evidence_communication")],
            ),
        ],
        responsibilities=[
            SimpleNamespace(content="设计平台架构"),
            SimpleNamespace(content="维护服务稳定性"),
        ],
        scenarios=[SimpleNamespace(content="模型训练平台")],
    )
    job = make_job()
    job.occupation_field = SimpleNamespace(display_name="人工智能")
    repository.get_by_id_with_version = AsyncMock(
        return_value=JobDetailRow(
            job=job,
            version=version,
            published_at=SOURCE_PUBLISHED_AT,
        )
    )
    repository.list_version_sources = AsyncMock(
        return_value=[
            JobSourceRow(
                source_id="source_example_jobs",
                source_name="示例招聘平台",
                source_type="job_board",
            )
        ]
    )

    query_as_of = datetime.fromisoformat(
        COMPREHENSIVE_RESULT["score_as_of"].replace("Z", "+00:00")
    )
    with patch("artifex.ontology.job_service.datetime") as clock:
        clock.now.return_value = query_as_of
        result = asyncio.run(
            JobService(
                repository,
                MagicMock(),
                quality_evaluation_repository=quality_repository,
                status_repository=status_repository,
            ).get_detail("job_ai_platform")
        )

    assert result.version == 2
    assert result.published_at == SOURCE_PUBLISHED_AT
    assert result.job_number == "JOB-000001"
    assert result.note is None
    assert result.core_responsibilities == ["设计平台架构", "维护服务稳定性"]
    assert result.application_scenarios == ["模型训练平台"]
    assert result.sources == [
        JobSourceResult(
            source_id="source_example_jobs",
            source_name="示例招聘平台",
            source_type="job_board",
        )
    ]
    assert result.field_name == "人工智能"
    assert result.required_skills[0].skill_name == "Python"
    assert result.required_skills[0].category == "software_development"
    assert result.required_skills[0].category_name == "软件研发"
    assert result.required_skills[0].evidence_ids == ["evidence_python"]
    assert result.preferred_skills[0].skill_name == ""
    assert result.preferred_skills[0].evidence_ids == ["evidence_communication"]
    assert result.quality_scores == replace(
        make_quality_score_result(),
        temporal_policy_version=TEMPORAL_POLICY_VERSION,
    )
    quality_repository.get_latest_for_job_version.assert_awaited_once_with(
        "jv_ai_platform_2"
    )
    quality_repository.get_latest_generated_for_job_version.assert_awaited_once_with(
        "jv_ai_platform_2"
    )
    status_repository.get_temporal_context.assert_awaited_once()


def test_service_get_detail_rejects_unknown_job() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.get_by_id_with_version = AsyncMock(return_value=None)

    with pytest.raises(JobNotFoundError, match="job_missing"):
        asyncio.run(
            JobService(repository, MagicMock()).get_detail("job_missing")
        )


def test_service_quality_reasons_pages_findings_and_fetches_evidence_on_demand() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.get_current_version = AsyncMock(
        return_value=SimpleNamespace(job_version_id="jv_ai_platform_2")
    )
    quality_repository = MagicMock(spec=JobQualityEvaluationRepository)
    quality_repository.get_latest_for_job_version = AsyncMock(
        return_value=SimpleNamespace(
            evaluation_id=COMPREHENSIVE_EVALUATION_ID,
            raw_posting_id=None,
            extraction_id="extract_ai_platform_2",
            evaluation_result=COMPREHENSIVE_RESULT,
        )
    )
    quality_repository.get_evidence_by_segment_ids = AsyncMock(
        return_value=[
            SimpleNamespace(
                segment_id="seg_title",
                source_text="岗位标题：AI 平台工程师",
                text_span="AI 平台工程师",
            )
        ]
    )

    result = asyncio.run(
        JobService(
            repository,
            MagicMock(),
            quality_evaluation_repository=quality_repository,
            status_repository=MagicMock(spec=JobStatusRepository),
        ).get_quality_reasons(
            "job_ai_platform",
            dimension="content_quality",
            limit=1,
            offset=0,
            include_evidence=True,
        )
    )

    assert result.available is True
    assert [dimension.key for dimension in result.dimensions] == [
        "data_record",
        "content_quality",
        "extraction_evidence",
        "temporal",
        "content_independence",
    ]
    assert result.detail is not None
    assert result.detail.subscores[0].key == "b1_core_content_completeness"
    assert len(result.detail.findings) == 1
    assert result.detail.findings[0].evidence == [
        JobQualityReasonEvidenceResult(text="岗位标题：AI 平台工程师")
    ]
    assert result.detail.findings[0].evidence_count == 1
    quality_repository.get_evidence_by_segment_ids.assert_awaited_once_with(
        extraction_id="extract_ai_platform_2",
        segment_ids=["seg_title"],
    )


def test_service_quality_reasons_exposes_cross_source_relation_without_internal_ids() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.get_current_version = AsyncMock(
        return_value=SimpleNamespace(job_version_id="jv_ai_platform_2")
    )
    quality_repository = MagicMock(spec=JobQualityEvaluationRepository)
    quality_repository.get_latest_for_job_version = AsyncMock(
        return_value=SimpleNamespace(
            evaluation_id=COMPREHENSIVE_EVALUATION_ID,
            raw_posting_id="raw_current",
            extraction_id="extract_ai_platform_2",
            evaluation_result=COMPREHENSIVE_RESULT,
        )
    )
    status_repository = MagicMock(spec=JobStatusRepository)
    status_repository.get_temporal_context = AsyncMock(return_value=None)
    comprehensive_repository = MagicMock(spec=JobComprehensiveQualityRepository)
    comprehensive_repository.list_relation_details_for_posting = AsyncMock(
        return_value=(
            (
                ContentRelationDetailRecord(
                    relation=SimpleNamespace(
                        left_raw_posting_id="raw_source",
                        right_raw_posting_id="raw_current",
                        candidate_source_raw_posting_id="raw_source",
                        relation_type="CONTENT_DERIVED_FROM_CANDIDATE",
                        review_status="auto_supported",
                        exact_hash_match=False,
                        copied_span_ratio=Decimal("0.8200"),
                        ngram_jaccard=Decimal("0.7800"),
                        semantic_similarity=Decimal("0.9100"),
                        template_overlap_ratio=Decimal("0.1200"),
                        chronology_confidence=Decimal("1.0000"),
                        directional_derivation_risk_score=Decimal("82.50"),
                        left_evidence_segment_ids=["seg_source"],
                        right_evidence_segment_ids=["seg_current"],
                    ),
                    current=ContentRelationPostingRecord(
                        raw_posting_id="raw_current",
                        source_id="source_company",
                        title="AI 平台工程师",
                        company="示例科技",
                        source_name="企业官网",
                        source_type="company_site",
                        source_url="https://example.com/current",
                        published_at=NOW,
                        collected_at=NOW,
                        cleaning_result={
                            "segments": [
                                {
                                    "segment_id": "seg_current",
                                    "source_text": "负责 AI 平台建设与交付。",
                                }
                            ]
                        },
                    ),
                    counterpart=ContentRelationPostingRecord(
                        raw_posting_id="raw_source",
                        source_id="source_board",
                        title="AI 平台开发工程师",
                        company="示例科技",
                        source_name="招聘平台",
                        source_type="job_board",
                        source_url="https://jobs.example.com/source",
                        published_at=NOW,
                        collected_at=NOW,
                        cleaning_result={
                            "segments": [
                                {
                                    "segment_id": "seg_source",
                                    "source_text": "负责 AI 平台建设及交付。",
                                }
                            ]
                        },
                    ),
                ),
            ),
            1,
        )
    )

    result = asyncio.run(
        JobService(
            repository,
            MagicMock(),
            quality_evaluation_repository=quality_repository,
            status_repository=status_repository,
            comprehensive_quality_repository=comprehensive_repository,
        ).get_quality_reasons(
            "job_ai_platform",
            dimension="content_independence",
            include_evidence=True,
        )
    )

    assert result.detail is not None
    assert result.detail.relation_total == 1
    assert result.detail.relation_has_more is False
    assert len(result.detail.relations) == 1
    relation = result.detail.relations[0]
    assert relation.direction == "current_is_derived"
    assert relation.current.source_name == "企业官网"
    assert relation.counterpart.source_name == "招聘平台"
    assert relation.current_evidence == [
        JobQualityReasonEvidenceResult(text="负责 AI 平台建设与交付。")
    ]
    assert relation.counterpart_evidence == [
        JobQualityReasonEvidenceResult(text="负责 AI 平台建设及交付。")
    ]
    assert "raw_current" not in relation.explanation
    comprehensive_repository.list_relation_details_for_posting.assert_awaited_once_with(
        "raw_current",
        offset=0,
        limit=10,
    )


def test_get_job_quality_reasons_endpoint_returns_small_envelope() -> None:
    service = MagicMock(spec=JobService)
    service.get_quality_reasons = AsyncMock(
        return_value=JobQualityReasonsResult(
            available=False,
            evaluation_id=None,
            job_version_id="jv_ai_platform_2",
            rubric_version=None,
            score_as_of=None,
            score_status="not_assessed",
            dimensions=[],
            selected_dimension=None,
            detail=None,
        )
    )

    result = asyncio.run(
        get_job_quality_reasons(
            "job_ai_platform",
            service,
            dimension=None,
            limit=10,
            offset=0,
            include_evidence=False,
        )
    )

    assert result["success"] is True
    assert result["data"] == {
        "available": False,
        "evaluation_id": None,
        "job_version_id": "jv_ai_platform_2",
        "rubric_version": None,
        "score_as_of": None,
        "score_status": "not_assessed",
        "dimensions": [],
        "selected_dimension": None,
        "detail": None,
    }
    service.get_quality_reasons.assert_awaited_once_with(
        "job_ai_platform",
        dimension=None,
        limit=10,
        offset=0,
        include_evidence=False,
    )


def test_get_job_evidence_quality_returns_server_owned_visible_evidence() -> None:
    service = MagicMock(spec=JobService)
    service.get_detail = AsyncMock(return_value=make_detail_result())
    extraction_service = MagicMock(spec=ExtractionRevisionService)
    extraction_service.get_current_evidence_claims = AsyncMock(
        return_value=[
            {
                "claim_type": "skill",
                "text": "Python",
                "requirement_type": "required",
                "evidence": [
                    {
                        "evidence_id": "evidence_python",
                        "segment_id": "segment_python",
                        "text_span": "熟练使用 Python 构建平台服务。",
                        "source_text": "岗位要求熟练使用 Python 构建平台服务。",
                    }
                ],
            }
        ]
    )

    result = asyncio.run(
        get_job_evidence_quality(
            "job_ai_platform",
            service,
            extraction_service,
        )
    )

    assert result["success"] is True
    report = result["data"]
    assert report["report_mode"] == "server_audit"
    assert report["status"] == "insufficient_evidence"
    assert report["overall_score"] is None
    assert report["claim_support"][0]["citation_status"] == "complete"
    assert report["evidence_excerpts"][0]["text_span"] == (
        "熟练使用 Python 构建平台服务。"
    )
    assert report["scope"]["source_count"] == 0
    assert report["findings"][0]["code"] == "SOURCE_LEDGER_NOT_AVAILABLE"
    assert report["jd_quality"]["jd_overall_score"] == 91.5


def test_get_job_evidence_quality_keeps_missing_extraction_unassessed() -> None:
    service = MagicMock(spec=JobService)
    service.get_detail = AsyncMock(return_value=make_detail_result())
    extraction_service = MagicMock(spec=ExtractionRevisionService)
    extraction_service.get_current_evidence_claims = AsyncMock(
        side_effect=ExtractionNotFoundError("job_ai_platform")
    )

    result = asyncio.run(
        get_job_evidence_quality(
            "job_ai_platform",
            service,
            extraction_service,
        )
    )

    report = result["data"]
    assert report["dimensions"]["grounding"]["assessment"] == "not_available"
    assert report["dimensions"]["grounding"]["citation_coverage"] is None
    assert report["findings"][0]["severity"] == "critical"


def test_service_creates_complete_draft_graph() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.check_field_is_active = AsyncMock(return_value=True)
    repository.check_skills_exist = AsyncMock(
        return_value=["skill_python", "skill_kubernetes"]
    )
    repository.check_evidences_exist = AsyncMock(
        return_value=["evidence_python", "evidence_kubernetes"]
    )
    repository.flush = AsyncMock()
    session = MagicMock(spec=AsyncSession)
    session.rollback = AsyncMock()

    result = asyncio.run(
        JobService(
            repository,
            session,
            job_number_generator=FixedJobNumberGenerator(),
        ).create_draft(
            job_name=" AI 平台工程师! ",
            field=DYNAMIC_FIELD,
            definition="负责 AI 平台建设",
            required_skills=[
                skill_payload(
                    "skill_python",
                    confidence=0.9,
                    evidence_id="evidence_python",
                )
            ],
            preferred_skills=[
                skill_payload(
                    "skill_kubernetes",
                    confidence=0.7,
                    evidence_id="evidence_kubernetes",
                )
            ],
            core_responsibilities=["设计平台架构", "维护服务稳定性"],
            application_scenarios=["模型训练平台"],
        )
    )

    persisted_job = repository.add_job.call_args.args[0]
    persisted_version = repository.add_version.call_args.args[0]
    assert result.job_id == persisted_job.job_id
    assert result.status == ReviewStatus.PUBLISHED.value
    assert result.version == 1
    assert result.change_log_id.startswith("cl_")
    assert persisted_job.job_id.startswith("job_")
    assert len(persisted_job.job_id) == 36
    assert persisted_job.job_id.isascii()
    assert persisted_job.job_number == "JOB-000999"
    assert result.job_number == "JOB-000999"
    assert result.note is None
    assert persisted_job.normalized_name == "ai_平台工程师"
    assert persisted_job.level == JobLevel.INTERMEDIATE.value
    assert persisted_job.current_version == 1
    assert persisted_version.job_id == persisted_job.job_id
    assert persisted_version.confidence == Decimal("0.8")
    assert persisted_version.review_status == ReviewStatus.PUBLISHED.value
    assert persisted_version.change_reason == "初始创建"
    repository.check_field_is_active.assert_awaited_once_with(DYNAMIC_FIELD)
    assert [
        call.args[0].requirement_type
        for call in repository.add_skill.call_args_list
    ] == [RequirementType.REQUIRED.value, RequirementType.PREFERRED.value]
    assert {
        call.args[0].evidence_id
        for call in repository.add_skill_evidence.call_args_list
    } == {"evidence_python", "evidence_kubernetes"}
    assert [
        call.args[0].sort_order
        for call in repository.add_responsibility.call_args_list
    ] == [0, 1]
    assert repository.add_scenario.call_args.args[0].sort_order == 0
    assert repository.flush.await_count == 2
    session.rollback.assert_not_awaited()


def test_service_create_avoids_second_flush_without_child_rows() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.check_field_is_active = AsyncMock(return_value=True)
    repository.check_skills_exist = AsyncMock(return_value=[])
    repository.check_evidences_exist = AsyncMock(return_value=[])
    repository.flush = AsyncMock()

    asyncio.run(
        JobService(
            repository,
            MagicMock(spec=AsyncSession),
            job_number_generator=FixedJobNumberGenerator(),
        ).create_draft(
            job_name="AI 平台工程师",
            field=DYNAMIC_FIELD,
            definition="负责 AI 平台建设",
            required_skills=[],
            preferred_skills=[],
            core_responsibilities=[],
            application_scenarios=[],
        )
    )

    repository.flush.assert_awaited_once_with()


def test_service_create_rejects_skill_in_both_requirement_lists() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.check_skills_exist = AsyncMock()

    with pytest.raises(SkillConflictError, match="skill_python"):
        asyncio.run(
            JobService(repository, MagicMock()).create_draft(
                job_name="AI 平台工程师",
                field=DYNAMIC_FIELD,
                definition="负责 AI 平台建设",
                required_skills=[skill_payload("skill_python")],
                preferred_skills=[skill_payload("skill_python")],
                core_responsibilities=[],
                application_scenarios=[],
            )
        )

    repository.check_skills_exist.assert_not_awaited()
    repository.add_job.assert_not_called()


def test_service_create_rejects_unknown_skill_before_writing() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.check_field_is_active = AsyncMock(return_value=True)
    repository.check_skills_exist = AsyncMock(return_value=["skill_python"])
    repository.check_evidences_exist = AsyncMock()

    with pytest.raises(SkillNotFoundError, match="skill_kubernetes"):
        asyncio.run(
            JobService(repository, MagicMock()).create_draft(
                job_name="AI 平台工程师",
                field=DYNAMIC_FIELD,
                definition="负责 AI 平台建设",
                required_skills=[skill_payload("skill_python")],
                preferred_skills=[skill_payload("skill_kubernetes")],
                core_responsibilities=[],
                application_scenarios=[],
            )
        )

    repository.check_evidences_exist.assert_not_awaited()
    repository.add_job.assert_not_called()


def test_service_create_rejects_archived_skill_before_writing() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.check_field_is_active = AsyncMock(return_value=True)
    repository.check_skills_exist = AsyncMock(return_value=[])
    repository.check_evidences_exist = AsyncMock()

    with pytest.raises(SkillNotFoundError, match="skill_archived"):
        asyncio.run(
            JobService(repository, MagicMock()).create_draft(
                job_name="AI 平台工程师",
                field=DYNAMIC_FIELD,
                definition="负责 AI 平台建设",
                required_skills=[skill_payload("skill_archived")],
                preferred_skills=[],
                core_responsibilities=[],
                application_scenarios=[],
            )
        )

    repository.check_evidences_exist.assert_not_awaited()
    repository.add_job.assert_not_called()


def test_service_create_rejects_unavailable_field_before_writing() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.check_field_is_active = AsyncMock(return_value=False)
    repository.check_skills_exist = AsyncMock()

    with pytest.raises(JobFieldNotFoundError, match=DYNAMIC_FIELD):
        asyncio.run(
            JobService(repository, MagicMock()).create_draft(
                job_name="AI 平台工程师",
                field=DYNAMIC_FIELD,
                definition="负责 AI 平台建设",
                required_skills=[],
                preferred_skills=[],
                core_responsibilities=[],
                application_scenarios=[],
            )
        )

    repository.check_skills_exist.assert_not_awaited()
    repository.add_job.assert_not_called()


@pytest.mark.parametrize(
    ("overrides", "error_match"),
    [
        ({"job_name": "岗" * (MAX_JOB_NAME_CHARS + 1)}, "job_name"),
        (
            {
                "required_skills": [
                    skill_payload(f"skill_{index}")
                    for index in range(MAX_JOB_SKILLS + 1)
                ]
            },
            "技能合计",
        ),
        (
            {
                "required_skills": [
                    {
                        **skill_payload("skill_python"),
                        "evidence_ids": [
                            f"ev_{index}"
                            for index in range(
                                MAX_JOB_EVIDENCE_REFERENCES_PER_SKILL + 1
                            )
                        ],
                    }
                ]
            },
            "evidence_ids",
        ),
        (
            {
                "required_skills": [
                    skill_payload("skill_python"),
                    skill_payload("skill_python"),
                ]
            },
            "重复的 skill_id",
        ),
    ],
)
def test_service_create_rejects_invalid_workloads_before_database_reads(
    overrides: dict[str, object],
    error_match: str,
) -> None:
    repository = MagicMock(spec=JobRepository)
    repository.check_field_is_active = AsyncMock()
    payload: dict[str, object] = {
        "job_name": "AI 平台工程师",
        "field": DYNAMIC_FIELD,
        "definition": "负责 AI 平台建设",
        "required_skills": [],
        "preferred_skills": [],
        "core_responsibilities": [],
        "application_scenarios": [],
    }
    payload.update(overrides)

    with pytest.raises(JobValidationError, match=error_match):
        asyncio.run(JobService(repository, MagicMock()).create_draft(**payload))

    repository.check_field_is_active.assert_not_awaited()
    repository.add_job.assert_not_called()


def test_service_update_note_rejects_oversized_input_before_database_read() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.get_by_id_for_update = AsyncMock()

    with pytest.raises(JobValidationError, match="note"):
        asyncio.run(
            JobService(repository, MagicMock()).update_note(
                job_id="job_ai_platform",
                note="备" * (MAX_JOB_NOTE_CHARS + 1),
            )
        )

    repository.get_by_id_for_update.assert_not_awaited()


def test_service_create_rolls_back_duplicate_job() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.check_field_is_active = AsyncMock(return_value=True)
    repository.check_skills_exist = AsyncMock(return_value=[])
    repository.check_evidences_exist = AsyncMock(return_value=[])
    repository.flush = AsyncMock(
        side_effect=IntegrityError("INSERT", {}, Exception("duplicate"))
    )
    session = MagicMock(spec=AsyncSession)
    session.rollback = AsyncMock()

    with pytest.raises(JobConflictError, match="岗位名称已存在"):
        asyncio.run(
            JobService(repository, session).create_draft(
                job_name="AI 平台工程师",
                field=DYNAMIC_FIELD,
                definition="负责 AI 平台建设",
                required_skills=[],
                preferred_skills=[],
                core_responsibilities=[],
                application_scenarios=[],
            )
        )

    session.rollback.assert_awaited_once_with()
    repository.add_skill.assert_not_called()


def test_service_update_note_does_not_create_job_version() -> None:
    repository = MagicMock(spec=JobRepository)
    session = MagicMock(spec=AsyncSession)
    job = make_job(status=ReviewStatus.PUBLISHED.value, current_version=2)
    repository.get_by_id_for_update = AsyncMock(return_value=job)
    repository.flush = AsyncMock()

    result = asyncio.run(
        JobService(repository, session).update_note(
            job_id="job_ai_platform",
            note="用于算法测试",
        )
    )

    assert result == JobNoteUpdateResult(
        job_id="job_ai_platform",
        job_number="JOB-000001",
        note="用于算法测试",
    )
    assert job.note == "用于算法测试"
    assert job.job_number == "JOB-000001"
    assert job.current_version == 2
    repository.add_version.assert_not_called()
    repository.get_current_version.assert_not_awaited()
    repository.flush.assert_awaited_once_with()


def test_service_update_note_can_clear_note() -> None:
    repository = MagicMock(spec=JobRepository)
    session = MagicMock(spec=AsyncSession)
    job = make_job(status=ReviewStatus.PUBLISHED.value)
    job.note = "旧备注"
    repository.get_by_id_for_update = AsyncMock(return_value=job)
    repository.flush = AsyncMock()

    result = asyncio.run(
        JobService(repository, session).update_note(
            job_id="job_ai_platform",
            note=None,
        )
    )

    assert job.note is None
    assert result.note is None
    repository.flush.assert_awaited_once_with()


def test_service_update_rejects_unknown_job() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.get_by_id_for_update = AsyncMock(return_value=None)
    repository.get_current_version = AsyncMock()

    with pytest.raises(JobNotFoundError, match="job_missing"):
        asyncio.run(
            JobService(repository, MagicMock()).update_note(
                job_id="job_missing",
                note="备注",
            )
        )


def test_service_update_rejects_non_editable_status() -> None:
    repository = MagicMock(spec=JobRepository)
    repository.get_by_id_for_update = AsyncMock(
        return_value=make_job(status=ReviewStatus.NEEDS_REVIEW.value)
    )
    repository.get_current_version = AsyncMock()

    with pytest.raises(JobConflictError, match="needs_review"):
        asyncio.run(
            JobService(repository, MagicMock()).update_note(
                job_id="job_ai_platform",
                note="备注",
            )
        )


def test_service_unarchives_job_and_publishes_current_version() -> None:
    repository = MagicMock(spec=JobRepository)
    job = make_job(status=ReviewStatus.ARCHIVED.value, current_version=2)
    version = make_version(version=2, review_status=ReviewStatus.ARCHIVED.value)
    repository.get_by_id_for_update = AsyncMock(return_value=job)
    repository.get_current_version = AsyncMock(return_value=version)
    repository.flush = AsyncMock()
    outbox = MagicMock()

    result = asyncio.run(
        JobService(repository, MagicMock(), outbox).unarchive_job(job.job_id)
    )

    assert result.status == ReviewStatus.PUBLISHED.value
    assert job.status == ReviewStatus.PUBLISHED.value
    assert job.published_version == version.version
    assert version.review_status == ReviewStatus.PUBLISHED.value
    repository.flush.assert_awaited_once_with()
    outbox.enqueue_job_published.assert_called_once_with(
        job_id=job.job_id,
        job_version_id=version.job_version_id,
    )


def test_service_unarchive_job_is_idempotent_for_published_job() -> None:
    repository = MagicMock(spec=JobRepository)
    job = make_job(status=ReviewStatus.PUBLISHED.value, current_version=2)
    job.published_version = 2
    version = make_version(version=2, review_status=ReviewStatus.PUBLISHED.value)
    repository.get_by_id_for_update = AsyncMock(return_value=job)
    repository.get_current_version = AsyncMock(return_value=version)
    repository.flush = AsyncMock()
    outbox = MagicMock()

    result = asyncio.run(
        JobService(repository, MagicMock(), outbox).unarchive_job(job.job_id)
    )

    assert result.status == ReviewStatus.PUBLISHED.value
    repository.flush.assert_not_awaited()
    outbox.enqueue_job_published.assert_not_called()


def test_service_unarchive_job_rejects_non_archived_job() -> None:
    repository = MagicMock(spec=JobRepository)
    job = make_job(status=ReviewStatus.DRAFT.value)
    version = make_version(review_status=ReviewStatus.DRAFT.value)
    repository.get_by_id_for_update = AsyncMock(return_value=job)
    repository.get_current_version = AsyncMock(return_value=version)
    repository.flush = AsyncMock()

    with pytest.raises(JobTransitionError, match="不能取消归档"):
        asyncio.run(JobService(repository, MagicMock()).unarchive_job(job.job_id))

    repository.flush.assert_not_awaited()


def test_unarchive_job_endpoint_maps_transition_conflict() -> None:
    service = MagicMock(spec=JobService)
    service.unarchive_job = AsyncMock(
        side_effect=JobTransitionError("岗位当前状态不能取消归档")
    )

    response = asyncio.run(unarchive_job("job_ai_platform", service))

    assert isinstance(response, JSONResponse)
    assert response.status_code == 409
    assert json.loads(response.body)["error"]["code"] == "JOB_INVALID_TRANSITION"


def test_create_skills_persists_evidence_links() -> None:
    repository = MagicMock()
    repository.flush = AsyncMock()
    service = JobService(repository, MagicMock())

    asyncio.run(
        service._create_skills(
            "jv_001",
            [
                JobSkillInput(
                    skill_id="skill_python",
                    weight=1.0,
                    confidence=0.9,
                    evidence_ids=["evidence_001", "evidence_002"],
                )
            ],
            [],
        )
    )

    assert repository.add_skill.call_count == 1
    assert repository.add_skill_evidence.call_count == 2
    assert {
        call.args[0].evidence_id
        for call in repository.add_skill_evidence.call_args_list
    } == {"evidence_001", "evidence_002"}
    assert repository.flush.await_count == 1


def test_job_skill_request_allows_empty_evidence_for_manual_jobs() -> None:
    request = JobSkillRequest(
        skill_id="skill_python",
        weight=1.0,
        confidence=0.9,
        evidence_texts=["熟悉 Python 后端开发"],
    )
    assert request.evidence_ids == []
    assert request.evidence_texts == ["熟悉 Python 后端开发"]


def test_job_skill_request_rejects_duplicate_evidence_ids() -> None:
    with pytest.raises(ValueError):
        JobSkillRequest(
            skill_id="skill_python",
            weight=1.0,
            confidence=0.9,
            evidence_ids=["evidence_001", "evidence_001"],
        )


def test_create_request_deduplicates_ordered_text_lists() -> None:
    payload = CreateJobRequest(
        job_name="AI 平台工程师",
        field=DYNAMIC_FIELD,
        definition="负责 AI 平台建设",
        core_responsibilities=["设计架构", "设计架构", "维护服务"],
        application_scenarios=["模型训练", "模型训练"],
    )

    assert payload.core_responsibilities == ["设计架构", "维护服务"]
    assert payload.application_scenarios == ["模型训练"]


def test_create_request_rejects_duplicate_skills_in_same_list() -> None:
    duplicate = JobSkillRequest(
        skill_id="skill_python",
        weight=1.0,
        confidence=0.9,
        evidence_ids=["evidence_python"],
    )

    with pytest.raises(ValueError, match="重复的 skill_id"):
        CreateJobRequest(
            job_name="AI 平台工程师",
            field=DYNAMIC_FIELD,
            definition="负责 AI 平台建设",
            required_skills=[duplicate, duplicate],
        )


@pytest.mark.parametrize(
    ("overrides", "field_name"),
    [
        ({"job_name": "岗" * (MAX_JOB_NAME_CHARS + 1)}, "job_name"),
        ({"definition": "定" * (MAX_JOB_DEFINITION_CHARS + 1)}, "definition"),
        (
            {
                "required_skills": [
                    {
                        "skill_id": f"skill_{index}",
                        "weight": 1,
                        "confidence": 1,
                    }
                    for index in range(MAX_JOB_SKILLS + 1)
                ]
            },
            "required_skills",
        ),
        (
            {
                "required_skills": [
                    {
                        "skill_id": "skill_python",
                        "weight": 1,
                        "confidence": 1,
                        "evidence_ids": [
                            f"ev_{index}"
                            for index in range(
                                MAX_JOB_EVIDENCE_REFERENCES_PER_SKILL + 1
                            )
                        ],
                    }
                ]
            },
            "evidence_ids",
        ),
        (
            {
                "required_skills": [
                    {
                        "skill_id": "skill_python",
                        "weight": 1,
                        "confidence": 1,
                        "evidence_texts": [
                            "证" * (MAX_JOB_EVIDENCE_TEXT_CHARS + 1)
                        ],
                    }
                ]
            },
            "evidence_texts",
        ),
        (
            {
                "core_responsibilities": [
                    f"职责 {index}" for index in range(MAX_JOB_RESPONSIBILITIES + 1)
                ]
            },
            "core_responsibilities",
        ),
        (
            {
                "core_responsibilities": [
                    "职" * (MAX_JOB_SECTION_TEXT_CHARS + 1)
                ]
            },
            "core_responsibilities",
        ),
    ],
)
def test_create_job_request_rejects_oversized_write_inputs(
    overrides: dict[str, object],
    field_name: str,
) -> None:
    payload: dict[str, object] = {
        "job_name": "AI 平台工程师",
        "field": DYNAMIC_FIELD,
        "definition": "负责 AI 平台建设",
    }
    payload.update(overrides)

    with pytest.raises(ValueError) as exc_info:
        CreateJobRequest(**payload)

    assert field_name in str(exc_info.value)


def test_create_job_request_rejects_too_many_combined_skills() -> None:
    required_count = MAX_JOB_SKILLS // 2 + 1
    preferred_count = MAX_JOB_SKILLS - required_count + 1

    with pytest.raises(ValueError, match="技能合计"):
        CreateJobRequest(
            job_name="AI 平台工程师",
            field=DYNAMIC_FIELD,
            definition="负责 AI 平台建设",
            required_skills=[
                {
                    "skill_id": f"required_{index}",
                    "weight": 1,
                    "confidence": 1,
                }
                for index in range(required_count)
            ],
            preferred_skills=[
                {
                    "skill_id": f"preferred_{index}",
                    "weight": 1,
                    "confidence": 1,
                }
                for index in range(preferred_count)
            ],
        )


def test_job_openapi_exposes_mutation_collection_limits() -> None:
    schemas = create_app().openapi()["components"]["schemas"]
    request = schemas["CreateJobRequest"]["properties"]
    skill = schemas["JobSkillInput"]["properties"]

    assert request["required_skills"]["maxItems"] == MAX_JOB_SKILLS
    assert request["core_responsibilities"]["maxItems"] == MAX_JOB_RESPONSIBILITIES
    assert (
        skill["evidence_ids"]["maxItems"]
        == MAX_JOB_EVIDENCE_REFERENCES_PER_SKILL
    )


def test_validate_evidences_rejects_unknown_references() -> None:
    repository = MagicMock()
    repository.check_evidences_exist = AsyncMock(return_value=["evidence_001"])
    service = JobService(repository, MagicMock())

    with pytest.raises(EvidenceNotFoundError, match="evidence_002"):
        asyncio.run(
            service._validate_evidences_exist(
                [
                    JobSkillInput(
                        skill_id="skill_python",
                        weight=1.0,
                        confidence=0.9,
                        evidence_ids=["evidence_001", "evidence_002"],
                    )
                ]
            )
        )


def test_list_jobs_endpoint_maps_page_and_filters() -> None:
    service = MagicMock(spec=JobService)
    service.list = AsyncMock(
        return_value=JobPageResult(
            items=[
                JobSummaryResult(
                    job_id="job_ai_platform",
                    job_number="JOB-000001",
                    note="岗位备注",
                    job_name="AI 平台工程师",
                    normalized_name="ai_platform_engineer",
                    field=DYNAMIC_FIELD,
                    level=JobLevel.SENIOR.value,
                    status=ReviewStatus.PUBLISHED.value,
                    confidence=0.88,
                    updated_at=NOW,
                )
            ],
            page=2,
            page_size=10,
            total=11,
            has_next=False,
        )
    )

    result = asyncio.run(
        list_jobs(
            service=service,
            page=2,
            page_size=10,
            keyword="平台",
            field=DYNAMIC_FIELD,
            level=JobLevel.SENIOR,
            status_filter=ReviewStatus.PUBLISHED,
        )
    )

    assert result["success"] is True
    assert result["data"]["items"][0]["job_id"] == "job_ai_platform"
    assert result["data"]["items"][0]["job_number"] == "JOB-000001"
    assert result["data"]["items"][0]["note"] == "岗位备注"
    assert result["data"]["page"] == 2
    assert result["data"]["has_next"] is False
    service.list.assert_awaited_once_with(
        page=2,
        page_size=10,
        keyword="平台",
        field=DYNAMIC_FIELD,
        level=JobLevel.SENIOR,
        status=ReviewStatus.PUBLISHED,
    )


def test_create_job_endpoint_forwards_payload_and_returns_mutation() -> None:
    service = MagicMock(spec=JobService)
    service.create_draft = AsyncMock(
        return_value=JobMutationResult(
            job_id="job_ai_platform",
            job_number="JOB-000001",
            note="人工录入岗位",
            status=ReviewStatus.DRAFT.value,
            version=1,
            change_log_id="cl_create",
        )
    )

    result = asyncio.run(create_job(make_create_request(), service, None, None))

    assert result["data"] == {
        "job_id": "job_ai_platform",
        "job_number": "JOB-000001",
        "note": "人工录入岗位",
        "status": ReviewStatus.DRAFT.value,
        "version": 1,
        "change_log_id": "cl_create",
    }
    call = service.create_draft.await_args.kwargs
    assert call["field"] == DYNAMIC_FIELD
    assert call["level"] is JobLevel.SENIOR
    assert call["required_skills"][0]["skill_id"] == "skill_python"
    assert call["core_responsibilities"] == ["设计平台架构"]


def test_create_job_endpoint_persists_initial_structured_revision_without_evidence() -> None:
    service = MagicMock(spec=JobService)
    service.create_draft = AsyncMock(
        return_value=JobMutationResult(
            job_id="job_ai_platform",
            job_number="JOB-000001",
            note=None,
            status=ReviewStatus.PUBLISHED.value,
            version=1,
            change_log_id="cl_create",
        )
    )
    service.get_detail = AsyncMock(
        return_value=replace(
            make_detail_result(),
            job_version_id="jv_ai_platform_1",
            version=1,
        )
    )
    extraction_service = MagicMock()
    extraction_service.create_human_revision = AsyncMock()
    request = MagicMock()
    request.headers = {"Idempotency-Key": "create-job-1"}
    request.state.principal = SimpleNamespace(actor_id="user_1")
    payload = CreateJobRequest(
        job_name="AI 平台工程师",
        field=DYNAMIC_FIELD,
        level=JobLevel.SENIOR,
        definition="负责 AI 平台建设",
        extraction={
            "title": "AI 平台工程师",
            "field": DYNAMIC_FIELD,
            "level": JobLevel.SENIOR,
            "definition": {
                "text": "负责 AI 平台建设",
                "confidence": 0.72,
            },
            "responsibilities": [],
            "application_scenarios": [],
            "skills": [],
            "overall_confidence": 0.72,
            "warnings": [],
        },
    )

    result = asyncio.run(create_job(payload, service, extraction_service, request))

    assert result["data"]["version"] == 1
    assert service.create_draft.await_args.kwargs["confidence"] == 0.72
    extraction_call = extraction_service.create_human_revision.await_args.kwargs
    assert extraction_call["expected_revision_no"] == 0
    assert extraction_call["job_version_id"] == "jv_ai_platform_1"
    assert extraction_call["payload"]["definition"]["evidence_texts"] == []


@pytest.mark.parametrize(
    ("service_error", "expected_status", "expected_code"),
    [
        (JobFieldNotFoundError("领域不存在"), 404, "FIELD_NOT_FOUND"),
        (SkillNotFoundError("技能不存在"), 404, "SKILL_NOT_FOUND"),
        (EvidenceNotFoundError("证据不存在"), 404, "EVIDENCE_NOT_FOUND"),
        (SkillConflictError("技能冲突"), 409, "SKILL_CONFLICT"),
        (JobConflictError("岗位冲突"), 409, "JOB_CONFLICT"),
        (JobValidationError("岗位输入不合法"), 400, "JOB_VALIDATION_FAILED"),
    ],
)
def test_create_job_endpoint_maps_domain_errors(
    service_error: Exception,
    expected_status: int,
    expected_code: str,
) -> None:
    service = MagicMock(spec=JobService)
    service.create_draft = AsyncMock(side_effect=service_error)

    result = asyncio.run(create_job(make_create_request(), service, None, None))

    assert isinstance(result, JSONResponse)
    assert result.status_code == expected_status
    assert json.loads(result.body)["error"]["code"] == expected_code


def test_get_job_endpoint_returns_complete_detail() -> None:
    service = MagicMock(spec=JobService)
    service.get_detail = AsyncMock(return_value=make_detail_result())

    result = asyncio.run(get_job("job_ai_platform", service))

    assert result["success"] is True
    assert result["data"]["job_version_id"] == "jv_ai_platform_2"
    assert result["data"]["field"] == DYNAMIC_FIELD
    assert result["data"]["field_name"] == "内容运营"
    assert result["data"]["sources"] == [
        {
            "source_id": "source_example_jobs",
            "source_name": "示例招聘平台",
            "source_type": "job_board",
        }
    ]
    assert result["data"]["required_skills"][0] == {
        "skill_id": "skill_python",
        "skill_name": "Python",
        "category": "software_development",
        "category_name": "软件研发",
        "weight": 1.0,
        "confidence": 0.9,
        "evidence_ids": ["evidence_python"],
    }
    assert result["data"]["created_at"] == "2026-07-28T08:30:00Z"
    assert result["data"]["quality_scores"]["rubric_version"] == (
        "jd_comprehensive_rubric_v3.0"
    )
    assert "jd_quality_score" not in result["data"]["quality_scores"]
    assert result["data"]["quality_scores"]["jd_overall_score"] == 91.5


def test_get_job_endpoint_maps_missing_job() -> None:
    service = MagicMock(spec=JobService)
    service.get_detail = AsyncMock(side_effect=JobNotFoundError("job_missing"))

    result = asyncio.run(get_job("job_missing", service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == 404
    assert json.loads(result.body)["error"] == {
        "code": "JOB_NOT_FOUND",
        "message": "岗位不存在",
    }


def test_update_job_endpoint_updates_only_note() -> None:
    service = MagicMock(spec=JobService)
    service.update_note = AsyncMock(
        return_value=JobNoteUpdateResult(
            job_id="job_ai_platform",
            job_number="JOB-000001",
            note="岗位备注",
        )
    )
    payload = UpdateJobRequest(note="岗位备注")

    result = asyncio.run(update_job("job_ai_platform", payload, service))

    assert result["data"] == {
        "job_id": "job_ai_platform",
        "job_number": "JOB-000001",
        "note": "岗位备注",
    }
    service.update_note.assert_awaited_once_with(
        job_id="job_ai_platform",
        note="岗位备注",
    )


@pytest.mark.parametrize(
    ("service_error", "expected_status", "expected_code"),
    [
        (JobNotFoundError("岗位不存在"), 404, "JOB_NOT_FOUND"),
        (JobConflictError("岗位冲突"), 409, "JOB_CONFLICT"),
    ],
)
def test_update_job_endpoint_maps_domain_errors(
    service_error: Exception,
    expected_status: int,
    expected_code: str,
) -> None:
    service = MagicMock(spec=JobService)
    service.update_note = AsyncMock(side_effect=service_error)
    payload = UpdateJobRequest(note="岗位备注")

    result = asyncio.run(update_job("job_ai_platform", payload, service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == expected_status
    assert json.loads(result.body)["error"]["code"] == expected_code


def test_repository_list_applies_filters_pagination_and_stable_order() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=2)
    query_result = MagicMock()
    query_result.all.return_value = [
        (
            SimpleNamespace(
                job_id="job_ai_platform",
                job_number="JOB-000001",
                note=None,
                normalized_name="ai_platform_engineer",
                field=DYNAMIC_FIELD,
                level=JobLevel.SENIOR.value,
                status=ReviewStatus.PUBLISHED.value,
                updated_at=NOW,
            ),
            SimpleNamespace(
                job_name="AI 平台工程师",
                confidence=Decimal("0.88"),
            ),
            SOURCE_PUBLISHED_AT,
        )
    ]
    session.execute = AsyncMock(return_value=query_result)

    rows, total = asyncio.run(
        JobRepository(session).list(
            page=2,
            page_size=10,
            keyword="平台",
            field=DYNAMIC_FIELD,
            level=JobLevel.SENIOR,
            status=ReviewStatus.PUBLISHED,
        )
    )

    assert total == 2
    assert rows == [
        JobSummaryRow(
            job_id="job_ai_platform",
            job_name="AI 平台工程师",
            normalized_name="ai_platform_engineer",
            field=DYNAMIC_FIELD,
            level=JobLevel.SENIOR.value,
            status=ReviewStatus.PUBLISHED.value,
            confidence=0.88,
            updated_at=NOW,
            job_number="JOB-000001",
            note=None,
            published_at=SOURCE_PUBLISHED_AT,
        )
    ]
    count_query = str(session.scalar.await_args.args[0])
    page_statement = session.execute.await_args.args[0]
    page_query = str(page_statement)
    assert "lower(job_versions.job_name) LIKE lower(" in page_query
    assert "jobs.field =" in page_query
    assert "jobs.level =" in page_query
    assert "jobs.status =" in page_query
    assert "job_version_sources" in page_query
    assert "raw_job_postings.published_at" in page_query
    assert "ORDER BY jobs.updated_at DESC, jobs.job_id DESC" in page_query
    assert "LIMIT" in page_query
    assert "OFFSET" in page_query
    assert "count(*)" in count_query.lower()
    assert "%平台%" in page_statement.compile().params.values()
    assert 10 in page_statement.compile().params.values()


def test_repository_list_without_filters_returns_empty_first_page() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=None)
    query_result = MagicMock()
    query_result.all.return_value = []
    session.execute = AsyncMock(return_value=query_result)

    rows, total = asyncio.run(
        JobRepository(session).list(page=1, page_size=20)
    )

    assert rows == []
    assert total == 0
    page_statement = session.execute.await_args.args[0]
    page_query = str(page_statement)
    assert "lower(job_versions.job_name)" not in page_query
    assert "jobs.field =" not in page_query
    assert "jobs.level =" not in page_query
    assert "jobs.status =" not in page_query


def test_repository_update_lookup_uses_row_lock() -> None:
    session = MagicMock(spec=AsyncSession)
    job = make_job()
    session.scalar = AsyncMock(return_value=job)

    result = asyncio.run(
        JobRepository(session).get_by_id_for_update("job_ai_platform")
    )

    statement = session.scalar.await_args.args[0]
    assert result is job
    assert "FOR UPDATE" in str(statement)
    assert "job_ai_platform" in statement.compile().params.values()


def test_repository_identity_lookups_target_requested_ids() -> None:
    session = MagicMock(spec=AsyncSession)
    job = make_job()
    version = make_version()
    skill = SimpleNamespace(skill_id="skill_python")
    session.scalar = AsyncMock(side_effect=[job, version, skill])
    repository = JobRepository(session)

    assert asyncio.run(repository.get_by_id("job_ai_platform")) is job
    assert asyncio.run(
        repository.get_current_version("job_ai_platform")
    ) is version
    assert asyncio.run(repository.get_skill_by_id("skill_python")) is skill

    job_statement = session.scalar.await_args_list[0].args[0]
    version_statement = session.scalar.await_args_list[1].args[0]
    skill_statement = session.scalar.await_args_list[2].args[0]
    assert "job_ai_platform" in job_statement.compile().params.values()
    assert "job_versions.version = jobs.current_version" in str(
        version_statement
    )
    assert "job_ai_platform" in version_statement.compile().params.values()
    assert "skill_python" in skill_statement.compile().params.values()


@pytest.mark.parametrize("database_row", [None, "present"])
def test_repository_get_detail_handles_missing_and_present_rows(
    database_row: str | None,
) -> None:
    session = MagicMock(spec=AsyncSession)
    query_result = MagicMock()
    job = make_job()
    version = make_version()
    query_result.first.return_value = (
        (job, version, SOURCE_PUBLISHED_AT)
        if database_row == "present"
        else None
    )
    session.execute = AsyncMock(return_value=query_result)

    result = asyncio.run(
        JobRepository(session).get_by_id_with_version("job_ai_platform")
    )

    if database_row == "present":
        assert result == JobDetailRow(
            job=job,
            version=version,
            published_at=SOURCE_PUBLISHED_AT,
        )
    else:
        assert result is None
    statement = session.execute.await_args.args[0]
    assert "job_versions.version = jobs.current_version" in str(statement)
    assert "job_ai_platform" in statement.compile().params.values()


def test_repository_reference_checks_short_circuit_and_query_active_ids() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalars = AsyncMock()
    repository = JobRepository(session)

    assert asyncio.run(repository.check_skills_exist([])) == []
    assert asyncio.run(repository.check_evidences_exist([])) == []
    session.scalars.assert_not_awaited()

    skill_result = MagicMock()
    skill_result.all.return_value = ["skill_python"]
    evidence_result = MagicMock()
    evidence_result.all.return_value = ["evidence_python"]
    session.scalars.side_effect = [skill_result, evidence_result]

    assert asyncio.run(
        repository.check_skills_exist(["skill_python", "skill_missing"])
    ) == ["skill_python"]
    assert asyncio.run(
        repository.check_evidences_exist(["evidence_python", "evidence_missing"])
    ) == ["evidence_python"]

    skill_statement = session.scalars.await_args_list[0].args[0]
    evidence_statement = session.scalars.await_args_list[1].args[0]
    assert ["skill_python", "skill_missing"] in (
        skill_statement.compile().params.values()
    )
    assert ReviewStatus.ARCHIVED.value in skill_statement.compile().params.values()
    assert ["evidence_python", "evidence_missing"] in (
        evidence_statement.compile().params.values()
    )
    assert skill_statement._for_update_arg is not None


def test_repository_loads_original_job_evidence_text_by_id() -> None:
    session = MagicMock(spec=AsyncSession)
    result = MagicMock()
    result.all.return_value = [
        ("evidence_original", "原始 JD 文本", "抽取片段"),
        ("evidence_fallback", "", "回退抽取片段"),
    ]
    session.execute = AsyncMock(return_value=result)
    repository = JobRepository(session)

    assert asyncio.run(repository.get_evidence_texts_by_ids([])) == {}
    session.execute.assert_not_awaited()

    texts = asyncio.run(
        repository.get_evidence_texts_by_ids(["evidence_original", "evidence_fallback"])
    )

    assert texts == {
        "evidence_original": "原始 JD 文本",
        "evidence_fallback": "回退抽取片段",
    }
    statement = session.execute.await_args.args[0]
    assert ["evidence_original", "evidence_fallback"] in (
        statement.compile().params.values()
    )


@pytest.mark.parametrize(("database_value", "expected"), [(DYNAMIC_FIELD, True), (None, False)])
def test_repository_checks_published_field_under_lock(
    database_value: str | None,
    expected: bool,
) -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=database_value)

    result = asyncio.run(JobRepository(session).check_field_is_active(DYNAMIC_FIELD))

    assert result is expected
    statement = session.scalar.await_args.args[0]
    params = statement.compile().params.values()
    assert DYNAMIC_FIELD in params
    assert ReviewStatus.PUBLISHED.value in params
    assert statement._for_update_arg is not None


def test_repository_resolves_active_skill_names_and_aliases() -> None:
    session = MagicMock(spec=AsyncSession)
    canonical = SimpleNamespace(
        skill_id="skill_python",
        normalized_name="python",
    )
    alias_target = SimpleNamespace(
        skill_id="skill_postgres",
        normalized_name="postgresql",
    )
    canonical_result = MagicMock()
    canonical_result.all.return_value = [canonical]
    alias_result = MagicMock()
    alias_result.all.return_value = [("postgres", alias_target)]
    session.scalars = AsyncMock(return_value=canonical_result)
    session.execute = AsyncMock(return_value=alias_result)

    resolved = asyncio.run(
        JobRepository(session).get_skills_by_normalized_names(
            ["python", "postgres"]
        )
    )

    assert resolved == {
        "python": canonical,
        "postgres": alias_target,
    }
    canonical_statement = session.scalars.await_args.args[0]
    alias_statement = session.execute.await_args.args[0]
    assert "skills.status !=" in str(canonical_statement)
    assert "skill_aliases.normalized_alias" in str(alias_statement)
    assert "skills.status !=" in str(alias_statement)


def test_repository_get_version_skills_maps_names_and_evidences() -> None:
    session = MagicMock(spec=AsyncSession)
    scalar_result = MagicMock()
    scalar_result.all.return_value = [
        SimpleNamespace(
            skill_id="skill_python",
            skill=SimpleNamespace(
                name="Python",
                category="software_development",
            ),
            requirement_type=RequirementType.REQUIRED.value,
            weight=Decimal("1.0"),
            confidence=Decimal("0.9"),
            evidences=[
                SimpleNamespace(evidence_id="evidence_python"),
                SimpleNamespace(evidence_id="evidence_typing"),
            ],
        ),
        SimpleNamespace(
            skill_id="skill_missing_name",
            skill=None,
            requirement_type=RequirementType.PREFERRED.value,
            weight=Decimal("0.5"),
            confidence=Decimal("0.6"),
            evidences=[],
        ),
    ]
    session.scalars = AsyncMock(return_value=scalar_result)

    result = asyncio.run(
        JobRepository(session).get_version_skills("jv_ai_platform_2")
    )

    assert result[0] == JobSkillRow(
        skill_id="skill_python",
        skill_name="Python",
        category="software_development",
        category_name="软件研发",
        requirement_type=RequirementType.REQUIRED.value,
        weight=Decimal("1.0"),
        confidence=Decimal("0.9"),
        evidence_ids=["evidence_python", "evidence_typing"],
    )
    assert result[1].skill_name == ""
    assert result[1].evidence_ids == []
    statement = session.scalars.await_args.args[0]
    assert "ORDER BY job_version_skills.created_at ASC" in str(statement)


def test_repository_reads_ordered_children() -> None:
    session = MagicMock(spec=AsyncSession)
    responsibilities = MagicMock()
    responsibilities.all.return_value = ["设计平台架构", "维护服务稳定性"]
    scenarios = MagicMock()
    scenarios.all.return_value = ["模型训练", "在线推理"]
    session.scalars = AsyncMock(side_effect=[responsibilities, scenarios])
    repository = JobRepository(session)

    assert asyncio.run(repository.get_responsibilities("jv_ai_platform_2")) == [
        "设计平台架构",
        "维护服务稳定性",
    ]
    assert asyncio.run(repository.get_scenarios("jv_ai_platform_2")) == [
        "模型训练",
        "在线推理",
    ]

    responsibilities_query = str(session.scalars.await_args_list[0].args[0])
    scenarios_query = str(session.scalars.await_args_list[1].args[0])
    assert "ORDER BY job_responsibilities.sort_order ASC" in responsibilities_query
    assert "ORDER BY job_scenarios.sort_order ASC" in scenarios_query


def test_repository_write_helpers_delegate_to_session() -> None:
    session = MagicMock(spec=AsyncSession)
    session.flush = AsyncMock()
    repository = JobRepository(session)
    entities = [object() for _ in range(6)]

    repository.add_job(entities[0])
    repository.add_version(entities[1])
    repository.add_skill(entities[2])
    repository.add_skill_evidence(entities[3])
    repository.add_responsibility(entities[4])
    repository.add_scenario(entities[5])
    asyncio.run(repository.flush())

    assert [call.args[0] for call in session.add.call_args_list] == entities
    session.flush.assert_awaited_once_with()
