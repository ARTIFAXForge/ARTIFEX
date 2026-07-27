"""Pull, preserve and validate Label Studio annotations.

使用方法（在 ``backend/`` 目录执行）::

    uv run python tools/import_label_studio_annotations.py \
      --config ../configs/label_studio.yaml \
      --project gold \
      --dataset ../data/annotations/label_studio_tasks/gold/assigned_records.jsonl \
      --output ../data/annotations/label_studio_raw/gold

该工具按 ``record_id`` 关联原始 DatasetRecord，并保留 Label Studio 原始导出。
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from artifex.evaluation.dataset_io import read_jsonl
from artifex.evaluation.label_studio import (
    LabelStudioClient,
    LabelStudioReviewService,
    load_label_studio_config,
    resolve_project_id,
)
from artifex.evaluation.label_studio.config import LabelStudioSettings


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="拉取并校验 Label Studio 审核结果。")
    parser.add_argument("--config", type=Path, required=True)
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
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True)
    return parser.parse_args()


async def run(args: argparse.Namespace) -> dict[str, int]:
    config = load_label_studio_config(args.config)
    section = config.get("label_studio")
    if not isinstance(section, dict):
        raise ValueError("配置缺少 label_studio")
    dataset_path = (
        args.dataset / "assigned_records.jsonl"
        if args.dataset.is_dir()
        else args.dataset
    )
    records = read_jsonl(dataset_path)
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
        return await LabelStudioReviewService(client).pull_and_validate(
            project_id=project_id,
            records=records,
            output_dir=args.output,
        )


def main() -> None:
    stats = asyncio.run(run(parse_args()))
    print("Label Studio annotation import:", stats)


if __name__ == "__main__":
    main()
