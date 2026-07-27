"""Export reviewed ARTIFEX extraction annotations as messages JSONL.

使用方法（在 ``backend/`` 目录执行）::

    uv run python tools/export_finetuning_dataset.py \
      --input data/dataset_final/reviewed_records.jsonl \
      --output data/finetuning \
      --dataset-version jd-extraction-v1

只会把符合正式数据集状态要求的人工审核记录导出为微调 messages JSONL。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from artifex.evaluation import export_finetuning_dataset
from artifex.evaluation.dataset_io import fingerprint_file, read_jsonl


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="导出 JD 小模型微调 messages JSONL。")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dataset-version", required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--label-studio-project-ids",
        type=Path,
        help="setup_label_studio_projects.py 生成的 project_ids.json。",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    input_path = args.input
    if input_path.is_dir():
        reviewed = input_path / "reviewed_records.jsonl"
        input_path = (
            reviewed if reviewed.exists() else input_path / "classified_records.jsonl"
        )
    manifest = export_finetuning_dataset(
        read_jsonl(input_path),
        args.output,
        dataset_version=args.dataset_version,
        random_seed=args.seed,
        input_fingerprints={str(input_path): fingerprint_file(input_path)},
        label_studio_project_ids=(
            json.loads(args.label_studio_project_ids.read_text(encoding="utf-8"))
            if args.label_studio_project_ids
            else None
        ),
    )
    print("finetuning export finished:", manifest["counts"])


if __name__ == "__main__":
    main()
