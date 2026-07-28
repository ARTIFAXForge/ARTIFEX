from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
from pathlib import Path
import sys

from artifex.cleaning import JobPostingCleaner
from artifex.evaluation.dataset_io import read_jsonl, write_jsonl
from artifex.evaluation.dataset_models import (
    DatasetRecord,
    DatasetType,
    HardCaseAction,
    HardCaseLevel,
    HardCaseReason,
    QualityReport,
)


ROOT = Path(__file__).resolve().parents[2]


def _record(record_id: str) -> DatasetRecord:
    raw_text = "负责模型研发。\n要求熟练使用 Python，并能跨团队协作。"
    cleaning = JobPostingCleaner().clean(
        title="高级机器学习工程师",
        raw_text=raw_text,
    ).to_dict()
    segments = cleaning["segments"]
    title_id = segments[0]["segment_id"]
    responsibility_id = segments[1]["segment_id"]
    skill_id = segments[2]["segment_id"]
    annotation = {
        "schema_version": "1.2.0",
        "normalized_title": "机器学习工程师",
        "normalized_title_confidence": 0.98,
        "normalized_title_evidence_segment_ids": [title_id],
        "field": "artificial_intelligence",
        "field_confidence": 0.96,
        "field_evidence_segment_ids": [responsibility_id],
        "level": "senior",
        "level_confidence": 0.9,
        "level_evidence_segment_ids": [title_id],
        "definition": {
            "text": "负责模型研发",
            "confidence": 0.94,
            "evidence_segment_ids": [responsibility_id],
        },
        "responsibilities": [
            {
                "text": "负责模型研发",
                "confidence": 0.97,
                "evidence_segment_ids": [responsibility_id],
            }
        ],
        "skills": [
            {
                "name": "Python",
                "category": "programming_language",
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
    return DatasetRecord(
        record_id=record_id,
        raw_job_id=f"raw_{record_id}",
        title="高级机器学习工程师",
        raw_text=raw_text,
        cleaning_result=cleaning,
        content_hash=str(cleaning["content_hash"]),
        field_catalog=[
            {
                "code": "artificial_intelligence",
                "display_name": "人工智能",
                "description": None,
            }
        ],
        extraction_status="succeeded",
        schema_version="1.2.0",
        prompt_version="1.2.0",
        model_name="test-model",
        annotation=annotation,
        quality=QualityReport(score=0.93, difficulty="normal"),
    )


def _load_tool():
    path = ROOT / "tools/export_label_studio_tasks.py"
    spec = importlib.util.spec_from_file_location(
        "export_label_studio_tasks_tool",
        path,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_local_export_writes_tasks_and_explicit_non_exportable_queue(
    tmp_path: Path,
) -> None:
    tool = _load_tool()
    valid = _record("record_valid")
    valid.dataset_type = DatasetType.SILVER_C
    valid.hard_case_reasons = [HardCaseReason.LOW_QUALITY_SCORE]
    valid.hard_case_level = HardCaseLevel.LOW
    valid.recommended_action = HardCaseAction.DEFER
    invalid = _record("record_invalid")
    invalid.dataset_type = DatasetType.SILVER_C
    invalid.annotation = None
    invalid.hard_case_reasons = [
        HardCaseReason.EXTRACTION_FAILED,
        HardCaseReason.MISSING_ANNOTATION,
    ]
    invalid.hard_case_level = HardCaseLevel.HIGH
    invalid.recommended_action = HardCaseAction.RETRY_LLM

    input_path = tmp_path / "classified_records.jsonl"
    output_path = tmp_path / "output"
    config_path = tmp_path / "label_studio.yaml"
    write_jsonl(input_path, [valid, invalid])
    config_path.write_text("reviewers:\n  - reviewer_01\n", encoding="utf-8")
    args = argparse.Namespace(
        input=input_path,
        config=config_path,
        dataset_category="silver_c",
        project="hard_cases",
        limit=None,
        offset=0,
        reviewer=None,
        review_batch="hard_case_001",
        batch_size=100,
        update_concurrency=8,
        seed=42,
        push=False,
        output=output_path,
        resume=True,
        dry_run=False,
        update_unannotated_predictions=False,
    )

    stats = asyncio.run(tool.run(args))

    assert stats == {"prepared": 1, "routed_out": 1}
    assert [
        record.record_id
        for record in read_jsonl(output_path / "assigned_records.jsonl")
    ] == ["record_valid"]
    assert [
        record.record_id
        for record in read_jsonl(output_path / "non_exportable_records.jsonl")
    ] == ["record_invalid"]
    tasks = json.loads(
        (output_path / "label_studio_tasks.json").read_text(encoding="utf-8")
    )
    assert [task["data"]["record_id"] for task in tasks] == ["record_valid"]
    report = json.loads(
        (output_path / "non_exportable_report.json").read_text(encoding="utf-8")
    )
    assert report == {
        "total": 1,
        "records": [
            {
                "record_id": "record_invalid",
                "dataset_type": "silver_c",
                "hard_case_reasons": [
                    "extraction_failed",
                    "missing_annotation",
                ],
                "hard_case_level": "high",
                "recommended_action": "retry_llm",
                "error_type": "ValueError",
                "error_message": (
                    "记录没有可导入的 Prediction: record_invalid"
                ),
            }
        ],
    }
