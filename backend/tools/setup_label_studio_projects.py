"""Create or reuse the ARTIFEX Label Studio review projects.

使用方法（在 ``backend/`` 目录执行）::

    uv run python tools/setup_label_studio_projects.py \
      --config ../configs/label_studio.yaml \
      --all
    uv run python tools/setup_label_studio_projects.py \
      --config ../configs/label_studio.yaml \
      --all \
      --update-config

默认复用同名项目；只有 ``--update-config`` 会更新已有 Labeling Config。
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
from typing import Any

from artifex.evaluation.dataset_io import write_json
from artifex.evaluation.label_studio import (
    LabelStudioClient,
    LabelStudioProjectService,
    load_label_studio_config,
)
from artifex.evaluation.label_studio.config import LabelStudioSettings


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="初始化 Label Studio 审核项目。")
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
    )
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--update-config", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


async def run(args: argparse.Namespace) -> dict[str, int | None]:
    config = load_label_studio_config(args.config)
    section = _section(config)
    projects = section.get("projects")
    field_codes = config.get("field_codes")
    if not isinstance(projects, dict) or not isinstance(field_codes, list):
        raise ValueError("配置必须包含 label_studio.projects 和 field_codes")
    names = {
        alias: str(value["name"])
        for alias, value in projects.items()
        if isinstance(value, dict) and value.get("name")
    }
    selected = {args.project} if args.project else None
    settings = LabelStudioSettings()
    async with LabelStudioClient(
        base_url=settings.base_url,
        api_token=settings.api_token.get_secret_value(),
        timeout_seconds=settings.timeout_seconds,
        max_retries=settings.max_retries,
    ) as client:
        await client.health()
        result = await LabelStudioProjectService(client).ensure_projects(
            project_names=names,
            field_codes=[str(value) for value in field_codes],
            selected=selected,
            update_config=args.update_config,
            dry_run=args.dry_run,
        )
    if not args.dry_run:
        write_json(
            args.config.parents[1] / "runtime" / "label-studio" / "project_ids.json",
            result,
        )
    return result


def _section(config: dict[str, Any]) -> dict[str, Any]:
    value = config.get("label_studio")
    if not isinstance(value, dict):
        raise ValueError("配置缺少 label_studio")
    return value


def main() -> None:
    args = parse_args()
    if args.project and args.all:
        raise ValueError("--project 和 --all 不能同时使用")
    result = asyncio.run(run(args))
    print("Label Studio projects:", result)


if __name__ == "__main__":
    main()
