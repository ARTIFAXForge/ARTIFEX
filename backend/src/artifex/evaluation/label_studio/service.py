from __future__ import annotations

import asyncio
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import random
from typing import Any

from artifex.evaluation.dataset_io import write_json
from artifex.evaluation.dataset_models import DatasetRecord, DatasetType
from artifex.evaluation.dataset_quality import validate_annotation

from .client import LabelStudioClient
from .config import DEFAULT_PROJECTS, build_labeling_config
from .converters import (
    annotation_to_review,
    prepare_label_studio_tasks,
)


class LabelStudioProjectService:
    def __init__(self, client: LabelStudioClient) -> None:
        self._client = client

    async def ensure_projects(
        self,
        *,
        project_names: dict[str, str],
        field_codes: list[str],
        selected: set[str] | None = None,
        update_config: bool = False,
        dry_run: bool = False,
    ) -> dict[str, int | None]:
        unknown = set(project_names) - set(DEFAULT_PROJECTS)
        if unknown:
            raise ValueError(f"未知 Label Studio 项目别名: {sorted(unknown)}")
        existing = await self._client.list_projects()
        by_title: dict[str, list[dict[str, Any]]] = {}
        for project in existing:
            by_title.setdefault(str(project.get("title")), []).append(project)
        result: dict[str, int | None] = {}
        for alias, title in project_names.items():
            if selected is not None and alias not in selected:
                continue
            hard_cases = alias in {"hard_cases", "silver_c"}
            label_config = build_labeling_config(
                field_codes,
                hard_cases=hard_cases,
            )
            matches = by_title.get(title, [])
            if len(matches) > 1:
                raise ValueError(f"Label Studio 项目名称不唯一: {title}")
            if matches:
                project_id = int(matches[0]["id"])
                if update_config and not dry_run:
                    await self._client.validate_label_config(project_id, label_config)
                    await self._client.update_project(
                        project_id, label_config=label_config
                    )
                result[alias] = project_id
                continue
            if dry_run:
                result[alias] = None
                continue
            created = await self._client.create_project(
                title=title,
                label_config=label_config,
                description=(
                    "ARTIFEX JD Hard Case 分诊与结构化抽取人工审核；"
                    "生产 Schema 1.3.0。"
                    if hard_cases
                    else "ARTIFEX JD 结构化抽取人工审核；生产 Schema 1.3.0。"
                ),
            )
            result[alias] = int(created["id"])
        return result


class LabelStudioTaskService:
    def __init__(self, client: LabelStudioClient) -> None:
        self._client = client

    async def sync_tasks(
        self,
        *,
        project_id: int,
        records: list[DatasetRecord],
        batch_size: int = 100,
        update_concurrency: int = 8,
        update_unannotated_predictions: bool = False,
        dry_run: bool = False,
    ) -> dict[str, int]:
        if update_concurrency < 1:
            raise ValueError("update_concurrency 必须大于 0")
        existing = await self._client.list_tasks(project_id)
        by_record_id = {
            str(task["data"]["record_id"]): task
            for task in existing
            if isinstance(task.get("data"), dict) and task["data"].get("record_id")
        }
        stats: Counter[str] = Counter()
        pending: list[dict[str, Any]] = []
        updates: list[tuple[dict[str, Any], dict[str, Any]]] = []
        preparation = prepare_label_studio_tasks(records)
        if preparation.failures:
            stats["routed_out"] = len(preparation.failures)
        for record, task in zip(
            preparation.records,
            preparation.tasks,
            strict=True,
        ):
            current = by_record_id.get(record.record_id)
            if current is None:
                pending.append(task)
                stats["created"] += 1
                continue
            if _has_annotations(current):
                stats["skipped_annotated"] += 1
                continue
            current_data = current.get("data")
            expected_fingerprint = task["data"]["task_fingerprint"]
            current_fingerprint = (
                current_data.get("task_fingerprint")
                if isinstance(current_data, dict)
                else None
            )
            if current_fingerprint == expected_fingerprint:
                stats["skipped_unchanged"] += 1
                continue
            if not update_unannotated_predictions:
                stats["skipped_changed"] += 1
                continue
            stats["updated"] += 1
            if dry_run:
                continue
            updates.append((current, task))

        semaphore = asyncio.Semaphore(update_concurrency)

        async def update_existing(
            current: dict[str, Any],
            task: dict[str, Any],
        ) -> None:
            async with semaphore:
                task_id = int(current["id"])
                await self._client.update_task_data(task_id, task["data"])
                current_data = current.get("data")
                current_prediction_fingerprint = (
                    current_data.get("prediction_fingerprint")
                    if isinstance(current_data, dict)
                    else None
                )
                if (
                    current_prediction_fingerprint
                    == task["data"]["prediction_fingerprint"]
                ):
                    return
                predictions = current.get("predictions")
                prediction = task["predictions"][0]
                if isinstance(predictions, list) and predictions:
                    await self._client.update_prediction(
                        int(predictions[0]["id"]), prediction
                    )
                else:
                    await self._client.import_predictions(
                        project_id,
                        [{**prediction, "task": task_id}],
                    )

        if updates:
            await asyncio.gather(
                *(update_existing(current, task) for current, task in updates)
            )

        if not dry_run:
            for index in range(0, len(pending), batch_size):
                await self._client.import_tasks(
                    project_id,
                    pending[index : index + batch_size],
                )
        return dict(stats)


class LabelStudioReviewService:
    def __init__(self, client: LabelStudioClient) -> None:
        self._client = client

    async def pull_and_validate(
        self,
        *,
        project_id: int,
        records: list[DatasetRecord],
        output_dir: Path,
    ) -> dict[str, int]:
        tasks = await self._client.export_project(project_id)
        output_dir.mkdir(parents=True, exist_ok=True)
        write_json(output_dir / "label_studio_export.json", tasks)
        record_by_id = {record.record_id: record for record in records}
        raw_rows: list[dict[str, Any]] = []
        valid_lines: list[str] = []
        diff_lines: list[str] = []
        rework_lines: list[str] = []
        stats: Counter[str] = Counter()
        for task in tasks:
            annotations = task.get("annotations")
            if not isinstance(annotations, list) or not annotations:
                stats["unreviewed"] += 1
                continue
            for annotation in annotations:
                raw_row = {
                    "project_id": project_id,
                    "task_id": task.get("id"),
                    "annotation_id": (
                        annotation.get("id") if isinstance(annotation, dict) else None
                    ),
                    "updated_at": (
                        annotation.get("updated_at")
                        if isinstance(annotation, dict)
                        else None
                    ),
                    "raw_annotation": annotation,
                }
                raw_row["fingerprint"] = sha256(
                    json.dumps(
                        annotation,
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode()
                ).hexdigest()
                raw_rows.append(raw_row)
                try:
                    if not isinstance(annotation, dict):
                        raise ValueError("Annotation 不是对象")
                    data = task.get("data")
                    task_record_id = (
                        str(data.get("record_id"))
                        if isinstance(data, dict) and data.get("record_id")
                        else ""
                    )
                    record = record_by_id.get(task_record_id)
                    if record is None:
                        raise ValueError(f"未知 record_id: {task_record_id}")
                    submission, diff = annotation_to_review(
                        task,
                        annotation,
                        source_record=record,
                    )
                    if submission.reviewed_annotation is not None:
                        field_codes = {
                            str(field["code"])
                            for field in record.field_catalog
                            if field.get("code")
                        }
                        _, validation, _ = validate_annotation(
                            submission.reviewed_annotation,
                            cleaning_result=record.cleaning_result,
                            published_field_codes=field_codes,
                        )
                        if not validation.schema_valid or not validation.evidence_valid:
                            raise ValueError(
                                "审核结果未通过生产 Schema/Evidence: "
                                + "; ".join(validation.schema_errors)
                            )
                    valid_lines.append(submission.model_dump_json())
                    diff_lines.append(
                        json.dumps(diff, ensure_ascii=False, separators=(",", ":"))
                    )
                    stats[str(submission.review_status)] += 1
                except Exception as error:
                    rework_lines.append(
                        json.dumps(
                            {
                                "task_id": task.get("id"),
                                "annotation": annotation,
                                "error_type": type(error).__name__,
                                "error_message": str(error),
                            },
                            ensure_ascii=False,
                            separators=(",", ":"),
                        )
                    )
                    stats["rework"] += 1
        write_json(output_dir / "raw_annotations.json", raw_rows)
        _atomic_lines(output_dir / "validated_reviews.jsonl", valid_lines)
        _atomic_lines(output_dir / "review_diffs.jsonl", diff_lines)
        _atomic_lines(output_dir / "rework_queue.jsonl", rework_lines)
        return dict(stats)


def assign_reviewers(
    records: list[DatasetRecord],
    *,
    reviewers: list[str],
    seed: int,
    batch_name: str,
) -> list[DatasetRecord]:
    if len(reviewers) < 1 or len(set(reviewers)) != len(reviewers):
        raise ValueError("reviewers 必须是非空且不重复的审核人列表")
    rng = random.Random(seed)
    reviewer_order = list(reviewers)
    rng.shuffle(reviewer_order)
    ordered = sorted(
        records,
        key=lambda record: (
            record.industry or "",
            _field_code(record),
            record.quality.difficulty,
            len(record.raw_text) // 500,
            sha256(f"{seed}:{record.record_id}".encode()).hexdigest(),
        ),
    )
    double_review_ratio = {
        DatasetType.GOLD_CANDIDATE: 0.10,
        DatasetType.DEV_CANDIDATE: 0.15,
        DatasetType.TEST_CANDIDATE: 0.20,
    }
    result: list[DatasetRecord] = []
    for index, source in enumerate(ordered):
        record = source.model_copy(deep=True)
        primary_index = index % len(reviewer_order)
        record.assigned_reviewer = reviewer_order[primary_index]
        record.review_batch = batch_name
        ratio = double_review_ratio.get(record.dataset_type, 0)
        selector = (
            int(
                sha256(f"secondary:{seed}:{record.record_id}".encode()).hexdigest()[:8],
                16,
            )
            / 0xFFFFFFFF
        )
        if selector < ratio and len(reviewer_order) > 1:
            record.secondary_reviewer = reviewer_order[
                (primary_index + 1) % len(reviewer_order)
            ]
        result.append(record)
    return sorted(result, key=lambda record: record.record_id)


def _field_code(record: DatasetRecord) -> str:
    if isinstance(record.annotation, dict):
        return str(record.annotation.get("field", ""))
    return ""


def _has_annotations(task: dict[str, Any]) -> bool:
    annotations = task.get("annotations")
    return (
        isinstance(annotations, list)
        and bool(annotations)
        or int(task.get("total_annotations") or 0) > 0
    )


async def resolve_project_id(
    client: LabelStudioClient,
    *,
    project_alias: str,
    project_config: dict[str, Any],
) -> int:
    projects = project_config.get("projects")
    if not isinstance(projects, dict) or project_alias not in projects:
        raise ValueError(f"配置中不存在项目别名: {project_alias}")
    configured = projects[project_alias]
    if not isinstance(configured, dict):
        raise ValueError(f"项目配置无效: {project_alias}")
    project_id = configured.get("id")
    if isinstance(project_id, int):
        project = await client.get_project(project_id)
        expected_name = configured.get("name")
        if expected_name and project.get("title") != expected_name:
            raise ValueError(
                f"项目 ID {project_id} 的名称与配置不一致: {project.get('title')}"
            )
        return project_id
    title = configured.get("name")
    matches = [
        project
        for project in await client.list_projects()
        if project.get("title") == title
    ]
    if len(matches) != 1:
        raise ValueError(f"无法唯一定位 Label Studio 项目: {project_alias}/{title}")
    return int(matches[0]["id"])


def _atomic_lines(path: Path, lines: list[str]) -> None:
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(
        "\n".join(lines) + ("\n" if lines else ""),
        encoding="utf-8",
    )
    temporary.replace(path)


__all__ = [
    "LabelStudioProjectService",
    "LabelStudioReviewService",
    "LabelStudioTaskService",
    "assign_reviewers",
    "resolve_project_id",
]
