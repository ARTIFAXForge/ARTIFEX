from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import httpx2
import pytest

from artifex.cleaning import JobPostingCleaner
from artifex.evaluation.dataset_models import (
    DatasetRecord,
    DatasetType,
    QualityReport,
)
from artifex.evaluation.label_studio import (
    AnnotationConversionError,
    LabelStudioClient,
    LabelStudioTaskService,
    annotation_to_review,
    assign_reviewers,
    build_labeling_config,
    record_to_label_studio_task,
)
from artifex.evaluation.dataset_quality import validate_annotation


def _record(record_id: str = "record_中文Ａ") -> DatasetRecord:
    raw_text = "负责模型研发。\r\n要求熟练使用 Python，并能跨团队协作。"
    cleaning = (
        JobPostingCleaner()
        .clean(
            title="高级机器学习工程师",
            raw_text=raw_text,
        )
        .to_dict()
    )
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
        source="test",
        external_id=f"ext_{record_id}",
        title="高级机器学习工程师",
        company="测试公司",
        location="上海",
        industry="信息技术",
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
        extractor_version="test-extractor/1.0",
        raw_model_output={"original": True},
        annotation=annotation,
        quality=QualityReport(score=0.93, difficulty="normal"),
        dataset_type=DatasetType.GOLD_CANDIDATE,
    )


def _review_annotation(
    task: dict[str, Any],
    *,
    status: str,
) -> dict[str, Any]:
    result = [dict(item) for item in task["predictions"][0]["result"]]
    result.append(
        {
            "from_name": "review_status",
            "to_name": "jd_text",
            "type": "choices",
            "value": {"choices": [status]},
        }
    )
    return {
        "id": 42,
        "completed_by": {"email": "reviewer@example.com"},
        "updated_at": datetime.now(UTC).isoformat(),
        "result": result,
    }


def test_task_preserves_raw_outputs_and_unicode_span_offsets() -> None:
    record = _record()
    task = record_to_label_studio_task(record)
    data = task["data"]
    assert data["raw_text"] == record.raw_text
    assert data["dataset_candidate_type"] == "gold_candidate"
    assert data["raw_model_output"] == {"original": True}
    assert data["parsed_prediction"] == record.annotation
    for result in task["predictions"][0]["result"]:
        if result["type"] != "labels":
            continue
        value = result["value"]
        assert data["annotation_text"][value["start"] : value["end"]] == value["text"]


def test_unclassified_live_record_has_explicit_non_final_candidate_type() -> None:
    record = _record()
    record.dataset_type = DatasetType.UNCLASSIFIED
    task = record_to_label_studio_task(record)
    assert task["data"]["dataset_candidate_type"] == "live_unclassified"


def test_silver_a_and_b_can_be_exported_for_optional_review() -> None:
    for dataset_type in (DatasetType.SILVER_A, DatasetType.SILVER_B):
        record = _record()
        record.dataset_type = dataset_type

        task = record_to_label_studio_task(record)

        assert task["data"]["dataset_candidate_type"] == dataset_type.value


def test_approved_annotation_keeps_production_prediction() -> None:
    record = _record()
    task = record_to_label_studio_task(record)
    submission, diff = annotation_to_review(
        task, _review_annotation(task, status="approved")
    )
    assert submission.record_id == record.record_id
    assert submission.reviewed_annotation == record.annotation
    assert submission.reviewer == "reviewer@example.com"
    assert diff["changed_fields"] == []


def test_modified_annotation_round_trips_to_production_schema() -> None:
    record = _record()
    task = record_to_label_studio_task(record)
    submission, _ = annotation_to_review(
        task, _review_annotation(task, status="modified")
    )
    assert submission.reviewed_annotation is not None
    result, report, _ = validate_annotation(
        submission.reviewed_annotation,
        cleaning_result=record.cleaning_result,
        published_field_codes={"artificial_intelligence"},
    )
    assert result is not None
    assert report.schema_valid
    assert report.evidence_valid
    assert result.skills[0].name == "Python"


def test_partial_or_forged_span_is_rework_not_fabricated_evidence() -> None:
    record = _record()
    task = record_to_label_studio_task(record)
    annotation = _review_annotation(task, status="modified")
    span = next(item for item in annotation["result"] if item["type"] == "labels")
    span["value"] = dict(span["value"])
    span["value"]["end"] -= 1
    span["value"]["text"] = span["value"]["text"][:-1]
    with pytest.raises(AnnotationConversionError, match="完整清洗片段"):
        annotation_to_review(task, annotation)


def test_missing_evidence_segment_is_not_assigned_fake_offsets() -> None:
    record = _record()
    assert record.annotation is not None
    record.annotation["skills"][0]["evidence_segment_ids"] = ["seg_missing"]
    with pytest.raises(ValueError, match="Evidence 找不到"):
        record_to_label_studio_task(record)


def test_label_config_uses_production_enums_and_no_json_editor() -> None:
    config = build_labeling_config(["artificial_intelligence"])
    assert 'Choice value="senior"' in config
    assert 'Choice value="programming_language"' in config
    assert 'Choice value="required"' in config
    assert "parsed_prediction" in config
    assert "JSON" not in config


def test_reviewer_assignment_is_balanced_and_reproducible() -> None:
    records = [_record(f"record_{index}") for index in range(40)]
    first = assign_reviewers(
        records,
        reviewers=["r1", "r2", "r3", "r4"],
        seed=42,
        batch_name="gold_001",
    )
    second = assign_reviewers(
        list(reversed(records)),
        reviewers=["r1", "r2", "r3", "r4"],
        seed=42,
        batch_name="gold_001",
    )
    assert [
        (item.record_id, item.assigned_reviewer, item.secondary_reviewer)
        for item in first
    ] == [
        (item.record_id, item.assigned_reviewer, item.secondary_reviewer)
        for item in second
    ]
    counts: dict[str, int] = {}
    for item in first:
        assert item.assigned_reviewer is not None
        counts[item.assigned_reviewer] = counts.get(item.assigned_reviewer, 0) + 1
    assert max(counts.values()) - min(counts.values()) <= 1
    assert sum(item.secondary_reviewer is not None for item in first) >= 1


def test_client_retries_transient_error_without_exposing_token() -> None:
    attempts = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx2.Response(503, json={"detail": "retry"}, request=request)
        return httpx2.Response(
            200,
            json={"count": 0, "results": [], "next": None},
            request=request,
        )

    async def run() -> bool:
        async with LabelStudioClient(
            base_url="http://label-studio.test",
            api_token="secret-token",
            max_retries=1,
            transport=httpx2.MockTransport(handler),
        ) as client:
            return await client.health()

    assert asyncio.run(run())
    assert attempts == 2


def test_client_accepts_community_task_pagination_shape() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={
                "tasks": [{"id": 1, "data": {"record_id": "record_1"}}],
                "total": 1,
                "total_annotations": 0,
                "total_predictions": 1,
            },
            request=request,
        )

    async def run() -> list[dict[str, Any]]:
        async with LabelStudioClient(
            base_url="http://label-studio.test",
            api_token="secret-token",
            transport=httpx2.MockTransport(handler),
        ) as client:
            return await client.list_tasks(1)

    assert asyncio.run(run()) == [{"id": 1, "data": {"record_id": "record_1"}}]


class _FakeTaskClient:
    def __init__(self) -> None:
        self.import_calls = 0
        self.tasks: list[dict[str, Any]] = []

    async def list_tasks(self, _project_id: int) -> list[dict[str, Any]]:
        return self.tasks

    async def import_tasks(
        self,
        _project_id: int,
        tasks: list[dict[str, Any]],
    ) -> dict[str, Any]:
        self.import_calls += 1
        self.tasks.extend(
            {"id": index + 1, **task, "total_annotations": 0}
            for index, task in enumerate(tasks)
        )
        return {"task_count": len(tasks)}


def test_task_sync_is_idempotent() -> None:
    client = _FakeTaskClient()
    service = LabelStudioTaskService(client)  # type: ignore[arg-type]

    async def run() -> tuple[dict[str, int], dict[str, int]]:
        first = await service.sync_tasks(project_id=1, records=[_record()])
        second = await service.sync_tasks(project_id=1, records=[_record()])
        return first, second

    first, second = asyncio.run(run())
    assert first == {"created": 1}
    assert second == {"skipped_unchanged": 1}
    assert client.import_calls == 1
