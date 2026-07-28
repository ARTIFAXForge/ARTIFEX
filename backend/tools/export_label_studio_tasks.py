"""Export dataset candidates and optionally sync them to Label Studio.

使用方法（在 ``backend/`` 目录执行）::

    uv run python tools/export_label_studio_tasks.py \
      --input ../data/dataset_build/classified_records.jsonl \
      --config ../configs/label_studio.yaml \
      --dataset-category gold_candidate \
      --project gold \
      --output ../data/annotations/label_studio_tasks/gold

默认只生成本地任务文件；增加 ``--push`` 才会同步到 Label Studio。
``--dry-run`` 可预演远程变更。
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from artifex.evaluation.dataset_io import iter_jsonl, write_json, write_jsonl
from artifex.evaluation.dataset_models import DatasetType
from artifex.evaluation.label_studio import (
    LabelStudioClient,
    LabelStudioTaskService,
    assign_reviewers,
    load_label_studio_config,
    prepare_label_studio_tasks,
    resolve_project_id,
)
from artifex.evaluation.label_studio.config import LabelStudioSettings


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="导出或推送 Label Studio 预标注任务。")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument(
        "--dataset-category",
        choices=[item.value for item in DatasetType],
        required=True,
    )
    parser.add_argument(
        "--project",
        choices=(
            "gold",
            "dev",
            "test",
            "hard_cases",
            "silver_a",
            "silver_b",
            "silver_c",
        ),
        required=True,
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--reviewer")
    parser.add_argument("--review-batch", default="batch_001")
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--update-concurrency", type=int, default=8)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--push", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--update-unannotated-predictions", action="store_true")
    return parser.parse_args()


async def run(args: argparse.Namespace) -> dict[str, int]:
    input_path = (
        args.input / "classified_records.jsonl" if args.input.is_dir() else args.input
    )
    records = [
        record
        for record in iter_jsonl(input_path)
        if record.dataset_type == DatasetType(args.dataset_category)
    ]
    records = records[args.offset :]
    if args.limit is not None:
        records = records[: args.limit]
    config = load_label_studio_config(args.config)
    reviewers = (
        [args.reviewer]
        if args.reviewer
        else [str(value) for value in config.get("reviewers", [])]
    )
    records = assign_reviewers(
        records,
        reviewers=reviewers,
        seed=args.seed,
        batch_name=args.review_batch,
    )
    preparation = prepare_label_studio_tasks(records)
    exportable_records = list(preparation.records)
    args.output.mkdir(parents=True, exist_ok=True)
    write_jsonl(args.output / "assigned_records.jsonl", exportable_records)
    write_json(
        args.output / "label_studio_tasks.json",
        list(preparation.tasks),
    )
    write_jsonl(
        args.output / "non_exportable_records.jsonl",
        [failure.record for failure in preparation.failures],
    )
    write_json(
        args.output / "non_exportable_report.json",
        {
            "total": len(preparation.failures),
            "records": [
                {
                    "record_id": failure.record.record_id,
                    "dataset_type": failure.record.dataset_type.value,
                    "hard_case_reasons": [
                        reason.value
                        for reason in failure.record.hard_case_reasons
                    ],
                    "hard_case_level": (
                        failure.record.hard_case_level.value
                        if failure.record.hard_case_level is not None
                        else None
                    ),
                    "recommended_action": (
                        failure.record.recommended_action.value
                        if failure.record.recommended_action is not None
                        else None
                    ),
                    "error_type": failure.error_type,
                    "error_message": failure.error_message,
                }
                for failure in preparation.failures
            ],
        },
    )
    local_stats = {
        "prepared": len(exportable_records),
        "routed_out": len(preparation.failures),
    }
    if not args.push or not exportable_records:
        return local_stats
    section = config.get("label_studio")
    if not isinstance(section, dict):
        raise ValueError("配置缺少 label_studio")
    settings = LabelStudioSettings()
    async with LabelStudioClient(
        base_url=settings.base_url,
        api_token=settings.api_token.get_secret_value(),
        timeout_seconds=settings.timeout_seconds,
        max_retries=settings.max_retries,
    ) as client:
        project_id = await resolve_project_id(
            client,
            project_alias=args.project,
            project_config=section,
        )
        sync_stats = await LabelStudioTaskService(client).sync_tasks(
            project_id=project_id,
            records=exportable_records,
            batch_size=args.batch_size,
            update_concurrency=args.update_concurrency,
            update_unannotated_predictions=args.update_unannotated_predictions,
            dry_run=args.dry_run,
        )
        return {**local_stats, **sync_stats}


def main() -> None:
    args = parse_args()
    stats = asyncio.run(run(args))
    print("Label Studio task sync:", stats)


if __name__ == "__main__":
    main()
