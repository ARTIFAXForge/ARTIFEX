"""Diagnose the real local BGE reranker without API or database dependencies."""

from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import json
import platform
from pathlib import Path
from time import perf_counter

from artifex.core.settings import Settings
from artifex.rag.reranker import BGERerankerProvider, RerankDocument


def _version(distribution: str) -> str | None:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


def _runtime() -> dict[str, object]:
    try:
        import torch

        cuda_available = bool(torch.cuda.is_available())
        return {
            "torch_version": torch.__version__,
            "cuda_available": cuda_available,
            "cuda_device_count": torch.cuda.device_count(),
            "gpu_name": torch.cuda.get_device_name(0) if cuda_available else None,
        }
    except ImportError:
        return {
            "torch_version": None,
            "cuda_available": False,
            "cuda_device_count": 0,
            "gpu_name": None,
        }


async def _measure(provider: BGERerankerProvider, documents: list[RerankDocument]) -> dict[str, object]:
    started = perf_counter()
    try:
        result = await provider.rerank(query="Python", documents=documents, top_k=len(documents))
    except Exception as error:
        return {
            "status": "FAIL",
            "elapsed_ms": round((perf_counter() - started) * 1000),
            "exception_type": type(error).__name__,
            "exception_message": str(error),
        }
    return {
        "status": "PASS",
        "elapsed_ms": round((perf_counter() - started) * 1000),
        "result_count": len(result),
        "top_ids": [item.evidence_id for item in result[:5]],
        "scores_present": all(item.raw_score is not None or item.score is not None for item in result),
        "ranks_present": all(item.rank > 0 for item in result),
    }


async def _run(args: argparse.Namespace) -> dict[str, object]:
    settings = Settings()
    cache_dir = args.cache_dir or settings.evidence_rerank_cache_dir
    provider = BGERerankerProvider(
        model_name=args.model or settings.evidence_rerank_model,
        batch_size=args.batch_size or settings.evidence_rerank_batch_size,
        use_fp16=settings.evidence_rerank_use_fp16,
        timeout_ms=args.timeout_ms or settings.evidence_rerank_timeout_ms,
        device=args.device or settings.evidence_rerank_device,
        cache_dir=cache_dir,
        max_length=args.max_length or settings.evidence_rerank_max_length,
        query_max_length=settings.evidence_rerank_query_max_length,
    )
    passage = "AI Agent Engineer requires Python and retrieval evidence. "
    documents = [
        RerankDocument(f"diagnostic-{index:02d}", (passage * max(1, args.passage_chars // len(passage)))[:args.passage_chars])
        for index in range(1, 21)
    ]
    report: dict[str, object] = {
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "flagembedding_version": _version("FlagEmbedding"),
        "configured": {
            "model": provider.model_name,
            "cache_dir": cache_dir,
            "device_requested": provider.device_requested,
            "fp16_requested": provider.use_fp16,
            "timeout_ms": provider.timeout_ms,
            "batch_size": provider.batch_size,
        },
        **_runtime(),
    }
    try:
        started = perf_counter()
        await provider.warmup()
        report["warmup_call_ms"] = round((perf_counter() - started) * 1000)
        report["provider"] = provider.diagnostics()
        report["three_pair_inference"] = await _measure(provider, documents[:3])
        report["twenty_pair_inference_first"] = await _measure(provider, documents)
        report["twenty_pair_inference_second"] = await _measure(provider, documents)
        report["status"] = "PASS"
    except Exception as error:
        report["status"] = "FAIL"
        report["exception_type"] = type(error).__name__
        report["exception_message"] = str(error)
        report["provider"] = provider.diagnostics()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model")
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--device", choices=("auto", "cpu", "cuda", "cuda:0"))
    parser.add_argument("--timeout-ms", type=int)
    parser.add_argument("--batch-size", type=int)
    parser.add_argument("--passage-chars", type=int, default=120, help="Synthetic passage length for the 20-pair test")
    parser.add_argument("--max-length", type=int, help="Override passage token budget")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = asyncio.run(_run(args))
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
