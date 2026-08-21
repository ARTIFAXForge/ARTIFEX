from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256

import pytest

from artifex.cleaning import JobPostingCleaner
from artifex.core.settings import Settings
from artifex.evaluation import (
    JobQualityEvaluationContext,
    JobQualityEvaluationError,
    JobQualityEvaluator,
)
from artifex.extraction import JobExtractionOutcome, JobExtractionResult
from tests.fakes import FakeStructuredLLMRuntime


RAW_TEXT = (
    "岗位职责：\n"
    "- 使用 FastAPI 和 PostgreSQL 开发岗位数据管理接口。\n"
    "任职要求：\n"
    "- 熟练使用 Python。\n"
    "- 熟悉 Docker 者优先。"
)


def _settings(**overrides: object) -> Settings:
    values = {
        "llm_base_url": "https://generic.example.com/v1",
        "llm_api_key": "generic-key",
        "llm_model": "generic-model",
        "llm_temperature": 0.8,
        "llm_max_retries": 0,
        "agent_llm_base_url": "https://agent.example.com/v1",
        "agent_llm_api_key": "agent-key",
        "agent_llm_model": "agent-model",
        "agent_llm_temperature": 0.1,
        "agent_llm_max_retries": 1,
        "neo4j_user": "neo4j",
        "neo4j_password": "neo4j-secret",
        "neo4j_db": "neo4j",
        "postgres_user": "artifex",
        "postgres_password": "postgres-secret",
        "postgres_db": "artifex",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def _inputs() -> tuple[
    dict[str, object],
    JobExtractionOutcome,
    JobQualityEvaluationContext,
]:
    cleaning = JobPostingCleaner().clean(
        title="高级后端工程师",
        raw_text=RAW_TEXT,
    )
    cleaning_result = cleaning.to_dict()
    title_segment = cleaning.segments[0].segment_id
    body_segments = [segment.segment_id for segment in cleaning.segments[1:]]
    extraction_result = JobExtractionResult.model_validate(
        {
            "schema_version": "1.3.0",
            "normalized_title": "高级后端工程师",
            "normalized_title_confidence": 0.98,
            "normalized_title_evidence_segment_ids": [title_segment],
            "field": "software_engineering",
            "field_confidence": 0.95,
            "field_evidence_segment_ids": [body_segments[1]],
            "level": "senior",
            "level_confidence": 0.90,
            "level_evidence_segment_ids": [title_segment],
            "definition": {
                "text": "开发岗位数据管理接口。",
                "confidence": 0.94,
                "evidence_segment_ids": [body_segments[1]],
            },
            "responsibilities": [
                {
                    "text": "使用 FastAPI 和 PostgreSQL 开发岗位数据管理接口。",
                    "confidence": 0.96,
                    "evidence_segment_ids": [body_segments[1]],
                }
            ],
            "skills": [
                {
                    "name": "Python",
                    "category": "software_development",
                    "requirement_type": "required",
                    "weight": 0.9,
                    "confidence": 0.95,
                    "evidence_segment_ids": [body_segments[3]],
                },
                {
                    "name": "Docker",
                    "category": "infrastructure_network",
                    "requirement_type": "preferred",
                    "weight": 0.6,
                    "confidence": 0.92,
                    "evidence_segment_ids": [body_segments[4]],
                },
            ],
            "application_scenarios": [],
            "overall_confidence": 0.94,
            "warnings": [],
        },
        context={
            "evidence_segment_ids": {
                segment.segment_id for segment in cleaning.segments
            },
            "published_field_codes": {"software_engineering"},
        },
    )
    extraction = JobExtractionOutcome(
        result=extraction_result,
        raw_response={"kind": "response"},
        input_tokens=120,
        output_tokens=80,
        latency_ms=250,
    )
    context = JobQualityEvaluationContext(
        jd_id="job_001",
        raw_posting_id="raw_job_001",
        cleaned_posting_id="cleaned_job_001",
        source_id="source_001",
        external_id="external_001",
        title="高级后端工程师",
        company="示例科技",
        location="上海",
        raw_text=RAW_TEXT,
        source_url="https://jobs.example.com/001",
        raw_content_hash=sha256(RAW_TEXT.encode("utf-8")).hexdigest(),
        published_at=datetime(2026, 8, 20, tzinfo=UTC),
        collected_at=datetime(2026, 8, 21, tzinfo=UTC),
        source_name="示例招聘平台",
        source_type="job_board",
        cleaned_content_hash=cleaning.content_hash,
        canonical_raw_posting_id=None,
        dedup_status="canonical",
        cleaning_result=cleaning_result,
    )
    return cleaning_result, extraction, context


def _assessment(*, finding_segment_id: str) -> dict[str, object]:
    return {
        "content": {
            "b1_core_content_completeness": 80,
            "b2_responsibility_specificity": 90,
            "b3_requirement_specificity": 85,
            "b4_internal_consistency": 100,
            "b5_information_density": 90,
            "b6_extractability": 95,
            "b7_evidence_friendliness": 85,
        },
        "extraction": {
            "c2_semantic_support": 95,
            "c3_relation_strength": 90,
            "c4_entity_normalization": 85,
        },
        "findings": [
            {
                "dimension": "B1_core_content_completeness",
                "severity": "minor",
                "message": "JD 未明确学历和薪资。",
                "evidence_segment_ids": [finding_segment_id],
                "evidence_not_available": False,
                "machine_reason_code": "CORE_FIELDS_PARTIAL",
                "remediation": "补充学历和薪资字段，或明确不限与面议。",
            }
        ],
    }


def test_job_quality_evaluator_recomputes_weighted_scores_and_uses_agent_profile() -> None:
    cleaning_result, extraction, context = _inputs()
    title_segment_id = str(cleaning_result["segments"][0]["segment_id"])
    runtime = FakeStructuredLLMRuntime(
        _assessment(finding_segment_id=title_segment_id),
        model_name="agent-model",
        input_tokens=77,
        output_tokens=33,
    )
    evaluator = JobQualityEvaluator(runtime, _settings())

    outcome = asyncio.run(
        evaluator.evaluate(
            context,
            extraction,
            extraction_model_name="job-model",
            extraction_prompt_version="1.3.2",
            extractor_version="llm-job-extractor/1.4.0",
        )
    )

    assert outcome.result.scores.data_record_score == 83.0
    assert outcome.result.scores.content_quality_score == 88.5
    assert outcome.result.scores.extraction_evidence_score == 94.0
    assert outcome.result.scores.jd_quality_score == 88.2
    assert outcome.result.usage.graph_eligibility is True
    assert outcome.result.usage.allow_formal_graph_publish is True
    assert outcome.result.status.observed_status == "unknown"
    assert outcome.result.versions.ontology_version is None
    assert outcome.input_tokens == 77
    assert outcome.output_tokens == 33
    assert runtime.calls[0]["retries"] == 1
    assert runtime.calls[0]["model_settings"]["temperature"] == 0.1
    assert "岗位数据管理接口" in runtime.calls[0]["prompt"]
    assert {finding.source for finding in outcome.result.findings} == {
        "rule",
        "llm",
    }


def test_job_quality_evaluator_rejects_unknown_finding_evidence() -> None:
    _cleaning_result, extraction, context = _inputs()
    runtime = FakeStructuredLLMRuntime(
        _assessment(finding_segment_id="seg_unknown")
    )
    evaluator = JobQualityEvaluator(runtime, _settings())

    with pytest.raises(
        JobQualityEvaluationError,
        match="LLM JD 评分失败",
    ):
        asyncio.run(
            evaluator.evaluate(
                context,
                extraction,
                extraction_model_name="job-model",
                extraction_prompt_version="1.3.2",
                extractor_version="llm-job-extractor/1.4.0",
            )
        )


def test_job_quality_evaluator_blocks_invalid_raw_hash_from_graph() -> None:
    cleaning_result, extraction, context = _inputs()
    title_segment_id = str(cleaning_result["segments"][0]["segment_id"])
    context = replace(context, raw_content_hash="0" * 64)
    evaluator = JobQualityEvaluator(
        FakeStructuredLLMRuntime(
            _assessment(finding_segment_id=title_segment_id)
        ),
        _settings(),
    )

    outcome = asyncio.run(
        evaluator.evaluate(
            context,
            extraction,
            extraction_model_name="job-model",
            extraction_prompt_version="1.3.2",
            extractor_version="llm-job-extractor/1.4.0",
        )
    )

    assert outcome.result.usage.graph_eligibility is False
    assert outcome.result.usage.allow_formal_graph_publish is False
    assert (
        outcome.result.dimension_scores.extraction_evidence.c1_evidence_reference_validity
        == 0
    )
    assert any(
        finding.machine_reason_code == "RAW_CONTENT_HASH_INVALID"
        for finding in outcome.result.findings
    )
