"""使用生产提取器构建可恢复的 JD 抽取标注数据集。

使用方法（在 ``backend/`` 目录执行）::

    uv run python tools/build_extraction_dataset.py \
      --input-json /path/to/jobs.json \
      --output data/dataset_build \
      --prepare-only
    uv run python tools/build_extraction_dataset.py \
      --source database \
      --output data/dataset_build \
      --resume

``--prepare-only`` 只清洗输入，不连接数据库或调用远程模型；正常构建默认从
已有 ``build_state.jsonl`` 恢复。
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from artifex.core.settings import Settings
from artifex.evaluation.dataset_builder import (
    DatasetBuilder,
    assert_production_extractor_compatible,
    model_provider_from_url,
)
from artifex.evaluation.dataset_io import load_json_records, write_jsonl
from artifex.evaluation.dataset_models import DatasetRecord
from artifex.extraction import JobPostingExtractor
from artifex.llm import create_llm_runtime
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.ontology import FieldCatalogEntry
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.dataset import DatasetSourceRepository
from artifex.storage.postgres.extractions import ExtractionRepository
from artifex.storage.postgres.fields import OccupationFieldRepository


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="复用生产抽取链路构建可恢复的 JD 微调数据集标注。",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input-json", type=Path)
    source.add_argument("--source", choices=("database",))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--workspace-id",
        default=DEFAULT_WORKSPACE_ID,
        help=f"读取指定 Workspace 的数据，默认 {DEFAULT_WORKSPACE_ID}",
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument("--concurrency", type=int, default=5)
    parser.add_argument("--requests-per-minute", type=float)
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument(
        "--consistency-runs",
        type=int,
        default=1,
        help="困难样本总抽取次数；默认 1，不产生额外调用。",
    )
    parser.add_argument(
        "--repeat-all",
        action="store_true",
        help="对全部样本执行 consistency runs，而不只处理困难样本。",
    )
    parser.add_argument(
        "--resume",
        action=argparse.BooleanOptionalAction,
        default=True,
    )
    parser.add_argument(
        "--prepare-only",
        action="store_true",
        help="只清洗和写出输入记录，不连接数据库或调用远程模型。",
    )
    return parser.parse_args()


async def run(args: argparse.Namespace) -> list[DatasetRecord]:
    if args.input_json:
        records = load_json_records(args.input_json, limit=args.limit)
    else:
        records = []

    if args.prepare_only:
        if not args.input_json:
            raise ValueError("--prepare-only 当前要求使用 --input-json")
        write_jsonl(args.output / "records.jsonl", records)
        return records

    settings = Settings()
    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(
        engine,
        workspace_id=args.workspace_id,
    )
    llm_runtime = create_llm_runtime(settings, scenario="job_extraction")
    try:
        async with session_factory() as session:
            fields = await OccupationFieldRepository(session).list_published()
            field_catalog = tuple(
                FieldCatalogEntry(
                    code=field.code,
                    display_name=field.display_name,
                    description=field.description,
                )
                for field in fields
            )
            if args.source == "database":
                rows = await DatasetSourceRepository(
                    session
                ).list_canonical_cleaned_jobs(limit=args.limit)
                records = [
                    DatasetRecord(
                        record_id=row.raw_job_id,
                        raw_job_id=row.raw_job_id,
                        source=row.source,
                        external_id=row.external_id,
                        title=row.title,
                        company=row.company,
                        location=row.location,
                        raw_text=row.raw_text,
                        cleaning_result=row.cleaning_result,
                        content_hash=row.content_hash,
                    )
                    for row in rows
                ]
        if not field_catalog:
            raise RuntimeError("数据库中没有已发布岗位领域，无法调用生产抽取器")

        async def lookup(fingerprint: str):
            async with session_factory() as lookup_session:
                return await ExtractionRepository(
                    lookup_session
                ).find_succeeded_by_fingerprint(fingerprint)

        extractor = JobPostingExtractor(llm_runtime, settings)
        assert_production_extractor_compatible(extractor)
        builder = DatasetBuilder(
            extractor,
            fields=field_catalog,
            historical_lookup=lookup,
            model_provider=model_provider_from_url(
                settings.llm_profile("job_extraction").base_url
            ),
            concurrency=args.concurrency,
            requests_per_minute=args.requests_per_minute,
            max_attempts=args.max_attempts,
            consistency_runs=args.consistency_runs,
            repeat_high_risk_only=not args.repeat_all,
        )
        return await builder.build(records, args.output, resume=args.resume)
    finally:
        await llm_runtime.close()
        await engine.dispose()


def main() -> None:
    args = parse_args()
    records = asyncio.run(run(args))
    succeeded = sum(record.extraction_status == "succeeded" for record in records)
    reused = sum(record.reused_history for record in records)
    print(
        f"dataset build finished: total={len(records)} "
        f"succeeded={succeeded} reused_history={reused}"
    )


if __name__ == "__main__":
    main()
