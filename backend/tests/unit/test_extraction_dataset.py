from __future__ import annotations

import asyncio
from collections import Counter
from datetime import UTC, datetime
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from artifex.cleaning import JobPostingCleaner
from artifex.evaluation import (
    DatasetExtractionStatus,
    DatasetReviewStatus,
    DatasetType,
    HardCaseAction,
    HardCaseLevel,
    HardCaseReason,
    ReviewSubmission,
    assert_split_isolation,
    classify_records,
    export_finetuning_dataset,
    hard_case_summary,
    merge_reviews,
    validate_annotation,
)
from artifex.evaluation.dataset_builder import DatasetBuilder
from artifex.evaluation.dataset_io import load_json_records, read_jsonl
from artifex.evaluation.dataset_models import DatasetRecord, ValidationReport
from artifex.extraction import (
    NORMALIZER_VERSION,
    JobExtractionOutcome,
    JobExtractionResult,
    build_extraction_fingerprint,
)
from artifex.llm.prompts import (
    JOB_POSTING_EXTRACTION_INSTRUCTIONS,
    JOB_POSTING_EXTRACTION_PROMPT_VERSION,
    render_job_posting_extraction_prompt,
)
from artifex.ontology import FieldCatalogEntry


FIELD = FieldCatalogEntry(
    code="artificial_intelligence",
    display_name="人工智能",
    description=None,
)


def make_record(
    record_id: str,
    *,
    raw_text: str | None = None,
    annotation: dict[str, Any] | None = None,
    status: str = "succeeded",
) -> DatasetRecord:
    text = raw_text or f"负责模型研发 {record_id}。\n要求熟练使用 Python {record_id}。"
    cleaning = JobPostingCleaner().clean(
        title=f"机器学习工程师 {record_id}",
        raw_text=text,
    ).to_dict()
    if annotation is None:
        annotation = make_annotation(cleaning)
    return DatasetRecord(
        record_id=record_id,
        raw_job_id=f"raw_{record_id}",
        source="test",
        external_id=record_id,
        title=f"机器学习工程师 {record_id}",
        company="测试公司",
        industry="信息技术与互联网",
        raw_text=text,
        cleaning_result=cleaning,
        content_hash=str(cleaning["content_hash"]),
        field_catalog=[FIELD.to_prompt_data()],
        extraction_status=status,
        schema_version="1.3.0",
        prompt_version=JOB_POSTING_EXTRACTION_PROMPT_VERSION,
        model_name="test-model",
        extractor_version="test-extractor/1.0",
        annotation=annotation,
        raw_model_output={"kind": "response", "original": True},
    )


def make_annotation(cleaning: dict[str, Any]) -> dict[str, Any]:
    segments = cleaning["segments"]
    title_id = segments[0]["segment_id"]
    body_id = segments[1]["segment_id"]
    skill_id = segments[-1]["segment_id"]
    return {
        "schema_version": "1.3.0",
        "normalized_title": "机器学习工程师",
        "normalized_title_confidence": 0.98,
        "normalized_title_evidence_segment_ids": [title_id],
        "field": "artificial_intelligence",
        "field_confidence": 0.96,
        "field_evidence_segment_ids": [body_id],
        "level": "intermediate",
        "level_confidence": 0.9,
        "level_evidence_segment_ids": [title_id],
        "definition": {
            "text": "负责模型研发。",
            "confidence": 0.94,
            "evidence_segment_ids": [body_id],
        },
        "responsibilities": [
            {
                "text": "负责模型研发。",
                "confidence": 0.97,
                "evidence_segment_ids": [body_id],
            }
        ],
        "skills": [
            {
                "name": "Python",
                "category": "software_development",
                "requirement_type": "required",
                "weight": 0.95,
                "confidence": 0.99,
                "evidence_segment_ids": [skill_id],
            }
        ],
        "application_scenarios": [],
        "overall_confidence": 0.93,
        "warnings": [],
    }


def test_quality_reuses_production_schema_and_evidence_validation() -> None:
    record = make_record("quality")
    result, validation, quality = validate_annotation(
        record.annotation,
        cleaning_result=record.cleaning_result,
        published_field_codes={FIELD.code},
    )
    assert isinstance(result, JobExtractionResult)
    assert validation.schema_valid
    assert validation.evidence_valid
    assert validation.evidence_count == validation.matched_count
    assert quality.score == pytest.approx(0.93)


def test_quality_rejects_unknown_evidence_with_path() -> None:
    record = make_record("bad-evidence")
    assert record.annotation is not None
    record.annotation["skills"][0]["evidence_segment_ids"] = ["seg_missing"]
    result, validation, _ = validate_annotation(
        record.annotation,
        cleaning_result=record.cleaning_result,
        published_field_codes={FIELD.code},
    )
    assert result is None
    assert validation.schema_valid
    assert not validation.evidence_valid
    assert validation.unmatched_count == 1
    assert validation.invalid_paths


def test_duplicate_normalized_skills_are_safely_merged_before_quality_scoring() -> None:
    record = make_record("duplicate-skills")
    assert record.annotation is not None
    duplicate = dict(record.annotation["skills"][0])
    duplicate["name"] = "Ｐｙｔｈｏｎ"
    record.annotation["skills"].append(duplicate)

    result, validation, quality = validate_annotation(
        record.annotation,
        cleaning_result=record.cleaning_result,
        published_field_codes={FIELD.code},
    )

    assert isinstance(result, JobExtractionResult)
    assert validation.schema_valid
    assert validation.evidence_valid
    assert len(result.skills) == 1
    assert result.skills[0].name == "Python"
    assert "duplicate_normalized_skills" not in validation.business_warnings
    assert quality.score == pytest.approx(0.93)
    assert quality.risk_reasons == []


class FakeExtractor:
    model_name = "test-model"
    runtime_provider = "test"
    endpoint_hostname = "test.local"
    route_config_version = "test-route/1.0"
    output_strategy = "prompted_json"
    runtime_version = "test-runtime/1.0"
    graph_version = "test-graph/1.0"
    prompt_version = JOB_POSTING_EXTRACTION_PROMPT_VERSION
    schema_version = "1.3.0"
    extractor_version = "test-extractor/1.0"

    def __init__(self, *, fail_ids: set[str] | None = None) -> None:
        self.calls = 0
        self.fail_ids = fail_ids or set()

    async def extract(
        self,
        cleaning_result: dict[str, Any],
        *,
        fields: tuple[FieldCatalogEntry, ...],
    ) -> JobExtractionOutcome:
        self.calls += 1
        title = str(cleaning_result["normalized_title"])
        if any(value in title for value in self.fail_ids):
            raise RuntimeError("synthetic failure")
        result = JobExtractionResult.model_validate(
            make_annotation(cleaning_result),
            context={
                "evidence_segment_ids": {
                    segment["segment_id"] for segment in cleaning_result["segments"]
                },
                "published_field_codes": {field.code for field in fields},
            },
        )
        return JobExtractionOutcome(
            result=result,
            raw_response={"kind": "response"},
            input_tokens=10,
            output_tokens=20,
            latency_ms=3,
        )


def test_builder_reuses_valid_history_without_model_call(tmp_path: Path) -> None:
    record = make_record("history", status="pending")
    extractor = FakeExtractor()
    history = SimpleNamespace(
        extraction_id="ext_history",
        parsed_result=record.annotation,
        raw_response={"kind": "historical"},
        created_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
        latency_ms=5,
        input_tokens=11,
        output_tokens=22,
    )

    async def lookup(_fingerprint: str):
        return history

    result = asyncio.run(
        DatasetBuilder(
            extractor,
            fields=(FIELD,),
            historical_lookup=lookup,
            model_provider="test",
        ).build([record], tmp_path)
    )
    assert extractor.calls == 0
    assert result[0].reused_history
    assert result[0].extraction_run_id == "ext_history"


def test_builder_uses_full_runtime_identity_for_history_lookup(tmp_path: Path) -> None:
    record = make_record("runtime-fingerprint", status="pending")
    extractor = FakeExtractor()
    fingerprints: list[str] = []

    async def lookup(fingerprint: str):
        fingerprints.append(fingerprint)
        return None

    asyncio.run(
        DatasetBuilder(
            extractor,
            fields=(FIELD,),
            historical_lookup=lookup,
            model_provider="test",
            max_attempts=1,
        ).build([record], tmp_path)
    )

    assert fingerprints == [
        build_extraction_fingerprint(
            content_hash=record.content_hash,
            model_name=extractor.model_name,
            runtime_provider=extractor.runtime_provider,
            endpoint_hostname=extractor.endpoint_hostname,
            route_config_version=extractor.route_config_version,
            output_strategy=extractor.output_strategy,
            runtime_version=extractor.runtime_version,
            graph_version=extractor.graph_version,
            prompt_version=extractor.prompt_version,
            schema_version=extractor.schema_version,
            normalizer_version=NORMALIZER_VERSION,
            extractor_version=extractor.extractor_version,
        )
    ]


def test_builder_isolates_failure_and_resumes_success(tmp_path: Path) -> None:
    records = [
        make_record("ok", status="pending"),
        make_record("fail", status="pending"),
    ]
    extractor = FakeExtractor(fail_ids={"fail"})

    async def lookup(_fingerprint: str):
        return None

    builder = DatasetBuilder(
        extractor,
        fields=(FIELD,),
        historical_lookup=lookup,
        model_provider="test",
        max_attempts=1,
    )
    first = asyncio.run(builder.build(records, tmp_path))
    assert {record.extraction_status for record in first} == {"succeeded", "failed"}
    assert len(read_jsonl(tmp_path / "records.jsonl")) == 2
    calls_after_first = extractor.calls
    second = asyncio.run(builder.build(records, tmp_path, resume=True))
    assert extractor.calls == calls_after_first + 1
    assert next(record for record in second if record.record_id == "ok").attempts == 1


def test_builder_resume_invalidates_changed_runtime_identity(tmp_path: Path) -> None:
    record = make_record("runtime-change", status="pending")
    extractor = FakeExtractor()

    async def lookup(_fingerprint: str):
        return None

    builder = DatasetBuilder(
        extractor,
        fields=(FIELD,),
        historical_lookup=lookup,
        model_provider="test",
        max_attempts=1,
    )
    first = asyncio.run(builder.build([record], tmp_path))[0]
    first_fingerprint = first.extraction_fingerprint
    calls_after_first = extractor.calls
    extractor.runtime_provider = "changed-provider"

    second = asyncio.run(builder.build([record], tmp_path, resume=True))[0]

    assert extractor.calls == calls_after_first + 1
    assert second.extraction_fingerprint != first_fingerprint


def test_builder_supports_optional_repeat_consistency(tmp_path: Path) -> None:
    record = make_record("repeat", status="pending")
    extractor = FakeExtractor()

    async def lookup(_fingerprint: str):
        return None

    result = asyncio.run(
        DatasetBuilder(
            extractor,
            fields=(FIELD,),
            historical_lookup=lookup,
            model_provider="test",
            consistency_runs=2,
            repeat_high_risk_only=False,
        ).build([record], tmp_path)
    )[0]
    assert extractor.calls == 2
    assert result.consistency_score == 1
    assert len(result.consistency_runs) == 1


def test_builder_preserves_provider_prompt_cache_usage(tmp_path: Path) -> None:
    record = make_record("cache-usage", status="pending")
    extractor = FakeExtractor()

    async def lookup(_fingerprint: str):
        return None

    original_extract = extractor.extract

    async def extract_with_cache(*args: Any, **kwargs: Any) -> JobExtractionOutcome:
        outcome = await original_extract(*args, **kwargs)
        return JobExtractionOutcome(
            result=outcome.result,
            raw_response=outcome.raw_response,
            input_tokens=100,
            output_tokens=20,
            latency_ms=3,
            cache_read_tokens=64,
            prompt_cache_hit_tokens=64,
            prompt_cache_miss_tokens=36,
            usage_details={
                "prompt_cache_hit_tokens": 64,
                "prompt_cache_miss_tokens": 36,
            },
        )

    extractor.extract = extract_with_cache  # type: ignore[method-assign]
    result = asyncio.run(
        DatasetBuilder(
            extractor,
            fields=(FIELD,),
            historical_lookup=lookup,
            model_provider="test",
        ).build([record], tmp_path)
    )[0]
    assert result.prompt_cache_hit_tokens == 64
    assert result.prompt_cache_miss_tokens == 36
    assert result.usage_details["prompt_cache_hit_tokens"] == 64


def test_classification_is_reproducible_and_candidates_are_not_gold() -> None:
    topics = (
        "视觉识别",
        "语音识别",
        "推荐系统",
        "搜索排序",
        "风险控制",
        "时序预测",
        "知识图谱",
        "自然语言",
        "强化学习",
        "数据治理",
        "云端部署",
        "边缘计算",
    )
    records = [
        make_record(
            f"r{index}",
            raw_text=f"负责{topic}方案设计与落地。\\n要求掌握{topic}专业工具。",
        )
        for index, topic in enumerate(topics)
    ]
    first = classify_records(
        records,
        gold_candidates=4,
        dev_candidates=2,
        test_candidates=2,
        seed=42,
        near_duplicate_threshold=1,
    )
    second = classify_records(
        records,
        gold_candidates=4,
        dev_candidates=2,
        test_candidates=2,
        seed=42,
        near_duplicate_threshold=1,
    )
    assert [
        (record.record_id, record.dataset_type) for record in first
    ] == [
        (record.record_id, record.dataset_type) for record in second
    ]
    assert sum(
        record.dataset_type == DatasetType.GOLD_CANDIDATE for record in first
    ) == 4
    assert all(record.dataset_type != DatasetType.GOLD for record in first)
    assert_split_isolation(first)


def test_candidate_selection_is_balanced_across_fields() -> None:
    fields = ("artificial_intelligence", "finance_accounting", "human_resources")
    catalog = [
        {"code": field, "display_name": field, "description": None}
        for field in fields
    ]
    records = []
    variants = ("甲", "乙", "丙", "丁", "戊", "己", "庚", "辛", "壬", "癸")
    for field in fields:
        for index, variant in enumerate(variants):
            record = make_record(
                f"{field}-{index}",
                raw_text=(
                    f"负责{field}{variant}类专项工作与交付。"
                    f"\n要求掌握{field}{variant}类专业能力。"
                ),
            )
            assert record.annotation is not None
            record.annotation["field"] = field
            record.field_catalog = catalog
            records.append(record)

    classified = classify_records(
        records,
        gold_candidates=9,
        dev_candidates=0,
        test_candidates=0,
        seed=42,
        near_duplicate_threshold=1,
    )

    counts = Counter(
        record.annotation["field"]
        for record in classified
        if record.dataset_type == DatasetType.GOLD_CANDIDATE
    )
    assert counts == {field: 3 for field in fields}


def test_near_duplicate_cluster_never_crosses_splits() -> None:
    duplicate_text = "负责模型研发。\n要求熟练使用 Python。" * 10
    records = [
        make_record("duplicate-a", raw_text=duplicate_text),
        make_record("duplicate-b", raw_text=duplicate_text),
        *[make_record(f"unique-{index}") for index in range(6)],
    ]
    classified = classify_records(
        records,
        gold_candidates=2,
        dev_candidates=2,
        test_candidates=2,
        seed=7,
        near_duplicate_threshold=0.8,
    )
    duplicate_records = [
        record for record in classified if record.record_id.startswith("duplicate")
    ]
    assert len({record.near_duplicate_cluster for record in duplicate_records}) == 1
    assert len({record.dataset_type for record in duplicate_records}) == 1
    assert_split_isolation(classified)


def test_mixed_eligibility_cluster_stays_out_of_dev_and_test() -> None:
    duplicate_text = "负责同一模型模板研发。\n要求熟练使用 Python。" * 5
    valid = make_record("mixed-valid", raw_text=duplicate_text)
    invalid = make_record("mixed-invalid", raw_text=duplicate_text)
    assert invalid.annotation is not None
    invalid.annotation["skills"][0]["evidence_segment_ids"] = ["seg_missing"]

    classified = classify_records(
        [valid, invalid],
        gold_candidates=0,
        dev_candidates=0,
        test_candidates=2,
        seed=42,
        near_duplicate_threshold=0.8,
    )

    assert {record.dataset_type for record in classified} == {
        DatasetType.SILVER_C
    }
    assert len(
        {record.near_duplicate_cluster for record in classified}
    ) == 1
    by_id = {record.record_id: record for record in classified}
    assert (
        HardCaseReason.MIXED_QUALITY_DUPLICATE_CLUSTER
        in by_id["mixed-valid"].hard_case_reasons
    )
    assert by_id["mixed-valid"].hard_case_level == HardCaseLevel.MEDIUM
    assert (
        by_id["mixed-valid"].recommended_action
        == HardCaseAction.HUMAN_REVIEW
    )
    assert HardCaseReason.EVIDENCE_NOT_FOUND in (
        by_id["mixed-invalid"].hard_case_reasons
    )
    assert_split_isolation(classified)


def test_hard_case_assessment_routes_schema_and_evidence_failures() -> None:
    schema_invalid = make_record("hard-schema")
    assert schema_invalid.annotation is not None
    schema_invalid.annotation["skills"][0]["confidence"] = 2
    evidence_missing = make_record("hard-evidence")
    assert evidence_missing.annotation is not None
    evidence_missing.annotation["skills"][0]["evidence_segment_ids"] = [
        "seg_missing"
    ]

    classified = classify_records(
        [schema_invalid, evidence_missing],
        gold_candidates=0,
        dev_candidates=0,
        test_candidates=0,
        near_duplicate_threshold=1,
    )
    by_id = {record.record_id: record for record in classified}

    assert by_id["hard-schema"].hard_case_reasons == [
        HardCaseReason.SCHEMA_INVALID
    ]
    assert by_id["hard-schema"].hard_case_level == HardCaseLevel.HIGH
    assert (
        by_id["hard-schema"].recommended_action
        == HardCaseAction.RETRY_LLM
    )
    assert by_id["hard-evidence"].hard_case_reasons == [
        HardCaseReason.CONTEXT_INVALID,
        HardCaseReason.EVIDENCE_NOT_FOUND,
    ]
    assert by_id["hard-evidence"].hard_case_level == HardCaseLevel.MEDIUM
    assert (
        by_id["hard-evidence"].recommended_action
        == HardCaseAction.AUTO_FIX
    )

    summary = hard_case_summary(classified)
    assert summary["total"] == 2
    assert summary["by_level"] == {"high": 1, "medium": 1}
    assert summary["by_recommended_action"] == {
        "auto_fix": 1,
        "retry_llm": 1,
    }


def test_empty_raw_jd_hard_case_is_rejected() -> None:
    record = make_record("empty-raw")
    record.raw_text = ""

    [classified] = classify_records(
        [record],
        gold_candidates=0,
        dev_candidates=0,
        test_candidates=0,
        near_duplicate_threshold=1,
    )

    assert classified.dataset_type == DatasetType.SILVER_C
    assert classified.hard_case_reasons == [HardCaseReason.RAW_JD_EMPTY]
    assert classified.hard_case_level == HardCaseLevel.HIGH
    assert classified.recommended_action == HardCaseAction.REJECT


@pytest.mark.parametrize(
    ("overall_confidence", "expected_level", "expected_action"),
    [
        (0.25, HardCaseLevel.HIGH, HardCaseAction.RETRY_LLM),
        (0.5, HardCaseLevel.MEDIUM, HardCaseAction.HUMAN_REVIEW),
        (0.7, HardCaseLevel.LOW, HardCaseAction.DEFER),
    ],
)
def test_hard_case_quality_score_controls_priority(
    overall_confidence: float,
    expected_level: HardCaseLevel,
    expected_action: HardCaseAction,
) -> None:
    record = make_record(f"quality-{overall_confidence}")
    assert record.annotation is not None
    record.annotation["overall_confidence"] = overall_confidence
    record.annotation["warnings"] = ["模型提示需要复核"]

    [classified] = classify_records(
        [record],
        gold_candidates=0,
        dev_candidates=0,
        test_candidates=0,
        near_duplicate_threshold=1,
    )

    assert classified.dataset_type == DatasetType.SILVER_C
    assert classified.hard_case_level == expected_level
    assert classified.recommended_action == expected_action


def test_cluster_classification_is_independent_of_input_order() -> None:
    first_text = "负责视觉识别模型研发。\n要求掌握计算机视觉。" * 5
    second_text = "负责语音识别模型研发。\n要求掌握语音算法。" * 5
    records = [
        make_record("z-member", raw_text=first_text),
        make_record("a-member", raw_text=first_text),
        make_record("y-member", raw_text=second_text),
        make_record("b-member", raw_text=second_text),
    ]
    records[0].industry = "最后行业"
    records[1].industry = "第一行业"
    records[2].industry = "中间行业"
    records[3].industry = "中间行业"

    forward = classify_records(
        records,
        gold_candidates=0,
        dev_candidates=0,
        test_candidates=2,
        seed=9,
        near_duplicate_threshold=0.8,
    )
    reverse = classify_records(
        list(reversed(records)),
        gold_candidates=0,
        dev_candidates=0,
        test_candidates=2,
        seed=9,
        near_duplicate_threshold=0.8,
    )

    assert {
        record.record_id: record.dataset_type for record in forward
    } == {
        record.record_id: record.dataset_type for record in reverse
    }


def test_review_keeps_original_and_promotes_only_reviewed_candidate() -> None:
    record = make_record("review")
    record.dataset_type = DatasetType.DEV_CANDIDATE
    original_annotation = json.loads(json.dumps(record.annotation))
    merged = merge_reviews(
        [record],
        [
            ReviewSubmission(
                record_id=record.record_id,
                review_status=DatasetReviewStatus.APPROVED,
                reviewer="reviewer-a",
            )
        ],
    )[0]
    assert merged.dataset_type == DatasetType.DEV
    assert merged.annotation == original_annotation
    assert merged.raw_model_output == {"kind": "response", "original": True}
    assert merged.review.reviewed_annotation == original_annotation


def test_approved_empty_annotation_is_rejected() -> None:
    record = make_record("empty-review")
    record.dataset_type = DatasetType.DEV_CANDIDATE

    with pytest.raises(ValueError, match="审核后标注未通过"):
        merge_reviews(
            [record],
            [
                ReviewSubmission(
                    record_id=record.record_id,
                    review_status=DatasetReviewStatus.APPROVED,
                    reviewed_annotation={},
                )
            ],
        )


def test_unreviewed_dev_and_test_and_silver_c_are_not_exported(
    tmp_path: Path,
) -> None:
    gold = make_record("gold")
    gold.dataset_type = DatasetType.GOLD_CANDIDATE
    gold = merge_reviews(
        [gold],
        [
            ReviewSubmission(
                record_id=gold.record_id,
                review_status=DatasetReviewStatus.APPROVED,
            )
        ],
    )[0]
    dev_candidate = make_record("dev")
    dev_candidate.dataset_type = DatasetType.DEV_CANDIDATE
    silver_c = make_record("silver-c")
    silver_c.dataset_type = DatasetType.SILVER_C
    manifest = export_finetuning_dataset(
        [gold, dev_candidate, silver_c],
        tmp_path,
        dataset_version="test-v1",
        random_seed=42,
    )
    assert manifest["counts"]["train_gold"] == 1
    assert manifest["counts"]["dev"] == 0
    assert manifest["label_studio_version"] == "1.23.0"
    assert manifest["label_studio_project_ids"] == {}
    assert manifest["validation_summary"]["schema_valid"] == 1
    assert manifest["dataset_counts"]["invalid"] == 0
    assert (tmp_path / "invalid_records.jsonl").read_text() == ""
    assert not (tmp_path / "train_silver_c.jsonl").exists()


def test_export_uses_production_prompts_and_parseable_assistant(
    tmp_path: Path,
) -> None:
    record = make_record("silver")
    record.dataset_type = DatasetType.SILVER_A
    manifest = export_finetuning_dataset(
        [record],
        tmp_path,
        dataset_version="test-v1",
        random_seed=42,
    )
    line = json.loads(
        (tmp_path / "train_silver_a.jsonl").read_text(encoding="utf-8").strip()
    )
    assert line["messages"][0]["content"] == JOB_POSTING_EXTRACTION_INSTRUCTIONS
    assert line["messages"][1]["content"] == render_job_posting_extraction_prompt(
        {
            "schema_version": "1.3.0",
            "available_fields": [FIELD.to_prompt_data()],
            "job_posting": {
                "cleaning_schema_version": record.cleaning_result["schema_version"],
                "normalized_title": record.cleaning_result["normalized_title"],
                "segments": [
                    {
                        "segment_id": segment["segment_id"],
                        "kind": segment["kind"],
                        "text": segment["text"],
                    }
                    for segment in record.cleaning_result["segments"]
                ],
            },
        }
    )
    parsed = JobExtractionResult.model_validate_json(
        line["messages"][2]["content"],
        context={
            "evidence_segment_ids": {
                segment["segment_id"]
                for segment in record.cleaning_result["segments"]
            },
            "published_field_codes": {FIELD.code},
        },
    )
    assert parsed.schema_version == "1.3.0"
    assert manifest["counts"]["train_silver_a"] == 1


def test_export_rejects_record_from_old_prompt_version(tmp_path: Path) -> None:
    record = make_record("old-prompt")
    record.dataset_type = DatasetType.SILVER_A
    record.prompt_version = "1.1.0"

    with pytest.raises(ValueError, match="Prompt 版本"):
        export_finetuning_dataset(
            [record],
            tmp_path,
            dataset_version="test-v1",
            random_seed=42,
        )


def test_report_rates_only_use_succeeded_records(tmp_path: Path) -> None:
    succeeded = make_record("report-succeeded")
    succeeded.dataset_type = DatasetType.SILVER_A
    succeeded.validation = ValidationReport(
        schema_valid=True,
        evidence_valid=True,
    )
    invalid = make_record("report-invalid", status="validation_failed")
    invalid.dataset_type = DatasetType.SILVER_C
    invalid.validation = ValidationReport(
        schema_valid=True,
        evidence_valid=True,
    )

    export_finetuning_dataset(
        [succeeded, invalid],
        tmp_path,
        dataset_version="test-v1",
        random_seed=42,
    )

    report = (tmp_path / "dataset_report.md").read_text(encoding="utf-8")
    assert "Schema 通过率：100.00%" in report
    assert "Evidence 通过率：100.00%" in report


def test_fallback_record_id_is_stable_across_input_reordering(
    tmp_path: Path,
) -> None:
    items = [
        {
            "title": "视觉算法工程师",
            "raw_text": "负责视觉模型研发。\n要求掌握 Python。",
            "source": "source-a",
        },
        {
            "title": "语音算法工程师",
            "raw_text": "负责语音模型研发。\n要求掌握 PyTorch。",
            "source": "source-a",
        },
    ]
    first_path = tmp_path / "first.json"
    second_path = tmp_path / "second.json"
    first_path.write_text(
        json.dumps({"items": items}, ensure_ascii=False),
        encoding="utf-8",
    )
    second_path.write_text(
        json.dumps({"items": list(reversed(items))}, ensure_ascii=False),
        encoding="utf-8",
    )

    first = {record.raw_text: record.record_id for record in load_json_records(first_path)}
    second = {
        record.raw_text: record.record_id for record in load_json_records(second_path)
    }

    assert first == second


def test_dataset_record_rejects_unknown_extraction_status() -> None:
    record = make_record("bad-status")
    data = record.model_dump(mode="json")
    data["extraction_status"] = "suceeded"

    with pytest.raises(ValidationError):
        DatasetRecord.model_validate(data)

    assert (
        record.extraction_status
        == DatasetExtractionStatus.SUCCEEDED
    )
