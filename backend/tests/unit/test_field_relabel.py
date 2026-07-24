from __future__ import annotations

import asyncio
from copy import deepcopy
from pathlib import Path

from artifex.cleaning import JobPostingCleaner
from artifex.evaluation.dataset_io import read_jsonl
from artifex.evaluation.dataset_models import DatasetRecord
from artifex.evaluation.field_relabel import (
    FIELD_RELABEL_PROMPT_VERSION,
    FieldRelabelBuilder,
    FieldRelabelOutcome,
    FieldRelabelResult,
)
from artifex.ontology import FieldCatalogEntry


FIELDS = (
    FieldCatalogEntry("artificial_intelligence", "人工智能", "算法与模型研发"),
    FieldCatalogEntry("sales_business_development", "销售与商务拓展", "销售"),
)


def make_record(record_id: str) -> DatasetRecord:
    text = "负责模型研发。\n要求熟练使用 Python。"
    cleaning = JobPostingCleaner().clean(
        title="机器学习工程师",
        raw_text=text,
    ).to_dict()
    segments = cleaning["segments"]
    title_id = segments[0]["segment_id"]
    body_id = segments[1]["segment_id"]
    skill_id = segments[-1]["segment_id"]
    annotation = {
        "schema_version": "1.2.0",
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
        title="机器学习工程师",
        raw_text=text,
        cleaning_result=cleaning,
        content_hash=str(cleaning["content_hash"]),
        extraction_status="succeeded",
        schema_version="1.2.0",
        prompt_version="1.2.0",
        model_name="test-model",
        extractor_version="test-extractor/1.0",
        annotation=annotation,
    )


class FakeClassifier:
    model_name = "field-test"
    model_provider = "test.local"

    def __init__(self) -> None:
        self.calls = 0

    async def classify_batch(
        self,
        records: list[DatasetRecord],
        fields: tuple[FieldCatalogEntry, ...],
    ) -> list[FieldRelabelOutcome]:
        self.calls += 1
        return [
            FieldRelabelOutcome(
                result=FieldRelabelResult(
                    record_id=record.record_id,
                    field="sales_business_development",
                    confidence=0.91,
                ),
                latency_ms=10,
                input_tokens=100,
                output_tokens=20,
                cache_read_tokens=80,
                cache_write_tokens=0,
                usage_details={"prompt_cache_hit_tokens": 80},
            )
            for record in records
        ]


def test_field_relabel_changes_only_field_values_and_resumes(tmp_path: Path) -> None:
    original = make_record("field-only")
    before = deepcopy(original.annotation)
    classifier = FakeClassifier()
    builder = FieldRelabelBuilder(
        classifier,
        fields=FIELDS,
        concurrency=2,
        batch_size=25,
        max_attempts=1,
    )

    first = asyncio.run(builder.build([original], tmp_path))
    second = asyncio.run(builder.build([original], tmp_path, resume=True))

    annotation = first[0].annotation
    assert annotation is not None
    assert annotation["field"] == "sales_business_development"
    assert annotation["field_confidence"] == 0.91
    assert annotation["field_evidence_segment_ids"]
    for key in before.keys() - {
        "field",
        "field_confidence",
        "field_evidence_segment_ids",
    }:
        assert annotation[key] == before[key]
    assert first[0].field_relabel_version == FIELD_RELABEL_PROMPT_VERSION
    assert first[0].field_relabel_model_name == "field-test"
    assert classifier.calls == 1
    assert second[0].annotation == first[0].annotation
    assert read_jsonl(tmp_path / "records.jsonl")[0].annotation == annotation


def test_field_relabel_can_target_only_selected_records(tmp_path: Path) -> None:
    selected = make_record("selected")
    untouched = make_record("untouched")
    classifier = FakeClassifier()

    result = asyncio.run(
        FieldRelabelBuilder(
            classifier,
            fields=FIELDS,
            concurrency=1,
            batch_size=25,
            max_attempts=1,
        ).build(
            [selected, untouched],
            tmp_path,
            target_record_ids={selected.record_id},
        )
    )

    by_id = {record.record_id: record for record in result}
    assert by_id["selected"].field_relabel_version == FIELD_RELABEL_PROMPT_VERSION
    assert by_id["untouched"].field_relabel_version is None
    assert by_id["untouched"].annotation["field"] == "artificial_intelligence"
