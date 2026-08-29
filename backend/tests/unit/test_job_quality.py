from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256

import pytest

from artifex.cleaning import JobPostingCleaner
from artifex.core.settings import LLMProfileSettings
from artifex.evaluation import (
    JobQualityEvaluationContext,
    JobQualityEvaluationError,
    JobQualityEvaluator,
    rebuild_job_quality_evaluation_from_assessment,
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


def _llm_profile(**overrides: object) -> LLMProfileSettings:
    values: dict[str, object] = {
        "base_url": "https://agent.example.com/v1",
        "api_key": "agent-key",
        "model": "agent-model",
        "timeout_seconds": 60.0,
        "max_retries": 1,
        "temperature": 0.1,
    }
    values.update(overrides)
    return LLMProfileSettings(**values)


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


def _content_assessment(*, finding_segment_id: str) -> dict[str, object]:
    return {
        "content": {
            "b1_core_content_completeness": 85,
            "b2_responsibility_specificity": 80,
            "b3_requirement_specificity": 60,
            "b4_internal_consistency": 100,
            "b5_information_density": 100,
            "b6_extractability": 100,
            "b7_evidence_friendliness": 80,
        },
        "findings": [
            {
                "dimension": "B6_extractability",
                "severity": "minor",
                "message": "职责与要求之间存在一个需要复核的结构边界。",
                "evidence_segment_ids": [finding_segment_id],
                "evidence_not_available": False,
                "machine_reason_code": "STRUCTURE_AMBIGUOUS",
                "remediation": "明确职责与任职要求的列表边界。",
            }
        ],
    }


def _extraction_assessment() -> dict[str, object]:
    normalization_claims = {
        "normalized_title",
        "field",
        "level",
        "skill:000",
        "skill:001",
    }
    relation_claims = {"skill:000", "skill:001"}
    claim_ids = (
        "normalized_title",
        "field",
        "level",
        "definition",
        "responsibility:000",
        "skill:000",
        "skill:001",
    )
    return {
        "semantic_support": {claim_id: "supported" for claim_id in claim_ids},
        "relation_strength": {
            claim_id: "correct" for claim_id in relation_claims
        },
        "entity_normalization": {
            claim_id: "correct" for claim_id in normalization_claims
        },
    }


def test_job_quality_evaluator_recomputes_weighted_scores_and_uses_agent_profile() -> None:
    cleaning_result, extraction, context = _inputs()
    title_segment_id = str(cleaning_result["segments"][0]["segment_id"])
    runtime = FakeStructuredLLMRuntime(
        responses=[
            _content_assessment(finding_segment_id=title_segment_id),
            _extraction_assessment(),
        ],
        model_name="agent-model",
        input_tokens=77,
        output_tokens=33,
    )
    evaluator = JobQualityEvaluator(runtime, _llm_profile())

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
    assert outcome.result.scores.content_quality_score == 85.0
    assert outcome.result.scores.extraction_evidence_score == 99.0
    assert outcome.result.scores.jd_quality_score == 87.9
    assert outcome.result.usage.graph_eligibility is True
    assert outcome.result.usage.allow_formal_graph_publish is True
    assert outcome.result.status.observed_status == "unknown"
    assert outcome.result.versions.ontology_version is None
    assert outcome.input_tokens == 154
    assert outcome.output_tokens == 66
    assert len(runtime.calls) == 2
    assert runtime.calls[0]["retries"] == 1
    assert runtime.calls[0]["model_settings"]["temperature"] == 0.1
    assert "岗位数据管理接口" in runtime.calls[0]["prompt"]
    assert '"claims"' not in runtime.calls[0]["prompt"]
    assert '"company"' not in runtime.calls[0]["prompt"]
    assert '"claims"' in runtime.calls[1]["prompt"]
    assert '"raw_text"' not in runtime.calls[1]["prompt"]
    assert outcome.raw_response.keys() == {"content", "extraction"}
    assert len(outcome.llm_assessment.extraction_claims) == 7
    assert {finding.source for finding in outcome.result.findings} == {
        "rule",
        "llm",
    }


def test_persisted_assessment_rebuild_revalidates_without_llm_call() -> None:
    cleaning_result, extraction, context = _inputs()
    title_segment_id = str(cleaning_result["segments"][0]["segment_id"])
    runtime = FakeStructuredLLMRuntime(
        responses=[
            _content_assessment(finding_segment_id=title_segment_id),
            _extraction_assessment(),
        ]
    )
    evaluator = JobQualityEvaluator(runtime, _llm_profile())
    original = asyncio.run(
        evaluator.evaluate(
            context,
            extraction,
            extraction_model_name="job-model",
            extraction_prompt_version="1.3.2",
            extractor_version="llm-job-extractor/1.4.0",
        )
    )

    rebuilt = rebuild_job_quality_evaluation_from_assessment(
        context,
        extraction,
        assessment_payload=original.llm_assessment.model_dump(mode="json"),
        extraction_model_name="job-model",
        extraction_prompt_version="1.3.2",
        extractor_version="llm-job-extractor/1.4.0",
        source_evaluation_id="jdeval_v3_source",
    )

    assert rebuilt.result == original.result
    assert rebuilt.llm_assessment == original.llm_assessment
    assert rebuilt.input_tokens == 0
    assert rebuilt.output_tokens == 0
    assert rebuilt.latency_ms == 0
    assert rebuilt.raw_response == {
        "kind": "persisted_job_quality_assessment_reuse",
        "source_evaluation_id": "jdeval_v3_source",
    }
    assert len(runtime.calls) == 2


def test_data_record_score_does_not_require_company_name() -> None:
    cleaning_result, extraction, context = _inputs()
    title_segment_id = str(cleaning_result["segments"][0]["segment_id"])
    runtime = FakeStructuredLLMRuntime(
        responses=[
            _content_assessment(finding_segment_id=title_segment_id),
            _extraction_assessment(),
        ]
    )
    evaluator = JobQualityEvaluator(runtime, _llm_profile())

    outcome = asyncio.run(
        evaluator.evaluate(
            replace(context, company=None),
            extraction,
            extraction_model_name="job-model",
            extraction_prompt_version="1.3.2",
            extractor_version="llm-job-extractor/1.4.0",
        )
    )

    assert outcome.result.scores.data_record_score == 83.0
    assert all(
        finding.machine_reason_code != "SOURCE_COMPANY_MISSING"
        for finding in outcome.result.findings
    )


def test_job_quality_evaluator_rejects_unknown_finding_evidence() -> None:
    _cleaning_result, extraction, context = _inputs()
    runtime = FakeStructuredLLMRuntime(
        responses=[
            _content_assessment(finding_segment_id="seg_unknown"),
            _extraction_assessment(),
        ]
    )
    evaluator = JobQualityEvaluator(runtime, _llm_profile())

    with pytest.raises(
        JobQualityEvaluationError,
        match="LLM JD 文本评分失败",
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


def test_job_quality_evaluator_coalesces_and_caches_identical_requests() -> None:
    cleaning_result, extraction, context = _inputs()
    title_segment_id = str(cleaning_result["segments"][0]["segment_id"])
    runtime = FakeStructuredLLMRuntime(
        responses=[
            _content_assessment(finding_segment_id=title_segment_id),
            _extraction_assessment(),
        ],
        input_tokens=77,
        output_tokens=33,
    )
    evaluator = JobQualityEvaluator(runtime, _llm_profile())

    async def evaluate_three_times():
        async def evaluate_once():
            return await evaluator.evaluate(
                context,
                extraction,
                extraction_model_name="job-model",
                extraction_prompt_version="1.3.2",
                extractor_version="llm-job-extractor/1.4.0",
            )

        first, second = await asyncio.gather(evaluate_once(), evaluate_once())
        third = await evaluate_once()
        return first, second, third

    first, second, third = asyncio.run(evaluate_three_times())

    assert len(runtime.calls) == 2
    assert first.result.scores == second.result.scores
    assert second.result.scores == third.result.scores
    assert first.input_tokens + second.input_tokens == 154
    assert first.output_tokens + second.output_tokens == 66
    assert third.input_tokens == 0
    assert third.output_tokens == 0
    assert third.raw_response["content"]["kind"] == (
        "jd_quality_evaluation_cache_hit"
    )
    assert third.raw_response["extraction"]["kind"] == (
        "jd_quality_evaluation_cache_hit"
    )


def test_job_quality_evaluator_computes_extraction_scores_from_claim_verdicts() -> None:
    cleaning_result, extraction, context = _inputs()
    title_segment_id = str(cleaning_result["segments"][0]["segment_id"])
    extraction_assessment = _extraction_assessment()
    semantic_support = extraction_assessment["semantic_support"]
    relation_strength = extraction_assessment["relation_strength"]
    entity_normalization = extraction_assessment["entity_normalization"]
    assert isinstance(semantic_support, dict)
    assert isinstance(relation_strength, dict)
    assert isinstance(entity_normalization, dict)
    semantic_support["responsibility:000"] = "insufficient_evidence"
    relation_strength["skill:000"] = "incorrect"
    entity_normalization["skill:001"] = "uncertain"
    evaluator = JobQualityEvaluator(
        FakeStructuredLLMRuntime(
            responses=[
                _content_assessment(finding_segment_id=title_segment_id),
                extraction_assessment,
            ]
        ),
        _llm_profile(),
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

    dimensions = outcome.result.dimension_scores.extraction_evidence
    assert dimensions.c2_semantic_support == 48.0
    assert dimensions.c3_relation_strength == 0.0
    assert dimensions.c4_entity_normalization == 80.0
    assert outcome.result.scores.extraction_evidence_score == 68.0
    assert outcome.result.usage.allow_formal_graph_publish is False
    assert {
        finding.machine_reason_code
        for finding in outcome.result.findings
        if finding.source == "llm" and finding.dimension.startswith("C")
    } == {
        "INSUFFICIENT_EXTRACTION_EVIDENCE",
        "REQUIREMENT_STRENGTH_MISMATCH",
        "ENTITY_NORMALIZATION_RISK",
    }


def test_job_quality_evaluator_marks_generated_findings_without_evidence() -> None:
    cleaning_result, extraction, context = _inputs()
    title_segment_id = str(cleaning_result["segments"][0]["segment_id"])
    first_skill = extraction.result.skills[0].model_copy(
        update={"evidence_segment_ids": []}
    )
    extraction = replace(
        extraction,
        result=extraction.result.model_copy(
            update={"skills": [first_skill, *extraction.result.skills[1:]]}
        ),
    )
    extraction_assessment = _extraction_assessment()
    semantic_support = extraction_assessment["semantic_support"]
    relation_strength = extraction_assessment["relation_strength"]
    entity_normalization = extraction_assessment["entity_normalization"]
    assert isinstance(semantic_support, dict)
    assert isinstance(relation_strength, dict)
    assert isinstance(entity_normalization, dict)
    semantic_support["skill:000"] = "insufficient_evidence"
    relation_strength["skill:000"] = "incorrect"
    entity_normalization["skill:000"] = "incorrect"
    evaluator = JobQualityEvaluator(
        FakeStructuredLLMRuntime(
            responses=[
                _content_assessment(finding_segment_id=title_segment_id),
                extraction_assessment,
            ]
        ),
        _llm_profile(),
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

    generated = [
        finding
        for finding in outcome.llm_assessment.findings
        if finding.machine_reason_code
        in {
            "INSUFFICIENT_EXTRACTION_EVIDENCE",
            "REQUIREMENT_STRENGTH_MISMATCH",
            "ENTITY_NORMALIZATION_RISK",
        }
    ]
    assert len(generated) == 3
    assert all(finding.evidence_segment_ids == [] for finding in generated)
    assert all(finding.evidence_not_available for finding in generated)


def test_job_quality_evaluator_requires_every_extraction_claim() -> None:
    cleaning_result, extraction, context = _inputs()
    title_segment_id = str(cleaning_result["segments"][0]["segment_id"])
    extraction_assessment = _extraction_assessment()
    semantic_support = extraction_assessment["semantic_support"]
    assert isinstance(semantic_support, dict)
    semantic_support.pop("skill:001")
    evaluator = JobQualityEvaluator(
        FakeStructuredLLMRuntime(
            responses=[
                _content_assessment(finding_segment_id=title_segment_id),
                extraction_assessment,
            ]
        ),
        _llm_profile(),
    )

    with pytest.raises(
        JobQualityEvaluationError,
        match="LLM JD 抽取验证失败",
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
            responses=[
                _content_assessment(finding_segment_id=title_segment_id),
                _extraction_assessment(),
            ]
        ),
        _llm_profile(),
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
