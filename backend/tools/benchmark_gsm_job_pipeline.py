"""运行真实的 JD 抽取，然后对 GSM 风格的技能阻断进行基准测试。

本脚本不会向 PostgreSQL 写入技能或执行任何合并操作。LLM 抽取阶段复用
ARTIFEX 生产环境的 ``JobPostingExtractor`` 和 ``DatasetBuilder``，随后针对
输入职位中抽取出的全部不重复技能运行离线 GSM 基准测试。

在 backend/ 目录下运行：

    uv run python tools/benchmark_gsm_job_pipeline.py \
      --input-jobs input_jobs.jsonl \
      --train-input ..\\测试集\\dev_input.jsonl \
      --train-gold ..\\测试集\\dev_gold.jsonl \
      --top-n 20
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import selectors
import sys
import time
import tracemalloc
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np

from artifex.core.settings import Settings
from artifex.evaluation.dataset_builder import (
    DatasetBuilder,
    assert_production_extractor_compatible,
    model_provider_from_url,
)
from artifex.evaluation.dataset_io import (
    load_json_records,
    read_jsonl,
    write_json,
    write_jsonl,
)
from artifex.evaluation.dataset_models import DatasetExtractionStatus
from artifex.extraction import JobPostingExtractor
from artifex.llm import create_llm_runtime
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.ontology import FieldCatalogEntry
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.fields import OccupationFieldRepository


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "input_jobs.jsonl"
DEFAULT_TRAIN_INPUT = ROOT.parent / "测试集" / "dev_input.jsonl"
DEFAULT_TRAIN_GOLD = ROOT.parent / "测试集" / "dev_gold.jsonl"
GSM_PATH = Path(__file__).with_name("benchmark_gsm_skill_blocking.py")


def load_gsm_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "artifex_gsm_benchmark",
        GSM_PATH,
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load GSM benchmark: {GSM_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        # dataclasses resolves postponed annotations through sys.modules while
        # importing the sibling tool.
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(spec.name, None)
        raise
    return module


async def monitor_extraction(state_path: Path, total: int, stop: asyncio.Event) -> None:
    last = -1
    while not stop.is_set():
        count = 0
        if state_path.is_file():
            count = sum(1 for line in state_path.read_text(encoding="utf-8").splitlines() if line.strip())
        if count != last:
            last = count
            print(f"\r[extract] [{('#' * int(28 * count / max(total, 1))) + ('.' * max(0, 28 - int(28 * count / max(total, 1))))}] {count}/{total}  LLM JD 抽取", end="", flush=True)
        await asyncio.sleep(0.5)
    print(flush=True)


async def extract_jobs(args: argparse.Namespace) -> tuple[list[Any], dict[str, Any]]:
    if args.input_jobs.suffix.lower() == ".jsonl":
        try:
            # Prefer complete DatasetRecord JSONL, which preserves prior
            # cleaning metadata and stable record IDs.
            records = read_jsonl(args.input_jobs)
            if args.limit is not None:
                records = records[: args.limit]
        except ValueError:
            # Also accept raw {title, raw_text, ...} JSONL for fresh LLM
            # extraction fixtures.
            records = load_json_records(args.input_jobs, limit=args.limit)
    else:
        records = load_json_records(args.input_jobs, limit=args.limit)
    if not records:
        raise RuntimeError("input_jobs.jsonl 没有可处理的 JD")
    # input_jobs.jsonl may already contain a prior annotation.  Clear only
    # extraction state so this experiment really calls the configured LLM;
    # raw_text and cleaning_result remain unchanged.
    records = [
        record.model_copy(
            update={
                "extraction_status": DatasetExtractionStatus.PENDING,
                "extraction_fingerprint": None,
                "annotation": None,
                "extraction_run_id": None,
                "reused_history": False,
            }
        )
        for record in records
    ]
    print(f"[extract] 输入读取完成: jobs={len(records)}", flush=True)

    settings = Settings()
    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(
        engine, workspace_id=args.workspace_id
    )
    llm_runtime = None
    try:
        llm_runtime = create_llm_runtime(settings, scenario="job_extraction")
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
        if not field_catalog:
            raise RuntimeError("数据库中没有已发布岗位领域，无法执行生产抽取器")
        extractor = JobPostingExtractor(llm_runtime, settings)
        assert_production_extractor_compatible(extractor)

        async def no_history(_: str) -> None:
            # This experiment is intended to call the configured LLM.  It does
            # not reuse historical extraction rows.
            return None

        output_dir = args.extraction_output
        output_dir.mkdir(parents=True, exist_ok=True)
        builder = DatasetBuilder(
            extractor,
            fields=field_catalog,
            historical_lookup=no_history,
            model_provider=model_provider_from_url(
                settings.llm_profile("job_extraction").base_url
            ),
            concurrency=args.extract_concurrency,
            requests_per_minute=args.requests_per_minute,
            max_attempts=args.max_attempts,
            consistency_runs=args.consistency_runs,
            repeat_high_risk_only=not args.repeat_all,
        )
        stop = asyncio.Event()
        monitor = asyncio.create_task(
            monitor_extraction(output_dir / "build_state.jsonl", len(records), stop)
        )
        started = time.perf_counter()
        try:
            results = await builder.build(records, output_dir, resume=False)
        finally:
            stop.set()
            await monitor
        elapsed = time.perf_counter() - started
        write_jsonl(output_dir / "records.jsonl", results)
        succeeded = sum(record.extraction_status == "succeeded" for record in results)
        failed = len(results) - succeeded
        reused = sum(bool(record.reused_history) for record in results)
        print(f"[extract] 抽取完成: succeeded={succeeded} failed={failed} reused={reused}", flush=True)
        return results, {
            "job_count": len(results),
            "succeeded": succeeded,
            "failed": failed,
            "reused_history": reused,
            "elapsed_seconds": elapsed,
            "output_dir": str(output_dir),
            "model": extractor.model_name,
            "concurrency": args.extract_concurrency,
        }
    finally:
        if llm_runtime is not None:
            await llm_runtime.close()
        await engine.dispose()


def extracted_skill_rows(records: list[Any]) -> tuple[list[dict[str, str]], dict[str, int]]:
    rows: list[dict[str, str]] = []
    mentions: dict[str, int] = {}
    for record in records:
        annotation = record.annotation or {}
        skills = annotation.get("skills", []) if isinstance(annotation, dict) else []
        if not isinstance(skills, list):
            continue
        names = [
            str(item.get("name", "")).strip()
            for item in skills
            if isinstance(item, dict) and str(item.get("name", "")).strip()
        ]
        for name in names:
            mentions[name] = mentions.get(name, 0) + 1
        for left, right in zip(names, names[1:]):
            rows.append({"term_a": left, "term_b": right})
    return rows, mentions


def run_blocking(args: argparse.Namespace, records: list[Any], extract_metrics: dict[str, Any]) -> dict[str, Any]:
    gsm = load_gsm_module()
    rows, mentions = extracted_skill_rows(records)
    terms = sorted(mentions, key=lambda value: gsm.normalize(value))
    pairs = gsm.full_pairs(len(terms))
    print(f"[gsm] 抽取技能汇总完成: unique_skills={len(terms)} mentions={sum(mentions.values())}", flush=True)
    print(f"[gsm] Baseline A 全量 pair: {len(pairs)}", flush=True)

    started = time.perf_counter()
    tracemalloc.start()
    features = gsm.build_features(terms, pairs)
    train_rows = gsm.load_jsonl(args.train_input)
    train_gold = gsm.load_gold(args.train_gold)
    merge_gold = gsm.load_gold(args.merge_gold) if args.merge_gold else []
    train_terms = gsm.unique_terms(train_rows)
    train_pairs = gsm.full_pairs(len(train_terms))
    train_features = gsm.build_features(train_terms, train_pairs)
    train_index = {
        gsm.pair_key(train_terms[p.left], train_terms[p.right]): index
        for index, p in enumerate(train_pairs)
    }
    train_labels, matched = gsm.labels_for(train_terms, train_gold, train_index)
    indexes = [
        train_index[gsm.pair_key(row.left, row.right)]
        for row in train_gold
        if gsm.pair_key(row.left, row.right) in train_index
    ]
    model = gsm.train_logistic(train_features[np.asarray(indexes)], train_labels)
    probabilities = gsm.predict(features, model)
    retained = gsm.prune(
        pairs,
        probabilities,
        len(terms),
        args.top_n,
        args.threshold,
        args.pruning,
    )
    merge_metrics = (
        gsm.evaluate(pairs, retained, terms, merge_gold) if merge_gold else None
    )
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    elapsed = time.perf_counter() - started
    result = {
        "format": "artifex-gsm-job-extraction-benchmark-v1",
        "input_jobs": str(args.input_jobs),
        "extraction": extract_metrics,
        "blocking": {
            "algorithm": "GSM-style supervised meta-blocking",
            "train_input": str(args.train_input),
            "train_gold": str(args.train_gold),
            "matched_train_gold": matched,
            "unique_skill_count": len(terms),
            "skill_mention_count": sum(mentions.values()),
            "full_pair_count": len(pairs),
            "filtered_pair_count": len(retained),
            "reduction_ratio": 1 - len(retained) / len(pairs) if pairs else 0.0,
            "pruning": {"mode": args.pruning, "top_n": args.top_n, "threshold": args.threshold},
            "gold_evaluation": merge_metrics,
            "elapsed_seconds": elapsed,
            "tracemalloc_peak_bytes": peak,
            "tracemalloc_current_bytes": current,
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.output, result)
    if args.candidates_output:
        args.candidates_output.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.candidates_output.with_name(
            f".{args.candidates_output.name}.tmp"
        )
        try:
            with temporary.open("w", encoding="utf-8") as stream:
                for index in sorted(
                    retained, key=lambda value: probabilities[value], reverse=True
                ):
                    pair = pairs[index]
                    stream.write(
                        json.dumps(
                            {
                                "term_a": terms[pair.left],
                                "term_b": terms[pair.right],
                                "score": float(probabilities[index]),
                                "mention_a": mentions[terms[pair.left]],
                                "mention_b": mentions[terms[pair.right]],
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
                stream.flush()
            temporary.replace(args.candidates_output)
        finally:
            temporary.unlink(missing_ok=True)
    report = [
        "# input_jobs.jsonl → JD 抽取 → GSM Blocking 实验报告", "",
        f"- JD 数量：`{extract_metrics['job_count']}`",
        f"- 抽取成功：`{extract_metrics['succeeded']}`",
        f"- 唯一技能：`{len(terms)}`",
        f"- 技能引用：`{sum(mentions.values())}`", "",
        "| 指标 | 结果 |", "|---|---:|",
        f"| Baseline A 全量 pair | {len(pairs)} |",
        f"| GSM 过滤后 pair | {len(retained)} |",
        f"| 候选减少率 | {result['blocking']['reduction_ratio']:.4f} |",
        f"| 抽取耗时（秒） | {extract_metrics['elapsed_seconds']:.4f} |",
        f"| GSM 耗时（秒） | {elapsed:.4f} |",
        f"| 抽取并发数 | {extract_metrics['concurrency']} |",
        f"| GSM 峰值 Python 分配（bytes） | {peak} |",
        "", 
        "> 由于真实 input_jobs.jsonl 没有技能合并 gold，本文只报告候选压缩和性能；blocking recall 需要另提供人工标注 pair。",
    ]
    if merge_metrics:
        report.extend(
            [
                "",
                f"| Gold blocking precision | {merge_metrics['blocking_precision']:.4f} |",
                f"| Gold blocking recall | {merge_metrics['blocking_recall']:.4f} |",
                f"| Gold blocking F1 | {merge_metrics['blocking_f1']:.4f} |",
            ]
        )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text("\n".join(report) + "\n", encoding="utf-8")
    print(f"[gsm] Experiment 完成: filtered_pairs={len(retained)} reduction={result['blocking']['reduction_ratio']:.2%}", flush=True)
    print(f"[gsm] 结果: {args.output}", flush=True)
    print(f"[gsm] 报告: {args.report}", flush=True)
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run LLM JD extraction and GSM skill blocking benchmark")
    parser.add_argument("--input-jobs", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--workspace-id", default=DEFAULT_WORKSPACE_ID)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--extract-concurrency", type=int, default=5)
    parser.add_argument("--requests-per-minute", type=float)
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--consistency-runs", type=int, default=1)
    parser.add_argument("--repeat-all", action="store_true")
    parser.add_argument("--extraction-output", type=Path, default=ROOT / "evaluation" / "gsm_job_extraction")
    parser.add_argument("--train-input", type=Path, default=DEFAULT_TRAIN_INPUT)
    parser.add_argument("--train-gold", type=Path, default=DEFAULT_TRAIN_GOLD)
    parser.add_argument("--merge-gold", type=Path)
    parser.add_argument("--pruning", choices=("topn", "threshold", "both"), default="topn")
    parser.add_argument("--top-n", type=int, default=20)
    parser.add_argument("--threshold", type=float, default=0.50)
    parser.add_argument("--output", type=Path, default=ROOT / "evaluation" / "gsm_job_pipeline.json")
    parser.add_argument("--report", type=Path, default=ROOT / "evaluation" / "gsm_job_pipeline.md")
    parser.add_argument("--candidates-output", type=Path)
    args = parser.parse_args()
    args.input_jobs = args.input_jobs.expanduser().resolve()
    args.train_input = args.train_input.expanduser().resolve()
    args.train_gold = args.train_gold.expanduser().resolve()
    if args.merge_gold:
        args.merge_gold = args.merge_gold.expanduser().resolve()
    args.extraction_output = args.extraction_output.expanduser().resolve()
    args.output = args.output.expanduser().resolve()
    args.report = args.report.expanduser().resolve()
    if args.candidates_output:
        args.candidates_output = args.candidates_output.expanduser().resolve()
    if (
        not args.input_jobs.is_file()
        or not args.train_input.is_file()
        or not args.train_gold.is_file()
        or (args.merge_gold is not None and not args.merge_gold.is_file())
    ):
        parser.error("input-jobs、train-input、train-gold 必须存在")
    if args.extract_concurrency < 1 or args.max_attempts < 1 or args.consistency_runs < 1:
        parser.error("抽取并发、重试次数和 consistency-runs 必须为正数")
    if args.limit is not None and args.limit < 1:
        parser.error("limit must be positive")
    if args.top_n < 1 or not 0 <= args.threshold <= 1:
        parser.error("top-n 必须为正数，threshold 必须在 [0,1] 范围")
    return args


async def async_main(args: argparse.Namespace) -> int:
    total_started = time.perf_counter()
    records, extraction_metrics = await extract_jobs(args)
    run_blocking(args, records, extraction_metrics)
    print(f"[e2e] 全流程完成: elapsed={time.perf_counter() - total_started:.2f}s", flush=True)
    return 0


def main() -> int:
    if sys.platform == "win32":
        return asyncio.run(
            async_main(parse_args()),
            loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
        )
    return asyncio.run(async_main(parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
