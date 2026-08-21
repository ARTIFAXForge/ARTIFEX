"""双向 ESCO 技能字段合并流程的 CPU 基准测试。

此基准测试测量本地 E5 + ESCO 候选阶段。默认不会调用 DeepSeek，因为 1,000 次实时
LLM 请求会产生外部费用，并使耗时依赖网络。输出包含估算独立调用成本所需的请求和
令牌统计信息。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
import tracemalloc
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).parents[1]
import sys

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.evaluate_paper_skill_match import (
    DEFAULT_MODEL,
    Progress,
    import_encoder,
    load_esco,
    load_jsonl_pairs,
    read_env,
    env_value,
    run_esco,
    translate_terms,
    classify_skill_pairs,
)


DEFAULT_INPUT = ROOT.parent / "测试集" / "dev_input.jsonl"
DEFAULT_ESCO = ROOT.parent / "参考项目" / "ESCO" / "skills_en.csv"


def _rss_bytes() -> int:
    try:
        import psutil

        return int(psutil.Process(os.getpid()).memory_info().rss)
    except Exception:
        return 0


def _make_cases(input_path: Path, count: int):
    source = load_jsonl_pairs(input_path)
    if not source:
        raise ValueError("benchmark input contains no pairs")
    return [
        replace(source[index % len(source)], case_id=f"benchmark-{index + 1:04d}")
        for index in range(count)
    ]


def _estimate_llm_usage(rows: list[dict], cases: list) -> dict[str, int]:
    unique_terms = len({term for case in cases for term in (case.left, case.right)})
    count = len(cases)
    translation_requests = unique_terms
    classification_requests = count
    translation_input_chars = unique_terms * 130
    classification_input_chars = sum(
        260 + sum(len(str(item["name"])) + 30 for item in row["candidates"])
        for row in rows
    )
    output_chars = count * 120
    return {
        "translation_requests": translation_requests,
        "unique_terms": unique_terms,
        "classification_requests": classification_requests,
        "total_requests": translation_requests + classification_requests,
        "estimated_input_tokens": (translation_input_chars + classification_input_chars) // 4,
        "estimated_output_tokens": output_chars // 4,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark CPU performance of skill-field merge retrieval")
    parser.add_argument("--count", type=int, default=1000)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--esco-csv", type=Path, default=DEFAULT_ESCO)
    parser.add_argument("--esco-cache", type=Path, default=ROOT / "evaluation" / "esco_e5_passages.npz")
    parser.add_argument("--model-path", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--top-k", type=int, default=40)
    parser.add_argument("--llm", action="store_true", help="make real DeepSeek translation and classification calls")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--base-url", default="")
    parser.add_argument("--api-key", default="")
    parser.add_argument("--llm-model", default="")
    parser.add_argument("--llm-concurrency", type=int, default=2)
    parser.add_argument("--llm-retries", type=int, default=2)
    parser.add_argument("--output", type=Path, default=ROOT / "evaluation" / "skill_field_merge_cpu_benchmark.json")
    args = parser.parse_args()
    if args.count < 1 or args.batch_size < 1 or args.top_k < 1:
        parser.error("--count, --batch-size, and --top-k must be positive")

    if args.llm_concurrency < 1 or args.llm_retries < 0:
        parser.error("--llm-concurrency must be positive and --llm-retries must be non-negative")
    cases = _make_cases(args.input, args.count)
    load_started = time.perf_counter()
    skills = load_esco(args.esco_csv)
    load_seconds = time.perf_counter() - load_started
    encode = import_encoder(args.model_path, args.batch_size, device="cpu")
    translations: dict[str, str] = {}
    llm_timing: dict[str, float] = {}
    llm_stats: dict[str, object] = {}
    if args.llm:
        env = read_env(args.env_file)
        base_url = args.base_url or env_value(env, "ARTIFEX_LLM_BASE_URL", "https://api.deepseek.com")
        api_key = args.api_key or env_value(env, "ARTIFEX_LLM_API_KEY")
        model_name = args.llm_model or env_value(env, "ARTIFEX_LLM_MODEL", "deepseek-chat")
        if not api_key:
            raise RuntimeError(f"LLM API key is missing; checked {args.env_file}")
        translation_started = time.perf_counter()
        translations = asyncio.run(translate_terms(
            [term for case in cases for term in (case.left, case.right)],
            base_url=base_url,
            api_key=api_key,
            model_name=model_name,
            retries=args.llm_retries,
        ))
        llm_timing["translation"] = time.perf_counter() - translation_started
    else:
        base_url = api_key = model_name = ""
    rss_before = _rss_bytes()
    tracemalloc.start()
    started = time.perf_counter()
    result = run_esco(
        cases,
        skills,
        encode,
        args.top_k,
        Progress(len(cases)),
        translations=translations,
        cache_path=args.esco_cache,
    )
    elapsed = time.perf_counter() - started
    if args.llm:
        classification_started = time.perf_counter()
        llm_stats = asyncio.run(classify_skill_pairs(
            result["rows"],
            base_url=base_url,
            api_key=api_key,
            model_name=model_name,
            concurrency=args.llm_concurrency,
            retries=args.llm_retries,
        ))
        llm_timing["classification"] = time.perf_counter() - classification_started
    _, python_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    rss_after = _rss_bytes()
    rows = result["rows"]
    benchmark = {
        "mode": "cpu_local_retrieval_only",
        "input": str(args.input),
        "esco_csv": str(args.esco_csv),
        "model_path": str(args.model_path),
        "count": args.count,
        "esco_skill_count": len(skills),
        "top_k": args.top_k,
        "batch_size": args.batch_size,
        "timing_seconds": {
            "esco_csv_load": round(load_seconds, 4),
            "e5_query_and_vectorized_retrieval": round(elapsed, 4),
            "total_local": round(load_seconds + elapsed, 4),
            "per_pair": round(elapsed / args.count, 6),
            "pairs_per_second": round(args.count / elapsed, 4) if elapsed else None,
        },
        "memory_bytes": {
            "rss_before": rss_before,
            "rss_after": rss_after,
            "rss_delta": max(0, rss_after - rss_before),
            "python_tracemalloc_peak": python_peak,
        },
        "llm_usage_estimate": _estimate_llm_usage(rows, cases),
        "note": "DeepSeek was not called; timing is local CPU E5 + ESCO retrieval only.",
    }
    if args.llm:
        relations: dict[str, int] = {}
        for row in result["rows"]:
            relation = str(row.get("llm_relation", "UNKNOWN"))
            relations[relation] = relations.get(relation, 0) + 1
        benchmark["mode"] = "cpu_local_retrieval_plus_real_deepseek"
        benchmark["timing_seconds"]["deepseek_translation"] = round(llm_timing["translation"], 4)
        benchmark["timing_seconds"]["deepseek_classification"] = round(llm_timing["classification"], 4)
        benchmark["timing_seconds"]["total_end_to_end"] = round(
            load_seconds + llm_timing["translation"] + elapsed + llm_timing["classification"], 4
        )
        benchmark["deepseek"] = {
            "base_url": base_url,
            "model": model_name,
            "concurrency": args.llm_concurrency,
            "retries": args.llm_retries,
            "stats": llm_stats,
            "relations": relations,
            "note": "Real DeepSeek API calls were made; estimated token usage is reported separately.",
        }
        benchmark["note"] = "Real DeepSeek calls were included in this benchmark."
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(benchmark, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(benchmark, ensure_ascii=False, indent=2))
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
