from __future__ import annotations

import asyncio
from copy import deepcopy
import json
from pathlib import Path
from typing import Any

import pytest

from artifex.cleaning import JobPostingCleaner
from artifex.core.settings import Settings
from artifex.evaluation.dataset_io import read_jsonl
from artifex.evaluation.dataset_models import DatasetRecord
from artifex.evaluation.field_relabel import (
    FIELD_RELABEL_PROMPT_VERSION,
    FieldRelabelBuilder,
    FieldRelabelBatchResult,
    FieldRelabelOutcome,
    FieldRelabelResult,
    LLMFieldClassifier,
)
from artifex.llm import GRAPH_VERSION, RUNTIME_VERSION, LLMUsageAccumulator
from artifex.ontology import FieldCatalogEntry
from tests.fakes import FakeStructuredLLMRuntime


FIELDS = (
    FieldCatalogEntry("artificial_intelligence", "人工智能", "算法与模型研发"),
    FieldCatalogEntry("sales_business_development", "销售与商务拓展", "销售"),
)


def make_settings(**overrides: object) -> Settings:
    values = {
        "llm_base_url": "https://llm.example.com/v1",
        "llm_api_key": "secret-key",
        "llm_model": "field-model",
        "llm_max_retries": 1,
        "neo4j_user": "neo4j",
        "neo4j_password": "neo4j-secret",
        "neo4j_db": "neo4j",
        "postgres_user": "artifex",
        "postgres_password": "postgres-secret",
        "postgres_db": "artifex",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def make_record(record_id: str) -> DatasetRecord:
    text = "负责模型研发。\n要求熟练使用 Python。"
    cleaning = (
        JobPostingCleaner()
        .clean(
            title="机器学习工程师",
            raw_text=text,
        )
        .to_dict()
    )
    segments = cleaning["segments"]
    title_id = segments[0]["segment_id"]
    body_id = segments[1]["segment_id"]
    skill_id = segments[-1]["segment_id"]
    annotation = {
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
    return DatasetRecord(
        record_id=record_id,
        raw_job_id=f"raw_{record_id}",
        title="机器学习工程师",
        raw_text=text,
        cleaning_result=cleaning,
        content_hash=str(cleaning["content_hash"]),
        extraction_status="succeeded",
        schema_version="1.3.0",
        prompt_version="1.3.0",
        model_name="test-model",
        extractor_version="test-extractor/1.0",
        annotation=annotation,
    )


class FakeClassifier:
    model_name = "field-test"
    model_provider = "test.local"
    relabel_version = FIELD_RELABEL_PROMPT_VERSION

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


class FailingClassifier(FakeClassifier):
    async def classify_batch(
        self,
        records: list[DatasetRecord],
        fields: tuple[FieldCatalogEntry, ...],
    ) -> list[FieldRelabelOutcome]:
        self.calls += 1
        raise ConnectionError("classifier unavailable")


class DetailedUsageRuntime(FakeStructuredLLMRuntime):
    provider = "test.local"
    endpoint_hostname = "llm.example.com"

    async def run(self, **kwargs: Any) -> Any:
        usage = kwargs.get("usage")
        if isinstance(usage, LLMUsageAccumulator):
            usage.record_response(
                {
                    "prompt_tokens_details": {"cached_tokens": 7},
                    "cache_creation_input_tokens": 3,
                }
            )
        return await super().run(**kwargs)


def test_llm_field_classifier_uses_runtime_context_and_preserves_usage() -> None:
    records = [make_record("record-a"), make_record("record-b")]
    runtime = DetailedUsageRuntime(
        output={
            "items": [
                {
                    "record_id": "record-b",
                    "field": "sales_business_development",
                    "confidence": 0.8,
                },
                {
                    "record_id": "record-a",
                    "field": "artificial_intelligence",
                    "confidence": 0.9,
                },
            ]
        },
        model_name="field-model",
        input_tokens=11,
        output_tokens=5,
    )
    classifier = LLMFieldClassifier(runtime, make_settings())

    outcomes = asyncio.run(classifier.classify_batch(records, FIELDS))

    assert [outcome.result.record_id for outcome in outcomes] == [
        "record-a",
        "record-b",
    ]
    assert [outcome.input_tokens for outcome in outcomes] == [6, 5]
    assert [outcome.output_tokens for outcome in outcomes] == [3, 2]
    assert [outcome.cache_read_tokens for outcome in outcomes] == [4, 3]
    assert [outcome.cache_write_tokens for outcome in outcomes] == [2, 1]
    assert [
        outcome.usage_details["prompt_tokens_details.cached_tokens"]
        for outcome in outcomes
    ] == [4, 3]
    assert [
        outcome.usage_details["cache_creation_input_tokens"] for outcome in outcomes
    ] == [2, 1]
    assert classifier.model_provider == "llm.example.com"
    assert classifier.relabel_version == (
        f"{FIELD_RELABEL_PROMPT_VERSION};runtime={RUNTIME_VERSION};"
        f"graph={GRAPH_VERSION};output=prompted_json"
    )

    call = runtime.calls[0]
    assert call["output_type"] is FieldRelabelBatchResult
    assert call["validation_context"] == {
        "field_codes": frozenset(field.code for field in FIELDS),
        "record_ids": frozenset(record.record_id for record in records),
    }
    assert call["retries"] == 1
    payload = json.loads(str(call["prompt"]).split("\n", maxsplit=1)[1])
    assert [job["record_id"] for job in payload["jobs"]] == [
        "record-a",
        "record-b",
    ]


@pytest.mark.parametrize(
    "items",
    [
        [
            {
                "record_id": "record-a",
                "field": "artificial_intelligence",
                "confidence": 0.9,
            }
        ],
        [
            {
                "record_id": "record-a",
                "field": "unknown_field",
                "confidence": 0.9,
            },
            {
                "record_id": "record-b",
                "field": "sales_business_development",
                "confidence": 0.8,
            },
        ],
    ],
    ids=("incomplete_batch", "field_outside_context"),
)
def test_llm_field_classifier_enforces_batch_validation_context(
    items: list[dict[str, object]],
) -> None:
    records = [make_record("record-a"), make_record("record-b")]
    runtime = FakeStructuredLLMRuntime(
        output={"items": items},
        model_name="field-model",
    )
    classifier = LLMFieldClassifier(runtime, make_settings())

    with pytest.raises(ValueError):
        asyncio.run(classifier.classify_batch(records, FIELDS))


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


def test_field_relabel_persists_final_batch_failure(tmp_path: Path) -> None:
    record = make_record("field-failure")
    classifier = FailingClassifier()
    result = asyncio.run(
        FieldRelabelBuilder(
            classifier,
            fields=FIELDS,
            concurrency=1,
            max_attempts=1,
        ).build([record], tmp_path)
    )

    state = json.loads((tmp_path / "field_relabel_state.jsonl").read_text())
    assert classifier.calls == 1
    assert state["status"] == "failed"
    assert state["error_type"] == "ConnectionError"
    assert state["error_message"] == "classifier unavailable"
    assert result[0].annotation == record.annotation


@pytest.mark.parametrize(
    ("attribute", "record_attribute", "changed_value"),
    [
        ("model_name", "field_relabel_model_name", "field-test-v2"),
        (
            "model_provider",
            "field_relabel_model_provider",
            "other.example.com",
        ),
        ("relabel_version", "field_relabel_version", "field-relabel/next"),
    ],
)
def test_field_relabel_resume_invalidates_changed_runtime_identity(
    tmp_path: Path,
    attribute: str,
    record_attribute: str,
    changed_value: str,
) -> None:
    record = make_record(f"field-runtime-{attribute}")
    classifier = FakeClassifier()
    builder = FieldRelabelBuilder(
        classifier,
        fields=FIELDS,
        concurrency=1,
        max_attempts=1,
    )
    asyncio.run(builder.build([record], tmp_path))
    calls_after_first = classifier.calls
    setattr(classifier, attribute, changed_value)

    result = asyncio.run(builder.build([record], tmp_path, resume=True))

    assert classifier.calls == calls_after_first + 1
    assert getattr(result[0], record_attribute) == changed_value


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
