"""Relabel only the field-related values in completed dataset records.

使用方法（在 ``backend/`` 目录执行）::

    uv run python tools/relabel_dataset_fields.py \
      --input-records data/dataset_build/records.jsonl \
      --field-catalog data/field_catalog.json \
      --output data/dataset_build/relabeled_records.jsonl \
      --only-unrelabeled

该工具只重新标注领域相关字段，并支持 ``--resume``、分批和置信度筛选。
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from artifex.core.settings import Settings
from artifex.evaluation.dataset_io import read_jsonl
from artifex.evaluation.field_relabel import FieldRelabelBuilder, LLMFieldClassifier
from artifex.llm import create_llm_runtime
from artifex.ontology import load_field_catalog


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="只重标 JD 数据集的 field 相关量。")
    parser.add_argument("--input-records", type=Path, required=True)
    parser.add_argument("--field-catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int)
    parser.add_argument(
        "--field-confidence-below",
        type=float,
        help="只处理现有 field_confidence 严格小于该值的记录。",
    )
    parser.add_argument(
        "--only-unrelabeled",
        action="store_true",
        help="只处理尚未包含 field_relabel_version 的记录。",
    )
    parser.add_argument("--concurrency", type=int, default=50)
    parser.add_argument("--batch-size", type=int, default=25)
    parser.add_argument("--max-attempts", type=int, default=2)
    parser.add_argument(
        "--resume",
        action=argparse.BooleanOptionalAction,
        default=True,
    )
    return parser.parse_args()


async def run(args: argparse.Namespace):
    records = read_jsonl(args.input_records)
    eligible = records
    if args.only_unrelabeled:
        eligible = [
            record for record in eligible if record.field_relabel_version is None
        ]
    if args.field_confidence_below is not None:
        if not 0 <= args.field_confidence_below <= 1:
            raise ValueError("--field-confidence-below 必须在 0 到 1 之间")
        eligible = [
            record
            for record in eligible
            if record.annotation is not None
            and record.annotation.get("field_confidence") is not None
            and float(record.annotation["field_confidence"])
            < args.field_confidence_below
        ]
    end = None if args.limit is None else args.offset + args.limit
    targets = eligible[args.offset:end]
    fields = load_field_catalog(args.field_catalog)
    settings = Settings()
    llm_runtime = create_llm_runtime(settings)
    try:
        builder = FieldRelabelBuilder(
            LLMFieldClassifier(llm_runtime, settings),
            fields=fields,
            concurrency=args.concurrency,
            batch_size=args.batch_size,
            max_attempts=args.max_attempts,
        )
        return await builder.build(
            records,
            args.output,
            resume=args.resume,
            target_record_ids={record.record_id for record in targets},
        )
    finally:
        await llm_runtime.close()


def main() -> None:
    args = parse_args()
    records = asyncio.run(run(args))
    succeeded = sum(record.field_relabel_version is not None for record in records)
    input_tokens = sum(record.field_relabel_input_tokens or 0 for record in records)
    output_tokens = sum(record.field_relabel_output_tokens or 0 for record in records)
    cache_tokens = sum(record.field_relabel_cache_read_tokens or 0 for record in records)
    print(
        f"field relabel finished: total={len(records)} succeeded={succeeded} "
        f"input_tokens={input_tokens} output_tokens={output_tokens} "
        f"cache_read_tokens={cache_tokens}"
    )


if __name__ == "__main__":
    main()
