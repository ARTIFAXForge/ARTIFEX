from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
from typing import Literal
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.cleaning import JobPostingCleaner
from artifex.evaluation.job_comprehensive_quality import (
    ContentCorpusRecord,
    ContentProvenanceAssessment,
    JobComprehensiveEvaluationResult,
    StatusObservationInput,
    TemporalPolicy,
    assess_content_independence,
    build_quality_corpus_snapshot,
    compose_comprehensive_evaluation,
    evaluate_temporal_quality,
    score_capture_latency,
    summarize_current_job_quality,
    summarize_job_quality,
)
from artifex.evaluation.job_quality import JobQualityEvaluationResult
from artifex.storage.postgres.job_comprehensive_quality import (
    EmbeddingProjectionResult,
    JobComprehensiveQualityRepository,
)


FIXTURES = Path(__file__).parents[1] / "fixtures"
AS_OF = datetime(2026, 8, 22, 8, tzinfo=UTC)


def _static_result() -> JobQualityEvaluationResult:
    return JobQualityEvaluationResult.model_validate(
        json.loads(
            (FIXTURES / "jd_quality_evaluation.json").read_text(encoding="utf-8")
        )
    )


def _comprehensive_fixture(name: str) -> JobComprehensiveEvaluationResult:
    return JobComprehensiveEvaluationResult.model_validate_json(
        (FIXTURES / name).read_text(encoding="utf-8")
    )


def _record(
    raw_posting_id: str,
    *,
    raw_text: str,
    title: str = "后端开发工程师",
    company: str = "示例科技",
    published_at: datetime | None = None,
    collected_at: datetime | None = None,
    canonical_raw_posting_id: str | None = None,
    source_id: str | None = None,
) -> ContentCorpusRecord:
    cleaning = JobPostingCleaner().clean(title=title, raw_text=raw_text)
    return ContentCorpusRecord(
        raw_posting_id=raw_posting_id,
        source_id=source_id or f"source_{raw_posting_id}",
        title=title,
        company=company,
        location="上海",
        published_at=published_at,
        collected_at=collected_at,
        canonical_raw_posting_id=canonical_raw_posting_id,
        cleaned_content_hash=cleaning.content_hash,
        cleaning_result=cleaning.to_dict(),
    )


@pytest.mark.parametrize(
    ("hours", "expected"),
    [
        (0, 100.0),
        (24, 100.0),
        (24.01, 85.0),
        (72, 85.0),
        (72.01, 80.0),
        (7 * 24, 80.0),
        (7 * 24 + 0.01, 70.0),
        (14 * 24, 70.0),
        (14 * 24 + 0.01, 60.0),
        (30 * 24, 60.0),
        (30 * 24 + 0.01, 45.0),
        (60 * 24, 45.0),
        (60 * 24 + 0.01, 30.0),
        (90 * 24, 30.0),
        (90 * 24 + 0.01, 15.0),
    ],
)
def test_capture_latency_boundaries(hours: float, expected: float) -> None:
    assert score_capture_latency(hours) == expected


def test_temporal_scoring_uses_explicit_as_of_and_active_sla() -> None:
    outcome = evaluate_temporal_quality(
        published_at=AS_OF - timedelta(days=3),
        collected_at=AS_OF - timedelta(days=1),
        source_type="job_board",
        latest_observation=StatusObservationInput(
            observation_id="jobobs_001",
            observed_status="active",
            observed_at=AS_OF - timedelta(hours=2),
            confidence=0.96,
        ),
        score_as_of=AS_OF,
    )

    assert outcome.assessment.capture_latency_score == 85.0
    assert outcome.assessment.market_freshness_score == 99.2
    assert outcome.assessment.score == 93.5
    assert outcome.assessment.basis == "observed_status"
    assert outcome.assessment.policy_version == "temporal-policy-v2"
    assert outcome.status.current_active_count_eligible is True
    assert outcome.valid_until == AS_OF + timedelta(hours=22)


def test_temporal_unknown_falls_back_without_claiming_active() -> None:
    outcome = evaluate_temporal_quality(
        published_at=AS_OF - timedelta(days=14),
        collected_at=AS_OF - timedelta(days=13),
        source_type="job_board",
        latest_observation=None,
        score_as_of=AS_OF,
    )

    assert outcome.assessment.score is not None
    assert outcome.assessment.basis == "published_at_estimate"
    assert outcome.status.observed_status == "unknown"
    assert outcome.status.current_active_count_eligible is False
    assert "不是岗位状态观察" in outcome.limitations[0]


def test_temporal_recent_unverified_posting_keeps_a_bounded_useful_score() -> None:
    outcome = evaluate_temporal_quality(
        published_at=AS_OF - timedelta(days=21),
        collected_at=AS_OF - timedelta(days=1),
        source_type="company_site",
        latest_observation=None,
        score_as_of=AS_OF,
    )

    assert outcome.assessment.capture_latency_score == 60.0
    assert outcome.assessment.market_freshness_score == 78.5
    assert outcome.assessment.score == 71.1
    assert outcome.assessment.basis == "published_at_estimate"
    assert outcome.status.observed_status == "unknown"
    assert outcome.status.current_active_count_eligible is False


def test_temporal_recent_published_estimate_cannot_match_verified_active() -> None:
    outcome = evaluate_temporal_quality(
        published_at=AS_OF - timedelta(days=3),
        collected_at=AS_OF - timedelta(days=1),
        source_type="job_board",
        latest_observation=None,
        score_as_of=AS_OF,
    )

    assert outcome.assessment.capture_latency_score == 85.0
    assert outcome.assessment.market_freshness_score == 80.0
    assert outcome.assessment.score == 82.0
    assert outcome.status.activity_estimate == 0.8
    assert outcome.status.current_active_count_eligible is False


def test_temporal_collected_proxy_remains_below_published_estimate() -> None:
    outcome = evaluate_temporal_quality(
        published_at=AS_OF + timedelta(hours=1),
        collected_at=AS_OF - timedelta(hours=1),
        source_type="job_board",
        latest_observation=None,
        score_as_of=AS_OF,
    )

    assert outcome.assessment.capture_latency_score == 100.0
    assert outcome.assessment.market_freshness_score == 60.0
    assert outcome.assessment.score == 76.0
    assert outcome.assessment.basis == "collected_at_proxy"
    assert outcome.status.current_active_count_eligible is False


def test_temporal_year_old_historical_posting_remains_low() -> None:
    outcome = evaluate_temporal_quality(
        published_at=AS_OF - timedelta(days=365),
        collected_at=AS_OF - timedelta(days=1),
        source_type="public_dataset",
        latest_observation=None,
        score_as_of=AS_OF,
    )

    assert outcome.assessment.capture_latency_score == 15.0
    assert outcome.assessment.market_freshness_score == 1.5
    assert outcome.assessment.score == 6.9
    assert outcome.status.current_active_count_eligible is False


@pytest.mark.parametrize(
    "overrides",
    [
        {"published_estimate_max_score": 0},
        {"published_estimate_max_score": 101},
        {"collected_proxy_max_score": 0},
        {"collected_proxy_max_score": 101},
    ],
)
def test_temporal_policy_rejects_invalid_fallback_caps(
    overrides: dict[str, float],
) -> None:
    with pytest.raises(ValueError, match="回退评分上限"):
        TemporalPolicy(**overrides)


@pytest.mark.parametrize("observed_status", ["closed", "inactive"])
def test_temporal_inactive_status_keeps_a_real_zero_market_score(
    observed_status: Literal["closed", "inactive"],
) -> None:
    outcome = evaluate_temporal_quality(
        published_at=AS_OF - timedelta(days=2),
        collected_at=AS_OF - timedelta(days=1),
        source_type="company_site",
        latest_observation=StatusObservationInput(
            observation_id=f"jobobs_{observed_status}",
            observed_status=observed_status,
            observed_at=AS_OF - timedelta(hours=1),
        ),
        score_as_of=AS_OF,
    )

    assert outcome.assessment.market_freshness_score == 0.0
    assert outcome.assessment.score == 40.0
    assert outcome.status.current_active_count_eligible is False


def test_temporal_stale_active_is_not_currently_eligible() -> None:
    outcome = evaluate_temporal_quality(
        published_at=AS_OF - timedelta(days=10),
        collected_at=AS_OF - timedelta(days=9),
        source_type="company_site",
        latest_observation=StatusObservationInput(
            observation_id="jobobs_stale",
            observed_status="active",
            observed_at=AS_OF - timedelta(days=8),
        ),
        score_as_of=AS_OF,
    )

    assert outcome.assessment.basis == "stale_observed_status"
    assert outcome.status.current_active_count_eligible is False
    assert "ACTIVE_OBSERVATION_STALE" in {
        finding.machine_reason_code for finding in outcome.findings
    }


def test_temporal_invalid_timestamps_create_findings_without_claiming_active() -> None:
    outcome = evaluate_temporal_quality(
        published_at=AS_OF + timedelta(days=1),
        collected_at=AS_OF - timedelta(days=1),
        source_type="job_board",
        latest_observation=StatusObservationInput(
            observation_id="jobobs_future",
            observed_status="active",
            observed_at=AS_OF + timedelta(hours=1),
        ),
        score_as_of=AS_OF,
    )

    reasons = {finding.machine_reason_code for finding in outcome.findings}
    assert reasons == {
        "STATUS_OBSERVATION_IN_FUTURE",
        "TEMPORAL_TIMESTAMP_CONFLICT",
    }
    assert outcome.status.current_active_count_eligible is False
    assert outcome.assessment.score is None


def test_exact_duplicate_only_penalizes_later_snapshot() -> None:
    text = "岗位职责：使用 Python 和 PostgreSQL 开发接口。\n任职要求：熟悉 Docker。"
    source = _record(
        "raw_job_source",
        raw_text=text,
        published_at=AS_OF - timedelta(days=4),
        collected_at=AS_OF - timedelta(days=3),
    )
    copy = _record(
        "raw_job_copy",
        raw_text=text,
        published_at=AS_OF - timedelta(days=2),
        collected_at=AS_OF - timedelta(days=1),
        canonical_raw_posting_id="raw_job_source",
    )

    copied = assess_content_independence(
        copy,
        (source, copy),
        corpus_scope="workspace",
        corpus_snapshot_id="jdcorpus_001",
        assessed_at=AS_OF,
    )
    original = assess_content_independence(
        source,
        (source, copy),
        corpus_scope="workspace",
        corpus_snapshot_id="jdcorpus_001",
        assessed_at=AS_OF,
    )

    assert copied.assessment.relation == "SAME_POSTING_REPOST"
    assert copied.dimension_scores.e_content_independence == 0.0
    assert copied.assessment.lineage_root_id == source.raw_posting_id
    assert copied.assessment.independent_signal_weight == 0.0
    assert copied.relations[0].left_evidence_segment_ids
    assert copied.relations[0].right_evidence_segment_ids
    assert original.dimension_scores.e_content_independence == 100.0
    assert original.assessment.lineage_root_id == source.raw_posting_id


def test_same_source_duplicate_is_excluded_from_cross_source_reuse_risk() -> None:
    text = "岗位职责：使用 Python 开发数据服务。\n任职要求：熟悉 PostgreSQL。"
    source = _record(
        "raw_job_source",
        source_id="source_same_board",
        raw_text=text,
        published_at=AS_OF - timedelta(days=4),
    )
    repost = _record(
        "raw_job_repost",
        source_id="source_same_board",
        raw_text=text,
        published_at=AS_OF - timedelta(days=1),
        canonical_raw_posting_id=source.raw_posting_id,
    )

    outcome = assess_content_independence(
        repost,
        (source, repost),
        corpus_scope="workspace",
        corpus_snapshot_id="jdcorpus_same_source",
        assessed_at=AS_OF,
    )

    assert outcome.assessment.relation == "UNIQUE_WITHIN_CORPUS"
    assert outcome.dimension_scores.e_content_independence == 100.0
    assert outcome.relations == ()
    assert any("同一数据源" in limitation for limitation in outcome.limitations)


def test_directionless_near_duplicate_is_inconclusive_not_zero() -> None:
    common = (
        "岗位职责：使用 Python、FastAPI 和 PostgreSQL 开发数据服务，"
        "编写自动化测试并维护容器化部署。\n"
        "任职要求：熟悉 Python、SQL、Docker 和 Linux。"
    )
    left = _record("raw_job_left", raw_text=common, company="甲公司")
    right = _record(
        "raw_job_right",
        raw_text=common.replace("自动化测试", "单元测试"),
        company="乙公司",
    )

    outcome = assess_content_independence(
        left,
        (left, right),
        corpus_scope="workspace",
        corpus_snapshot_id="jdcorpus_002",
        assessed_at=AS_OF,
        lexical_threshold=0.70,
    )

    assert outcome.dimension_scores.e_content_independence is None
    assert outcome.assessment.relation == "INCONCLUSIVE"
    assert outcome.assessment.review_status == "candidate"


@pytest.mark.parametrize(
    "edited_text",
    [
        (
            "岗位职责：\n"
            "1. 负责公司核心业务系统的后端研发，使用 Python 和 FastAPI "
            "设计高可用接口；\n"
            "2. 参与 PostgreSQL 数据库设计、性能优化和故障排查；\n"
            "3. 编写自动化测试，维护 Docker 和 Kubernetes 部署流程；\n"
            "4. 与产品经理协作完成需求分析、技术方案设计和代码评审。\n"
            "任职要求：\n"
            "1. 本科及以上学历，计算机相关专业，四年以上后端开发经验；\n"
            "2. 熟悉 Python、SQL、Redis、Linux，理解分布式系统基础；\n"
            "3. 具备良好的沟通能力、问题定位能力和团队协作精神。"
        ),
        (
            "岗位职责：\n"
            "1. 负责公司核心交易系统的后端研发及持续优化，使用 Python 和 "
            "FastAPI 设计高可用接口；\n"
            "2. 参与 PostgreSQL 数据库设计、性能优化和故障排查；\n"
            "3. 编写单元测试与集成测试，维护 Docker 和 Kubernetes 部署流程；\n"
            "4. 与产品经理协作完成需求分析、技术方案设计和代码评审。\n"
            "任职要求：\n"
            "1. 本科及以上学历，计算机相关专业，三年以上后端开发经验；\n"
            "2. 熟悉 Python、SQL、Redis、Linux，理解分布式系统基础；\n"
            "3. 具备优秀的学习能力和良好的沟通能力、问题定位能力和团队协作精神。"
        ),
        (
            "岗位职责：\n"
            "1. 负责公司核心交易系统的后端研发，使用 Python 和 FastAPI "
            "开发稳定可靠的 API；\n"
            "2. 负责 PostgreSQL 的建模、调优与线上问题诊断；\n"
            "3. 编写单元测试与集成测试，维护 Docker 和 Kubernetes 部署流程；\n"
            "4. 配合产品团队分析需求，制定技术方案并参与代码审核。\n"
            "任职要求：\n"
            "1. 本科及以上学历，计算机相关专业，三年以上后端开发经验；\n"
            "2. 熟悉 Python、SQL、Redis、Linux，理解分布式系统基础；\n"
            "3. 具备良好的沟通能力、问题定位能力和团队协作精神。"
        ),
    ],
)
def test_lightly_edited_copy_is_detected_and_scored(edited_text: str) -> None:
    source_text = (
        "岗位职责：\n"
        "1. 负责公司核心交易系统的后端研发，使用 Python 和 FastAPI "
        "设计高可用接口；\n"
        "2. 参与 PostgreSQL 数据库设计、性能优化和故障排查；\n"
        "3. 编写单元测试与集成测试，维护 Docker 和 Kubernetes 部署流程；\n"
        "4. 与产品经理协作完成需求分析、技术方案设计和代码评审。\n"
        "任职要求：\n"
        "1. 本科及以上学历，计算机相关专业，三年以上后端开发经验；\n"
        "2. 熟悉 Python、SQL、Redis、Linux，理解分布式系统基础；\n"
        "3. 具备良好的沟通能力、问题定位能力和团队协作精神。"
    )
    source = _record(
        "raw_job_source",
        raw_text=source_text,
        company="甲公司",
        published_at=AS_OF - timedelta(days=4),
    )
    edited = _record(
        "raw_job_edited",
        raw_text=edited_text,
        company="乙公司",
        published_at=AS_OF - timedelta(days=1),
    )

    outcome = assess_content_independence(
        edited,
        (source, edited),
        corpus_scope="workspace",
        corpus_snapshot_id="jdcorpus_light_edit",
        assessed_at=AS_OF,
    )

    assert outcome.assessment.relation == "CONTENT_DERIVED_FROM_CANDIDATE"
    assert outcome.assessment.review_status == "auto_supported"
    assert outcome.dimension_scores.e_content_independence < 50
    assert len(outcome.relations) == 1
    relation = outcome.relations[0]
    assert relation.exact_hash_match is False
    assert relation.copied_span_ratio >= 0.65
    assert relation.left_evidence_segment_ids
    assert relation.right_evidence_segment_ids


def test_shared_backend_terms_do_not_create_a_copy_relation() -> None:
    source = _record(
        "raw_job_source",
        raw_text=(
            "岗位职责：负责支付系统接口设计、账务一致性和线上故障排查，"
            "使用 Python、PostgreSQL 与 Redis。任职要求：熟悉分布式事务和"
            "容器化部署，能够独立完成技术方案。"
        ),
        company="甲公司",
        published_at=AS_OF - timedelta(days=4),
    )
    independent = _record(
        "raw_job_independent",
        raw_text=(
            "岗位职责：建设数据分析平台，维护批处理任务并优化查询性能。"
            "任职要求：掌握 Python 和 SQL，熟悉 Linux、Docker，具备良好的"
            "沟通和跨团队协作能力。"
        ),
        company="乙公司",
        published_at=AS_OF - timedelta(days=1),
    )

    outcome = assess_content_independence(
        independent,
        (source, independent),
        corpus_scope="workspace",
        corpus_snapshot_id="jdcorpus_shared_terms",
        assessed_at=AS_OF,
        semantic_candidates={source.raw_posting_id: 0.99},
    )

    assert outcome.assessment.relation == "UNIQUE_WITHIN_CORPUS"
    assert outcome.dimension_scores.e_content_independence == 100.0
    assert outcome.relations == ()


def test_collection_order_alone_does_not_support_content_direction() -> None:
    text = "岗位职责：开发 Python API。\n任职要求：熟悉 PostgreSQL。"
    earlier_collection = _record(
        "raw_job_earlier_collection",
        raw_text=text,
        collected_at=AS_OF - timedelta(days=2),
    )
    later_collection = _record(
        "raw_job_later_collection",
        raw_text=text,
        collected_at=AS_OF - timedelta(days=1),
    )

    outcome = assess_content_independence(
        later_collection,
        (earlier_collection, later_collection),
        corpus_scope="workspace",
        corpus_snapshot_id="jdcorpus_collection_order",
        assessed_at=AS_OF,
    )

    assert outcome.dimension_scores.e_content_independence is None
    assert outcome.assessment.relation == "INCONCLUSIVE"
    assert outcome.assessment.lineage_root_id is None
    assert outcome.assessment.review_status == "candidate"
    assert outcome.relations[0].chronology_confidence == 0.6
    assert outcome.relations[0].candidate_source_raw_posting_id is None
    assert outcome.relations[0].directional_derivation_risk_score is None


def test_no_comparable_corpus_is_not_assessed() -> None:
    record = _record("raw_job_only", raw_text="岗位职责：开发接口。")

    outcome = assess_content_independence(
        record,
        (record,),
        corpus_scope="workspace",
        corpus_snapshot_id="jdcorpus_only",
        assessed_at=AS_OF,
    )

    assert outcome.dimension_scores.e_content_independence is None
    assert outcome.assessment.relation is None
    assert outcome.findings[0].machine_reason_code == "CORPUS_NOT_COMPARABLE"


def test_incremental_index_can_score_unique_without_loading_the_full_corpus() -> None:
    target = _record(
        "raw_job_target",
        raw_text="岗位职责：开发风控规则平台。任职要求：熟悉 Python 和 SQL。",
    )

    outcome = assess_content_independence(
        target,
        (target,),
        corpus_scope="workspace",
        corpus_snapshot_id="jdcorpus_bounded_recall",
        assessed_at=AS_OF,
        corpus_record_count=500,
    )

    assert outcome.assessment.corpus_record_count == 500
    assert outcome.assessment.relation == "UNIQUE_WITHIN_CORPUS"
    assert outcome.dimension_scores.e_content_independence == 100.0
    assert outcome.relations == ()


def test_repository_does_not_expose_a_full_workspace_corpus_loader() -> None:
    assert hasattr(JobComprehensiveQualityRepository, "list_corpus_records_by_ids")
    assert not hasattr(
        JobComprehensiveQualityRepository,
        "list_workspace_corpus_records",
    )


def test_template_only_target_is_not_scored_as_unique() -> None:
    target = _record(
        "raw_job_template",
        raw_text="福利待遇：五险一金、节日福利、带薪年假。",
    )
    comparable = _record(
        "raw_job_real",
        raw_text="岗位职责：开发 Python API。任职要求：熟悉 PostgreSQL。",
    )

    outcome = assess_content_independence(
        target,
        (target, comparable),
        corpus_scope="workspace",
        corpus_snapshot_id="jdcorpus_template",
        assessed_at=AS_OF,
    )

    assert outcome.dimension_scores.e_content_independence is None
    assert outcome.findings[0].machine_reason_code == (
        "TARGET_CORE_CONTENT_NOT_COMPARABLE"
    )


def test_compose_v3_scores_and_expiry_without_plagiarism_weight() -> None:
    static = _static_result()
    temporal = evaluate_temporal_quality(
        published_at=AS_OF - timedelta(days=3),
        collected_at=AS_OF - timedelta(days=1),
        source_type="job_board",
        latest_observation=StatusObservationInput(
            observation_id="jobobs_001",
            observed_status="active",
            observed_at=AS_OF - timedelta(hours=2),
        ),
        score_as_of=AS_OF,
    )
    target = _record(
        "raw_job_001",
        raw_text="岗位职责：开发岗位数据接口。\n任职要求：熟悉 Python。",
        published_at=AS_OF - timedelta(days=3),
        collected_at=AS_OF - timedelta(days=2),
    )
    other = _record(
        "raw_job_other",
        raw_text="岗位职责：负责品牌设计。\n任职要求：熟悉 Figma。",
        company="设计公司",
        title="品牌设计师",
        published_at=AS_OF - timedelta(days=4),
        collected_at=AS_OF - timedelta(days=3),
    )
    provenance = assess_content_independence(
        target,
        (target, other),
        corpus_scope="workspace",
        corpus_snapshot_id="jdcorpus_scored",
        assessed_at=AS_OF,
    )

    result = compose_comprehensive_evaluation(
        static_result=static,
        temporal=temporal,
        provenance=provenance,
        score_as_of=AS_OF,
    )

    assert result.score_status == "scored"
    assert result.missing_dimensions == []
    assert result.dimension_scores.data_record.a5_deduplication_and_lineage == 100
    assert result.scores.data_record_score == 92.0
    assert result.scores.jd_snapshot_quality_score == 90.9
    assert result.scores.jd_overall_score == 91.5
    assert "NEAR_DUPLICATE_NOT_ASSESSED" not in {
        finding.machine_reason_code for finding in result.findings
    }

    closed = compose_comprehensive_evaluation(
        static_result=static,
        temporal=evaluate_temporal_quality(
            published_at=AS_OF - timedelta(days=3),
            collected_at=AS_OF - timedelta(days=1),
            source_type="job_board",
            latest_observation=StatusObservationInput(
                observation_id="jobobs_closed",
                observed_status="closed",
                observed_at=AS_OF - timedelta(hours=1),
            ),
            score_as_of=AS_OF,
        ),
        provenance=provenance,
        score_as_of=AS_OF,
    )
    assert closed.scores.jd_snapshot_quality_score == (
        result.scores.jd_snapshot_quality_score
    )
    assert closed.scores.temporal_score == 34.0

    expired = result.as_of(AS_OF + timedelta(days=2))
    assert expired.score_status == "expired"
    assert expired.scores.jd_overall_score is None
    assert result.score_status == "scored"

    summary = summarize_job_quality(
        snapshot_evaluation_id="jdeval_static",
        result=expired,
    )
    assert summary.snapshot_evaluation_id == "jdeval_static"
    assert summary.score_status == "expired"
    assert summary.jd_snapshot_quality_score == 90.9
    assert summary.jd_overall_score is None


def test_compose_v3_partial_keeps_missing_dimension_null() -> None:
    static = _static_result()
    temporal = evaluate_temporal_quality(
        published_at=None,
        collected_at=None,
        source_type="manual",
        latest_observation=None,
        score_as_of=AS_OF,
    )
    record = _record("raw_job_001", raw_text="岗位职责：开发接口。")
    provenance = assess_content_independence(
        record,
        (record,),
        corpus_scope="workspace",
        corpus_snapshot_id="jdcorpus_partial",
        assessed_at=AS_OF,
    )

    result = compose_comprehensive_evaluation(
        static_result=static,
        temporal=temporal,
        provenance=provenance,
        score_as_of=AS_OF,
    )

    assert result.score_status == "partial"
    assert result.scores.temporal_score is None
    assert result.scores.content_independence_score is None
    assert result.scores.jd_overall_score is None
    assert result.missing_dimensions == ["temporal", "content_independence"]


def test_inconclusive_plagiarism_does_not_block_overall_score_or_create_review() -> None:
    static = _static_result()
    temporal = evaluate_temporal_quality(
        published_at=AS_OF - timedelta(days=3),
        collected_at=AS_OF - timedelta(days=1),
        source_type="job_board",
        latest_observation=StatusObservationInput(
            observation_id="jobobs_automatic",
            observed_status="active",
            observed_at=AS_OF - timedelta(hours=2),
        ),
        score_as_of=AS_OF,
    )
    common = (
        "岗位职责：使用 Python、FastAPI 和 PostgreSQL 开发数据服务，"
        "编写自动化测试并维护容器化部署。\n"
        "任职要求：熟悉 Python、SQL、Docker 和 Linux。"
    )
    target = _record("raw_job_target", raw_text=common, company="甲公司")
    candidate = _record(
        "raw_job_candidate",
        raw_text=common.replace("自动化测试", "单元测试"),
        company="乙公司",
    )
    provenance = assess_content_independence(
        target,
        (target, candidate),
        corpus_scope="workspace",
        corpus_snapshot_id="jdcorpus_automatic_only",
        assessed_at=AS_OF,
        lexical_threshold=0.70,
    )

    result = compose_comprehensive_evaluation(
        static_result=static,
        temporal=temporal,
        provenance=provenance,
        score_as_of=AS_OF,
    )

    assert provenance.assessment.review_status == "candidate"
    assert provenance.dimension_scores.e_content_independence is None
    assert result.score_status == "scored"
    assert result.missing_dimensions == ["content_independence"]
    assert result.scores.jd_overall_score == 91.5
    assert result.dimension_scores.data_record.a5_deduplication_and_lineage == 100
    assert "DEDUPLICATION_RELATION_INCONCLUSIVE" not in {
        finding.machine_reason_code for finding in result.findings
    }
    assert any("不进入人工复核流程" in item for item in result.limitations)

    historical_manual = provenance.assessment.model_dump()
    historical_manual["review_status"] = "human_supported"
    with pytest.raises(ValueError):
        ContentProvenanceAssessment.model_validate(historical_manual)


def test_policy_v2_snapshot_keeps_legacy_five_dimension_formula() -> None:
    payload = _comprehensive_fixture(
        "jd_comprehensive_quality_scored.json"
    ).model_dump(mode="json")
    payload["versions"]["score_policy_version"] = "jd-overall-policy-v2"
    payload["scores"]["jd_overall_score"] = 92.8

    legacy = JobComprehensiveEvaluationResult.model_validate(payload)

    assert legacy.scores.jd_overall_score == 92.8
    payload["scores"]["content_independence_score"] = None
    payload["content_provenance"]["directional_derivation_risk_score"] = None
    payload["content_provenance"]["independent_signal_weight"] = None
    payload["missing_dimensions"] = ["content_independence"]
    with pytest.raises(ValueError, match="scored 必须具有当前策略要求的分项"):
        JobComprehensiveEvaluationResult.model_validate(payload)


def test_current_summary_recomposes_new_status_without_mutating_snapshot() -> None:
    snapshot = _comprehensive_fixture("jd_comprehensive_quality_scored.json")
    snapshot_before = snapshot.model_dump(mode="json")
    query_as_of = AS_OF + timedelta(hours=12)
    observed_at = query_as_of - timedelta(hours=1)

    current = summarize_current_job_quality(
        snapshot_evaluation_id="jdeval_static_001",
        snapshot=snapshot,
        published_at=AS_OF - timedelta(days=3),
        collected_at=AS_OF - timedelta(days=1),
        source_type="job_board",
        latest_observation=StatusObservationInput(
            observation_id="jobobs_refreshed",
            observed_status="active",
            observed_at=observed_at,
            confidence=0.98,
        ),
        query_as_of=query_as_of,
    )

    assert current.snapshot_evaluation_id == "jdeval_static_001"
    assert current.status_observation_id == "jobobs_refreshed"
    assert current.observed_status == "active"
    assert current.score_as_of == query_as_of
    assert current.valid_until == observed_at + timedelta(days=1)
    assert current.current_active_count_eligible is True
    assert current.jd_overall_score is not None
    assert snapshot.model_dump(mode="json") == snapshot_before
    assert snapshot.status.status_observation_id == "jobobs_001"


def test_current_summary_expires_stale_active_and_keeps_snapshot_score() -> None:
    snapshot = _comprehensive_fixture("jd_comprehensive_quality_scored.json")
    query_as_of = AS_OF + timedelta(days=2)

    current = summarize_current_job_quality(
        snapshot_evaluation_id="jdeval_static_001",
        snapshot=snapshot,
        published_at=AS_OF - timedelta(days=3),
        collected_at=AS_OF - timedelta(days=1),
        source_type="job_board",
        latest_observation=StatusObservationInput(
            observation_id="jobobs_stale",
            observed_status="active",
            observed_at=AS_OF,
            confidence=0.95,
        ),
        query_as_of=query_as_of,
    )

    assert current.score_status == "expired"
    assert current.temporal_basis == "stale_observed_status"
    assert current.current_active_count_eligible is False
    assert current.jd_overall_score is None
    assert current.jd_snapshot_quality_score == (
        snapshot.scores.jd_snapshot_quality_score
    )


def test_current_summary_uses_recent_closed_observation_without_plagiarism_weight() -> None:
    snapshot = _comprehensive_fixture("jd_comprehensive_quality_scored.json")
    query_as_of = AS_OF + timedelta(hours=12)

    current = summarize_current_job_quality(
        snapshot_evaluation_id="jdeval_static_001",
        snapshot=snapshot,
        published_at=AS_OF - timedelta(days=3),
        collected_at=AS_OF - timedelta(days=1),
        source_type="job_board",
        latest_observation=StatusObservationInput(
            observation_id="jobobs_closed",
            observed_status="closed",
            observed_at=query_as_of - timedelta(hours=1),
            confidence=0.99,
        ),
        query_as_of=query_as_of,
    )

    assert current.score_status == "scored"
    assert current.observed_status == "closed"
    assert current.market_freshness_score == 0.0
    assert current.temporal_score == 34.0
    assert current.jd_overall_score == 81.0
    assert current.valid_until == query_as_of - timedelta(hours=1) + timedelta(days=7)


def test_current_summary_keeps_missing_dimensions_null() -> None:
    snapshot = _comprehensive_fixture("jd_comprehensive_quality_partial.json")

    current = summarize_current_job_quality(
        snapshot_evaluation_id="jdeval_partial",
        snapshot=snapshot,
        published_at=None,
        collected_at=None,
        source_type="manual",
        latest_observation=None,
        query_as_of=AS_OF + timedelta(days=1),
    )

    assert current.score_status == "partial"
    assert current.temporal_score is None
    assert current.content_independence_score == 100.0
    assert current.jd_overall_score is None
    assert current.missing_dimensions == ("temporal",)


def test_repository_writes_corpus_members_only_when_snapshot_is_new() -> None:
    corpus = build_quality_corpus_snapshot(
        workspace_id="ws_default",
        records=(
            _record(
                "raw_job_001",
                raw_text="负责 Python 后端服务开发、性能优化与生产故障排查。",
                collected_at=AS_OF,
            ),
        ),
    )
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(side_effect=[corpus.snapshot_id, None])
    session.execute = AsyncMock()
    repository = JobComprehensiveQualityRepository(session)

    for _ in range(2):
        asyncio.run(
            repository.ensure_corpus_and_relations(
                workspace_id="ws_default",
                corpus=corpus,
                relations=(),
            )
        )

    assert session.scalar.await_count == 2
    session.execute.assert_awaited_once()


@pytest.mark.parametrize(
    ("state_count", "expected_execute_count"),
    [(0, 0), (3, 1), (501, 2)],
)
def test_repository_batches_embedding_projection_state_upserts(
    state_count: int,
    expected_execute_count: int,
) -> None:
    session = MagicMock(spec=AsyncSession)
    session.execute = AsyncMock()
    repository = JobComprehensiveQualityRepository(session)
    states = tuple(
        EmbeddingProjectionResult(
            raw_posting_id=f"raw_job_{index}",
            projection_hash=f"hash_{index}",
            projection_version="jd-content-projection-v1",
            embedding_model="embedding-test",
            embedding_dimension=3,
            qdrant_collection="jd-content-test",
            qdrant_point_id=f"point_{index}",
            projection_status="indexed",
            indexed_at=AS_OF,
        )
        for index in range(state_count)
    )

    asyncio.run(
        repository.upsert_embedding_projection_states(
            workspace_id="ws_default",
            states=states,
        )
    )

    assert session.execute.await_count == expected_execute_count


def test_repository_batches_content_relation_inserts() -> None:
    text = "岗位职责：使用 Python 和 PostgreSQL 开发接口。任职要求：熟悉 Docker。"
    source = _record(
        "raw_job_source",
        raw_text=text,
        published_at=AS_OF - timedelta(days=2),
    )
    copy = _record(
        "raw_job_copy",
        raw_text=text,
        published_at=AS_OF - timedelta(days=1),
        canonical_raw_posting_id=source.raw_posting_id,
    )
    relation = assess_content_independence(
        copy,
        (source, copy),
        corpus_scope="workspace",
        corpus_snapshot_id="jdcorpus_batch_relations",
        assessed_at=AS_OF,
    ).relations[0]
    relations = tuple(
        relation.model_copy(
            update={
                "relation_id": f"relation_{index}",
                "right_raw_posting_id": f"raw_job_copy_{index}",
            }
        )
        for index in range(3)
    )
    inserted_result = MagicMock()
    inserted_result.scalars.return_value.all.return_value = [
        item.relation_id for item in relations
    ]
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(side_effect=[item.relation_id for item in relations])
    session.execute = AsyncMock(return_value=inserted_result)
    repository = JobComprehensiveQualityRepository(session)

    inserted = asyncio.run(
        repository.add_content_relations(
            workspace_id="ws_default",
            relations=relations,
        )
    )

    assert inserted == 3
    session.execute.assert_awaited_once()
