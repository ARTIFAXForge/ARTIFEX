"""Merge human review submissions without overwriting model annotations.

使用方法（在 ``backend/`` 目录执行）::

    uv run python tools/merge_dataset_reviews.py \
      --dataset data/dataset_build \
      --reviews data/reviews/review_results.jsonl \
      --output data/dataset_final/reviewed_records.jsonl

省略 ``--output`` 时在数据集文件旁写入 ``reviewed_records.jsonl``。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from artifex.evaluation import ReviewSubmission, merge_reviews
from artifex.evaluation.dataset_io import read_jsonl, write_jsonl


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="合并 JD 数据集人工审核结果。")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--reviews", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    return parser.parse_args()


def load_reviews(path: Path) -> list[ReviewSubmission]:
    reviews: list[ReviewSubmission] = []
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                reviews.append(ReviewSubmission.model_validate(json.loads(line)))
            except Exception as error:
                raise ValueError(f"{path}:{line_number} 审核记录无效") from error
    return reviews


def main() -> None:
    args = parse_args()
    dataset_path = (
        args.dataset / "classified_records.jsonl"
        if args.dataset.is_dir()
        else args.dataset
    )
    output_path = args.output or dataset_path.with_name("reviewed_records.jsonl")
    records = merge_reviews(read_jsonl(dataset_path), load_reviews(args.reviews))
    write_jsonl(output_path, records)
    print(f"review merge finished: total={len(records)} output={output_path}")


if __name__ == "__main__":
    main()
