from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import json
from typing import Any
from xml.etree import ElementTree

import httpx2
import pytest

from artifex.cleaning import JobPostingCleaner
from artifex.evaluation.dataset_models import (
    DatasetRecord,
    DatasetType,
    HardCaseAction,
    HardCaseLevel,
    HardCaseReason,
    QualityReport,
)
from artifex.evaluation.label_studio import (
    AnnotationConversionError,
    LabelStudioClient,
    LabelStudioProjectService,
    LabelStudioTaskService,
    annotation_to_review,
    assign_reviewers,
    build_labeling_config,
    prepare_label_studio_tasks,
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
        "schema_version": "1.3.0",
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
        schema_version="1.3.0",
        prompt_version="1.3.0",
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


def test_task_keeps_only_review_fields_and_unicode_span_offsets() -> None:
    record = _record()
    task = record_to_label_studio_task(record)
    data = task["data"]
    assert data["dataset_candidate_type"] == "gold_candidate"
    assert set(data) == {
        "record_id",
        "dataset_candidate_type",
        "assigned_reviewer",
        "secondary_reviewer",
        "review_batch",
        "annotation_text",
        "prediction_summary",
        "task_summary",
        "hard_case_reasons",
        "hard_case_level",
        "recommended_action",
        "hard_case_summary",
        "prediction_fingerprint",
        "task_fingerprint",
    }
    assert "raw_model_output" not in json.dumps(task, ensure_ascii=False)
    assert "cleaning_segments" not in data
    assert "parsed_prediction" not in data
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


def test_hard_case_triage_is_exported_to_label_studio() -> None:
    record = _record()
    record.dataset_type = DatasetType.SILVER_C
    record.hard_case_reasons = [
        HardCaseReason.EVIDENCE_NOT_FOUND,
        HardCaseReason.LOW_REPEAT_CONSISTENCY,
    ]
    record.hard_case_level = HardCaseLevel.MEDIUM
    record.recommended_action = HardCaseAction.HUMAN_REVIEW

    task = record_to_label_studio_task(record)

    assert task["data"]["dataset_candidate_type"] == "hard_case"
    assert task["data"]["hard_case_reasons"] == [
        "evidence_not_found",
        "low_repeat_consistency",
    ]
    assert task["data"]["hard_case_level"] == "medium"
    assert task["data"]["recommended_action"] == "human_review"
    assert "medium / human_review" in task["data"]["task_summary"]


def test_task_preparation_routes_invalid_records_without_aborting_batch() -> None:
    valid = _record("record_valid")
    invalid = _record("record_invalid")
    invalid.annotation = None

    preparation = prepare_label_studio_tasks([invalid, valid])

    assert [record.record_id for record in preparation.records] == [
        "record_valid"
    ]
    assert [task["data"]["record_id"] for task in preparation.tasks] == [
        "record_valid"
    ]
    assert len(preparation.failures) == 1
    assert preparation.failures[0].record.record_id == "record_invalid"
    assert preparation.failures[0].error_type == "ValueError"
    assert "没有可导入的 Prediction" in preparation.failures[0].error_message


def test_approved_annotation_keeps_production_prediction() -> None:
    record = _record()
    task = record_to_label_studio_task(record)
    submission, diff = annotation_to_review(
        task,
        _review_annotation(task, status="approved"),
        source_record=record,
    )
    assert submission.record_id == record.record_id
    assert submission.reviewed_annotation == record.annotation
    assert submission.reviewer == "reviewer@example.com"
    assert diff["changed_fields"] == []


def test_modified_annotation_round_trips_to_production_schema() -> None:
    record = _record()
    task = record_to_label_studio_task(record)
    submission, _ = annotation_to_review(
        task,
        _review_annotation(task, status="modified"),
        source_record=record,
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


def test_modified_annotation_applies_global_confidence_and_skill_scores() -> None:
    record = _record()
    task = record_to_label_studio_task(record)
    annotation = _review_annotation(task, status="modified")
    results = annotation["result"]
    overall = next(
        item for item in results if item.get("from_name") == "overall_confidence"
    )
    overall["value"] = {"number": 0.88}
    skill_region = next(
        item
        for item in results
        if item.get("type") == "labels"
        and item.get("value", {}).get("labels") == ["SKILL_REQUIRED"]
    )
    region_id = skill_region["id"]
    skill_weight = next(
        item
        for item in results
        if item.get("id") == region_id
        and item.get("from_name") == "skill_weight"
    )
    skill_weight["value"] = {"text": ["0.75"]}
    skill_confidence = next(
        item
        for item in results
        if item.get("id") == region_id
        and item.get("from_name") == "item_confidence"
    )
    skill_confidence["value"] = {"text": ["0.85"]}

    submission, _ = annotation_to_review(
        task,
        annotation,
        source_record=record,
    )

    assert submission.reviewed_annotation is not None
    assert submission.reviewed_annotation["overall_confidence"] == 0.88
    skill = submission.reviewed_annotation["skills"][0]
    assert skill["weight"] == 0.75
    assert skill["confidence"] == 0.85


def test_partial_or_forged_span_is_rework_not_fabricated_evidence() -> None:
    record = _record()
    task = record_to_label_studio_task(record)
    annotation = _review_annotation(task, status="modified")
    span = next(item for item in annotation["result"] if item["type"] == "labels")
    span["value"] = dict(span["value"])
    span["value"]["end"] -= 1
    span["value"]["text"] = span["value"]["text"][:-1]
    with pytest.raises(AnnotationConversionError, match="完整清洗片段"):
        annotation_to_review(task, annotation, source_record=record)


def test_missing_evidence_segment_is_not_assigned_fake_offsets() -> None:
    record = _record()
    assert record.annotation is not None
    record.annotation["skills"][0]["evidence_segment_ids"] = ["seg_missing"]
    with pytest.raises(ValueError, match="Evidence 找不到"):
        record_to_label_studio_task(record)


def test_label_config_uses_fast_review_and_conditional_editing() -> None:
    config = build_labeling_config(["artificial_intelligence"])
    assert 'Choice value="senior"' in config
    assert 'Choice value="software_development"' in config
    assert 'Choice value="approved" html="直接通过" hotkey="1"' in config
    assert 'whenChoiceValue="modified"' in config
    assert 'whenChoiceValue="modified,uncertain,rejected"' in config
    assert 'html="必需技能"' in config
    assert 'Choices name="skill_requirement"' in config
    assert "全局置信度（均为 0 到 1，可直接修改）" in config
    assert "所选条目的置信度（0 到 1）" in config
    assert "所选技能的权重（0 到 1）" in config
    assert "点击上方 JD 中的彩色 Evidence 片段后编辑" in config
    assert 'placeholder="请输入 0 到 1，例如 0.80"' in config
    assert "raw_model_output" not in config
    assert "parsed_prediction" not in config
    assert "Hard Case 分诊" not in config


def test_hard_case_label_config_has_dedicated_triage_panel() -> None:
    config = build_labeling_config(
        ["artificial_intelligence"],
        hard_cases=True,
    )

    assert "Hard Case 分诊" in config
    assert "$hard_case_summary" in config
    assert 'Choice value="approved" html="确认可用" hotkey="1"' in config


def test_label_configs_are_well_formed_xml() -> None:
    ElementTree.fromstring(build_labeling_config(["artificial_intelligence"]))
    ElementTree.fromstring(
        build_labeling_config(
            ["artificial_intelligence"],
            hard_cases=True,
        )
    )


class _FakeProjectClient:
    def __init__(self) -> None:
        self.created: list[dict[str, Any]] = []

    async def list_projects(self) -> list[dict[str, Any]]:
        return []

    async def create_project(self, **payload: Any) -> dict[str, Any]:
        self.created.append(payload)
        return {"id": len(self.created)}


def test_project_service_uses_dedicated_hard_case_config() -> None:
    client = _FakeProjectClient()
    service = LabelStudioProjectService(client)  # type: ignore[arg-type]

    result = asyncio.run(
        service.ensure_projects(
            project_names={
                "gold": "JD-Gold-Review",
                "hard_cases": "JD-Hard-Cases-Review",
            },
            field_codes=["artificial_intelligence"],
        )
    )

    assert result == {"gold": 1, "hard_cases": 2}
    assert "Hard Case 分诊" not in client.created[0]["label_config"]
    assert "Hard Case 分诊" in client.created[1]["label_config"]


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


def test_client_retries_remote_protocol_disconnect() -> None:
    attempts = 0

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx2.RemoteProtocolError(
                "server disconnected",
                request=request,
            )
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
        self.task_update_calls = 0
        self.prediction_update_calls = 0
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

    async def update_task_data(
        self,
        task_id: int,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        self.task_update_calls += 1
        task = next(item for item in self.tasks if item["id"] == task_id)
        task["data"] = data
        return task

    async def update_prediction(
        self,
        _prediction_id: int,
        _prediction: dict[str, Any],
    ) -> dict[str, Any]:
        self.prediction_update_calls += 1
        return {}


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


def test_task_sync_routes_invalid_record_and_imports_valid_record() -> None:
    client = _FakeTaskClient()
    invalid = _record("record_invalid")
    invalid.annotation = None
    service = LabelStudioTaskService(client)  # type: ignore[arg-type]

    stats = asyncio.run(
        service.sync_tasks(
            project_id=1,
            records=[invalid, _record("record_valid")],
        )
    )

    assert stats == {"routed_out": 1, "created": 1}
    assert client.import_calls == 1
    assert [task["data"]["record_id"] for task in client.tasks] == [
        "record_valid"
    ]


def test_task_sync_updates_hard_case_metadata_without_rewriting_prediction() -> None:
    client = _FakeTaskClient()
    record = _record()
    record.dataset_type = DatasetType.SILVER_C
    original = record_to_label_studio_task(record)
    client.tasks = [
        {
            "id": 1,
            **original,
            "data": {
                key: value
                for key, value in original["data"].items()
                if key != "task_fingerprint"
            },
            "predictions": [{"id": 7, **original["predictions"][0]}],
            "total_annotations": 0,
        }
    ]
    record.hard_case_reasons = [HardCaseReason.LOW_QUALITY_SCORE]
    record.hard_case_level = HardCaseLevel.LOW
    record.recommended_action = HardCaseAction.DEFER
    service = LabelStudioTaskService(client)  # type: ignore[arg-type]

    stats = asyncio.run(
        service.sync_tasks(
            project_id=1,
            records=[record],
            update_unannotated_predictions=True,
        )
    )

    assert stats == {"updated": 1}
    assert client.task_update_calls == 1
    assert client.prediction_update_calls == 0
